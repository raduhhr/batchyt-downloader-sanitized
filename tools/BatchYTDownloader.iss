#define AppName "Batch YouTube Downloader"
#define AppExeName "BatchYTDownloader.exe"
#define SourceDir GetEnv("BATCHYT_SOURCE_DIR")
#define AppVersion GetEnv("BATCHYT_VERSION")

[Setup]
AppId={{2F5C69C4-7E93-4E2E-B514-B37550B2DA26}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Batch YouTube Downloader
DefaultDirName={code:GetDefaultInstallDir}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
OutputDir={#SourceDir}\dist\installer
OutputBaseFilename=BatchYTDownloaderSetup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern dynamic hidebevels
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile={#SourceDir}\assets\app_icon.ico
WizardImageFile={#SourceDir}\assets\wizard-image.bmp
WizardSmallImageFile={#SourceDir}\assets\wizard-small-image.bmp
WizardBackColor=#efe8ff
WizardBackColorDynamicDark=#22132f
UninstallDisplayIcon={app}\{#AppExeName}
UninstallDisplayName={#AppName}
SetupMutex=BatchYTDownloaderSetupMutex
CloseApplications=yes
RestartApplications=yes

[Files]
Source: "{#SourceDir}\dist\{#AppExeName}"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent

[Code]
function PowerShellQuote(Value: String): String;
begin
  Result := Value;
  StringChangeEx(Result, '''', '''''', True);
  Result := '''' + Result + '''';
end;

function ReadFirstLine(Path: String): String;
var
  Lines: TArrayOfString;
begin
  Result := '';
  if LoadStringsFromFile(Path, Lines) and (GetArrayLength(Lines) > 0) then
    Result := Trim(Lines[0]);
end;

function DetectRunningAppDir(): String;
var
  ResultCode: Integer;
  TempFile: String;
  Command: String;
begin
  Result := '';
  TempFile := ExpandConstant('{tmp}\batchyt-running-dir.txt');
  DeleteFile(TempFile);

  Command :=
    '-NoProfile -ExecutionPolicy Bypass -Command "' +
    '$temp = ' + PowerShellQuote(TempFile) + '; ' +
    '$tempRoot = [IO.Path]::GetTempPath(); ' +
    '$path = Get-CimInstance Win32_Process -Filter ''Name=''''{#AppExeName}'''''' ' +
    '| ForEach-Object { $_.ExecutablePath } ' +
    '| Where-Object { $_ -and -not $_.StartsWith($tempRoot, [StringComparison]::OrdinalIgnoreCase) } ' +
    '| Select-Object -First 1; ' +
    'if ($path) { Split-Path -Parent $path | Set-Content -LiteralPath $temp -Encoding UTF8 }' +
    '"';

  if Exec('powershell.exe', Command, '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
    Result := ReadFirstLine(TempFile);
end;

function GetDefaultInstallDir(Param: String): String;
begin
  Result := DetectRunningAppDir();
  if Result = '' then
    Result := ExpandConstant('{localappdata}\Programs\BatchYTDownloader');
end;

procedure StopRunningAppInDir(InstallDir: String);
var
  ResultCode: Integer;
  Command: String;
begin
  Command :=
    '-NoProfile -ExecutionPolicy Bypass -Command "' +
    '$dir = ' + PowerShellQuote(InstallDir) + '; ' +
    '$exe = [IO.Path]::Combine($dir, ''{#AppExeName}''); ' +
    'Get-CimInstance Win32_Process -Filter ''Name=''''{#AppExeName}'''''' ' +
    '| Where-Object { $_.ExecutablePath -and ($_.ExecutablePath -ieq $exe) } ' +
    '| ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; ' +
    'Start-Sleep -Milliseconds 750' +
    '"';

  Exec('powershell.exe', Command, '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopRunningAppInDir(ExpandConstant('{app}'));
  Result := '';
end;
