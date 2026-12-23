@echo off
title Wahid VPS WinHost Launcher
cd /d "%~dp0"

echo ===================================================
echo     Wahid VPS WinHost - Multi Project Hosting
echo ===================================================
echo Memeriksa dependensi Python...

python -m pip install -r requirements.txt --quiet --no-warn-script-location

echo Menjalankan Wahid VPS WinHost...
REM pythonw = tanpa jendela terminal (log tetap tampil di panel aplikasi)
start "" pythonw main.py

if %ERRORLEVEL% NEQ 0 (
    echo.
    echo Aplikasi ditutup dengan error (%ERRORLEVEL%).
    pause
)
