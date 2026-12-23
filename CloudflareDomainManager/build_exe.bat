@echo off
rem ============================================================
rem  Build EXE Wahid Cloudflare Domain Manager (PyInstaller)
rem  Hasil: dist\CFDomainManager\CFDomainManager.exe  (portable)
rem ============================================================
cd /d "%~dp0"

echo [1/4] Memeriksa dependensi...
python -m pip install -r requirements.txt pyinstaller >nul
if errorlevel 1 (
    echo GAGAL memasukkan dependensi.
    pause
    exit /b 1
)

echo [2/4] Menjalankan smoke test...
python test_cf_manager.py >nul 2>&1
if errorlevel 1 (
    echo GAGAL: smoke test tidak lulus. Perbaiki dulu sebelum build.
    pause
    exit /b 1
)
echo       Smoke test LULUS.

echo [3/4] Build EXE dengan PyInstaller...
python -m PyInstaller --noconfirm CFDomainManager.spec
if errorlevel 1 (
    echo GAGAL build PyInstaller.
    pause
    exit /b 1
)

echo [4/4] Selesai.
echo.
echo Hasil build:
echo   Portable : dist\CFDomainManager\CFDomainManager.exe
echo   Jalankan langsung tanpa instalasi.
echo.
pause
