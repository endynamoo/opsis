# Register and start the Opsis worker as a scheduled task.
#
# The task runs in the logged-on session under the task scheduler, outside any
# editor's process job - the only launch channel that has survived a session
# teardown on this machine. Re-run it whenever the repo moves.
#
# It always leaves exactly one worker running: a stale worker from before a code
# change would keep serving the old modules (Comfy then reports every node as
# cached and "renders" in 0.01 s).
#
# Stop the worker with:  New-Item "$env:LOCALAPPDATA\Opsis\worker.stop"
# Remove the task with:  schtasks /Delete /TN OpsisWorker /F
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$script = Join-Path $here 'scripts\run_worker.ps1'

if (-not (Test-Path $script)) {
    Write-Host "run_worker.ps1 not found at $script"
    exit 1
}

# one worker, and one only
schtasks /End /TN "OpsisWorker" 2>$null | Out-Null
Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
    Where-Object { $_.ProcessId -ne $PID -and $_.CommandLine -and $_.CommandLine -like '*opsis.worker_main*' } |
    ForEach-Object {
        Write-Host "stopping stale worker $($_.ProcessId)"
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    }
$stop = Join-Path $env:LOCALAPPDATA 'Opsis\worker.stop'
if (Test-Path $stop) { Remove-Item $stop -Force }
Start-Sleep -Seconds 1

$action = "powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`""
schtasks /Create /TN "OpsisWorker" /TR $action /SC ONCE /ST 23:59 /F /IT /RL LIMITED
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
schtasks /Run /TN "OpsisWorker"
exit $LASTEXITCODE
