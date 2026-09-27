@echo off
chcp 65001 >nul
cd /d "%~dp0"
call settings.cmd
echo ==========================================================
echo  DS port diagnostic
echo  Expected DS port: %APP_PORT%
echo ==========================================================
echo.
echo Checking port 5000 (the conflicting port)...
netstat -ano | findstr ":5000"
echo.
echo Checking DS port %APP_PORT%...
netstat -ano | findstr ":%APP_PORT%"
echo.
echo After run_windows.bat starts successfully, open:
echo http://127.0.0.1:%APP_PORT%
pause
