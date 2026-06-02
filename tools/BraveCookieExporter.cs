using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;

internal sealed class Program
{
    private static readonly string[] DefaultHostSuffixes = new[]
    {
        "youtube.com",
        "google.com",
        "googlevideo.com",
        "ytimg.com",
        "gstatic.com",
        "youtu.be",
    };

    private const long ChromeEpochOffsetMicroseconds = 11644473600000000L;

    public static int Main(string[] args)
    {
        try
        {
            Options options = Options.Parse(args);

            options.Browser = NormalizeBrowserName(options.Browser);

            if (options.HostSuffixes.Count == 0 && !options.AllDomains)
            {
                options.HostSuffixes.AddRange(DefaultHostSuffixes);
            }

            if (options.Browser == "firefox")
            {
                ExportFirefoxCookies(options);
                return 0;
            }

            if (string.IsNullOrWhiteSpace(options.UserDataRoot))
            {
                options.UserDataRoot = DefaultChromiumUserDataRoot(options.Browser);
            }

            string localStatePath = Path.Combine(options.UserDataRoot, "Local State");
            string profile = ResolveChromiumProfile(options);
            string cookieDir = ChromiumCookieDirectory(options.UserDataRoot, options.Browser, profile);
            string cookieDbPath = Path.Combine(cookieDir, "Cookies");

            if (!File.Exists(localStatePath))
            {
                throw new InvalidOperationException(options.Browser + " Local State file was not found: " + localStatePath);
            }

            if (!File.Exists(cookieDbPath))
            {
                throw new InvalidOperationException(options.Browser + " cookie database was not found: " + cookieDbPath);
            }

            Directory.CreateDirectory(Path.GetDirectoryName(options.OutputPath) ?? ".");

            byte[] masterKey = ChromiumCrypto.ReadMasterKey(localStatePath);
            string tempDir = Path.Combine(Path.GetTempPath(), "batch-yt-downloader-browser", Guid.NewGuid().ToString("N", CultureInfo.InvariantCulture));
            Directory.CreateDirectory(tempDir);

            try
            {
                List<CookieRow> cookies = ReadChromiumCookies(cookieDbPath, cookieDir, tempDir);
                int exportedCount = 0;
                int skippedCount = 0;
                int v20Count = 0;
                string tempOutputPath = options.OutputPath + ".tmp";

                using (var writer = new StreamWriter(tempOutputPath, false, new UTF8Encoding(false)))
                {
                    writer.WriteLine("# Netscape HTTP Cookie File");
                    writer.WriteLine("# Generated from " + options.Browser + " on Windows for batch-yt-downloader.");
                    writer.WriteLine("# Profile: " + profile);

                    for (int i = 0; i < cookies.Count; i++)
                    {
                        CookieRow cookie = cookies[i];
                        if (!ShouldExport(cookie.HostKey, options))
                        {
                            continue;
                        }

                        if (HasPrefix(cookie.EncryptedValue, "v20"))
                        {
                            v20Count++;
                        }

                        string value;
                        try
                        {
                            value = ChromiumCrypto.DecryptCookieValue(cookie, masterKey);
                        }
                        catch
                        {
                            skippedCount++;
                            continue;
                        }

                        if (value == null)
                        {
                            skippedCount++;
                            continue;
                        }

                        writer.WriteLine(ToNetscapeLine(cookie, value));
                        exportedCount++;
                    }
                }

                if (exportedCount == 0 && v20Count > 0)
                {
                    TryDeleteFile(tempOutputPath);
                    throw new InvalidOperationException(
                        options.Browser + " is storing the matching cookies in Chromium's v20 App-Bound format. " +
                        "This Windows exporter cannot decrypt those cookies outside the browser process. " +
                        "Use a browser-side export path such as a cookies.txt extension, or a native browser-integrated download path.");
                }

                if (exportedCount == 0)
                {
                    TryDeleteFile(tempOutputPath);
                    throw new InvalidOperationException(
                        "No matching " + options.Browser + " cookies were exported. Make sure you are signed in and have recent YouTube/Google cookies in this profile.");
                }

                if (File.Exists(options.OutputPath))
                {
                    File.Delete(options.OutputPath);
                }

                File.Move(tempOutputPath, options.OutputPath);

                Console.WriteLine(
                    "Exported {0} cookies to {1}{2}",
                    exportedCount,
                    options.OutputPath,
                    skippedCount > 0 ? " (" + skippedCount + " skipped)" : string.Empty);
            }
            finally
            {
                try
                {
                    Directory.Delete(tempDir, true);
                }
                catch
                {
                }
            }

            return 0;
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine("Error: " + ex.Message);
            return 1;
        }
    }

