param(
    [string]$InnoSetupCompiler = "",
    [string]$UpdateManifestUrl = $env:BATCHYT_UPDATE_MANIFEST_URL,
    [string]$InstallerUrl = "",
    [string[]]$Notes = @()
)

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$buildScript = Join-Path $PSScriptRoot "build-gui.ps1"
$issFile = Join-Path $PSScriptRoot "BatchYTDownloader.iss"
$exePath = Join-Path $root "dist\BatchYTDownloader.exe"
$installerPath = Join-Path $root "dist\installer\BatchYTDownloaderSetup.exe"
$manifestScript = Join-Path $PSScriptRoot "write-update-manifest.ps1"
$version = (Get-Content -Raw (Join-Path $root "VERSION")).Trim()

& $buildScript -UpdateManifestUrl $UpdateManifestUrl

if (-not (Test-Path $exePath)) {
    throw "Expected GUI exe was not created: $exePath"
}

if (-not $InnoSetupCompiler) {
    $candidates = @(
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
    )
    foreach ($candidate in $candidates) {
        if ($candidate -and (Test-Path $candidate)) {
            $InnoSetupCompiler = $candidate
            break
        }
    }
}

if (-not $InnoSetupCompiler -or -not (Test-Path $InnoSetupCompiler)) {
    Write-Host ""
    Write-Host "Portable exe is ready:"
    Write-Host "  $exePath"
    Write-Host ""
    Write-Host "Installer was not built because Inno Setup 6 was not found."
    Write-Host "Install Inno Setup 6, then rerun:"
    Write-Host "  .\tools\build-windows-installer.ps1"
    exit 0
}

$env:BATCHYT_SOURCE_DIR = $root
$env:BATCHYT_VERSION = $version
& $InnoSetupCompiler $issFile
if ($LASTEXITCODE -ne 0) {
    throw "Inno Setup failed with exit code $LASTEXITCODE"
}

if (-not (Test-Path $installerPath)) {
    throw "Expected installer was not created: $installerPath"
}

if ($InstallerUrl) {
    & $manifestScript -InstallerPath $installerPath -Version $version -InstallerUrl $InstallerUrl -Notes $Notes
}

Write-Host ""
Write-Host "Installer ready:"
Write-Host "  $installerPath"
