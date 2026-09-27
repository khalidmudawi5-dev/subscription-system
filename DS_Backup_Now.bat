@echo off
chcp 65001 >nul
cd /d "%~dp0"
call settings.cmd
call .venv\Scripts\activate
python maintenance.py backup
pause
