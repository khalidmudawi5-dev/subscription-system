@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0deploy\windows-autostart.ps1" %*
pause
