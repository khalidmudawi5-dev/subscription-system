@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
net session >nul 2>&1
if errorlevel 1 (
  powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
powershell -NoProfile -ExecutionPolicy Bypass -Command "$t='DS_PublicLink';if(Get-ScheduledTask -TaskName $t -ErrorAction SilentlyContinue){Stop-ScheduledTask -TaskName $t -ErrorAction SilentlyContinue;Unregister-ScheduledTask -TaskName $t -Confirm:$false;Write-Host 'DS_PublicLink removed.' -ForegroundColor Green}else{Write-Host 'DS_PublicLink is not installed.'};Get-Process cloudflared -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue"
echo DS will fall back to the Tailscale link automatically.
pause
