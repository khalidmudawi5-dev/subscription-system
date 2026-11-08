@echo off
setlocal EnableExtensions
REM DS daily backup: database + data folder -> DS_BACKUP_DIR (default C:\DS_Backups).
REM Run by the DS_DailyBackup task at 02:00, or double-click to run now.
cd /d "%~dp0..\.."
call "%CD%\settings.cmd"
set "PYTHONUNBUFFERED=1"
"%CD%\.venv\Scripts\python.exe" "%CD%\deploy\server\daily_backup.py"
exit /b %ERRORLEVEL%
