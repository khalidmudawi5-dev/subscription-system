@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
call settings.cmd
call :find_tailscale
if not defined TS_EXE (
  echo Tailscale is installed in Windows but its CLI could not be found.
  echo Expected location: C:\Program Files\Tailscale\tailscale.exe
  echo Run 02_check_tailscale.bat for diagnostics.
  pause
  exit /b 1
)

echo ==========================================================
echo  Enabling PUBLIC HTTPS access to DS
echo  Backend: http://127.0.0.1:%APP_PORT%
echo  Tailscale: %TS_EXE%
echo ==========================================================
echo.
echo IMPORTANT: Keep the DS Production Server running using run_windows.bat.
echo.

"%TS_EXE%" funnel --bg http://127.0.0.1:%APP_PORT%
if errorlevel 1 (
  echo.
  echo Funnel could not be enabled yet.
  echo If Tailscale displayed a browser approval URL, open it and approve Funnel.
  echo Then run this file again.
  pause
  exit /b 1
)

echo.
echo Funnel status / PUBLIC URL:
"%TS_EXE%" funnel status
echo.
echo Anyone with the HTTPS URL can reach the DS LOGIN page.
echo A valid DS user account is still required to enter the system.
pause
exit /b 0

:find_tailscale
set "TS_EXE="
if exist "%ProgramFiles%\Tailscale\tailscale.exe" set "TS_EXE=%ProgramFiles%\Tailscale\tailscale.exe"
if not defined TS_EXE if exist "%ProgramFiles(x86)%\Tailscale\tailscale.exe" set "TS_EXE=%ProgramFiles(x86)%\Tailscale\tailscale.exe"
if not defined TS_EXE if exist "%LOCALAPPDATA%\Tailscale\tailscale.exe" set "TS_EXE=%LOCALAPPDATA%\Tailscale\tailscale.exe"
if not defined TS_EXE for /f "delims=" %%I in ('where tailscale.exe 2^>nul') do if not defined TS_EXE set "TS_EXE=%%I"
exit /b 0
