@echo off
cd /d "%~dp0"
start "Job Portal Worker" /min .venv\Scripts\python.exe worker.py
start "Job Portal Web" /min .venv\Scripts\python.exe app.py
timeout /t 4 >nul
start "" http://127.0.0.1:8090
