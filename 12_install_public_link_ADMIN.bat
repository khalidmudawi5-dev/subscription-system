@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

REM ==========================================================
REM  DS - Public link via Cloudflare Quick Tunnel (free, no domain, no account)
REM  Works in all browsers including Safari on iPhone.
REM  Runs as its own scheduled task (DS_PublicLink) at logon, separate from DS,
REM  so restarting DS does NOT change the link. The link changes only after
REM  a computer restart / sign-out.
REM ==========================================================
net session >nul 2>&1
if errorlevel 1 (
  echo Requesting Administrator permissions...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)

call "%~dp0settings.cmd"
if not defined APP_PORT set "APP_PORT=5088"
if not exist "%~dp0data\logs" mkdir "%~dp0data\logs" >nul 2>&1

if not exist "%~dp0tools\cloudflared.exe" (
  echo.
  echo ERROR: tools\cloudflared.exe was not found.
  echo Download "cloudflared-windows-amd64.exe" from:
  echo   https://github.com/cloudflare/cloudflared/releases/latest
  echo Rename it to cloudflared.exe and put it in:
  echo   %~dp0tools\
  echo Then run this file again.
  echo.
  pause
  exit /b 1
)

echo Installing scheduled task DS_PublicLink ...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
 "$ErrorActionPreference='Stop';" ^
 "$task='DS_PublicLink';" ^
 "$folder='%~dp0';" ^
 "$exe=Join-Path $folder 'tools\cloudflared.exe';" ^
 "$log=Join-Path $folder 'data\logs\cloudflared.log';" ^
 "$user=[System.Security.Principal.WindowsIdentity]::GetCurrent().Name;" ^
 "if(Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue){Stop-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue;Unregister-ScheduledTask -TaskName $task -Confirm:$false};" ^
 "Get-Process cloudflared -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue;" ^
 "if(Test-Path $log){Remove-Item $log -Force -ErrorAction SilentlyContinue};" ^
 "$q=[char]34;$arg='tunnel --no-autoupdate --url http://127.0.0.1:%APP_PORT% --logfile '+$q+$log+$q;" ^
 "$action=New-ScheduledTaskAction -Execute $exe -Argument $arg -WorkingDirectory $folder;" ^
 "$trigger=New-ScheduledTaskTrigger -AtLogOn -User $user;" ^
 "$settings=New-ScheduledTaskSettingsSet -StartWhenAvailable -RestartCount 50 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero);" ^
 "$principal=New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Highest;" ^
 "Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null;" ^
 "Start-ScheduledTask -TaskName $task;" ^
 "Write-Host 'Waiting for the public link...';" ^
 "$url='';for($i=0;$i -lt 40 -and -not $url;$i++){Start-Sleep -Seconds 1;if(Test-Path $log){$m=Select-String -Path $log -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' -AllMatches | Select-Object -Last 1;if($m){$url=$m.Matches[-1].Value}}};" ^
 "if($url){Write-Host '';Write-Host ('PUBLIC LINK: '+$url) -ForegroundColor Green;Write-Host 'DS uses this link automatically in WhatsApp/email messages.'}else{Write-Host 'Link not ready yet. Check data\logs\cloudflared.log' -ForegroundColor Yellow}"

echo.
pause
exit /b 0
