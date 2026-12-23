# Product Requirement Document (PRD)
# Wahid VPS MacHost — Multi-Project Hosting Platform for macOS

---

## 1. Identitas & Metadata Dokumen

| Parameter | Keterangan |
|---|---|
| **Nama Produk** | **Wahid VPS MacHost** *(Multi-Project Hosting Edition for macOS)* |
| **Versi Produk** | **1.0.0 (macOS Edition Baseline)** |
| **Platform Target** | **macOS Monterey (macOS 12.0+)**, macOS Ventura (13+), Sonoma (14+), Sequoia (15+) |
| **Arsitektur CPU** | Apple Silicon (`arm64` - M1/M2/M3/M4) & Intel Mac (`x86_64`) / *Universal 2 Binary* |
| **Teknologi Utama** | Python 3.10–3.12, CustomTkinter (Cocoa/Tk 8.6), Pillow, Cloudflared Darwin, PyInstaller |
| **Target Pengguna** | Developer Web Kampus/Kantor, Dosen, Mahasiswa IT, Fullstack Engineer pengguna MacBook / Mac mini / iMac |
| **Status Dokumen** | **Approved / Ready for Development** |
| **Tanggal Terbit** | 26 November 2026 |

---

## 2. Ringkasan Eksekutif & Karakteristik Ekosistem macOS

### 2.1 Latar Belakang & Masalah di macOS
Pengembang web di lingkungan Apple macOS (terutama MacBook Air, MacBook Pro, Mac mini) sering kali menjalankan banyak proyek lokal sekaligus (Laravel, Node.js React/Next.js, FastAPI Python, Go).

Ketika ingin membagikan proyek ke jaringan lokal (Wi-Fi lab/kantor) atau ke internet publik tanpa konfigurasi Nginx/DNS rumit, developer macOS menghadapi tantangan spesifik:
1. **Konflik Port Bawaan macOS Monterey:** Fitur *AirPlay Receiver* di macOS Monterey secara default mengunci port `5000` (sering dipakai Flask) dan port `7000`.
2. **Ketiadaan IP Publik Statis & CGNAT Kampus:** Jaringan kantor/kampus berada di balik NAT sehingga tidak bisa diakses dari smartphone atau penguji luar tanpa port-forwarding.
3. **Izin Keamanan Gatekeeper & App Translocation:** Aplikasi pihak ketiga di macOS sering diblokir atau dijalankan di sandbox acak (*Read-Only*) jika tidak dikemas dalam format `.app` bundle dan `.dmg` yang benar.
4. **Perbedaan Arsitektur CPU (M1/M2 ARM vs Intel x86):** Biner tunnel seperti Cloudflare memiliki varian berbeda untuk Mac M1 (`darwin-arm64`) dan Mac Intel (`darwin-amd64`).

### 2.2 Solusi: Wahid VPS MacHost
**Wahid VPS MacHost** mengubah Mac menjadi server hosting lokal otomatis dengan fitur:
- Orkestrasi multi-runtime (PHP, Laravel, Node, Vite, Python, Go, Static HTML).
- Master Reverse Proxy & Gateway terintegrasi pada port default `8000` dengan dukungan *Host Header Subdomain Routing* & *Path Alias*.
- Akses publik gratis global via **Cloudflare Tunnel (Quick Tunnel & Custom Token)** menggunakan biner resmi Darwin.
- Tampilan modern native macOS (CustomTkinter dengan font **SF Pro Display** dan **Menlo**) lengkap dengan **6 Corak Motif Tema**.
- Format distribusi native Mac: **Apple Disk Image (`.dmg`)** siap pasang di folder `/Applications`.

---

## 3. Sasaran & Batasan Produk (Goals & Non-Goals)

### 3.1 Goals
- **Native macOS Experience:** Mengikuti pedoman Apple Human Interface Guidelines (HIG) untuk pemilihan font (`SF Pro`), pintasan keyboard (`Cmd+C`, `Cmd+V`, `Cmd+Q`), dan lokasi data standar.
- **Universal Architecture Support:** Berjalan optimal baik di Mac Apple Silicon (M1/M2/M3/M4) maupun Mac lawas berbasis Intel Core.
- **Auto AirPlay Conflict Resolution:** Otomatis mendeteksi jika port 5000/7000 dipakai AirPlay Receiver dan mencarikan port alternatif bebas secara transparan.
- **Zero Config Cloudflare Tunnel:** Otomatis mengunduh dan mengelola biner resmi `cloudflared` untuk Darwin sesuai arsitektur mesin pengguna.
- **Single-Instance via POSIX File Lock:** Menghindari instance ganda menggunakan `fcntl.flock` dan mengaktifkan jendela yang ada via AppleScript.

### 3.2 Non-Goals
- Tidak menggantikan web server skala enterprise (Apache/Nginx cluster tingkat data center).
- Tidak memodifikasi file sistem read-only macOS (`/System` / SIP - System Integrity Protection).
- Tidak mengelola database MySQL/PostgreSQL secara internal (database dikelola oleh Homebrew, Docker Desktop, atau DBngin lokal).