    private static string NormalizeBrowserName(string browser)
    {
        string normalized = (browser ?? string.Empty).Trim().ToLowerInvariant();
        if (normalized == "mozilla")
        {
            return "firefox";
        }
        if (normalized == "chrome" || normalized == "edge" || normalized == "brave" || normalized == "firefox" || normalized == "opera")
        {
            return normalized;
        }
        return "brave";
    }

    private static string DefaultChromiumUserDataRoot(string browser)
    {
        string localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        string appData = Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData);
        if (browser == "chrome")
        {
            return Path.Combine(localAppData, "Google", "Chrome", "User Data");
        }
        if (browser == "edge")
        {
            return Path.Combine(localAppData, "Microsoft", "Edge", "User Data");
        }
        if (browser == "opera")
        {
            string operaStable = Path.Combine(appData, "Opera Software", "Opera Stable");
            if (Directory.Exists(operaStable))
            {
                return operaStable;
            }
            return Path.Combine(appData, "Opera Software", "Opera GX Stable");
        }
        return Path.Combine(localAppData, "BraveSoftware", "Brave-Browser", "User Data");
    }

    private static string ChromiumCookieDirectory(string userDataRoot, string browser, string profile)
    {
        if (browser == "opera")
        {
            return Path.Combine(userDataRoot, "Network");
        }
        return Path.Combine(userDataRoot, profile, "Network");
    }

    private static string ResolveChromiumProfile(Options options)
    {
        string requested = (options.Profile ?? string.Empty).Trim();
        if (options.Browser == "opera")
        {
            return "Default";
        }
        if (!string.IsNullOrEmpty(requested) && !requested.Equals("auto", StringComparison.OrdinalIgnoreCase))
        {
            return requested;
        }

        var profiles = new List<string>();
        profiles.Add("Default");
        if (Directory.Exists(options.UserDataRoot))
        {
            foreach (string dir in Directory.GetDirectories(options.UserDataRoot))
            {
                string name = Path.GetFileName(dir);
                if (Regex.IsMatch(name ?? string.Empty, @"^Profile \d+$") && !profiles.Contains(name))
                {
                    profiles.Add(name);
                }
            }
        }

        string bestProfile = "Default";
        DateTime bestTime = DateTime.MinValue;
        foreach (string profile in profiles)
        {
            string cookiePath = Path.Combine(options.UserDataRoot, profile, "Network", "Cookies");
            if (!File.Exists(cookiePath))
            {
                continue;
            }
            DateTime lastWrite = File.GetLastWriteTimeUtc(cookiePath);
            if (lastWrite > bestTime)
            {
                bestTime = lastWrite;
                bestProfile = profile;
            }
        }
        return bestProfile;
    }

    private static void ExportFirefoxCookies(Options options)
    {
        string profilesRoot = string.IsNullOrWhiteSpace(options.UserDataRoot)
            ? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "Mozilla", "Firefox", "Profiles")
            : options.UserDataRoot;
        string profileDir = ResolveFirefoxProfileDirectory(profilesRoot, options.Profile);
        string cookieDbPath = Path.Combine(profileDir, "cookies.sqlite");
        if (!File.Exists(cookieDbPath))
        {
            throw new InvalidOperationException("Firefox cookie database was not found: " + cookieDbPath);
        }

        Directory.CreateDirectory(Path.GetDirectoryName(options.OutputPath) ?? ".");
        string tempDir = Path.Combine(Path.GetTempPath(), "batch-yt-downloader-firefox", Guid.NewGuid().ToString("N", CultureInfo.InvariantCulture));
        Directory.CreateDirectory(tempDir);
        try
        {
            string tempDbPath = Path.Combine(tempDir, "cookies.sqlite");
            List<FirefoxCookieRow> cookies = ReadFirefoxCookies(cookieDbPath, tempDbPath);
            int exportedCount = 0;
            string tempOutputPath = options.OutputPath + ".tmp";
            using (var writer = new StreamWriter(tempOutputPath, false, new UTF8Encoding(false)))
            {
                writer.WriteLine("# Netscape HTTP Cookie File");
                writer.WriteLine("# Generated from firefox on Windows for batch-yt-downloader.");
                writer.WriteLine("# Profile: " + Path.GetFileName(profileDir));
                for (int i = 0; i < cookies.Count; i++)
                {
                    FirefoxCookieRow cookie = cookies[i];
                    if (!ShouldExport(cookie.HostKey, options))
                    {
                        continue;
                    }
                    writer.WriteLine(ToNetscapeLine(cookie));
                    exportedCount++;
                }
            }

            if (exportedCount == 0)
            {
                TryDeleteFile(tempOutputPath);
                throw new InvalidOperationException(
                    "No matching Firefox cookies were exported. Make sure you are signed in and have recent YouTube/Google cookies in this profile.");
            }
            if (File.Exists(options.OutputPath))
            {
                File.Delete(options.OutputPath);
            }
            File.Move(tempOutputPath, options.OutputPath);
            Console.WriteLine("Exported {0} cookies to {1}", exportedCount, options.OutputPath);
        }
        finally
        {
            try
            {
                Directory.Delete(tempDir, true);
            }
            catch
            {
            }
        }
    }

    private static string ResolveFirefoxProfileDirectory(string profilesRoot, string requestedProfile)
    {
        if (!string.IsNullOrWhiteSpace(requestedProfile) && !requestedProfile.Equals("auto", StringComparison.OrdinalIgnoreCase))
        {
            string exact = Path.Combine(profilesRoot, requestedProfile);
            if (Directory.Exists(exact))
            {
                return exact;
            }
        }

        string best = null;
        DateTime bestTime = DateTime.MinValue;
        if (Directory.Exists(profilesRoot))
        {
            foreach (string profileDir in Directory.GetDirectories(profilesRoot))
            {
                string cookiePath = Path.Combine(profileDir, "cookies.sqlite");
                if (!File.Exists(cookiePath))
                {
                    continue;
                }
                DateTime lastWrite = File.GetLastWriteTimeUtc(cookiePath);
                if (lastWrite > bestTime)
                {
                    bestTime = lastWrite;
                    best = profileDir;
                }
            }
        }

        if (best == null)
        {
            throw new InvalidOperationException("No Firefox profile with cookies.sqlite was found in " + profilesRoot);
        }
        return best;
    }

    private static bool ShouldExport(string hostKey, Options options)
    {
        if (options.AllDomains)
        {
            return true;
        }

        string normalizedHost = (hostKey ?? string.Empty).Trim().TrimStart('.').ToLowerInvariant();
        for (int i = 0; i < options.HostSuffixes.Count; i++)
        {
            string suffix = options.HostSuffixes[i].Trim().TrimStart('.').ToLowerInvariant();
            if (suffix.Length == 0)
            {
                continue;
            }

            if (normalizedHost.Equals(suffix, StringComparison.OrdinalIgnoreCase) ||
                normalizedHost.EndsWith("." + suffix, StringComparison.OrdinalIgnoreCase))
            {
                return true;
            }
        }

        return false;
    }

    private static string ToNetscapeLine(CookieRow cookie, string value)
    {
        string host = Sanitize(cookie.HostKey);
        string includeSubdomains = host.StartsWith(".", StringComparison.Ordinal) ? "TRUE" : "FALSE";
        string path = string.IsNullOrEmpty(cookie.Path) ? "/" : Sanitize(cookie.Path);
        string secure = cookie.IsSecure ? "TRUE" : "FALSE";
        long expiresUnix = 0;
        if (cookie.ExpiresUtc > 0)
        {
            expiresUnix = Math.Max(0L, (cookie.ExpiresUtc - ChromeEpochOffsetMicroseconds) / 1000000L);
        }

        return string.Join(
            "\t",
            host,
            includeSubdomains,
            path,
            secure,
            expiresUnix.ToString(CultureInfo.InvariantCulture),
            Sanitize(cookie.Name),
            Sanitize(value));
    }

    private static string ToNetscapeLine(FirefoxCookieRow cookie)
    {
        string host = Sanitize(cookie.HostKey);
        string includeSubdomains = host.StartsWith(".", StringComparison.Ordinal) ? "TRUE" : "FALSE";
        string path = string.IsNullOrEmpty(cookie.Path) ? "/" : Sanitize(cookie.Path);
        string secure = cookie.IsSecure ? "TRUE" : "FALSE";
        long expiresUnix = Math.Max(0L, cookie.ExpiresUnix);

        return string.Join(
            "\t",
            host,
            includeSubdomains,
            path,
            secure,
            expiresUnix.ToString(CultureInfo.InvariantCulture),
            Sanitize(cookie.Name),
            Sanitize(cookie.Value));
    }

    private static string Sanitize(string value)
    {
        return (value ?? string.Empty)
            .Replace("\t", " ")
            .Replace("\r", " ")
            .Replace("\n", " ");
    }

    private static bool HasPrefix(byte[] value, string prefix)
    {
        if (value == null || value.Length < prefix.Length)
        {
            return false;
        }

        return Encoding.ASCII.GetString(value, 0, prefix.Length) == prefix;
    }

    private static void TryDeleteFile(string path)
    {
        try
        {
            if (File.Exists(path))
            {
                File.Delete(path);
            }
        }
        catch
        {
        }
    }

    private static void CopyOptionalSharedFile(string sourcePath, string destPath)
    {
        if (File.Exists(sourcePath))
        {
            try
            {
                CopySharedFile(sourcePath, destPath);
            }
            catch (InvalidOperationException ex)
            {
                if (!IsBrowserCookieReadError(ex))
                {
                    throw;
                }

                Console.Error.WriteLine("Warning: Could not copy optional browser cookie sidecar " + Path.GetFileName(sourcePath) + "; continuing with the main cookie database.");
            }
        }
    }

    private static List<CookieRow> ReadChromiumCookies(string cookieDbPath, string cookieDir, string tempDir)
    {
        string tempDbPath = Path.Combine(tempDir, "Cookies");
        try
        {
            CopySharedFile(cookieDbPath, tempDbPath);
            CopyOptionalSharedFile(Path.Combine(cookieDir, "Cookies-wal"), Path.Combine(tempDir, "Cookies-wal"));
            CopyOptionalSharedFile(Path.Combine(cookieDir, "Cookies-shm"), Path.Combine(tempDir, "Cookies-shm"));
            return SqliteCookieReader.ReadCookies(tempDbPath);
        }
        catch (InvalidOperationException ex)
        {
            if (!IsBrowserCookieReadError(ex))
            {
                throw;
            }

            Console.Error.WriteLine("Warning: Could not copy the browser cookie database; trying read-only live database access.");
            return SqliteCookieReader.ReadCookies(cookieDbPath);
        }
    }

    private static List<FirefoxCookieRow> ReadFirefoxCookies(string cookieDbPath, string tempDbPath)
    {
        try
        {
            CopySharedFile(cookieDbPath, tempDbPath);
            return FirefoxCookieReader.ReadCookies(tempDbPath);
        }
        catch (InvalidOperationException ex)
        {
            if (!IsBrowserCookieReadError(ex))
            {
                throw;
            }

            Console.Error.WriteLine("Warning: Could not copy the Firefox cookie database; trying read-only live database access.");
            return FirefoxCookieReader.ReadCookies(cookieDbPath);
        }
    }

    private static void CopySharedFile(string sourcePath, string destPath)
    {
        try
        {
            using (var source = new FileStream(sourcePath, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
            using (var dest = new FileStream(destPath, FileMode.Create, FileAccess.Write, FileShare.None))
            {
                source.CopyTo(dest);
            }
        }
        catch (Exception ex)
        {
            if (!(ex is IOException) && !(ex is UnauthorizedAccessException))
            {
                throw;
            }

            throw new InvalidOperationException(
                "Could not read the browser cookie database. The browser may still be locking it. " +
                "Close the browser or choose a cookies.txt export.",
                ex);
        }
    }

    private static bool IsBrowserCookieReadError(Exception ex)
    {
        while (ex != null)
        {
            if (ex is IOException || ex is UnauthorizedAccessException)
            {
                return true;
            }

            ex = ex.InnerException;
        }

        return false;
    }
}

internal sealed class Options
{
    public string Browser = "brave";
    public string Profile = "Default";
    public string OutputPath = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "cookies.txt");
    public string UserDataRoot;
    public bool AllDomains;
    public readonly List<string> HostSuffixes = new List<string>();

    public static Options Parse(string[] args)
    {
        var options = new Options();
        for (int i = 0; i < args.Length; i++)
        {
            string arg = args[i];
            switch (arg)
            {
                case "--browser":
                    options.Browser = RequireValue(arg, args, ref i);
                    break;
                case "--profile":
                    options.Profile = RequireValue(arg, args, ref i);
                    break;
                case "--output":
                    options.OutputPath = Path.GetFullPath(RequireValue(arg, args, ref i));
                    break;
                case "--user-data-root":
                    options.UserDataRoot = Path.GetFullPath(RequireValue(arg, args, ref i));
                    break;
                case "--host-suffix":
                    options.HostSuffixes.Add(RequireValue(arg, args, ref i));
                    break;
                case "--all-domains":
                    options.AllDomains = true;
                    break;
                case "--help":
                case "-h":
                    PrintUsage();
                    Environment.Exit(0);
                    break;
                default:
                    throw new InvalidOperationException("Unknown argument: " + arg);
            }
        }

        return options;
    }

    private static string RequireValue(string argName, string[] args, ref int index)
    {
        if (index + 1 >= args.Length)
        {
            throw new InvalidOperationException("Missing value for " + argName);
        }

        index++;
        return args[index];
    }

    private static void PrintUsage()
    {
        Console.WriteLine("BraveCookieExporter --browser brave --profile Default --output cookies.txt [--host-suffix youtube.com]");
        Console.WriteLine("BraveCookieExporter --browser firefox --profile auto --output cookies.txt --all-domains");
    }
}

