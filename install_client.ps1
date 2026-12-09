# On ANOTHER laptop (not the one running Sanae): a "Sanae" shortcut that opens her from the main laptop.
# Needs this repo (git pull) with a .venv that has pywebview (pip install pywebview), and Tailscale on.
$root = $PSScriptRoot
$py = Join-Path $root ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $py)) { $py = (Get-Command pythonw.exe -ErrorAction Stop).Source }
$shell = New-Object -ComObject WScript.Shell
foreach ($dir in @([Environment]::GetFolderPath("Desktop"), (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"))) {
    $lnk = $shell.CreateShortcut((Join-Path $dir "Sanae (remote).lnk"))
    $lnk.TargetPath = $py
    $lnk.Arguments = "-m sanae.client"
    $lnk.WorkingDirectory = $root
    $icon = Join-Path $root "sanae\app\sanae.ico"
    if (Test-Path $icon) { $lnk.IconLocation = $icon }
    $lnk.Save()
}
Write-Host "Made 'Sanae (remote)' on the Desktop and in the Start menu."
