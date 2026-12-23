param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^\d+\.\d+\.\d+$')]
    [string]$Version,
    [switch]$ReplaceExisting
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$ReleaseDir = Join-Path $Root 'release'
$PortableSource = Join-Path $Root 'dist\WinHost'
$InstallerSource = Join-Path $Root "build\installer\Wahid-VPS-WinHost-Setup-$Version.exe"
$PortableDirName = "Wahid-VPS-WinHost-Portable-$Version"
$PortableDir = Join-Path $ReleaseDir $PortableDirName
$PortableZipName = "$PortableDirName.zip"
$PortableZip = Join-Path $ReleaseDir $PortableZipName
$InstallerName = "Wahid-VPS-WinHost-Setup-$Version.exe"
$InstallerTarget = Join-Path $ReleaseDir $InstallerName
$Checksums = Join-Path $ReleaseDir "SHA256SUMS-$Version.txt"
$Guide = Join-Path $ReleaseDir "PANDUAN-INSTALASI-$Version.txt"

if (-not (Test-Path -LiteralPath (Join-Path $PortableSource 'WinHost.exe'))) {
    throw "EXE portable tidak ditemukan: $PortableSource"
}
if (-not (Test-Path -LiteralPath $InstallerSource)) {
    throw "Installer hasil Inno Setup tidak ditemukan: $InstallerSource"
}
foreach ($Output in @($PortableDir, $PortableZip, $InstallerTarget, $Checksums, $Guide)) {
    if (Test-Path -LiteralPath $Output) {
        if (-not $ReplaceExisting) {
            throw "Output versi ini sudah ada. Gunakan -ReplaceExisting untuk mengganti paket release versi yang sama: $Output"
        }
        $ResolvedOutput = (Resolve-Path -LiteralPath $Output).Path
        if (-not $ResolvedOutput.StartsWith($ReleaseDir, [StringComparison]::OrdinalIgnoreCase)) {
            throw "Path output berada di luar folder release: $ResolvedOutput"
        }
        Remove-Item -LiteralPath $ResolvedOutput -Recurse -Force
    }
}

New-Item -ItemType Directory -Path $ReleaseDir -Force | Out-Null
Copy-Item -LiteralPath $PortableSource -Destination $PortableDir -Recurse
Compress-Archive -Path (Join-Path $PortableDir '*') -DestinationPath $PortableZip -CompressionLevel Optimal
Copy-Item -LiteralPath $InstallerSource -Destination $InstallerTarget

$Lines = foreach ($Artifact in @($PortableZip, $InstallerTarget)) {
    $Hash = (Get-FileHash -LiteralPath $Artifact -Algorithm SHA256).Hash.ToLowerInvariant()
    "{0}  {1}" -f $Hash, (Split-Path -Leaf $Artifact)
}
Set-Content -LiteralPath $Checksums -Value $Lines -Encoding ascii

$GuideText = @"
WAHID VPS WINHOST $Version
========================

Installer: $InstallerName
Portable : $PortableZipName
Checksum : $(Split-Path -Leaf $Checksums)

Windows 10/11 64-bit. Runtime proyek (PHP, Node.js, Python, Go) dipasang terpisah sesuai kebutuhan.
Konfigurasi aplikasi disimpan per pengguna di %APPDATA%\WinHost.

Fitur website utama: atur judul, logo, favicon, domain utama, dan gerbang kata sandi dari tab Proyek > Kelola Halaman Utama.
Gerbang kata sandi hanya berlaku pada domain utama yang diatur. Cloudflare Access tetap disarankan untuk kebijakan akses berbasis akun.
"@
Set-Content -LiteralPath $Guide -Value $GuideText -Encoding utf8

Write-Host "Release sinkron dibuat di $ReleaseDir"
