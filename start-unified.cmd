@echo off
chcp 65001 >nul
setlocal
pushd "%~dp0" || goto failed
powershell.exe -NoProfile -Command "try { $app = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8003/launch-status' -TimeoutSec 2; if ($app.Content -eq 'bgtu-unified') { Start-Process 'http://127.0.0.1:8003/'; exit 0 } } catch {}; exit 1"
if not errorlevel 1 exit /b 0
if not exist ".venv\Scripts\python.exe" (
    py -m venv .venv || goto failed
)
.venv\Scripts\python.exe -m pip install -r requirements.txt || goto failed
call npm.cmd --prefix frontend ci || goto failed
call npm.cmd --prefix frontend run build || goto failed
call npm.cmd --prefix "практика\программа\frontend" ci || goto failed
call npm.cmd --prefix "практика\программа\frontend" run build -- --base=/spo/ --outDir dist-unified || goto failed
set "LOCAL_DEMO_REGISTRATION=1"
set "DATABASE_URL=sqlite:///data/presentation-ready-2026.sqlite3"
set "ADMISSIONS_PRESENTATION_DATE=2026-09-01"
set "SPO_DATABASE_URL=sqlite:///практика/программа/data/practice-demo.sqlite3"
if not exist "data\presentation-ready-2026.sqlite3" goto load-vuz
if exist "data\presentation-ready-2026.initialized" goto load-spo
:load-vuz
.venv\Scripts\python.exe -m admissions presentation --snapshots "demo-data\presentation-2026\PK_20260717.xlsx" "demo-data\presentation-2026\DO_20260901.xlsx" || goto failed
echo 2026-09-01>"data\presentation-ready-2026.initialized"
:load-spo
.venv\Scripts\python.exe -m admissions.unified seed-spo-demo || goto failed
for /f "delims=" %%s in ('.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"') do set "JWT_SECRET=%%s"
start "" /b powershell.exe -NoProfile -Command "for ($i=0; $i -lt 30; $i++) { try { $app = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8003/launch-status' -TimeoutSec 2; if ($app.Content -eq 'bgtu-unified') { Start-Process 'http://127.0.0.1:8003/'; break } } catch {}; Start-Sleep -Seconds 1 }"
.venv\Scripts\python.exe -m uvicorn admissions.unified:create_app --factory --host 127.0.0.1 --port 8003 --no-proxy-headers
if errorlevel 1 goto failed
exit /b 0
:failed
echo Setup failed. Check the error above.
if /i not "%~1"=="--hidden" pause
exit /b 1
