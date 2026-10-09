@echo off
REM SQL Server local settings. Edit only if your server/instance is different.
set SQL_SERVER=localhost,1433
set SQL_DATABASE=RASD_SUBSCRIPTIONS
REM Leave blank to use Windows Authentication.
set SQL_USER=
set SQL_PASSWORD=
REM Optional: leave blank for automatic ODBC Driver 18/17 detection.
set SQL_DRIVER=

REM DS web application port. Keep it separate from other local apps.
set APP_PORT=5088
