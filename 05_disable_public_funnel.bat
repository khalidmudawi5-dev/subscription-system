@echo off
chcp 65001 >nul
setlocal
call :find_tailscale
if not defined TS_EXE (
  echo Tailscale CLI could not be found.
  pause
  exit /b 1
)
echo This will disable the public Funnel configuration on this device.
"%TS_EXE%" funnel reset
echo.
"%TS_EXE%" funnel status
pause
exit /b 0
:find_tailscale
set "TS_EXE="
if exist "%ProgramFiles%\Tailscale\tailscale.exe" set "TS_EXE=%ProgramFiles%\Tailscale\tailscale.exe"
if not defined TS_EXE if exist "%ProgramFiles(x86)%\Tailscale\tailscale.exe" set "TS_EXE=%ProgramFiles(x86)%\Tailscale\tailscale.exe"
if not defined TS_EXE if exist "%LOCALAPPDATA%\Tailscale\tailscale.exe" set "TS_EXE=%LOCALAPPDATA%\Tailscale\tailscale.exe"
if not defined TS_EXE for /f "delims=" %%I in ('where tailscale.exe 2^>nul') do if not defined TS_EXE set "TS_EXE=%%I"
exit /b 0
