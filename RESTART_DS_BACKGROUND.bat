@echo off
setlocal EnableExtensions EnableDelayedExpansion
chcp 65001 >nul
cd /d "%~dp0"

REM v8: يحتاج صلاحيات مسؤول حتى يقدر يوقف سيرفر DS الذي تشغّله المهمة المجدولة (تعمل بصلاحيات مرتفعة)
net session >nul 2>&1
if errorlevel 1 (
  echo Requesting Administrator permissions...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
call "%~dp0settings.cmd"
if not defined APP_PORT set "APP_PORT=5088"

if not exist "%~dp0data\logs" mkdir "%~dp0data\logs" >nul 2>&1
set "LOG=%~dp0data\logs\ds_background.log"

echo ==========================================================
echo  DS - Restart background server v8
echo ==========================================================
echo.
echo Stopping old DS process on port %APP_PORT% ...
for /f "tokens=5" %%P in ('netstat -ano ^| findstr /R /C:":%APP_PORT% .*LISTENING"') do (
  if not "%%P"=="0" taskkill /PID %%P /F >nul 2>&1
)
timeout /t 2 /nobreak >nul

REM طريقة تشغيل واحدة: لو المهمة المجدولة DS_Production موجودة نشغّل منها فقط
schtasks /Query /TN "DS_Production" >nul 2>&1
if not errorlevel 1 (
  echo Starting DS from scheduled task DS_Production...
  schtasks /End /TN "DS_Production" >nul 2>&1
  timeout /t 1 /nobreak >nul
  schtasks /Run /TN "DS_Production" >nul 2>&1
  if errorlevel 1 (
    echo Task start failed - starting hidden instead...
    start "" "%WINDIR%\System32\wscript.exe" "%~dp0start_ds_hidden.vbs"
  )
) else (
  echo Starting DS hidden in the background...
  start "" "%WINDIR%\System32\wscript.exe" "%~dp0start_ds_hidden.vbs"
)

echo Waiting for DS web server on port %APP_PORT% ...
set "UP=0"
for /L %%I in (1,1,30) do (
  powershell -NoProfile -ExecutionPolicy Bypass -Command "try{$r=Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:%APP_PORT%/healthz' -TimeoutSec 2;if([int]$r.StatusCode -eq 200){exit 0}else{exit 1}}catch{exit 1}" >nul 2>&1
  if !errorlevel! EQU 0 (
    set "UP=1"
    goto :server_up
  )
  echo Waiting... %%I sec
  timeout /t 1 /nobreak >nul
)

:server_up
if "%UP%"=="0" (
  echo.
  echo ERROR: DS web server did not start within 30 seconds.
  echo --- Port status ---
  netstat -ano | findstr ":%APP_PORT%"
  echo.
  echo --- Last DS background log lines ---
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$p='%LOG%';if(Test-Path $p){Get-Content $p -Tail 120}else{Write-Host 'ds_background.log not found'}"
  echo.
  echo --- Last DS startup log lines ---
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$p='%~dp0data\logs\ds_startup.log';if(Test-Path $p){Get-Content $p -Tail 120}else{Write-Host 'ds_startup.log not found'}"
  echo.
  pause
  exit /b 1
)

echo Health HTTP: 200
echo DS web server is running.
echo.
echo Checking SQL Server readiness...
powershell -NoProfile -ExecutionPolicy Bypass -Command "try{$r=Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:%APP_PORT%/readyz' -TimeoutSec 5;if([int]$r.StatusCode -eq 200){Write-Host 'Database readiness: READY' -ForegroundColor Green;exit 0}else{Write-Host ('Database readiness HTTP: '+[int]$r.StatusCode) -ForegroundColor Yellow;exit 2}}catch{Write-Host 'Database readiness: still initializing or unavailable' -ForegroundColor Yellow;exit 2}"
set "DBRC=%ERRORLEVEL%"

echo.
if "%DBRC%"=="0" (
  echo SUCCESS: DS and SQL Server are ready on port %APP_PORT%.
) else (
  echo DS is online on port %APP_PORT%, but SQL initialization may still be finishing.
  echo The public URL should no longer show 502. Wait 30-60 seconds, then refresh/login.
)
echo You do not need run_windows.bat.
echo.
pause
exit /b 0
