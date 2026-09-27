@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

net session >nul 2>&1
if errorlevel 1 (
  echo Requesting Administrator permissions...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)

echo ==========================================================
echo  DS - Repair automatic background task
echo ==========================================================
echo.

REM Stop only an old process that is listening on the DS port (5088).
powershell -NoProfile -ExecutionPolicy Bypass -Command "$p=Get-NetTCPConnection -LocalPort 5088 -State Listen -ErrorAction SilentlyContinue; if($p){$p | Select-Object -ExpandProperty OwningProcess -Unique | ForEach-Object {Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue}; Start-Sleep -Seconds 2}"

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
 "$ErrorActionPreference='Stop';" ^
 "$task='DS_Production';" ^
 "$folder='%~dp0';" ^
 "$bat=Join-Path $folder 'start_production_only.bat';" ^
 "$user=[System.Security.Principal.WindowsIdentity]::GetCurrent().Name;" ^
 "if(Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue){Stop-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue;Unregister-ScheduledTask -TaskName $task -Confirm:$false};" ^
 "$args='/d /c ""'+$bat+'""';" ^
 "$action=New-ScheduledTaskAction -Execute $env:ComSpec -Argument $args -WorkingDirectory $folder;" ^
 "$trigger=New-ScheduledTaskTrigger -AtLogOn -User $user;" ^
 "$settings=New-ScheduledTaskSettingsSet -StartWhenAvailable -RestartCount 20 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero);" ^
 "$principal=New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Highest;" ^
 "Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null;" ^
 "Start-ScheduledTask -TaskName $task;" ^
 "Start-Sleep -Seconds 8;" ^
 "$info=Get-ScheduledTaskInfo -TaskName $task; $t=Get-ScheduledTask -TaskName $task;" ^
 "Write-Host ('Task state: '+$t.State); Write-Host ('Last result: '+$info.LastTaskResult);" ^
 "try{$r=Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:5088/healthz' -TimeoutSec 5; Write-Host ('Health HTTP: '+[int]$r.StatusCode) -ForegroundColor Green}catch{Write-Host 'Health check failed.' -ForegroundColor Red; $log=Join-Path $folder 'data\logs\ds_background.log'; if(Test-Path $log){Write-Host '--- Last DS log lines ---'; Get-Content $log -Tail 35}}"

if errorlevel 1 (
  echo.
  echo Failed to repair the DS background task.
  pause
  exit /b 1
)

echo.
echo If Health HTTP shows 200, DS is now running in the background.
echo You do NOT need to keep run_windows.bat open.
echo.
pause
