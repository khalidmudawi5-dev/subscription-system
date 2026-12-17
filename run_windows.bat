@echo off
chcp 65001 >nul
cd /d "%~dp0"
call settings.cmd

echo ==========================================================
echo  DS - Production Server / Microsoft SQL Server
echo ==========================================================
echo Server   : %SQL_SERVER%
echo Database : %SQL_DATABASE%
echo.

where python >nul 2>nul
if errorlevel 1 (
  echo Python was not found. Install Python 3 and enable Add Python to PATH.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Creating Python environment...
  python -m venv .venv
)

call .venv\Scripts\activate

echo Updating pip...
python -m pip install --upgrade pip setuptools wheel
if errorlevel 1 goto :install_failed

echo.
echo Installing pyodbc binary package...
python -m pip install --only-binary=:all: pyodbc==5.3.0
if errorlevel 1 goto :install_failed

echo.
echo Installing application packages...
python -m pip install Flask==3.1.0 openpyxl==3.1.5 waitress==3.0.2 segno==1.6.6 cryptography==51.0.1 hijridate==2.6.0
if errorlevel 1 goto :install_failed

echo.
echo Checking Microsoft SQL Server connection...
python check_sql_server.py
if errorlevel 1 (
  echo.
  echo SQL Server connection check failed.
  pause
  exit /b 1
)

echo.
echo Starting PRODUCTION server with Waitress...
echo Local: http://127.0.0.1:%APP_PORT%
echo LAN  : http://YOUR-PC-IP:%APP_PORT%
echo Public URL: run 03_enable_public_funnel.bat once.
echo.
python production_server.py
pause
exit /b 0

:install_failed
echo.
echo Failed to install Python packages.
pause
exit /b 1
