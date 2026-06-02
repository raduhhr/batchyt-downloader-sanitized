param(
    [string]$Profile = $(if ($env:BROWSER_PROFILE) { $env:BROWSER_PROFILE } else { "Default" }),
    [string]$OutputPath = $(Join-Path $PSScriptRoot "cookies.txt"),
    [string]$UserDataRoot = "$env:LOCALAPPDATA\BraveSoftware\Brave-Browser\User Data",
    [string[]]$HostSuffix = @("youtube.com", "google.com", "googlevideo.com", "ytimg.com", "gstatic.com", "youtu.be"),
    [switch]$AllDomains,
    [switch]$CloseBrave
)

$sourcePath = Join-Path $PSScriptRoot "tools\BraveCookieExporter.cs"
$generatedDir = Join-Path $PSScriptRoot ".generated"
$exePath = Join-Path $generatedDir "BraveCookieExporter.exe"
$compilerPath = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"

if (-not (Test-Path $sourcePath)) {
    Write-Error "Cookie exporter source was not found: $sourcePath"
    exit 1
}

if (-not (Test-Path $compilerPath)) {
    Write-Error "The Windows C# compiler was not found at $compilerPath"
    exit 1
}

if (-not (Test-Path $generatedDir)) {
    New-Item -ItemType Directory -Path $generatedDir | Out-Null
}

$shouldCompile = -not (Test-Path $exePath)
if (-not $shouldCompile) {
    $shouldCompile = (Get-Item $sourcePath).LastWriteTimeUtc -gt (Get-Item $exePath).LastWriteTimeUtc
}

if ($shouldCompile) {
    & $compilerPath /nologo /target:exe /platform:anycpu /out:$exePath /r:System.Security.dll $sourcePath
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Failed to compile BraveCookieExporter.exe"
        exit $LASTEXITCODE
    }
}

if (-not (Test-Path (Split-Path -Parent $OutputPath))) {
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $OutputPath) | Out-Null
}

if ($CloseBrave) {
    $braveProcesses = Get-Process -Name brave -ErrorAction SilentlyContinue
    if ($braveProcesses) {
        $braveProcesses | Stop-Process -Force
        for ($i = 0; $i -lt 30; $i++) {
            Start-Sleep -Milliseconds 250
            if (-not (Get-Process -Name brave -ErrorAction SilentlyContinue)) {
                break
            }
        }
    }
}

$arguments = @(
    "--profile", $Profile,
    "--output", ([System.IO.Path]::GetFullPath($OutputPath)),
    "--user-data-root", ([System.IO.Path]::GetFullPath($UserDataRoot))
)

if ($AllDomains) {
    $arguments += "--all-domains"
} else {
    foreach ($suffix in $HostSuffix) {
        if (-not [string]::IsNullOrWhiteSpace($suffix)) {
            $arguments += @("--host-suffix", $suffix)
        }
    }
}

& $exePath @arguments
exit $LASTEXITCODE
