@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

REM ==========================================================
REM  DS - توحيد طريقة التشغيل (مرة واحدة فقط)
REM  - يحذف اختصار بدء التشغيل القديم DS_Production.lnk (سبب تشغيل نسختين)
REM  - يثبّت/يصلح المهمة المجدولة DS_Production كطريقة التشغيل الوحيدة
REM    (تعمل عند تسجيل الدخول داخل جلسة المستخدم — ضروري لميزات Outlook وواتساب)
REM ==========================================================
net session >nul 2>&1
if errorlevel 1 (
  echo Requesting Administrator permissions...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)

echo Removing old Startup shortcut (if any)...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$startup=[Environment]::GetFolderPath('Startup');$lnk=Join-Path $startup 'DS_Production.lnk';if(Test-Path $lnk){Remove-Item $lnk -Force;Write-Host 'Old Startup shortcut removed.' -ForegroundColor Green}else{Write-Host 'No old Startup shortcut found.' -ForegroundColor Yellow}"

echo Installing single startup method (scheduled task DS_Production)...
call "%~dp009_install_DS_background_task_ADMIN.bat"
