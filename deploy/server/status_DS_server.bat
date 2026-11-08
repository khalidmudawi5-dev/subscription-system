@echo off
setlocal EnableExtensions
REM DS - server status: tasks, local health, public HTTPS + certificate expiry, last backup.
cd /d "%~dp0..\.."
call "%CD%\settings.cmd"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0status_DS_server.ps1"
pause
