# Opsis launcher: run the desktop window from the project venv.
# ASCII only: PowerShell 5.1 reads BOM-less UTF-8 as ANSI.
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$py = Join-Path $here '.venv\Scripts\python.exe'

if (-not (Test-Path $py)) {
    Write-Host 'No .venv yet. Create it with:'
    Write-Host '  uv venv --python 3.12'
    Write-Host '  uv pip install -r requirements.txt'
    exit 1
}

& $py (Join-Path $here 'app.py')
$code = $LASTEXITCODE
if ($code -ne 0) {
    $crash = Join-Path $env:LOCALAPPDATA 'Opsis\crash.log'
    Write-Host "Opsis exited with code $code."
    if (Test-Path $crash) {
        Write-Host '--- crash.log ---'
        Get-Content $crash -Tail 40
    }
}
exit $code
