@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo Fixing pyodbc for Python 3.14...
if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv
)
call .venv\Scripts\activate
python -m pip install --upgrade pip setuptools wheel
python -m pip uninstall -y pyodbc >nul 2>nul
python -m pip install --only-binary=:all: pyodbc==5.3.0
if errorlevel 1 (
  echo.
  echo pyodbc installation failed.
  pause
  exit /b 1
)
echo.
echo pyodbc installed successfully.
python -c "import pyodbc; print('pyodbc version:', pyodbc.version); print('ODBC drivers:', pyodbc.drivers())"
echo.
echo Now run run_windows.bat
pause