internal sealed class CookieRow
{
    public string HostKey;
    public string Name;
    public string Path;
    public long ExpiresUtc;
    public bool IsSecure;
    public byte[] EncryptedValue;
    public string Value;
}

internal sealed class FirefoxCookieRow
{
    public string HostKey;
    public string Name;
    public string Path;
    public long ExpiresUnix;
    public bool IsSecure;
    public string Value;
}

internal static class ChromiumCrypto
{
    public static byte[] ReadMasterKey(string localStatePath)
    {
        string localState = File.ReadAllText(localStatePath);
        Match match = Regex.Match(localState, "\"encrypted_key\"\\s*:\\s*\"([^\"]+)\"", RegexOptions.IgnoreCase);
        if (!match.Success)
        {
            throw new InvalidOperationException("Could not locate Brave encrypted_key in Local State.");
        }

        byte[] encryptedKey = Convert.FromBase64String(match.Groups[1].Value);
        const int dpapiPrefixLength = 5;
        if (encryptedKey.Length <= dpapiPrefixLength)
        {
            throw new InvalidOperationException("Brave encrypted_key was too short to decrypt.");
        }

        byte[] keyPayload = new byte[encryptedKey.Length - dpapiPrefixLength];
        Buffer.BlockCopy(encryptedKey, dpapiPrefixLength, keyPayload, 0, keyPayload.Length);
        return ProtectedData.Unprotect(keyPayload, null, DataProtectionScope.CurrentUser);
    }

