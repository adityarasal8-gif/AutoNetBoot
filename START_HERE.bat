@echo off
title AutoNetBoot - QEMU PXE Deployment System
color 0B
cd /d "%~dp0"

echo.
echo  =====================================================
echo  +        AUTONETBOOT  -  QEMU Edition               +
echo  +   PXE Network Boot  ^|  No Local Storage          +
echo  +   Ubuntu 22.04 LTS  ^|  Zoho-Ready               +
echo  =====================================================
echo.

if "%~1"=="elevated" goto :is_admin

fsutil dirty query %systemdrive% >nul
if %errorLevel% neq 0 (
    echo  [!] Needs Administrator rights. Relaunching...
    powershell -Command "Start-Process '%~f0' -ArgumentList 'elevated' -Verb RunAs"
    exit /b
)

:is_admin

where python >nul 2>&1
if %errorLevel% neq 0 (
    echo  [*] Python not found — installing via winget...
    winget install Python.Python.3.11 -e --silent
    echo  [*] Restart this script after Python installs.
    pause & exit /b
)

echo  [*] Checking Python dependencies...
pip install flask requests --quiet

echo  [*] Launching AutoNetBoot dashboard...
echo  [*] Browser will open at http://localhost:5000
echo.
python core\server.py
pause
