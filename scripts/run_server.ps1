# Opsis server on 127.0.0.1:8792, started by the OpsisServer scheduled task.
# ASCII only: PowerShell 5.1 reads BOM-less UTF-8 as ANSI, which breaks paths with
# non-ASCII characters in them.
#
# Start-Process with redirection rather than `&` + `*>>`: PowerShell 5.1 treats a
# native program's stderr as NativeCommandError, and with $ErrorActionPreference =
# 'Stop' that aborts the script the moment uvicorn prints a log line.
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$py = Join-Path $here '.venv\Scripts\python.exe'
$data = Join-Path $env:LOCALAPPDATA 'Opsis'
New-Item -ItemType Directory -Force $data | Out-Null

$log = Join-Path $data 'server.log'
$err = Join-Path $data 'server.err.log'

$proc = Start-Process -FilePath $py -WorkingDirectory $here -PassThru -NoNewWindow `
    -RedirectStandardOutput $log -RedirectStandardError $err `
    -ArgumentList '-m', 'uvicorn', 'opsis.server:app_factory', '--factory',
                  '--host', '127.0.0.1', '--port', '8792'
$proc.WaitForExit()
exit $proc.ExitCode