    public static string DecryptCookieValue(CookieRow cookie, byte[] masterKey)
    {
        if (!string.IsNullOrEmpty(cookie.Value))
        {
            return cookie.Value;
        }

        if (cookie.EncryptedValue == null || cookie.EncryptedValue.Length == 0)
        {
            return string.Empty;
        }

        if (cookie.EncryptedValue.Length > 3)
        {
            string prefix = Encoding.ASCII.GetString(cookie.EncryptedValue, 0, 3);
            if (prefix == "v10" || prefix == "v11")
            {
                return BcryptAesGcm.Decrypt(cookie.EncryptedValue, masterKey);
            }
        }

        byte[] decrypted = ProtectedData.Unprotect(cookie.EncryptedValue, null, DataProtectionScope.CurrentUser);
        return Encoding.UTF8.GetString(decrypted);
    }
}

internal static class BcryptAesGcm
{
    private const string BcryptAesAlgorithm = "AES";
    private const string BcryptChainingMode = "ChainingMode";
    private const string BcryptChainModeGcm = "ChainingModeGCM";
    private const string BcryptObjectLength = "ObjectLength";

    public static string Decrypt(byte[] encryptedValue, byte[] masterKey)
    {
        if (encryptedValue.Length < 3 + 12 + 16)
        {
            throw new InvalidOperationException("Encrypted Chromium cookie payload was shorter than expected.");
        }

        byte[] nonce = new byte[12];
        Buffer.BlockCopy(encryptedValue, 3, nonce, 0, nonce.Length);

        int ciphertextLength = encryptedValue.Length - 3 - nonce.Length - 16;
        byte[] ciphertext = new byte[ciphertextLength];
        Buffer.BlockCopy(encryptedValue, 3 + nonce.Length, ciphertext, 0, ciphertext.Length);

        byte[] tag = new byte[16];
        Buffer.BlockCopy(encryptedValue, encryptedValue.Length - tag.Length, tag, 0, tag.Length);

        IntPtr algorithmHandle = IntPtr.Zero;
        IntPtr keyHandle = IntPtr.Zero;
        byte[] keyObject = null;
        GCHandle nonceHandle = default(GCHandle);
        GCHandle tagHandle = default(GCHandle);

        try
        {
            CheckStatus(NativeMethods.BCryptOpenAlgorithmProvider(out algorithmHandle, BcryptAesAlgorithm, null, 0), "opening AES provider");

            byte[] chainingModeBytes = Encoding.Unicode.GetBytes(BcryptChainModeGcm + "\0");
            CheckStatus(
                NativeMethods.BCryptSetProperty(
                    algorithmHandle,
                    BcryptChainingMode,
                    chainingModeBytes,
                    chainingModeBytes.Length,
                    0),
                "setting AES-GCM mode");

            int keyObjectLength = GetInt32Property(algorithmHandle, BcryptObjectLength);
            keyObject = new byte[keyObjectLength];

            CheckStatus(
                NativeMethods.BCryptGenerateSymmetricKey(
                    algorithmHandle,
                    out keyHandle,
                    keyObject,
                    keyObject.Length,
                    masterKey,
                    masterKey.Length,
                    0),
                "creating AES key");

            byte[] plaintext = new byte[ciphertext.Length];
            nonceHandle = GCHandle.Alloc(nonce, GCHandleType.Pinned);
            tagHandle = GCHandle.Alloc(tag, GCHandleType.Pinned);

            var authInfo = new NativeMethods.BCRYPT_AUTHENTICATED_CIPHER_MODE_INFO();
            authInfo.cbSize = Marshal.SizeOf(typeof(NativeMethods.BCRYPT_AUTHENTICATED_CIPHER_MODE_INFO));
            authInfo.dwInfoVersion = 1;
            authInfo.pbNonce = nonceHandle.AddrOfPinnedObject();
            authInfo.cbNonce = nonce.Length;
            authInfo.pbTag = tagHandle.AddrOfPinnedObject();
            authInfo.cbTag = tag.Length;

            int resultSize;
            CheckStatus(
                NativeMethods.BCryptDecrypt(
                    keyHandle,
                    ciphertext,
                    ciphertext.Length,
                    ref authInfo,
                    null,
                    0,
                    plaintext,
                    plaintext.Length,
                    out resultSize,
                    0),
                "decrypting Chromium cookie");

            return Encoding.UTF8.GetString(plaintext, 0, resultSize);
        }
        finally
        {
            if (nonceHandle.IsAllocated)
            {
                nonceHandle.Free();
            }

            if (tagHandle.IsAllocated)
            {
                tagHandle.Free();
            }

            if (keyHandle != IntPtr.Zero)
            {
                NativeMethods.BCryptDestroyKey(keyHandle);
            }

            if (algorithmHandle != IntPtr.Zero)
            {
                NativeMethods.BCryptCloseAlgorithmProvider(algorithmHandle, 0);
            }
        }
    }

