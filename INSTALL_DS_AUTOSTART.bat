@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

echo ==========================================================
echo  DS - Install hidden autostart v7.2
echo ==========================================================
echo.
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop';$startup=[Environment]::GetFolderPath('Startup');$lnk=Join-Path $startup 'DS_Production.lnk';$ws=New-Object -ComObject WScript.Shell;$s=$ws.CreateShortcut($lnk);$s.TargetPath=$env:WINDIR+'\System32\wscript.exe';$s.Arguments='""%~dp0start_ds_hidden.vbs""';$s.WorkingDirectory='%~dp0';$s.WindowStyle=7;$s.Description='DS Production Server';$s.Save();Write-Host ('Startup shortcut: '+$lnk) -ForegroundColor Cyan"
if errorlevel 1 (
  echo Failed to create Startup shortcut.
  pause
  exit /b 1
)
echo Autostart installed.
echo.
call "%~dp0RESTART_DS_BACKGROUND.bat"
exit /b %ERRORLEVEL%
