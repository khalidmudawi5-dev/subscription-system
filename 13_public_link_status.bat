@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
echo ==========================================================
echo  DS - Current public link (Cloudflare Quick Tunnel)
echo ==========================================================
powershell -NoProfile -ExecutionPolicy Bypass -Command "$log='%~dp0data\logs\cloudflared.log';$t=Get-ScheduledTask -TaskName 'DS_PublicLink' -ErrorAction SilentlyContinue;if($t){Write-Host ('Task state: '+$t.State)}else{Write-Host 'Task DS_PublicLink is not installed. Run 12_install_public_link_ADMIN.bat' -ForegroundColor Yellow};$p=Get-Process cloudflared -ErrorAction SilentlyContinue;if($p){Write-Host 'cloudflared: running' -ForegroundColor Green}else{Write-Host 'cloudflared: NOT running' -ForegroundColor Red};if(Test-Path $log){$m=Select-String -Path $log -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' -AllMatches | Select-Object -Last 1;if($m){Write-Host ('PUBLIC LINK: '+$m.Matches[-1].Value) -ForegroundColor Green}else{Write-Host 'No link found in log yet.'}}else{Write-Host 'cloudflared.log not found.'}"
echo.
pause
