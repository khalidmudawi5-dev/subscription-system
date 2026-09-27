@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$startup=[Environment]::GetFolderPath('Startup');$lnk=Join-Path $startup 'DS_Production.lnk';if(Test-Path $lnk){Remove-Item $lnk -Force;Write-Host 'DS autostart removed.' -ForegroundColor Green}else{Write-Host 'No DS autostart shortcut was found.' -ForegroundColor Yellow}"
pause
