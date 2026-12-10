@echo off
rem Download platform-tools and Heimdall into tools\ (no Python required).
setlocal
cd /d "%~dp0"

where powershell >nul 2>nul
if errorlevel 1 (
  echo PowerShell was not found. Windows 10 or 11 is required.
  pause
  exit /b 1
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup-tools.ps1"
if errorlevel 1 (
  echo.
  echo Setup did not finish. Read the message above.
  pause
  exit /b 1
)

echo.
pause
