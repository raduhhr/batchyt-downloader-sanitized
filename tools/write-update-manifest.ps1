param(
    [string]$InstallerPath = $(Join-Path (Split-Path -Parent $PSScriptRoot) "dist\installer\BatchYTDownloaderSetup.exe"),
    [string]$Version = "",
    [string]$InstallerUrl = "",
    [string]$OutPath = $(Join-Path (Split-Path -Parent $PSScriptRoot) "dist\installer\update.json"),
    [string[]]$Notes = @()
)

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
if (-not $Version) {
    $Version = (Get-Content -Raw (Join-Path $root "VERSION")).Trim()
}

if (-not (Test-Path $InstallerPath)) {
    throw "Installer was not found: $InstallerPath"
}

if (-not $InstallerUrl) {
    throw "InstallerUrl is required. Example: https://your-domain.example/batchyt/BatchYTDownloaderSetup.exe"
}

$payload = [ordered]@{
    version = $Version
    date = (Get-Date).ToUniversalTime().ToString("yyyy-MM-dd")
    installer_url = $InstallerUrl
    sha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $InstallerPath).Hash.ToLowerInvariant()
    notes = $Notes
}

New-Item -ItemType Directory -Force -Path (Split-Path -Parent $OutPath) | Out-Null
$payload | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $OutPath -Encoding UTF8
Write-Host "Wrote update manifest:"
Write-Host "  $OutPath"
