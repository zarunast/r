@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -Command "$ErrorActionPreference='Stop'; $desktop=[Environment]::GetFolderPath('DesktopDirectory'); $launcher=Join-Path $PWD 'start-practice.cmd'; $icon=Join-Path $PWD 'practice.ico'; $shell=New-Object -ComObject WScript.Shell; $shortcut=$shell.CreateShortcut((Join-Path $desktop 'AIS PK BGTU.lnk')); $shortcut.TargetPath=$launcher; $shortcut.Arguments='--open'; $shortcut.WorkingDirectory=$PWD.Path; $shortcut.IconLocation=$icon; $shortcut.Description='AIS PK BGTU'; $shortcut.Save()"
if errorlevel 1 (
    echo Could not create the desktop shortcut. See the error above.
    pause
    exit /b 1
)
echo Desktop shortcut created: AIS PK BGTU
pause
