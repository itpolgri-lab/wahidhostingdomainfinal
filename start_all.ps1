# ============================================
# START ALL SERVICES - WinHost Auto Start
# Jalankan otomatis saat PC hidup
# ============================================

$ErrorActionPreference = "SilentlyContinue"
$LOG = "$env:APPDATA\WinHost\autostart.log"

function Log($msg) {
    $timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    "[$timestamp] $msg" | Out-File -FilePath $LOG -Append -Encoding UTF8
}

Log "=== AUTO START DIMULAI ==="

# 1. MariaDB (sudah otomatis via service, tapi cek)
Log "Cek MariaDB..."
$maria = Get-Service -Name "MariaDB" -ErrorAction SilentlyContinue
if ($maria -and $maria.Status -ne "Running") {
    Start-Service -Name "MariaDB"
    Log "MariaDB dijalankan"
} elseif ($maria) {
    Log "MariaDB sudah jalan"
}

# 2. WinHost GUI + Gateway (exe Portable 2.2.0 - kode terbaru, tanpa terminal)
# PENTING: Saat berjalan sebagai SYSTEM (task scheduler saat boot), JANGAN start GUI -
# %APPDATA% SYSTEM berbeda, jadi WinHost membaca sites.json kosong (hanya portal default)
# dan mengambil port 8000, sehingga WinHost user (yang punya sites benar) gagal bind.
# GUI cukup start saat user logon via Startup folder.
Log "Cek WinHost..."
$isSystem = ([Security.Principal.WindowsIdentity]::GetCurrent()).Name -eq "NT AUTHORITY\SYSTEM"
if ($isSystem) {
    Log "Berjalan sebagai SYSTEM - WinHost GUI dilewati (start saat user logon via Startup)"
} else {
    # Deteksi: WinHost.exe 2.2.0 ATAU instance dev lama (pythonw main.py)
    $winhostExe = Get-Process -Name "WinHost" -ErrorAction SilentlyContinue
    $winhostDev = Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Where-Object {
        $_.CommandLine -like "*main.py*"
    }
    if ($winhostExe -or $winhostDev) {
        Log "WinHost sudah jalan"
    } else {
        $exePath = "C:\WinHost_Sites\WahidHostingDomainFinal\release\Wahid-VPS-WinHost-Portable-2.2.0\WinHost.exe"
        if (Test-Path $exePath) {
            Start-Process -FilePath $exePath
            Log "WinHost Portable 2.2.0 dijalankan"
        } else {
            # Fallback: versi dev via pythonw (tanpa jendela terminal)
            $pythonw = "C:\Users\Admin\AppData\Local\Python\pythoncore-3.15-64\pythonw.exe"
            $mainScript = "C:\WinHost_Sites\WahidHostingDomainFinal\main.py"
            if (Test-Path $pythonw) {
                Start-Process -FilePath $pythonw -ArgumentList $mainScript -WorkingDirectory "C:\WinHost_Sites\WahidHostingDomainFinal"
                Log "WinHost DEV (pythonw main.py) dijalankan - exe 2.2.0 tidak ditemukan"
            }
        }
    }
}

# 3. Nginx
Log "Cek Nginx..."
$nginx = Get-Process -Name "nginx" -ErrorAction SilentlyContinue
if (-not $nginx) {
    $nginxExe = "C:\nginx\nginx-1.27.4\nginx.exe"
    if (Test-Path $nginxExe) {
        Start-Process -FilePath $nginxExe -WorkingDirectory "C:\nginx\nginx-1.27.4" -WindowStyle Hidden
        Log "Nginx dijalankan (port 8080)"
    }
} else {
    Log "Nginx sudah jalan"
}

# 4. Apache
Log "Cek Apache..."
$apache = Get-Process -Name "httpd" -ErrorAction SilentlyContinue
if (-not $apache) {
    $apacheDir = Get-ChildItem "C:\Users\Admin\AppData\Local\Microsoft\WinGet\Packages\ApacheLounge.httpd_Microsoft.Winget.Source_8wekyb3d8bbwe" -Directory -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName
    $httpdExe = "$apacheDir\Apache24\bin\httpd.exe"
    if (Test-Path $httpdExe) {
        Start-Process -FilePath $httpdExe -WorkingDirectory "$apacheDir\Apache24" -WindowStyle Hidden
        Log "Apache dijalankan (port 8081)"
    }
} else {
    Log "Apache sudah jalan"
}

# 5. Cloudflared Tunnel
Log "Cek Cloudflared..."
$cloudflared = Get-Process -Name "cloudflared" -ErrorAction SilentlyContinue
if (-not $cloudflared) {
    $cloudflaredExe = "C:\WinHost_Sites\WahidHostingDomainFinal\bin\cloudflared.exe"
    $tunnelConfig = "$env:USERPROFILE\.cloudflared\config.yml"
    if ((Test-Path $cloudflaredExe) -and (Test-Path $tunnelConfig)) {
        Start-Process -FilePath $cloudflaredExe -ArgumentList "tunnel", "--config", $tunnelConfig, "run" -WindowStyle Hidden
        Log "Cloudflared Tunnel dijalankan"
    }
} else {
    Log "Cloudflared sudah jalan"
}

Log "=== AUTO START SELESAI ==="
