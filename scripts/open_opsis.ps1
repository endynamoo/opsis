# Opens Opsis: makes sure the server task is running, then opens the app address.
#
# Double-clicking web\index.html opens the source file, which has no API behind it -
# that is the page where nothing loads and no clip plays. This is the thing to click.
$ErrorActionPreference = "Continue"
$url = "http://127.0.0.1:8792/"

function Test-Port([int]$port) {
    return ($null -ne (Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue))
}

if (-not (Test-Port 8792)) {
    Write-Host "starting OpsisServer..."
    schtasks /Run /TN "OpsisServer" | Out-Null
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Seconds 1
        if (Test-Port 8792) { break }
    }
}

if (-not (Test-Port 8792)) {
    Write-Host "Opsis did not start. Last lines of its log:"
    Get-Content (Join-Path $env:LOCALAPPDATA 'Opsis\server.log') -Tail 15 -ErrorAction SilentlyContinue
    Read-Host "press Enter to close"
    exit 1
}

Start-Process $url
