@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
echo Checking notification_service.py...
if not exist "%~dp0notification_service.py" (
  echo ERROR: notification_service.py is missing.
  pause
  exit /b 1
)
if not exist "%~dp0.venv\Scripts\python.exe" (
  echo ERROR: Python virtual environment not found.
  pause
  exit /b 2
)
"%~dp0.venv\Scripts\python.exe" -c "import notification_service; print('notification_service: OK')"
if errorlevel 1 (
  echo.
  echo Import failed. Send this screen to ChatGPT.
  pause
  exit /b 3
)
echo.
echo Module check passed.
echo Now run RESTART_DS_BACKGROUND.bat
pause
