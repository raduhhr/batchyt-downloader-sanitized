param(
    [string]$InstallerPath = "",
    [string]$ManifestPath = "",
    [string]$InstallerUrl = "https://updates.raduhhr.xyz/batchyt/BatchYTDownloaderSetup.exe",
    [string]$ManifestUrl = "https://updates.raduhhr.xyz/batchyt/update.json",
    [string]$RemoteHost = "updates.raduhhr.xyz",
    [string]$RemoteUser = "batchyt-deploy",
    [string]$RemoteDir = "/var/www/updates.raduhhr.xyz/batchyt",
    [string]$SshKey = "",
    [string[]]$Notes = @(),
    [switch]$SkipVerify
)

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
if (-not $InstallerPath) {
    $InstallerPath = Join-Path $root "dist\installer\BatchYTDownloaderSetup.exe"
}
if (-not $ManifestPath) {
    $ManifestPath = Join-Path $root "dist\installer\update.json"
}

$manifestScript = Join-Path $PSScriptRoot "write-update-manifest.ps1"
if (-not (Test-Path $InstallerPath)) {
    throw "Installer was not found: $InstallerPath"
}
if (-not (Test-Path $manifestScript)) {
    throw "Manifest writer was not found: $manifestScript"
}

Write-Host "Writing update manifest for VPS endpoint..."
& $manifestScript `
    -InstallerPath $InstallerPath `
    -InstallerUrl $InstallerUrl `
    -OutPath $ManifestPath `
    -Notes $Notes
if ($null -ne $LASTEXITCODE -and $LASTEXITCODE -ne 0) {
    throw "Manifest writer failed with exit code $LASTEXITCODE"
}

$manifest = Get-Content -Raw -LiteralPath $ManifestPath | ConvertFrom-Json
$expectedHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $InstallerPath).Hash.ToLowerInvariant()
$manifestHash = "$($manifest.sha256)".ToLowerInvariant()
if ($manifestHash -ne $expectedHash) {
    throw "Manifest SHA256 does not match installer hash."
}
if ("$($manifest.installer_url)" -ne $InstallerUrl) {
    throw "Manifest installer_url does not match InstallerUrl."
}

$sshTarget = "${RemoteUser}@${RemoteHost}"
$sshArgs = @(
    "-4",
    "-o", "KexAlgorithms=curve25519-sha256,ecdh-sha2-nistp256,diffie-hellman-group14-sha256",
    "-o", "StrictHostKeyChecking=accept-new",
    "-o", "BatchMode=yes",
    "-o", "ConnectTimeout=30"
)
if ($SshKey) {
    if (-not (Test-Path $SshKey)) {
        throw "SSH key was not found: $SshKey"
    }
    $sshArgs += @("-i", $SshKey, "-o", "IdentitiesOnly=yes")
}

Write-Host "Ensuring remote directory exists: ${sshTarget}:$RemoteDir"
& ssh @sshArgs $sshTarget "mkdir -p -- '$RemoteDir'"
if ($LASTEXITCODE -ne 0) {
    throw "ssh mkdir failed with exit code $LASTEXITCODE"
}

Write-Host "Uploading installer first..."
& scp @sshArgs -p $InstallerPath "${sshTarget}:$RemoteDir/BatchYTDownloaderSetup.exe"
if ($LASTEXITCODE -ne 0) {
    throw "scp installer upload failed with exit code $LASTEXITCODE"
}

Write-Host "Uploading manifest last..."
& scp @sshArgs -p $ManifestPath "${sshTarget}:$RemoteDir/update.json"
if ($LASTEXITCODE -ne 0) {
    throw "scp manifest upload failed with exit code $LASTEXITCODE"
}

if (-not $SkipVerify) {
    Write-Host "Verifying public update manifest..."
    $remoteManifest = Invoke-RestMethod -Uri $ManifestUrl -Headers @{ "Cache-Control" = "no-cache" } -TimeoutSec 30
    $remoteHash = "$($remoteManifest.sha256)".ToLowerInvariant()
    if ($remoteHash -ne $expectedHash) {
        throw "Remote manifest SHA256 does not match local installer."
    }

    Write-Host "Verifying public installer URL..."
    $response = Invoke-WebRequest -Method Head -Uri $InstallerUrl -UseBasicParsing -TimeoutSec 30
    if ([int]$response.StatusCode -lt 200 -or [int]$response.StatusCode -ge 400) {
        throw "Installer URL returned HTTP $($response.StatusCode)."
    }
}

Write-Host ""
Write-Host "Published BatchYTDownloader update:"
Write-Host "  $ManifestUrl"
Write-Host "  $InstallerUrl"
