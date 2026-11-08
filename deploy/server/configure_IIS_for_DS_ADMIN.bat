@echo off
setlocal EnableExtensions
REM ==========================================================================
REM  DS - Configure IIS as the HTTPS front door (run once, as Administrator)
REM
REM  Usage:  configure_IIS_for_DS_ADMIN.bat ds.yourcompany.com
REM
REM  Before running, install: IIS (Web Server role), URL Rewrite 2.1,
REM  Application Request Routing 3.0.
REM
REM  What it does:
REM   - ARR server settings: proxy ON, timeout 3 minutes (PDF generation can be
REM     slow), real client IP in X-Forwarded-For WITHOUT the port, keep Host header.
REM   - Allows the HTTP_X_FORWARDED_PROTO server variable (used by web.config).
REM   - Creates app pool "DS" (No Managed Code) and site "DS" on port 80 for the
REM     domain, folder C:\inetpub\ds, and copies web.config there.
REM  After this: run win-acme (wacs.exe) to add the HTTPS certificate.
REM ==========================================================================

net session >nul 2>&1
if errorlevel 1 (
  echo Requesting Administrator permissions...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -ArgumentList '%~1' -Verb RunAs"
  exit /b
)

set "HERE=%~dp0"
set "DOMAIN=%~1"
if not defined DOMAIN set /p "DOMAIN=Domain for DS (e.g. ds.yourcompany.com): "
if not defined DOMAIN (echo Domain is required. & pause & exit /b 1)

set "APP_PORT=5088"
if exist "%HERE%..\..\settings.cmd" call "%HERE%..\..\settings.cmd"
if not defined APP_PORT set "APP_PORT=5088"

set "APPCMD=%windir%\system32\inetsrv\appcmd.exe"
set "SITE_DIR=C:\inetpub\ds"

if not exist "%APPCMD%" (echo ERROR: IIS is not installed. & pause & exit /b 1)
if not exist "%windir%\system32\inetsrv\rewrite.dll" (echo ERROR: URL Rewrite module is not installed. & pause & exit /b 1)
if not exist "%ProgramFiles%\IIS\Application Request Routing\requestRouter.dll" (
  echo ERROR: Application Request Routing ^(ARR^) is not installed.
  pause
  exit /b 1
)

echo ==========================================================
echo  Domain : %DOMAIN%
echo  Backend: http://127.0.0.1:%APP_PORT%
echo  Folder : %SITE_DIR%
echo ==========================================================

echo [1/4] ARR proxy settings...
"%APPCMD%" set config -section:system.webServer/proxy /enabled:"True" /preserveHostHeader:"True" /timeout:"00:03:00" /includePortInXForwardedFor:"False" /reverseRewriteHostInResponseHeaders:"False" /commit:apphost
if errorlevel 1 (echo ERROR: could not change ARR settings. & pause & exit /b 1)

echo [2/4] Allow HTTP_X_FORWARDED_PROTO server variable...
"%APPCMD%" list config -section:system.webServer/rewrite/allowedServerVariables | findstr /I "HTTP_X_FORWARDED_PROTO" >nul
if errorlevel 1 "%APPCMD%" set config -section:system.webServer/rewrite/allowedServerVariables /+"[name='HTTP_X_FORWARDED_PROTO']" /commit:apphost

echo [3/4] Site folder and web.config...
if not exist "%SITE_DIR%" mkdir "%SITE_DIR%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "(Get-Content -Raw -LiteralPath '%HERE%web.config').Replace('127.0.0.1:5088','127.0.0.1:%APP_PORT%') | Set-Content -LiteralPath '%SITE_DIR%\web.config' -Encoding UTF8"
if errorlevel 1 (echo ERROR: could not write %SITE_DIR%\web.config & pause & exit /b 1)

echo [4/4] App pool and site "DS"...
"%APPCMD%" list apppool /name:DS >nul 2>&1 || "%APPCMD%" add apppool /name:DS /managedRuntimeVersion:"" /managedPipelineMode:Integrated
"%APPCMD%" list site /name:DS >nul 2>&1
if errorlevel 1 (
  "%APPCMD%" add site /name:DS /physicalPath:"%SITE_DIR%" /bindings:http/*:80:%DOMAIN%
  "%APPCMD%" set app "DS/" /applicationPool:DS
) else (
  echo Site DS already exists - keeping its bindings. Folder and web.config were updated.
)
"%APPCMD%" start site /site.name:DS >nul 2>&1

echo.
echo ==========================================================
echo  IIS is ready. Next steps:
echo   1) DNS: A record  %DOMAIN%  -^>  this server's public IP
echo   2) Run win-acme (wacs.exe) as Administrator:
echo        N  (create certificate, default settings) -^> choose site "DS"
echo      It adds the https binding and renews the certificate automatically.
echo   3) Open https://%DOMAIN%/healthz  - it should show: ok
echo ==========================================================
pause
