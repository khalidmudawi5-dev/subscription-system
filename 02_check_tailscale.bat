@echo off
chcp 65001 >nul
setlocal
call :find_tailscale
if not defined TS_EXE (
  echo Tailscale is not installed or could not be found.
  echo Run 01_install_tailscale.bat first.
  pause
  exit /b 1
)
echo Tailscale executable:
echo %TS_EXE%
echo.
echo Tailscale version:
"%TS_EXE%" version
echo.
echo Account / connection status:
"%TS_EXE%" status
echo.
echo If your device appears above, Tailscale is connected correctly.
pause
exit /b 0

:find_tailscale
set "TS_EXE="
if exist "%ProgramFiles%\Tailscale\tailscale.exe" set "TS_EXE=%ProgramFiles%\Tailscale\tailscale.exe"
if not defined TS_EXE if exist "%ProgramFiles(x86)%\Tailscale\tailscale.exe" set "TS_EXE=%ProgramFiles(x86)%\Tailscale\tailscale.exe"
if not defined TS_EXE if exist "%LOCALAPPDATA%\Tailscale\tailscale.exe" set "TS_EXE=%LOCALAPPDATA%\Tailscale\tailscale.exe"
if not defined TS_EXE for /f "delims=" %%I in ('where tailscale.exe 2^>nul') do if not defined TS_EXE set "TS_EXE=%%I"
exit /b 0
