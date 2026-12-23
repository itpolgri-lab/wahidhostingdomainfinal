@echo off
chcp 65001 >nul
title Setup Cloudflare Tunnel - polgri.my.id
echo ============================================
echo   Setup Cloudflare Tunnel - polgri.my.id
echo ============================================
echo.
echo Menjalankan setup otomatis...
echo.

powershell -ExecutionPolicy Bypass -File "%~dp0setup_tunnel.ps1"

echo.
pause