---

## 4. Arsitektur Sistem & Alur Data di macOS

```mermaid
flowchart TD
    subgraph Clients["Klien Akses"]
        ExtUser["Klien Internet Publik"]
        LANUser["iPhone / iPad / Mac di Wi-Fi Sama"]
    end

    subgraph AppleCloud["Jaringan Edge"]
        CF["Cloudflare Edge Network"]
    end

    subgraph MacOSMachine["Mesin macOS Monterey / Ventura / Sonoma"]
        subgraph OSIntegration["Integrasi Sistem macOS"]
            AppSupport["~/Library/Application Support/WahidVPS/"]
            AppleScriptBridge["AppleScript / osascript (Window Focus)"]
            FileLock["/tmp/WahidVPSMacHost.lock (fcntl.flock)"]
        end

        subgraph CoreEngine["Master Core Gateway (:8000)"]
            MacGUI["MacHost GUI (CustomTkinter + SF Pro)"]
            ProxyRouter["Reverse Proxy Engine (Dual-Stack IPv4/IPv6)"]
            DarwinAdapter["DarwinPlatformAdapter (src/platform_adapters/darwin.py)"]
            TunnelDarwin["TunnelManager (cloudflared-darwin)"]
        end

        subgraph ProjectRuntimes["Multi-Runtime Server"]
            NodeVite["Vite/Next.js (:3001)"]
            LaravelPHP["Laravel/PHP (:8123)"]
            PythonFastAPI["Python / FastAPI (:8125)"]
            StaticWeb["Static HTML (:58428)"]
        end
    end

    ExtUser -->|HTTPS| CF
    CF -->|Outbound TLS| TunnelDarwin
    TunnelDarwin --> ProxyRouter
    LANUser -->|HTTP via IP LAN:8000| ProxyRouter

    ProxyRouter --> NodeVite
    ProxyRouter --> LaravelPHP
    ProxyRouter --> PythonFastAPI
    ProxyRouter --> StaticWeb

    MacGUI <--> DarwinAdapter
    DarwinAdapter <--> AppSupport
    DarwinAdapter <--> FileLock
    DarwinAdapter <--> AppleScriptBridge
```

---

## 5. Rincian Modul & Adaptasi Spesifik macOS

### Modul 1: Platform Adapter macOS (`src/platform_adapters/darwin.py`)
Menggantikan seluruh dependensi Win32 dengan standar POSIX dan Cocoa:

1. **Folder Penyimpanan Konfigurasi:**
   - Standar macOS: `~/Library/Application Support/WahidVPS/`
   - File konfigurasi: `config.json` dan `sites.json`.
2. **Keamanan & Enkripsi Kredensial:**
   - Token Cloudflare diamankan dengan kunci mesin lokal berbasis `IOPlatformUUID` (didapatkan via `ioreg -rd1 -c IOPlatformExpertDevice`) + base64 encoding ber-prefix `DARWIN:`.
3. **Single-Instance Enforcement & Window Activation:**
   - Lock file: `/tmp/WahidVPSMacHost.lock` menggunakan syscall `fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)`.
   - Aktivasi jendela lama: Menjalankan AppleScript `osascript -e 'tell application "Wahid VPS MacHost" to activate'`.
4. **Shell Integration & Buka Folder:**
   - Menggunakan perintah CLI bawaan Mac: `open <path>`.

---

### Modul 2: Resolver Biner Cloudflare Darwin (`src/tunnel_manager.py`)
Mendeteksi arsitektur chip Mac secara dinamis:

| Arsitektur Mac | Deteksi Python `platform.machine()` | URL Biner Cloudflare |
|---|---|---|
| **Apple Silicon (M1/M2/M3/M4)** | `arm64` | `https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-darwin-arm64.tgz` |
| **Intel Mac (x86_64)** | `x86_64` | `https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-darwin-amd64.tgz` |

- File `.tgz` otomatis diekstrak menggunakan modul Python `tarfile` ke direktori `~/Library/Application Support/WahidVPS/bin/cloudflared`.
- Otomatis memberikan izin eksekusi: `os.chmod(binary_path, 0o755)`.

---

### Modul 3: Manajemen Port & Resolusi Konflik AirPlay
- Di macOS Monterey, port `5000` dan `7000` direservasi oleh AirPlay Receiver (`/usr/libexec/AirPlayXPCHelper`).
- **Logika Cerdas:**
  1. Saat proyek ditambahkan atau di-start, sistem mengecek listening port via `socket.connect_ex`.
  2. Jika port 5000/7000 terdeteksi aktif milik sistem, runner otomatis mengalihkan port proyek internal ke rentang aman (`8101` s/d `8999`).
  3. Menampilkan pesan panduan ramah di tab log jika pengguna ingin mematikan AirPlay (*System Preferences -> Sharing -> AirPlay Receiver*).

