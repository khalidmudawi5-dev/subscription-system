@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (py -3 -m venv .venv || python -m venv .venv)
if not exist .venv\Scripts\python.exe (echo Python 3.11 or newer is required: https://www.python.org/downloads/ & pause & exit /b 1)
.venv\Scripts\python.exe -m pip install -r requirements.txt || (echo Install failed. & pause & exit /b 1)
.venv\Scripts\python.exe manage.py init || (pause & exit /b 1)
.venv\Scripts\python.exe manage.py set-password || (pause & exit /b 1)
.venv\Scripts\python.exe manage.py check
echo.
echo Done. Run START_PORTAL.bat, or AUTOSTART_ADMIN.bat as Administrator to start with Windows.
pause
