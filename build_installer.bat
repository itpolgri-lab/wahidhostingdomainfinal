@echo off
setlocal EnableExtensions EnableDelayedExpansion
title Wahid VPS WinHost - Build EXE + Installer
cd /d "%~dp0"

echo ===================================================
echo   Wahid VPS WinHost - Build EXE dan Installer Windows
echo ===================================================
echo.

echo [1/4] Memasang dependensi build...
python -m pip install -r requirements.txt --quiet --no-warn-script-location
python -m pip install "pyinstaller>=6.10" --quiet --no-warn-script-location
if errorlevel 1 goto :fail

echo [2/4] Memeriksa cloudflared.exe...
if not exist "bin\cloudflared.exe" (
    python download_bin.py
    if errorlevel 1 goto :fail
) else (
    echo       bin\cloudflared.exe ditemukan.
)

echo [3/4] Membangun EXE (PyInstaller)...
for /f "delims=" %%i in ('python -c "import sys; print(sys.base_prefix)"') do set "PYTHON_BASE=%%i"
for /f "delims=" %%i in ('python -c "import tkinter; print(tkinter.Tcl().eval('info library'))" 2^>nul') do set "TCL_LIBRARY=%%i"
if not defined TCL_LIBRARY set "TCL_LIBRARY=%PYTHON_BASE%\tcl\tcl8.6"
if not defined TK_LIBRARY set "TK_LIBRARY=%PYTHON_BASE%\tcl\tk8.6"
python -c "import os,tkinter; os.environ['TCL_LIBRARY']=r'%TCL_LIBRARY%'; os.environ['TK_LIBRARY']=r'%TK_LIBRARY%'; tkinter.Tcl()" >nul 2>&1
if errorlevel 1 (
    echo       Python Tcl/Tk tidak berfungsi; mencari runtime dari portable lama...
    for /d %%d in ("release\Wahid-VPS-WinHost-Portable-*\_internal") do (
        if exist "%%~d\_tcl_data\init.tcl" if exist "%%~d\_tk_data\tk.tcl" (
            set "TCL_LIBRARY=%%~d\_tcl_data"
            set "TK_LIBRARY=%%~d\_tk_data"
        )
    )
    if not exist "!TCL_LIBRARY!\init.tcl" goto :fail_tk
    if not exist "!TK_LIBRARY!\tk.tcl" goto :fail_tk
)
echo       Tcl/Tk: %TCL_LIBRARY%
python -m PyInstaller --noconfirm --clean WinHost.spec
if errorlevel 1 goto :fail
echo       Hasil portable: dist\WinHost\WinHost.exe

set "ISCC="
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not defined ISCC for /f "delims=" %%i in ('where iscc 2^>nul') do set "ISCC=%%i"

if not defined ISCC (
    echo.
    echo [4/4] Inno Setup belum terpasang, installer belum dibuat.
    echo       Pasang sekali dengan perintah:
    echo           winget install --id JRSoftware.InnoSetup -e
    echo       Lalu jalankan build_installer.bat lagi.
    echo       Sementara itu, versi portable sudah siap di dist\WinHost\.
    pause
    exit /b 0
)

echo [4/4] Membuat installer dengan Inno Setup...
"%ISCC%" installer.iss
if errorlevel 1 goto :fail

echo Membuat paket rilis sinkron (installer + portable ZIP + checksum)...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0package_release.ps1" -Version 2.1.0 -ReplaceExisting
if errorlevel 1 goto :fail

echo.
echo Selesai.
echo   Portable : dist\WinHost\WinHost.exe
echo   Installer: build\installer\Wahid-VPS-WinHost-Setup-2.1.0.exe
echo   Rilis    : release\Wahid-VPS-WinHost-Setup-2.1.0.exe
echo              release\Wahid-VPS-WinHost-Portable-2.1.0.zip
pause
exit /b 0

:fail
echo.
echo BUILD GAGAL. Periksa pesan error di atas.
pause
exit /b 1

:fail_tk
echo Tcl/Tk tidak tersedia. Pasang ulang Python 3.12 dengan komponen Tcl/Tk, atau sediakan portable lama di folder release.
pause
exit /b 1
