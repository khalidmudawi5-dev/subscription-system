@echo off
chcp 65001 >nul
cd /d "%~dp0"
call settings.cmd
call .venv\Scripts\activate
echo This restores the latest APPLICATION backup only.
echo Customer/SQL data is NOT rolled back automatically.
choice /M "Continue with rollback"
if errorlevel 2 exit /b 0
python maintenance.py rollback
pause
