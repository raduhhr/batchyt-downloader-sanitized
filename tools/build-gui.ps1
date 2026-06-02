param(
    [switch]$OneDir,
    [string]$UpdateManifestUrl = $env:BATCHYT_UPDATE_MANIFEST_URL
)

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$venv = Join-Path $root ".venv-gui"
$python = Join-Path $venv "Scripts\python.exe"
$pyinstaller = Join-Path $venv "Scripts\pyinstaller.exe"
$generatedBin = Join-Path $root ".generated\gui-bin"
$nodeVersion = "22.22.0"
$versionFile = Join-Path $root "VERSION"
$updateConfig = Join-Path $generatedBin "update_config.json"
$cookieExporter = Join-Path $generatedBin "BraveCookieExporter.exe"
$cookieExporterSource = Join-Path $root "tools\BraveCookieExporter.cs"
$csharpCompiler = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"

if (-not (Test-Path $versionFile)) {
    throw "VERSION file was not found: $versionFile"
}
$appVersion = (Get-Content -Raw $versionFile).Trim()
if (-not $appVersion) {
    throw "VERSION file is empty: $versionFile"
}

if (-not (Test-Path $python)) {
    py -3 -m venv $venv
}

& $python -m pip install --upgrade pip
& $python -m pip install -r (Join-Path $root "requirements-gui.txt")
& $python (Join-Path $root "tools\generate-assets.py")

New-Item -ItemType Directory -Force -Path $generatedBin | Out-Null
@{
    manifest_url = $(if ($UpdateManifestUrl) { $UpdateManifestUrl } else { "" })
} | ConvertTo-Json | Set-Content -LiteralPath $updateConfig -Encoding UTF8
if (Test-Path $cookieExporterSource) {
    if (-not (Test-Path $csharpCompiler)) {
        throw "The Windows C# compiler was not found at $csharpCompiler"
    }
    & $csharpCompiler /nologo /target:exe /platform:anycpu /out:$cookieExporter /r:System.Security.dll $cookieExporterSource
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to build BraveCookieExporter.exe"
    }
}
$imageioFfmpeg = (& $python -c "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())").Trim()
if ($imageioFfmpeg -and (Test-Path $imageioFfmpeg)) {
    Copy-Item -LiteralPath $imageioFfmpeg -Destination (Join-Path $generatedBin "ffmpeg.exe") -Force
}

$bundledNode = Join-Path $generatedBin "node.exe"
$customNode = Join-Path $root "tools\bin\node.exe"
if (Test-Path $customNode) {
    Copy-Item -LiteralPath $customNode -Destination $bundledNode -Force
} elseif (-not (Test-Path $bundledNode)) {
    $nodeZip = Join-Path $generatedBin "node-v$nodeVersion-win-x64.zip"
    $checksumFile = Join-Path $generatedBin "SHASUMS256.txt"
    $nodeUrl = "https://nodejs.org/dist/v$nodeVersion/node-v$nodeVersion-win-x64.zip"
    $checksumUrl = "https://nodejs.org/dist/v$nodeVersion/SHASUMS256.txt"
    Invoke-WebRequest -Uri $nodeUrl -OutFile $nodeZip -UseBasicParsing
    Invoke-WebRequest -Uri $checksumUrl -OutFile $checksumFile -UseBasicParsing
    $nodeFileName = Split-Path -Leaf $nodeZip
    $checksumMatch = Select-String -Path $checksumFile -SimpleMatch "  $nodeFileName" | Select-Object -First 1
    if (-not $checksumMatch) {
        throw "No SHA256 entry found for $nodeFileName"
    }
    $expectedHash = $checksumMatch.Line.Split(" ")[0]
    $actualHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $nodeZip).Hash.ToLowerInvariant()
    if (-not $expectedHash -or $actualHash -ne $expectedHash.ToLowerInvariant()) {
        throw "SHA256 verification failed for $nodeFileName"
    }
    Expand-Archive -LiteralPath $nodeZip -DestinationPath $generatedBin -Force
    Copy-Item -LiteralPath (Join-Path $generatedBin "node-v$nodeVersion-win-x64\node.exe") -Destination $bundledNode -Force
}

$args = @(
    "--noconfirm",
    "--clean",
    "--windowed",
    "--name", "BatchYTDownloader",
    "--collect-all", "yt_dlp",
    "--icon", (Join-Path $root "assets\app_icon.ico"),
    "--add-data", "$(Join-Path $root 'assets\app_icon.ico');assets",
    "--add-data", "$(Join-Path $root 'assets\app_icon.png');assets",
    "--add-data", "$versionFile;.",
    "--add-data", "$updateConfig;."
)

if (-not $OneDir) {
    $args += "--onefile"
}

$ytDlpExe = Join-Path $venv "Scripts\yt-dlp.exe"
if (Test-Path $ytDlpExe) {
    $args += @("--add-binary", "$ytDlpExe;.")
}

$ffmpegExe = Join-Path $root "tools\bin\ffmpeg.exe"
if (Test-Path $ffmpegExe) {
    $args += @("--add-binary", "$ffmpegExe;.")
} else {
    $generatedFfmpeg = Join-Path $generatedBin "ffmpeg.exe"
    if (Test-Path $generatedFfmpeg) {
        $args += @("--add-binary", "$generatedFfmpeg;.")
    }
}

$ffprobeExe = Join-Path $root "tools\bin\ffprobe.exe"
if (Test-Path $ffprobeExe) {
    $args += @("--add-binary", "$ffprobeExe;.")
}

$nodeExe = Join-Path $generatedBin "node.exe"
if (Test-Path $nodeExe) {
    $args += @("--add-binary", "$nodeExe;.")
}

if (Test-Path $cookieExporter) {
    $args += @("--add-binary", "$cookieExporter;.")
}

$args += (Join-Path $root "batch_yt_qt.py")
& $pyinstaller @args
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed with exit code $LASTEXITCODE"
}

Write-Host ""
Write-Host "Build finished. Output is in:"
Write-Host "  $(Join-Path $root 'dist')"
Write-Host ""
Write-Host "ffmpeg is bundled automatically through imageio-ffmpeg unless tools\bin\ffmpeg.exe exists."
Write-Host "node.exe is bundled automatically for yt-dlp JavaScript challenges unless tools\bin\node.exe exists."
Write-Host "Tip: put ffprobe.exe in tools\bin before building if you also want ffprobe bundled."
