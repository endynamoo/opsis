# Starts the Opsis server on 127.0.0.1:8791 as a scheduled task.
#
# Why a task and not Start-Process: a process started from an editor session dies with
# that session (job object teardown), which looks exactly like "the app crashed" while
# the window is still open. The task runs in the logged-on session, outside any shell.
#
# Python runs directly rather than through a PowerShell -File wrapper: that wrapper
# exited with code 1 and wrote nothing to either log, which tells you nothing.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
$data = Join-Path $env:LOCALAPPDATA "Opsis"
New-Item -ItemType Directory -Force -Path $data | Out-Null

$log = Join-Path $data "server.log"
$err = Join-Path $data "server.err.log"
Remove-Item $log, $err -ErrorAction SilentlyContinue

$args = "-m uvicorn opsis.server:app_factory --factory --host 127.0.0.1 --port 8791 --app-dir `"$root`""
$action = "cmd /c `"`"$python`" $args 1>> `"$log`" 2>> `"$err`"`""

schtasks /create /tn "OpsisServer" /tr $action /sc onlogon /it /f | Out-Null
schtasks /run /tn "OpsisServer" | Out-Null
Start-Sleep -Seconds 8

$up = (Get-NetTCPConnection -State Listen -LocalPort 8791 -ErrorAction SilentlyContinue) -ne $null
"OpsisServer listening on 8791: $up"
if (-not $up) { Get-Content $err -Tail 10 -ErrorAction SilentlyContinue }
"logs: $log"
