@echo off
cd /d "%~dp0"

where python >nul 2>&1
if errorlevel 1 (
    echo Python is not installed or not on PATH.
    echo Install from https://www.python.org/downloads/
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment...
    python -m venv .venv
    call .venv\Scripts\activate.bat
    pip install -r requirements.txt
) else (
    call .venv\Scripts\activate.bat
)

if exist "dist\NetworkSwitch.exe" (
    echo Launching built exe...
    powershell -NoProfile -Command "Start-Process -FilePath 'dist\NetworkSwitch.exe' -Verb RunAs -WorkingDirectory '%CD%\dist'"
) else (
    powershell -NoProfile -Command "Start-Process -FilePath '.venv\Scripts\python.exe' -ArgumentList 'main.py' -Verb RunAs -WorkingDirectory '%CD%'"
)
