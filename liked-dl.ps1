$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$launcher = Join-Path $scriptDir "batch_yt_downloader.py"

if ($args.Count -gt 0 -and $args[0] -eq "--tui") {
    $launcher = Join-Path $scriptDir "batch_yt_tui.py"
    if ($args.Count -gt 1) {
        $args = $args[1..($args.Count - 1)]
    } else {
        $args = @()
    }
}

if ($args.Count -gt 0 -and $args[0] -eq "--gui") {
    $launcher = Join-Path $scriptDir "batch_yt_qt.py"
    if ($args.Count -gt 1) {
        $args = $args[1..($args.Count - 1)]
    } else {
        $args = @()
    }
}

$pythonCandidates = @()
if ($env:PYTHON_BIN) {
    $pythonCandidates += $env:PYTHON_BIN
}
$pythonCandidates += @("py", "python", "python3")

foreach ($candidate in $pythonCandidates) {
    $command = Get-Command $candidate -ErrorAction SilentlyContinue
    if (-not $command) {
        continue
    }

    if ($command.Name -eq "py.exe" -or $command.Name -eq "py") {
        & $command.Source -3 $launcher @args
    } else {
        & $command.Source $launcher @args
    }
    exit $LASTEXITCODE
}

Write-Error "Python was not found. Install Python or run the Docker Compose workflow instead."
exit 1