    private static int GetInt32Property(IntPtr handle, string propertyName)
    {
        byte[] buffer = new byte[4];
        int bytesWritten;
        CheckStatus(
            NativeMethods.BCryptGetProperty(handle, propertyName, buffer, buffer.Length, out bytesWritten, 0),
            "reading property " + propertyName);

        if (bytesWritten != 4)
        {
            throw new InvalidOperationException("Unexpected size for property " + propertyName + ".");
        }

        return BitConverter.ToInt32(buffer, 0);
    }

    private static void CheckStatus(int status, string operation)
    {
        if (status != 0)
        {
            throw new InvalidOperationException(operation + " failed with status 0x" + status.ToString("X8", CultureInfo.InvariantCulture));
        }
    }
}

internal static class SqliteCookieReader
{
    private const int SqliteOk = 0;
    private const int SqliteRow = 100;
    private const int SqliteDone = 101;

    public static List<CookieRow> ReadCookies(string sqlitePath)
    {
        IntPtr db = IntPtr.Zero;
        IntPtr stmt = IntPtr.Zero;
        var cookies = new List<CookieRow>();

        try
        {
            int openResult = NativeMethods.sqlite3_open16(sqlitePath, out db);
            if (openResult != SqliteOk)
            {
                throw new InvalidOperationException("Could not open Chromium cookie database: " + GetSqliteError(db));
            }

            string sql = "SELECT host_key, name, path, expires_utc, is_secure, encrypted_value, value FROM cookies ORDER BY host_key, name;";
            int prepareResult = NativeMethods.sqlite3_prepare16_v2(db, sql, -1, out stmt, IntPtr.Zero);
            if (prepareResult != SqliteOk)
            {
                throw new InvalidOperationException("Could not query Chromium cookies: " + GetSqliteError(db));
            }

            while (true)
            {
                int stepResult = NativeMethods.sqlite3_step(stmt);
                if (stepResult == SqliteDone)
                {
                    break;
                }

                if (stepResult != SqliteRow)
                {
                    throw new InvalidOperationException("Could not read Chromium cookies: " + GetSqliteError(db));
                }

                cookies.Add(new CookieRow
                {
                    HostKey = GetText16(stmt, 0),
                    Name = GetText16(stmt, 1),
                    Path = GetText16(stmt, 2),
                    ExpiresUtc = NativeMethods.sqlite3_column_int64(stmt, 3),
                    IsSecure = NativeMethods.sqlite3_column_int(stmt, 4) != 0,
                    EncryptedValue = GetBlob(stmt, 5),
                    Value = GetText16(stmt, 6),
                });
            }
        }
        finally
        {
            if (stmt != IntPtr.Zero)
            {
                NativeMethods.sqlite3_finalize(stmt);
            }

            if (db != IntPtr.Zero)
            {
                NativeMethods.sqlite3_close(db);
            }
        }

        return cookies;
    }

