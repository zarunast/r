@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    py -m venv .venv || goto failed
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto failed

if not exist "frontend\dist\index.html" (
    pushd frontend
    call npm.cmd ci || goto failed
    call npm.cmd run build || goto failed
    popd
)

set "ADMISSIONS_PRESENTATION_DATE="
set "DATABASE_URL=sqlite:///data/presentation.sqlite3"
if exist "data\PK_20260717.xlsx" goto snapshots
if exist "data\DO_20260901.xlsx" goto snapshots
".venv\Scripts\python.exe" -m admissions presentation || goto failed
goto launch

:snapshots
if not exist "data\PK_20260717.xlsx" goto missing
if not exist "data\DO_20260901.xlsx" goto missing
".venv\Scripts\python.exe" -m admissions presentation --snapshots "data\PK_20260717.xlsx" "data\DO_20260901.xlsx" || goto failed
set "DATABASE_URL=sqlite:///data/presentation-2026.sqlite3"
set "ADMISSIONS_PRESENTATION_DATE=2026-09-01"

:launch
for /f "delims=" %%s in ('.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"') do set "JWT_SECRET=%%s"
set "INTERNAL_NETWORKS=127.0.0.0/8,::1/128"
echo Open http://127.0.0.1:8001/ after Uvicorn starts.
".venv\Scripts\python.exe" -m uvicorn admissions.api:create_app --factory --host 127.0.0.1 --port 8001 --no-proxy-headers
if errorlevel 1 goto failed
exit /b 0

:missing
echo Copy both PK_20260717.xlsx and DO_20260901.xlsx into the data folder.

:failed
echo Setup failed. Check the error above.
pause
exit /b 1
