@echo off
rem Start the Android Flash window without a console window.
setlocal
cd /d "%~dp0"

set "RUN="
where pyw >nul 2>nul
if not errorlevel 1 set "RUN=pyw -3"
if not defined RUN (
  where pythonw >nul 2>nul
  if not errorlevel 1 set "RUN=pythonw"
)

if not defined RUN (
  echo Python 3 with tkinter is required.
  echo Install it from https://www.python.org/downloads/windows/
  echo and tick "Add python.exe to PATH", then run setup.bat.
  pause
  exit /b 1
)

start "" %RUN% "%~dp0android_flash_gui.py"
