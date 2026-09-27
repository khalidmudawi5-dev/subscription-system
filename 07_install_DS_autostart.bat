@echo off
chcp 65001 >nul
echo This older startup method has been replaced in DS v6.7.
echo Starting the new background-task installer...
call "%~dp009_install_DS_background_task_ADMIN.bat"
