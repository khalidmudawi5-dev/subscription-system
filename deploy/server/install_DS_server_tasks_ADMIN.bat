@echo off
setlocal EnableExtensions
REM ==========================================================================
REM  DS - Install Windows tasks for a SERVER (run once, as Administrator)
REM
REM  1) DS_Production  : starts DS when the server boots (no user logon needed),
REM                      runs as SYSTEM, restarts automatically if it stops.
REM  2) DS_DailyBackup : every day at 02:00 - database (.bak) + data folder
REM                      copied to DS_BACKUP_DIR (default C:\DS_Backups).
REM
REM  This replaces 09_install_DS_background_task_ADMIN.bat on the server
REM  (that one starts DS only when a user logs on - fine for a PC, not a server).
REM  Requirement: settings.cmd uses a SQL login (SQL_USER / SQL_PASSWORD),
REM  because the SYSTEM account cannot use Windows Authentication to SQL Server.
REM ==========================================================================

net session >nul 2>&1
if errorlevel 1 (
  echo Requesting Administrator permissions...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)

set "ROOT=%~dp0..\.."
pushd "%ROOT%" || (echo Cannot open project folder. & pause & exit /b 1)
set "ROOT=%CD%"

if not exist "%ROOT%\settings.cmd" (
  echo ERROR: settings.cmd not found in %ROOT%
  echo Copy deploy\server\settings.server.cmd.example to settings.cmd and fill it first.
  pause
  exit /b 1
)
if not exist "%ROOT%\.venv\Scripts\python.exe" (
  echo ERROR: .venv not found. Run:  python -m venv .venv  then  .venv\Scripts\pip install -r requirements.txt
  pause
  exit /b 1
)
call "%ROOT%\settings.cmd"
if not defined APP_PORT set "APP_PORT=5088"
if "%SQL_USER%"=="" (
  echo WARNING: SQL_USER is empty in settings.cmd.
  echo The tasks run as SYSTEM, which usually cannot log in to SQL Server with Windows Authentication.
  echo Create a SQL login ^(see deploy\server\README_SERVER_AR.md^) and set SQL_USER / SQL_PASSWORD.
  echo.
  choice /M "Continue anyway"
  if errorlevel 2 exit /b 1
)

echo ==========================================================
echo  Installing DS server tasks in: %ROOT%
echo ==========================================================

REM Stop an old DS process listening on the port (e.g. one started by hand).
powershell -NoProfile -ExecutionPolicy Bypass -Command "$p=Get-NetTCPConnection -LocalPort %APP_PORT% -State Listen -ErrorAction SilentlyContinue; if($p){$p | Select-Object -ExpandProperty OwningProcess -Unique | ForEach-Object {Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue}; Start-Sleep -Seconds 2}"

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
 "$ErrorActionPreference='Stop';" ^
 "$root='%ROOT%';" ^
 "$principal=New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest;" ^
 "foreach($old in 'DS_Production','DS_DailyBackup'){ if(Get-ScheduledTask -TaskName $old -ErrorAction SilentlyContinue){ Stop-ScheduledTask -TaskName $old -ErrorAction SilentlyContinue; Unregister-ScheduledTask -TaskName $old -Confirm:$false } };" ^
 "$bat=Join-Path $root 'start_production_only.bat';" ^
 "$action=New-ScheduledTaskAction -Execute $env:ComSpec -Argument ('/d /c ""'+$bat+'""') -WorkingDirectory $root;" ^
 "$trigger=New-ScheduledTaskTrigger -AtStartup; $trigger.Delay='PT1M';" ^
 "$settings=New-ScheduledTaskSettingsSet -StartWhenAvailable -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries;" ^
 "Register-ScheduledTask -TaskName 'DS_Production' -Description 'DS web application (waitress on 127.0.0.1)' -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null;" ^
 "$bk=Join-Path $root 'deploy\server\backup_DS_daily.bat';" ^
 "$action2=New-ScheduledTaskAction -Execute $env:ComSpec -Argument ('/d /c ""'+$bk+'""') -WorkingDirectory $root;" ^
 "$trigger2=New-ScheduledTaskTrigger -Daily -At 2am;" ^
 "$settings2=New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 2);" ^
 "Register-ScheduledTask -TaskName 'DS_DailyBackup' -Description 'DS daily backup: database + data folder' -Action $action2 -Trigger $trigger2 -Settings $settings2 -Principal $principal -Force | Out-Null;" ^
 "Start-ScheduledTask -TaskName 'DS_Production';" ^
 "Write-Host 'Tasks registered. Waiting for DS to start...';" ^
 "$ok=$false; for($i=0;$i -lt 20;$i++){ Start-Sleep -Seconds 3; try{ $r=Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:%APP_PORT%/healthz' -TimeoutSec 4; if($r.StatusCode -eq 200){$ok=$true; break} }catch{} };" ^
 "if($ok){ Write-Host 'DS is running: http://127.0.0.1:%APP_PORT%/healthz = 200' -ForegroundColor Green } else { Write-Host 'DS did not answer yet. Last log lines:' -ForegroundColor Red; $log=Join-Path $root 'data\logs\ds_background.log'; if(Test-Path $log){ Get-Content $log -Tail 30 } };" ^
 "Get-ScheduledTask -TaskName 'DS_Production','DS_DailyBackup' | Format-Table TaskName,State -AutoSize"

if errorlevel 1 (
  echo.
  echo Failed to install the DS server tasks.
  popd
  pause
  exit /b 1
)

echo.
echo Done. DS now starts with the server, and backups run daily at 02:00.
echo Check anytime with: deploy\server\status_DS_server.bat
popd
pause
