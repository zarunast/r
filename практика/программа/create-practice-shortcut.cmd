@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -Command "$ErrorActionPreference='Stop'; $desktop=[Environment]::GetFolderPath('DesktopDirectory'); $launcher=Join-Path $PWD 'start-practice.cmd'; $icon=Join-Path $PWD 'practice.ico'; if (!(Test-Path -LiteralPath $launcher -PathType Leaf)) { throw 'Launcher not found' }; if (!(Test-Path -LiteralPath $desktop -PathType Container)) { throw 'Desktop folder not found' }; $shell=New-Object -ComObject WScript.Shell; $shortcut=$shell.CreateShortcut((Join-Path $desktop 'AIS PK BGTU.lnk')); $q=[char]34; $shortcut.TargetPath=$env:ComSpec; $shortcut.Arguments='/d /c '+$q+$q+$launcher+$q+' --open'+$q; $shortcut.WorkingDirectory=$PWD.Path; $shortcut.IconLocation=$icon+',0'; $shortcut.Description='AIS PK BGTU - SPO practice'; $shortcut.Save()"
if errorlevel 1 (
    echo Could not create the desktop shortcut. See the error above.
    if /i not "%~1"=="--quiet" pause
    exit /b 1
)
if /i "%~1"=="--quiet" exit /b 0
echo Desktop shortcut created: AIS PK BGTU
pause