---

### Modul 4: Antarmuka UI/UX macOS (CustomTkinter + HIG)
- **Font UI:** `SF Pro Display` / `SF Pro Text` (fallback ke `Helvetica Neue`).
- **Font Kode / Log:** `Menlo` (fallback ke `Monaco`).
- **Menu Bar Mac:** Integrasi menu bar atas khas macOS (*About*, *Preferences Cmd+,*, *Quit Cmd+Q*).
- **Corak Motif Tema:** 6 motif corak (Batik Kawung, Grid Blueprint, Dot Matrix, Hexagon, Waves, Polos) tetap dirender sempurna dengan kontras optimal pada tema Dark Mode dan Light Mode macOS.

---

## 6. Struktur Berkas Proyek di macOS

```
WahidVPS-MacHost/
├── WahidVPS.app/                     # macOS Application Bundle
│   └── Contents/
│       ├── MacOS/
│       │   └── WahidVPS              # Executable Mach-O binary
│       ├── Resources/
│       │   ├── app.icns              # Ikon resolusi tinggi Mac (Apple Icon Set)
│       │   ├── assets/               # Gambar latar & ornamen motif tema
│       │   └── bin/                  # cloudflared (darwin-arm64 / amd64)
│       └── Info.plist                # Manifest metadata bundle macOS
├── src/
│   ├── platform_adapters/
│   │   ├── base.py                   # Interface kontrak
│   │   └── darwin.py                 # Adaptor macOS Monterey
│   ├── gateway_server.py             # Dual-Stack Reverse Proxy
│   ├── gui.py                        # GUI CustomTkinter
│   ├── project_runner.py             # Process orchestrator POSIX
│   └── ...
├── build_mac_dmg.sh                  # Script kompilasi 1-klik ke .dmg
└── WahidVPS-MacHost-v1.0.0.dmg       # Installer akhir untuk pengguna
```

---

## 7. Panduan Build, Packaging & Distribusi macOS

### 7.1 Kompilasi PyInstaller (.app Bundle)
Perintah kompilasi universal binary di Mac:
```bash
pyinstaller \
    --name="Wahid VPS MacHost" \
    --windowed \
    --icon="src/assets/app.icns" \
    --add-data="src/assets:assets" \
    --target-arch=universal2 \
    --noconfirm \
    main.py
```

### 7.2 Pembuatan Installer Disk Image (.dmg)
Menggunakan tool standar `create-dmg`:
```bash
create-dmg \
  --volname "Wahid VPS MacHost Installer" \
  --volicon "src/assets/app.icns" \
  --window-pos 200 120 \
  --window-size 660 400 \
  --icon-size 128 \
  --icon "Wahid VPS MacHost.app" 180 170 \
  --hide-extension "Wahid VPS MacHost.app" \
  --app-drop-link 480 170 \
  "WahidVPS-MacHost-v1.0.0.dmg" \
  "dist/Wahid VPS MacHost.app"
```

### 7.3 Penanganan Gatekeeper (Ad-hoc Signing)
Agar aplikasi dapat dibuka tanpa pesan error *"App is damaged"* di macOS Monterey:
```bash
codesign --force --deep --sign - "dist/Wahid VPS MacHost.app"
```
Panduan pengguna jika diblokir Gatekeeper:
> *"Klik kanan pada Wahid VPS MacHost.app -> Pilih Open -> Klik Open"* atau jalankan `xattr -cr /Applications/Wahid\ VPS\ MacHost.app`.

---

## 8. Spesifikasi Sistem & Persyaratan Minimum

| Komponen | Spesifikasi Minimum | Rekomendasi |
|---|---|---|
| **Sistem Operasi** | macOS Monterey 12.0+ | macOS Ventura 13.0+ / Sonoma 14.0+ |
| **Prosesor (CPU)** | Intel Core i5 (64-bit) atau Apple M1 | Apple Silicon M1/M2/M3 |
| **Memori RAM** | 4 GB RAM | 8 GB RAM atau lebih |
| **Penyimpanan Disk**| 200 MB ruang kosong | SSD |
| **Jaringan** | Port outbound TCP/UDP 443 terbuka ke Cloudflare Edge | Koneksi internet stabil |

---

## 9. Rencana Rilis & Milestone Pengembangan
1. **Milestone 1:** Verifikasi `src/platform_adapters/darwin.py` di mesin macOS Monterey (Lulus 100%).
2. **Milestone 2:** Konversi ikon `app.ico` ke format Apple `.icns` resolusi multi-tier (16x16 s/d 1024x1024).
3. **Milestone 3:** Penyesuaian keyboard shortcut macOS (`Cmd+Q` quit, `Cmd+,` preferences) di `gui.py`.
4. **Milestone 4:** Packaging `.app` bundle dan pembuatan file installer disk image `.dmg`.
