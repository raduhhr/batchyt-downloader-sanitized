param(
    [string]$Profile = $(if ($env:BROWSER_PROFILE) { $env:BROWSER_PROFILE } else { "Default" }),
    [switch]$AllDomains,
    [switch]$CloseBrave,
    [switch]$NoBuild,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ComposeArgs
)

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$cookieSyncScript = Join-Path $scriptDir "sync-brave-cookies.ps1"
$dockerCommand = Get-Command docker -ErrorAction SilentlyContinue

if (-not $dockerCommand) {
    $dockerExe = "C:\Program Files\Docker\Docker\resources\bin\docker.exe"
    if (-not (Test-Path $dockerExe)) {
        Write-Error "Docker was not found on PATH and docker.exe was not found at $dockerExe"
        exit 1
    }
    $dockerCommand = Get-Command $dockerExe
}

$cookieParams = @{
    Profile = $Profile
}
if ($AllDomains) {
    $cookieParams.AllDomains = $true
}
if ($CloseBrave) {
    $cookieParams.CloseBrave = $true
}

& $cookieSyncScript @cookieParams
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

$upArgs = @("compose", "up")
if (-not $NoBuild) {
    $upArgs += "--build"
}
if ($ComposeArgs) {
    $upArgs += $ComposeArgs
} else {
    $upArgs += "downloader"
}

& $dockerCommand.Source @upArgs
exit $LASTEXITCODE
