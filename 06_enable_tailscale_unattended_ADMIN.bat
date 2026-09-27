@echo off
chcp 65001 >nul
net session >nul 2>&1
if errorlevel 1 (
  echo Requesting Administrator permissions...
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
setlocal
call :find_tailscale
if not defined TS_EXE (
  echo Tailscale CLI could not be found.
  pause
  exit /b 1
)
echo Enabling Tailscale unattended mode...
"%TS_EXE%" up --unattended=true
echo.
echo Done. Tailscale can remain connected after Windows restarts.
pause
exit /b 0
:find_tailscale
set "TS_EXE="
if exist "%ProgramFiles%\Tailscale\tailscale.exe" set "TS_EXE=%ProgramFiles%\Tailscale\tailscale.exe"
if not defined TS_EXE if exist "%ProgramFiles(x86)%\Tailscale\tailscale.exe" set "TS_EXE=%ProgramFiles(x86)%\Tailscale\tailscale.exe"
if not defined TS_EXE if exist "%LOCALAPPDATA%\Tailscale\tailscale.exe" set "TS_EXE=%LOCALAPPDATA%\Tailscale\tailscale.exe"
if not defined TS_EXE for /f "delims=" %%I in ('where tailscale.exe 2^>nul') do if not defined TS_EXE set "TS_EXE=%%I"
exit /b 0
