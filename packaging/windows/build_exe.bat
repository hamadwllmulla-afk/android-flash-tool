@echo off
rem Build standalone AndroidFlash.exe and D2Rescue.exe with PyInstaller.
rem Run this on Windows after setup.bat.
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if errorlevel 1 (
  echo Python 3 is required. Run setup.bat first.
  pause
  exit /b 1
)

echo Installing PyInstaller...
py -3 -m pip install --upgrade pip pyinstaller
if errorlevel 1 goto failed

echo Building AndroidFlash.exe...
py -3 -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name AndroidFlash --add-data "android_flash.py;." android_flash_gui.py
if errorlevel 1 goto failed

echo Building D2Rescue.exe...
py -3 -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name D2Rescue --add-data "android_flash.py;." --add-data "d2_rescue.py;." d2_rescue_gui.py
if errorlevel 1 goto failed

echo.
echo Built in the dist folder:
echo   dist\AndroidFlash.exe
echo   dist\D2Rescue.exe
pause
exit /b 0

:failed
echo.
echo The build failed. Read the message above.
pause
exit /b 1
