param(
    [Alias("?", "h")]
    [switch]$Help,
    [string]$ProjectDir = "",
    [string]$UpdateManifestUrl = "https://updates.raduhhr.xyz/batchyt/update.json",
    [string]$InstallerUrl = "https://updates.raduhhr.xyz/batchyt/BatchYTDownloaderSetup.exe",
    [string[]]$Notes = @("BatchYT Downloader update"),
    [string]$RemoteHost = "updates.raduhhr.xyz",
    [string]$RemoteUser = "batchyt-deploy",
    [string]$RemoteDir = "/var/www/updates.raduhhr.xyz/batchyt",
    [string]$SshKey = "",
    [switch]$Deploy,
    [switch]$AllowSameVersionDeploy,
    [switch]$SkipVerify
)

$ErrorActionPreference = "Stop"

if ($Help) {
    Write-Host "Build BatchYTDownloader installer/update artifacts."
    Write-Host ""
    Write-Host "Usage:"
    Write-Host "  .\tools\build-batchyt-updates.cmd"
    Write-Host "  .\tools\build-batchyt-updates.cmd -Deploy"
    Write-Host ""
    Write-Host "Options:"
    Write-Host "  -Deploy      Build, then publish with tools\publish-vps.ps1."
    Write-Host "  -AllowSameVersionDeploy"
    Write-Host "               Permit publishing a same/lower version. Clients will not prompt from this."
    Write-Host "  -Notes TEXT  Release note text for update.json."
    exit 0
}

function Write-Step {
    param([string]$Message)
    Write-Host ""
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Compare-AppVersion {
    param(
        [string]$Left,
        [string]$Right
    )

    $leftParts = [regex]::Matches(($Left -replace '^[vV]', ''), '\d+') | ForEach-Object { [int]$_.Value }
    $rightParts = [regex]::Matches(($Right -replace '^[vV]', ''), '\d+') | ForEach-Object { [int]$_.Value }
    $max = [Math]::Max($leftParts.Count, $rightParts.Count)
    for ($i = 0; $i -lt $max; $i++) {
        $l = if ($i -lt $leftParts.Count) { $leftParts[$i] } else { 0 }
        $r = if ($i -lt $rightParts.Count) { $rightParts[$i] } else { 0 }
        if ($l -gt $r) { return 1 }
        if ($l -lt $r) { return -1 }
    }
    return 0
}

if (-not $ProjectDir) {
    $ProjectDir = Split-Path -Parent $PSScriptRoot
}

$ProjectDir = (Resolve-Path -LiteralPath $ProjectDir).Path
$BuildScript = Join-Path $ProjectDir "tools\build-windows-installer.ps1"
$PublishScript = Join-Path $ProjectDir "tools\publish-vps.ps1"
$InstallerPath = Join-Path $ProjectDir "dist\installer\BatchYTDownloaderSetup.exe"
$ManifestPath = Join-Path $ProjectDir "dist\installer\update.json"

if (-not (Test-Path -LiteralPath $BuildScript)) {
    throw "Build script not found: $BuildScript"
}
if ($Deploy -and -not (Test-Path -LiteralPath $PublishScript)) {
    throw "Publish script not found: $PublishScript"
}

Write-Step "Building BatchYTDownloader installer and update manifest"
& $BuildScript `
    -UpdateManifestUrl $UpdateManifestUrl `
    -InstallerUrl $InstallerUrl `
    -Notes $Notes

if (-not (Test-Path -LiteralPath $InstallerPath)) {
    throw "Installer not found after build: $InstallerPath"
}

if (-not (Test-Path -LiteralPath $ManifestPath)) {
    throw "Update manifest not found after build: $ManifestPath"
}

Write-Step "Verifying update manifest"
$InstallerHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $InstallerPath).Hash.ToLowerInvariant()
$Manifest = Get-Content -Raw -LiteralPath $ManifestPath | ConvertFrom-Json

if ($Manifest.installer_url -ne $InstallerUrl) {
    throw "Manifest installer_url mismatch. Expected '$InstallerUrl', got '$($Manifest.installer_url)'."
}

if ($Manifest.sha256.ToLowerInvariant() -ne $InstallerHash) {
    throw "Manifest sha256 does not match installer hash."
}

Write-Host ""
Write-Host "Build OK" -ForegroundColor Green
Write-Host "Version:   $($Manifest.version)"
Write-Host "Installer: $InstallerPath"
Write-Host "Manifest:  $ManifestPath"
Write-Host "SHA256:    $InstallerHash"

if ($Deploy) {
    if (-not $AllowSameVersionDeploy) {
        Write-Step "Checking currently published update version"
        try {
            $remoteUrl = $UpdateManifestUrl
            $separator = if ($remoteUrl.Contains("?")) { "&" } else { "?" }
            $remoteUrl = "$remoteUrl${separator}t=$([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds())"
            $RemoteManifest = Invoke-WebRequest -UseBasicParsing -Uri $remoteUrl | Select-Object -ExpandProperty Content | ConvertFrom-Json
            $remoteVersion = "$($RemoteManifest.version)"
            if ($remoteVersion -and (Compare-AppVersion $Manifest.version $remoteVersion) -le 0) {
                throw (
                    "Refusing to deploy version $($Manifest.version) over published version $remoteVersion. " +
                    "The app only prompts when the manifest version is higher than the installed version. " +
                    "Bump VERSION first, or pass -AllowSameVersionDeploy if you really want this."
                )
            }
        } catch {
            if ($_.Exception.Message -like "Refusing to deploy*") {
                throw
            }
            Write-Warning "Could not check the published manifest before deploy: $($_.Exception.Message)"
        }
    }

    Write-Step "Publishing to $RemoteHost"
    $publishArgs = @(
        "-InstallerPath", $InstallerPath,
        "-ManifestPath", $ManifestPath,
        "-InstallerUrl", $InstallerUrl,
        "-ManifestUrl", $UpdateManifestUrl,
        "-RemoteHost", $RemoteHost,
        "-RemoteUser", $RemoteUser,
        "-RemoteDir", $RemoteDir
    )
    if ($SshKey) {
        $publishArgs += @("-SshKey", $SshKey)
    }
    if ($SkipVerify) {
        $publishArgs += "-SkipVerify"
    }
    if ($Notes.Count -gt 0) {
        $publishArgs += "-Notes"
        $publishArgs += $Notes
    }
    & $PublishScript @publishArgs
    Write-Host ""
    Write-Host "Deploy OK" -ForegroundColor Green
} else {
    Write-Host ""
    Write-Host "Deploy when ready:" -ForegroundColor Yellow
    Write-Host "  .\tools\build-batchyt-updates.cmd -Deploy"
}
