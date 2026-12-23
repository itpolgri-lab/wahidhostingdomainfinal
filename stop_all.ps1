# ============================================
# STOP ALL SERVICES - WinHost Auto Stop
# ============================================

$ErrorActionPreference = "SilentlyContinue"
$LOG = "$env:APPDATA\WinHost\autostart.log"

function Log($msg) {
    $timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    "[$timestamp] $msg" | Out-File -FilePath $LOG -Append -Encoding UTF8
}

Log "=== AUTO STOP DIMULAI ==="

# 1. Stop Cloudflared
Log "Stop Cloudflared..."
Get-Process -Name "cloudflared" -ErrorAction SilentlyContinue | Stop-Process -Force

# 2. Stop Apache
Log "Stop Apache..."
Get-Process -Name "httpd" -ErrorAction SilentlyContinue | Stop-Process -Force

# 3. Stop Nginx
Log "Stop Nginx..."
Get-Process -Name "nginx" -ErrorAction SilentlyContinue | Stop-Process -Force

# 4. Stop WinHost (exe 2.2.0 / dev pythonw main.py / portable lama)
Log "Stop WinHost..."
Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Where-Object {
    $_.CommandLine -like "*main.py*"
} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Get-Process -Name "WinHost" -ErrorAction SilentlyContinue | Stop-Process -Force

# MariaDB tetap jalan (service Windows)

Log "=== AUTO STOP SELESAI ==="
