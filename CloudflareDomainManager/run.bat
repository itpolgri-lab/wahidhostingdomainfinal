@echo off
cd /d "%~dp0"
python main.py
if errorlevel 1 (
  echo.
  echo Aplikasi berhenti dengan error. Lihat pesan di atas.
  pause
)
