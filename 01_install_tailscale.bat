@echo off
chcp 65001 >nul
setlocal
set "TS_EXE="
if exist "%ProgramFiles%\Tailscale\tailscale.exe" set "TS_EXE=%ProgramFiles%\Tailscale\tailscale.exe"
if not defined TS_EXE if exist "%ProgramFiles(x86)%\Tailscale\tailscale.exe" set "TS_EXE=%ProgramFiles(x86)%\Tailscale\tailscale.exe"
if not defined TS_EXE if exist "%LOCALAPPDATA%\Tailscale\tailscale.exe" set "TS_EXE=%LOCALAPPDATA%\Tailscale\tailscale.exe"
if not defined TS_EXE for /f "delims=" %%I in ('where tailscale.exe 2^>nul') do if not defined TS_EXE set "TS_EXE=%%I"

if defined TS_EXE (
  echo Tailscale is already installed.
  echo Executable: %TS_EXE%
  "%TS_EXE%" version
  echo.
  echo No reinstall is needed.
  pause
  exit /b 0
)

echo Tailscale was not found on this PC.
echo The official Windows download page will open now.
start "" "https://tailscale.com/download/windows"
echo.
echo Install Tailscale, sign in, then run 02_check_tailscale.bat
pause
