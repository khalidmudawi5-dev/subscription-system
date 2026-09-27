@echo off
chcp 65001 >nul
echo Removing the DS v6.7 background task...
call "%~dp010_remove_DS_background_task_ADMIN.bat"
