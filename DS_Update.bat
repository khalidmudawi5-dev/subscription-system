@echo off
chcp 65001 >nul
cd /d "%~dp0"
call settings.cmd
if not exist ".venv\Scripts\python.exe" (
  echo DS virtual environment is missing. Run run_windows.bat first.
  pause
  exit /b 1
)
set "UPDATE_ZIP=%~1"
if not defined UPDATE_ZIP (
  echo ==========================================================
  echo  DS Update - Backup / Update / Health Check / Auto Rollback
  echo ==========================================================
  echo Drag the NEW update ZIP file into this window and press Enter:
  set /p "UPDATE_ZIP=> "
)
set "UPDATE_ZIP=%UPDATE_ZIP:"=%"
if not exist "%UPDATE_ZIP%" (
  echo Update file not found: %UPDATE_ZIP%
  pause
  exit /b 1
)
call .venv\Scripts\activate
python maintenance.py update "%UPDATE_ZIP%"
if errorlevel 1 (
  echo.
  echo Update failed. The updater attempted an automatic rollback.
  pause
  exit /b 1
)
echo.
echo Update completed. The same public URL remains active.
pause