    private static string GetSqliteError(IntPtr db)
    {
        if (db == IntPtr.Zero)
        {
            return "unknown SQLite error";
        }

        IntPtr errorPtr = NativeMethods.sqlite3_errmsg16(db);
        return errorPtr == IntPtr.Zero ? "unknown SQLite error" : Marshal.PtrToStringUni(errorPtr);
    }

    private static string GetText16(IntPtr stmt, int index)
    {
        IntPtr valuePtr = NativeMethods.sqlite3_column_text16(stmt, index);
        if (valuePtr == IntPtr.Zero)
        {
            return string.Empty;
        }

        int byteCount = NativeMethods.sqlite3_column_bytes16(stmt, index);
        if (byteCount <= 0)
        {
            return string.Empty;
        }

        return Marshal.PtrToStringUni(valuePtr, byteCount / 2);
    }

    private static byte[] GetBlob(IntPtr stmt, int index)
    {
        IntPtr valuePtr = NativeMethods.sqlite3_column_blob(stmt, index);
        if (valuePtr == IntPtr.Zero)
        {
            return new byte[0];
        }

        int byteCount = NativeMethods.sqlite3_column_bytes(stmt, index);
        if (byteCount <= 0)
        {
            return new byte[0];
        }

        byte[] buffer = new byte[byteCount];
        Marshal.Copy(valuePtr, buffer, 0, byteCount);
        return buffer;
    }
}

