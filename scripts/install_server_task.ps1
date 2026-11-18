# Register and start the Opsis server as a scheduled task.
#
# Same launch channel as the worker, and for the same reason: a process started from
# an editor session dies with that session (job object teardown), which looks exactly
# like "the app crashed" while the window is still open.
#
# Remove with:  schtasks /Delete /TN OpsisServer /F
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$script = Join-Path $here 'scripts\run_server.ps1'

if (-not (Test-Path $script)) {
    Write-Host "run_server.ps1 not found at $script"
    exit 1
}

schtasks /End /TN "OpsisServer" 2>$null | Out-Null
Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
    Where-Object { $_.ProcessId -ne $PID -and $_.CommandLine -and $_.CommandLine -like '*uvicorn*opsis.server*' } |
    ForEach-Object {
        Write-Host "stopping stale server $($_.ProcessId)"
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    }
Start-Sleep -Seconds 1

$action = "powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`""
schtasks /Create /TN "OpsisServer" /TR $action /SC ONCE /ST 23:59 /F /IT /RL LIMITED | Out-Null
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
schtasks /Run /TN "OpsisServer" | Out-Null
Start-Sleep -Seconds 8

$up = (Get-NetTCPConnection -State Listen -LocalPort 8792 -ErrorAction SilentlyContinue) -ne $null
"OpsisServer listening on 8792: $up"
if (-not $up) { Get-Content (Join-Path $env:LOCALAPPDATA 'Opsis\server.log') -Tail 12 -ErrorAction SilentlyContinue }
