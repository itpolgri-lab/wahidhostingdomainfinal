# Setup Cloudflare Named Tunnel untuk polgri.my.id
# Jalankan: powershell -ExecutionPolicy Bypass -File setup_tunnel.ps1

$Cloudflared = Join-Path $PSScriptRoot "bin\cloudflared.exe"
if (-not (Test-Path $Cloudflared)) {
    Write-Host "[ERROR] cloudflared.exe tidak ditemukan di bin\" -ForegroundColor Red
    exit 1
}

$TunnelName = "polgri-tunnel"
$Domain = "polgri.my.id"

Write-Host "============================================" -ForegroundColor Cyan
Write-Host "  Setup Cloudflare Tunnel - $Domain" -ForegroundColor Cyan
Write-Host "============================================" -ForegroundColor Cyan
Write-Host ""

# Langkah 1: Login ke Cloudflare
Write-Host "[1/4] Login ke Cloudflare..." -ForegroundColor Yellow
Write-Host "      Browser akan terbuka, pilih domain $Domain" -ForegroundColor Gray
Write-Host ""
& $Cloudflared tunnel login
if ($LASTEXITCODE -ne 0) {
    Write-Host "[ERROR] Login gagal." -ForegroundColor Red
    exit 1
}
Write-Host "[OK] Login berhasil." -ForegroundColor Green
Write-Host ""

# Langkah 2: Buat tunnel
Write-Host "[2/4] Membuat tunnel '$TunnelName'..." -ForegroundColor Yellow
& $Cloudflared tunnel create $TunnelName
Write-Host ""

# Langkah 3: Route DNS
Write-Host "[3/4] Mengatur DNS $Domain -> tunnel..." -ForegroundColor Yellow
& $Cloudflared tunnel route dns $TunnelName $Domain
Write-Host ""

# Langkah 4: Selesai
Write-Host "[4/4] Selesai!" -ForegroundColor Green
Write-Host ""
Write-Host "============================================" -ForegroundColor Cyan
Write-Host "  LANGKAH SELANJUTNYA:" -ForegroundColor Cyan
Write-Host "============================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "1. Buka WinHost -> Pengaturan" -ForegroundColor White
Write-Host "2. Mode publik: Custom Token" -ForegroundColor White
Write-Host "3. Ambil token tunnel:" -ForegroundColor White
Write-Host "   cloudflared tunnel token $TunnelName" -ForegroundColor Yellow
Write-Host "4. Tempel token di WinHost" -ForegroundColor White
Write-Host "5. Base domain: $Domain" -ForegroundColor White
Write-Host "6. Klik Start Hosting" -ForegroundColor White
Write-Host ""
