# Puts an "Agentrator" shortcut on your Windows desktop (and in the Start menu).
# Uses the installed Desktop App if there is one, otherwise runs the Desktop App
# from this folder (desktop\, after `npm install` there).
#   powershell -ExecutionPolicy Bypass -File scripts\desktop-shortcut.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$installed = Join-Path $env:LOCALAPPDATA "Programs\Agentrator\Agentrator.exe"
$icon = Join-Path $root "desktop\build\icon.ico"

if (Test-Path $installed) {
    $target = $installed; $arguments = ""; $workdir = Split-Path $installed; $icon = $installed
} else {
    $electron = Join-Path $root "desktop\node_modules\electron\dist\electron.exe"
    if (-not (Test-Path $electron)) {
        Write-Host "Electron isn't installed yet. Run: cd desktop; npm install; npm start   (once), then run this again." -ForegroundColor Yellow
        exit 1
    }
    $target = $electron; $arguments = '"' + (Join-Path $root "desktop") + '"'; $workdir = Join-Path $root "desktop"
}

$shell = New-Object -ComObject WScript.Shell
$places = @([Environment]::GetFolderPath("Desktop"), (Join-Path ([Environment]::GetFolderPath("Programs")) ""))
foreach ($dir in $places) {
    $lnk = $shell.CreateShortcut((Join-Path $dir "Agentrator.lnk"))
    $lnk.TargetPath = $target
    $lnk.Arguments = $arguments
    $lnk.WorkingDirectory = $workdir
    $lnk.IconLocation = "$icon,0"
    $lnk.Description = "Agentrator: see and steer your coding agents"
    $lnk.Save()
    Write-Host "Shortcut created: $(Join-Path $dir 'Agentrator.lnk')"
}
