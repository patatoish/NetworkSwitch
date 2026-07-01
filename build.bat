@echo off
cd /d "%~dp0"
setlocal

echo Building Network Switch standalone exe...
echo.

where python >nul 2>&1
if errorlevel 1 (
    echo Python is not installed or not on PATH.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
)
call .venv\Scripts\activate.bat
pip install -r requirements.txt -q

if not exist "windivert\WinDivert.dll" (
    echo Downloading WinDivert...
    powershell -NoProfile -Command ^
        "$zip = Join-Path $env:TEMP 'WinDivert.zip';" ^
        "Invoke-WebRequest -Uri 'https://www.reqrypt.org/download/WinDivert-2.2.2-A.zip' -OutFile $zip -UseBasicParsing;" ^
        "Expand-Archive -Path $zip -DestinationPath (Join-Path $env:TEMP 'WinDivert') -Force;" ^
        "New-Item -ItemType Directory -Force -Path 'windivert' | Out-Null;" ^
        "Copy-Item (Join-Path $env:TEMP 'WinDivert\WinDivert-2.2.2-A\x64\WinDivert.dll') 'windivert\' -Force;" ^
        "Copy-Item (Join-Path $env:TEMP 'WinDivert\WinDivert-2.2.2-A\x64\WinDivert64.sys') 'windivert\' -Force"
)

if exist "dist\NetworkSwitch.exe" del /f "dist\NetworkSwitch.exe"

pyinstaller --noconfirm ^
    --onefile ^
    --windowed ^
    --uac-admin ^
    --name NetworkSwitch ^
    --add-data "config.json;." ^
    --add-data "windivert\WinDivert.dll;windivert" ^
    --add-data "windivert\WinDivert64.sys;windivert" ^
    --hidden-import keyboard ^
    --hidden-import pystray ^
    --hidden-import pystray._win32 ^
    --hidden-import PIL._tkinter_finder ^
    --hidden-import pydivert ^
    --collect-all pystray ^
    main.py

if errorlevel 1 (
    echo Build failed.
    pause
    exit /b 1
)

mkdir "dist\windivert" 2>nul
copy /y "windivert\WinDivert.dll" "dist\windivert\" >nul
copy /y "windivert\WinDivert64.sys" "dist\windivert\" >nul
copy /y "config.json" "dist\" >nul

echo.
echo Done: dist\NetworkSwitch.exe
echo Also copied dist\windivert\ for the packet driver.
echo Run NetworkSwitch.exe as Administrator.
echo.
pause
