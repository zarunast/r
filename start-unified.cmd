@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" py -m venv .venv || goto failed
.venv\Scripts\python.exe -m pip install -r requirements.txt || goto failed
call npm.cmd --prefix frontend ci || goto failed
call npm.cmd --prefix frontend run build || goto failed
call npm.cmd --prefix "практика\программа\frontend" ci || goto failed
call npm.cmd --prefix "практика\программа\frontend" run build -- --base=/spo/ --outDir dist-unified || goto failed
set "DATABASE_URL=sqlite:///data/presentation.sqlite3"
set "SPO_DATABASE_URL=sqlite:///практика/программа/data/practice-demo.sqlite3"
.venv\Scripts\python.exe -m admissions presentation || goto failed
.venv\Scripts\python.exe -m admissions.unified seed-spo-demo || goto failed
for /f "delims=" %%s in ('.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"') do set "JWT_SECRET=%%s"
echo Open http://127.0.0.1:8003/ after Uvicorn starts.
.venv\Scripts\python.exe -m uvicorn admissions.unified:create_app --factory --host 127.0.0.1 --port 8003 --no-proxy-headers
if errorlevel 1 goto failed
exit /b 0
:failed
echo Setup failed. Check the error above.
pause
exit /b 1
