@echo off
setlocal EnableExtensions
REM ==========================================================================
REM  DS - Update the server to the latest version from git (run as Administrator)
REM
REM  1) Backup now (database + data folder)      -> deploy\server\backup_DS_daily.bat
REM  2) git pull --ff-only                        (only if the folder is a git clone)
REM  3) pip install -r requirements.txt
REM  4) Restart the DS_Production task and check http://127.0.0.1:PORT/healthz
REM  5) If DS does not come back: offer to return to the previous version.
REM
REM  No git on the server? Use DS_Update.bat with an update ZIP instead.
REM ==========================================================================

net session >nul 2>&1
if errorlevel 1 (
  echo Requesting Administrator permissions...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)

cd /d "%~dp0..\.."
set "ROOT=%CD%"
call "%ROOT%\settings.cmd"
if not defined APP_PORT set "APP_PORT=5088"
set "PY=%ROOT%\.venv\Scripts\python.exe"

if not exist "%ROOT%\.git" (
  echo This folder is not a git clone.
  echo Use DS_Update.bat with the update ZIP file instead.
  pause
  exit /b 1
)
where git >nul 2>&1 || (echo ERROR: git is not installed or not in PATH. & pause & exit /b 1)

echo ==========================================================
echo  [1/5] Backup before update
echo ==========================================================
call "%ROOT%\deploy\server\backup_DS_daily.bat"
if errorlevel 1 (
  echo Backup reported errors ^(see data\logs\ds_backup.log^).
  choice /M "Continue the update without a complete backup"
  if errorlevel 2 exit /b 1
)

for /f "delims=" %%H in ('git rev-parse HEAD') do set "OLD_COMMIT=%%H"
echo.
echo ==========================================================
echo  [2/5] Download new version  ^(current: %OLD_COMMIT%^)
echo ==========================================================
git pull --ff-only
if errorlevel 1 (
  echo ERROR: git pull failed. Nothing was changed. Check "git status" on the server.
  pause
  exit /b 1
)
for /f "delims=" %%H in ('git rev-parse HEAD') do set "NEW_COMMIT=%%H"
if "%OLD_COMMIT%"=="%NEW_COMMIT%" (
  echo Already up to date. Nothing to do.
  pause
  exit /b 0
)
git log --oneline %OLD_COMMIT%..%NEW_COMMIT%

echo.
echo ==========================================================
echo  [3/5] Python packages
echo ==========================================================
"%PY%" -m pip install -q -r "%ROOT%\requirements.txt"
if errorlevel 1 echo WARNING: pip install reported an error.

call :restart_and_check
if not errorlevel 1 (
  echo.
  echo Update completed: %NEW_COMMIT%
  pause
  exit /b 0
)

echo.
echo DS did not start after the update. Last log lines:
powershell -NoProfile -Command "$p='%ROOT%\data\logs\ds_background.log'; if(Test-Path $p){Get-Content $p -Tail 30}"
echo.
choice /M "Return to the previous version %OLD_COMMIT%"
if errorlevel 2 (pause & exit /b 1)
git reset --hard %OLD_COMMIT%
"%PY%" -m pip install -q -r "%ROOT%\requirements.txt"
call :restart_and_check
if errorlevel 1 (echo DS still does not start. Check data\logs. & pause & exit /b 1)
echo Returned to the previous version. DS is running.
pause
exit /b 1

:restart_and_check
echo.
echo ==========================================================
echo  [4/5] Restart DS   [5/5] Health check
echo ==========================================================
"%PY%" "%ROOT%\restart_helper.py" %APP_PORT% "%ROOT%"
powershell -NoProfile -Command "for($i=0;$i -lt 30;$i++){ Start-Sleep -Seconds 3; try{ $r=Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:%APP_PORT%/healthz' -TimeoutSec 4; if($r.StatusCode -eq 200){ Write-Host 'DS is running (healthz 200).' -ForegroundColor Green; exit 0 } }catch{} }; Write-Host 'DS did not answer within 90 seconds.' -ForegroundColor Red; exit 1"
exit /b %ERRORLEVEL%
