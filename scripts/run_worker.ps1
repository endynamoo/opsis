# Opsis worker: runs render jobs outside the app, so closing the window cannot
# kill a render. ASCII only: PowerShell 5.1 reads BOM-less UTF-8 as ANSI.
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$py = Join-Path $here '.venv\Scripts\python.exe'
$data = Join-Path $env:LOCALAPPDATA 'Opsis'
New-Item -ItemType Directory -Force $data | Out-Null

$stop = Join-Path $data 'worker.stop'
if (Test-Path $stop) { Remove-Item $stop -Force }

Set-Location $here
& $py -m opsis.worker_main *>> (Join-Path $data 'worker.log')
exit $LASTEXITCODE
