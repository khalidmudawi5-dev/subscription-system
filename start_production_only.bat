@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
call "%~dp0settings.cmd"

if not exist "%~dp0data\logs" mkdir "%~dp0data\logs" >nul 2>&1
set "LOG=%~dp0data\logs\ds_background.log"

echo.>>"%LOG%"
echo ==========================================================>>"%LOG%"
echo [%date% %time%] Starting DS background server>>"%LOG%"
echo Folder: %CD%>>"%LOG%"
echo Port: %APP_PORT%>>"%LOG%"

if not exist "%~dp0.venv\Scripts\python.exe" (
  echo [%date% %time%] ERROR: .venv\Scripts\python.exe not found.>>"%LOG%"
  exit /b 2
)

set "PYTHONUNBUFFERED=1"
"%~dp0.venv\Scripts\python.exe" "%~dp0production_server.py" >>"%LOG%" 2>&1
set "RC=%ERRORLEVEL%"
echo [%date% %time%] DS process exited with code %RC%.>>"%LOG%"
exit /b %RC%