internal static class FirefoxCookieReader
{
    private const int SqliteOk = 0;
    private const int SqliteRow = 100;
    private const int SqliteDone = 101;

    public static List<FirefoxCookieRow> ReadCookies(string sqlitePath)
    {
        IntPtr db = IntPtr.Zero;
        IntPtr stmt = IntPtr.Zero;
        var cookies = new List<FirefoxCookieRow>();

        try
        {
            int openResult = NativeMethods.sqlite3_open16(sqlitePath, out db);
            if (openResult != SqliteOk)
            {
                throw new InvalidOperationException("Could not open Firefox cookie database copy: " + GetSqliteError(db));
            }

            string sql = "SELECT host, name, path, expiry, isSecure, value FROM moz_cookies ORDER BY host, name;";
            int prepareResult = NativeMethods.sqlite3_prepare16_v2(db, sql, -1, out stmt, IntPtr.Zero);
            if (prepareResult != SqliteOk)
            {
                throw new InvalidOperationException("Could not query Firefox cookies: " + GetSqliteError(db));
            }

            while (true)
            {
                int stepResult = NativeMethods.sqlite3_step(stmt);
                if (stepResult == SqliteDone)
                {
                    break;
                }

                if (stepResult != SqliteRow)
                {
                    throw new InvalidOperationException("Could not read Firefox cookies: " + GetSqliteError(db));
                }

                cookies.Add(new FirefoxCookieRow
                {
                    HostKey = GetText16(stmt, 0),
                    Name = GetText16(stmt, 1),
                    Path = GetText16(stmt, 2),
                    ExpiresUnix = NativeMethods.sqlite3_column_int64(stmt, 3),
                    IsSecure = NativeMethods.sqlite3_column_int(stmt, 4) != 0,
                    Value = GetText16(stmt, 5),
                });
            }
        }
        finally
        {
            if (stmt != IntPtr.Zero)
            {
                NativeMethods.sqlite3_finalize(stmt);
            }

            if (db != IntPtr.Zero)
            {
                NativeMethods.sqlite3_close(db);
            }
        }

        return cookies;
    }

