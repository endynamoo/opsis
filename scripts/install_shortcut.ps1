# Puts "Opsis" on the desktop and in the start menu: one click opens the app.
#
# The shortcut runs scripts\open_opsis.ps1, which starts the server task if it is not
# running and then opens http://127.0.0.1:8792/. Re-run after moving the repo.
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$script = Join-Path $here 'scripts\open_opsis.ps1'
if (-not (Test-Path $script)) { Write-Host "open_opsis.ps1 not found at $script"; exit 1 }

$shell = New-Object -ComObject WScript.Shell
$icon = Join-Path $here 'web\favicon.svg'
$targets = @(
    (Join-Path ([Environment]::GetFolderPath('Desktop')) 'Opsis.lnk'),
    (Join-Path ([Environment]::GetFolderPath('Programs')) 'Opsis.lnk')
)

foreach ($path in $targets) {
    $shortcut = $shell.CreateShortcut($path)
    $shortcut.TargetPath = 'powershell.exe'
    $shortcut.Arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`""
    $shortcut.WorkingDirectory = $here
    $shortcut.Description = 'Opsis - book to film studio'
    if (Test-Path $icon) { $shortcut.IconLocation = 'powershell.exe,0' }
    $shortcut.Save()
    Write-Host "wrote $path"
}
