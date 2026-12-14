@echo off
chcp 65001 >nul
setlocal
pushd "%~dp0" || goto failed
powershell.exe -NoProfile -Command "try { $app = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8003/launch-status' -TimeoutSec 2; if ($app.Content -eq 'bgtu-unified') { Start-Process 'http://127.0.0.1:8003/'; exit 0 } } catch {}; exit 1"
if not errorlevel 1 exit /b 0
if not exist ".venv\Scripts\python.exe" (
    py -m venv .venv || goto failed
)
if not exist ".venv\installed-requirements.txt" goto install-python
fc /b requirements.txt ".venv\installed-requirements.txt" >nul
if not errorlevel 1 goto load-demo
:install-python
.venv\Scripts\python.exe -m pip install -r requirements.txt || goto failed
copy /y requirements.txt ".venv\installed-requirements.txt" >nul || goto failed
:load-demo
.venv\Scripts\python.exe -m admissions.demo_bundle || goto failed
set "LOCAL_DEMO_REGISTRATION=1"
set "DATABASE_URL=sqlite:///data/presentation-bundled-2026.sqlite3"
set "ADMISSIONS_PRESENTATION_DATE=2026-09-01"
set "SPO_DATABASE_URL=sqlite:///практика/программа/data/practice-bundled-2026.sqlite3"
for /f "delims=" %%s in ('.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"') do set "JWT_SECRET=%%s"
start "" /b powershell.exe -NoProfile -Command "for ($i=0; $i -lt 30; $i++) { try { $app = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8003/launch-status' -TimeoutSec 2; if ($app.Content -eq 'bgtu-unified') { Start-Process 'http://127.0.0.1:8003/'; break } } catch {}; Start-Sleep -Seconds 1 }"
.venv\Scripts\python.exe -m uvicorn admissions.unified:create_app --factory --host 127.0.0.1 --port 8003 --no-proxy-headers
if errorlevel 1 goto failed
exit /b 0
:failed
echo Setup failed. Check the error above.
if /i not "%~1"=="--hidden" pause
exit /b 1