    private static string GetSqliteError(IntPtr db)
    {
        if (db == IntPtr.Zero)
        {
            return "unknown SQLite error";
        }

        IntPtr errorPtr = NativeMethods.sqlite3_errmsg16(db);
        return errorPtr == IntPtr.Zero ? "unknown SQLite error" : Marshal.PtrToStringUni(errorPtr);
    }

    private static string GetText16(IntPtr stmt, int index)
    {
        IntPtr valuePtr = NativeMethods.sqlite3_column_text16(stmt, index);
        if (valuePtr == IntPtr.Zero)
        {
            return string.Empty;
        }

        int byteCount = NativeMethods.sqlite3_column_bytes16(stmt, index);
        if (byteCount <= 0)
        {
            return string.Empty;
        }

        return Marshal.PtrToStringUni(valuePtr, byteCount / 2);
    }
}

internal static class NativeMethods
{
    [StructLayout(LayoutKind.Sequential)]
    internal struct BCRYPT_AUTHENTICATED_CIPHER_MODE_INFO
    {
        public int cbSize;
        public int dwInfoVersion;
        public IntPtr pbNonce;
        public int cbNonce;
        public IntPtr pbAuthData;
        public int cbAuthData;
        public IntPtr pbTag;
        public int cbTag;
        public IntPtr pbMacContext;
        public int cbMacContext;
        public int cbAAD;
        public long cbData;
        public int dwFlags;
    }

    [DllImport("bcrypt.dll", CharSet = CharSet.Unicode)]
    internal static extern int BCryptOpenAlgorithmProvider(
        out IntPtr phAlgorithm,
        string pszAlgId,
        string pszImplementation,
        int dwFlags);

    [DllImport("bcrypt.dll", CharSet = CharSet.Unicode)]
    internal static extern int BCryptSetProperty(
        IntPtr hObject,
        string pszProperty,
        byte[] pbInput,
        int cbInput,
        int dwFlags);

    [DllImport("bcrypt.dll", CharSet = CharSet.Unicode)]
    internal static extern int BCryptGetProperty(
        IntPtr hObject,
        string pszProperty,
        byte[] pbOutput,
        int cbOutput,
        out int pcbResult,
        int dwFlags);

    [DllImport("bcrypt.dll")]
    internal static extern int BCryptGenerateSymmetricKey(
        IntPtr hAlgorithm,
        out IntPtr phKey,
        byte[] pbKeyObject,
        int cbKeyObject,
        byte[] pbSecret,
        int cbSecret,
        int dwFlags);

    [DllImport("bcrypt.dll")]
    internal static extern int BCryptDecrypt(
        IntPtr hKey,
        byte[] pbInput,
        int cbInput,
        ref BCRYPT_AUTHENTICATED_CIPHER_MODE_INFO pPaddingInfo,
        byte[] pbIV,
        int cbIV,
        byte[] pbOutput,
        int cbOutput,
        out int pcbResult,
        int dwFlags);

    [DllImport("bcrypt.dll")]
    internal static extern int BCryptDestroyKey(IntPtr hKey);

    [DllImport("bcrypt.dll")]
    internal static extern int BCryptCloseAlgorithmProvider(IntPtr hAlgorithm, int dwFlags);

    [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl, CharSet = CharSet.Unicode)]
    internal static extern int sqlite3_open16(string filename, out IntPtr db);

    [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl, CharSet = CharSet.Unicode)]
    internal static extern int sqlite3_prepare16_v2(IntPtr db, string sql, int bytes, out IntPtr stmt, IntPtr tail);

    [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl)]
    internal static extern int sqlite3_step(IntPtr stmt);

    [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl)]
    internal static extern int sqlite3_finalize(IntPtr stmt);

    [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl)]
    internal static extern int sqlite3_close(IntPtr db);

    [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl)]
    internal static extern IntPtr sqlite3_errmsg16(IntPtr db);

    [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl)]
    internal static extern IntPtr sqlite3_column_text16(IntPtr stmt, int columnIndex);

    [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl)]
    internal static extern int sqlite3_column_bytes16(IntPtr stmt, int columnIndex);

    [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl)]
    internal static extern long sqlite3_column_int64(IntPtr stmt, int columnIndex);

    [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl)]
    internal static extern int sqlite3_column_int(IntPtr stmt, int columnIndex);

    [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl)]
    internal static extern IntPtr sqlite3_column_blob(IntPtr stmt, int columnIndex);

    [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl)]
    internal static extern int sqlite3_column_bytes(IntPtr stmt, int columnIndex);
}
