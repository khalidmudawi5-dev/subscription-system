@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
call "%~dp0settings.cmd"
if not defined APP_PORT set "APP_PORT=5088"

echo ==========================================================
echo  DS Status v7.1.3
echo ==========================================================
echo.
echo Port %APP_PORT%:
netstat -ano | findstr /R /C:":%APP_PORT% .*LISTENING"
echo.
powershell -NoProfile -ExecutionPolicy Bypass -Command "try{$r=Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:%APP_PORT%/healthz' -TimeoutSec 4;Write-Host ('Web health: HTTP '+[int]$r.StatusCode) -ForegroundColor Green}catch{Write-Host 'Web health: FAILED' -ForegroundColor Red};try{$r=Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:%APP_PORT%/readyz' -TimeoutSec 4;Write-Host ('Database readiness: HTTP '+[int]$r.StatusCode) -ForegroundColor Green}catch{Write-Host 'Database readiness: NOT READY' -ForegroundColor Yellow};$startup=[Environment]::GetFolderPath('Startup');$lnk=Join-Path $startup 'DS_Production.lnk';if(Test-Path $lnk){Write-Host ('Autostart: INSTALLED - '+$lnk) -ForegroundColor Green}else{Write-Host 'Autostart: NOT INSTALLED' -ForegroundColor Yellow}"
echo.
echo --- Last startup log ---
powershell -NoProfile -ExecutionPolicy Bypass -Command "$p='%~dp0data\logs\ds_startup.log';if(Test-Path $p){Get-Content $p -Tail 80}else{Write-Host 'No startup log yet.'}"
echo.
pause
