# Product Requirement Document (PRD)
# Wahid VPS WinHost — Multi-Project Hosting Platform

---

## 1. Identitas & Metadata Dokumen

| Parameter | Keterangan |
|---|---|
| **Nama Produk** | **Wahid VPS WinHost** *(Multi-Project Hosting Edition)* |
| **Versi Produk** | **2.0.1** *(P1 Security & Stability Patch)* |
| **Platform Target** | Windows 10 (Build 19041+) & Windows 11 (64-bit) |
| **Arsitektur Binary** | x86_64 / AMD64 |
| **Teknologi Utama** | Python 3.12, CustomTkinter 6.0, Pillow 12.3, Cloudflared, Inno Setup 6 |
| **Target Pengguna** | Developer Kampus/Institusi, Staf IT, Dosen, Mahasiswa, System Administrator |
| **Status Dokumen** | **Approved / Production Ready (P1 Enhanced)** |
| **Tanggal Pembaruan** | 20 November 2026 |

---

## 2. Ringkasan Eksekutif & Latar Belakang

### 2.1 Masalah (Problem Statement)
Pada lingkungan kampus, kantor, atau lab pengembang, sering kali seorang developer atau sysadmin mengelola **banyak aplikasi web sekaligus** (misalnya sistem HRIS kampus, portal PMB, web prodi, backend API Express/Flask, dan web profil statis) di satu PC kerja lokal.

Ketika ingin membagikan proyek tersebut ke jaringan lokal (Wi-Fi lab/kantor) atau ke internet publik (penguji luar kampus, klien, akreditasi), mereka menghadapi kendala besar:
1. **Konflik Port:** Setiap proyek butuh port sendiri (`8000`, `3000`, `5000`, `8080`), sehingga sulit diakses secara rapi.
2. **Ketiadaan IP Publik Statis & Kendala NAT:** Jaringan kampus atau router kantor umumnya berada di balik CGNAT / firewall institusi tanpa port forwarding.
3. **Kerumitan Konfigurasi SSL/TLS:** Memasang sertifikat HTTPS di server lokal merepotkan dan sering memunculkan pesan peringatan keamanan (*self-signed certificate*).
4. **Masalah Akses Wi-Fi Lokal:** Windows Defender Firewall secara bawaan memblokir koneksi masuk dari perangkat lain di Wi-Fi yang sama.

### 2.2 Solusi: Wahid VPS WinHost
**Wahid VPS WinHost** mengubah sebuah PC Windows biasa menjadi **server VPS multi-proyek otomatis**. Aplikasi ini mengorkestrasi:
- Menjalankan multi-runtime proyek secara simultan (PHP, Laravel, Node.js, Python, Go, HTML/Statis).
- Menyediakan **Master Gateway & Reverse Proxy** pada satu port pintu gerbang (default `8000`) dengan perutean ganda (*Subdomain Routing* & *Path Alias Routing*).
- Menghubungkan proyek ke internet tanpa IP publik via **Cloudflare Tunnel (Quick Tunnel gratis maupun Custom Named Tunnel `*.polgri.ac.id`)** lengkap dengan SSL/TLS otomatis.
- Membuka Windows Firewall secara otomatis untuk akses perangkat smartphone/laptop satu Wi-Fi via QR Code.
- Tampilan antarmuka desktop modern (CustomTkinter) dengan ornamen **6 Corak Motif Tema** elegan khas Indonesia dan arsitektur IT modern.

---

## 3. Sasaran & Batasan Produk (Goals & Non-Goals)

### 3.1 Goals
- **Zero Configuration Deployment:** Cukup pilih folder proyek, sistem mendeteksi jenis framework dan perintah jalannya secara otomatis.
- **Multi-Tunnel Terisolasi:** Setiap proyek yang menyala dapat memiliki URL publik tersendiri (misal 5 proyek = 5 URL publik berbeda).
- **Dual Network Access:** Akses cepat offline via Wi-Fi/LAN (IP private + QR Code) dan akses online global via Cloudflare Edge.
- **Keamanan Kredensial Maksimal:** Token Cloudflare dienkripsi menggunakan standar kriptografi Windows DPAPI (terikat langsung dengan akun Windows pengguna).
- **Single-Instance Safety & Auto Recovery:** Mencegah dua instance aplikasi berjalan bersamaan berebut port melalui Windows Win32 Mutex, dilengkapi aktivasi otomatis (*Bring-to-Front*) dan dialog pemulihan untuk mematikan proses zombie latar belakang jika aplikasi macet.
- **Kenyamanan Visual (UI/UX):** Dukungan penuh tema gelap/terang serta 6 pilihan motif corak visual yang konsisten di aplikasi desktop maupun portal web gateway.

### 3.2 Non-Goals
- Aplikasi ini bukan pengganti virtual machine / container hypervisor seperti Proxmox atau Docker Engine murni.
- Tidak ditujukan untuk sistem operasi Linux atau macOS (fokus optimalisasi 100% Windows desktop).
- Tidak mengelola database server terpusat (MySQL/PostgreSQL dikelola oleh instalasi lokal pengguna seperti XAMPP atau Docker terpisah).

---

## 4. Arsitektur Sistem & Alur Data

```mermaid
flowchart TD
    subgraph Klien["Perangkat Klien"]
        UserInternet["Pengguna Internet / Luar Kampus"]
        UserLAN["Smartphone / Laptop Wi-Fi Kampus"]
    end

    subgraph Cloud["Cloudflare Edge Network"]
        CF["Cloudflare Named / Quick Tunnel"]
    end

    subgraph Host["PC Windows: Wahid VPS WinHost"]
        subgraph Security["Keamanan & Firewall"]
            FW["Windows Defender Firewall (netsh rule)"]
            DPAPI["Windows DPAPI Enkripsi Token"]
        end

        subgraph Core["Gateway & Core Orchestrator"]
            AppUI["Desktop UI (CustomTkinter + Corak Tema)"]
            Config["ConfigManager (%APPDATA%/WinHost/config.json)"]
            SitesMgr["SitesManager (sites.json)"]
            TunnelMgr["TunnelManager & PublicTunnelManager (cloudflared.exe)"]
            MasterGateway["Master Gateway & Reverse Proxy (:8000)"]
            HubPage["Portal Web Hub (:8000/)"]
        end

        subgraph Runners["Multi-Runtime Project Runners"]
            P1["Proyek 1: Laravel (:8123)"]
            P2["Proyek 2: HRIS Node.js (:3001)"]
            P3["Proyek 3: Python FastAPI (:8125)"]
            P4["Proyek 4: Web Statis HTML (:58428)"]
        end
    end

    UserInternet -->|HTTPS Enkripsi| CF
    CF -->|Outbound TLS Tunnel| TunnelMgr
    TunnelMgr --> MasterGateway
    UserLAN -->|HTTP via IP LAN:8000| FW
    FW --> MasterGateway

    MasterGateway -->|Routing /alias/ atau Host Header| P1
    MasterGateway -->|Routing /hris/| P2
    MasterGateway -->|Routing /api/| P3
    MasterGateway -->|Routing /web/| P4
    MasterGateway -->|Akses Root / tanpa alias| HubPage

    AppUI <--> Config
    AppUI <--> SitesMgr
    Config <--> DPAPI
```

---

## 5. Rincian Modul & Kebutuhan Fungsional

### Modul 1: Manajemen Proyek & Multi-Runtime Runner (`src/project_runner.py` & `src/sites_manager.py`)
Mampu mendeteksi secara otomatis dan menjalankan berbagai ekosistem bahasa pemrograman:

| Runtime / Framework | File Penanda (Detector) | Perintah Bawaan (Command) |
|---|---|---|
| **PHP Standar** | `*.php`, `index.php` | `php -S 127.0.0.1:{port} -t .` |
| **Laravel Framework** | `artisan` | `php artisan serve --host=127.0.0.1 --port {port}` |
| **Node.js / Express** | `package.json` (`scripts.start`) | `npm run start` (dengan `PORT={port}`) |
| **Node.js / Vite / React** | `package.json` (`scripts.dev`) | `npm run dev -- --host 127.0.0.1 --port {port}` |
| **Python (Flask/FastAPI)** | `requirements.txt`, `manage.py`, `app.py` | `python app.py` / `uvicorn main:app --port {port}` |
| **Golang** | `go.mod`, `*.go` | `go run .` (mendukung `PORT={port}` & flag) |
| **Web Statis** | `index.html` murni | Origin HTTP server internal bawaan |

**Fitur Cerdas Runner:**
- **Pembersihan Cache Vite:** Otomatis menghapus file `public/hot` lama saat server Vite mati agar tidak menyebabkan layar putih pada browser klien.
- **Alokasi Port Otomatis:** Menghindari tabrakan port; jika port target bentrok, sistem otomatis mencarikan port internal bebas terdekat.
- **Health Check & Restart Otomatis:** Memeriksa ketersediaan socket listening dan menghidupkan kembali proses jika mati mendadak.

---

### Modul 2: Master Gateway & Reverse Proxy (`src/gateway_server.py`)
Pintu masuk tunggal (default port `8000`) yang mendistribusikan lalu lintas HTTP:

- **Dukungan Metode HTTP Penuh:** `GET`, `POST`, `PUT`, `PATCH`, `DELETE`, `OPTIONS`, dan `HEAD`.
- **Dual-Stack Socket Binding (Anti-Hijack IPv4/IPv6):** Gateway mengikat socket secara dual-stack (`[::]:8000` dengan `IPV6_V6ONLY = 0`) sehingga mengamankan antarmuka IPv6 (`[::1]`) dan IPv4 (`127.0.0.1` / `0.0.0.0`) secara serentak. Ini mencegah pembajakan lalu lintas oleh proses eksternal liar (mis. PHP built-in server `[::1]:8000`).
- **Pre-flight Port Conflict Check & Instant Recovery:** Mendeteksi proses luar yang menduduki port gateway via `NetworkManager.get_port_process` dan menyediakan prompt pemulihan satu-klik untuk menghentikan proses bentrok tanpa konfigurasi manual.
- **Dukungan WebSocket:** Otomatis mendeteksi header `Upgrade: websocket` untuk meneruskan stream WebSocket dua arah tanpa putus (cocok untuk HMR Vite, Socket.io, chat, dan dashboard realtime).
- **Dual Routing Strategy:**
  1. **Domain-Based:** Berdasarkan Host Header (misal `toko.polgri.ac.id`, `andrian.onebest.my.id`, `dora.onebest.my.id` langsung diarahkan ke proyek yang cocok).
  2. **Path-Based Alias:** Berdasarkan prefix URL (misal `http://192.168.1.50:8000/hris-gabungan/` diarahkan ke port 3001).
- **Auto Host Header Rewriting (Vite 6 & Node.js Protection):** Gateway otomatis menulis ulang header `Host: 127.0.0.1:{port}` saat meneruskan request ke proyek bertipe `node` atau `static`. Hal ini mengeliminasi error Vite 6 DNS rebinding (*"Blocked request. This host is not allowed"*) tanpa mengharuskan developer mengubah `server.allowedHosts` secara manual di setiap proyek.
- **Location Header Rewriting:** Menulis ulang respons redirect HTTP 301/302 dari server internal agar browser tetap berada di URL gateway yang benar.
- **Proteksi Traversal Direktori:** Menolak percobaan akses path berbahaya (`../`, `..\\`) dengan HTTP 403 Forbidden.
- **Halaman Hub Otomatis (`/`):** Jika URL root diakses tanpa alias yang cocok, gateway menampilkan portal daftar proyek aktif lengkap dengan corak tema.

---

### Modul 3: Tunnel Manager & Akses Publik Multi-Tunnel (`src/tunnel_manager.py` & `src/public_tunnel.py`)
Menghubungkan localhost ke internet secara aman melalui Cloudflare:

1. **Mode Quick Tunnel (TryCloudflare):**
   - Gratis, tanpa perlu mendaftar domain atau akun Cloudflare.
   - Menghasilkan URL aman publik berformat `https://*.trycloudflare.com`.
2. **Mode Custom Token (Named Tunnel):**
   - Menggunakan token dari Cloudflare Zero Trust Dashboard.
   - Terhubung langsung ke domain institusi permanen maupun domain kustom (misal `https://wahid.polgri.ac.id`, `*.onebest.my.id`).
   - **Arsitektur Public Hostname:** Mengarahkan Public Hostname di dashboard Cloudflare Zero Trust ke `http://localhost:8000` (atau `http://127.0.0.1:8000`), sehingga seluruh subdomain dialirkan ke Master Gateway WinHost yang kemudian memetakan ke masing-masing proyek berdasarkan Host Header secara otomatis.
3. **Multi-Tunnel Per-Site:**
   - Membuka instance `cloudflared.exe` terpisah untuk setiap proyek yang berjalan.
   - Setiap proyek memiliki URL publik yang mandiri dan tidak bercampur.

---

### Modul 4: Jaringan Lokal, Firewall & QR Code (`src/network_manager.py`)
Memudahkan pengujian langsung dari smartphone di satu ruangan:

- **Deteksi IP Otomatis:** Mengambil alamat IPv4 private aktif (`192.168.x.x` / `10.x.x.x`).
- **QR Code Generator:** Membuat QR code langsung di layar antarmuka desktop. Pengguna cukup mengarahkan kamera HP untuk membuka website.
- **Automated Windows Firewall:** Menambahkan *Inbound Allow Rule* pada Windows Defender Firewall via perintah `netsh advfirewall` agar port 8000 dapat diakses perangkat lain.

---

### Modul 5: Keamanan & Enkripsi Kredensial (`src/config_manager.py`)
- **Windows DPAPI (Data Protection API):** Token Cloudflare dienkripsi menggunakan fungsi `CryptProtectData` Win32 API.
- File terenkripsi hanya dapat didekripsi oleh pengguna Windows yang sama pada PC tersebut. Jika file disalin ke komputer lain, token tidak dapat dibaca.

---

### Modul 6: Tampilan UI/UX & Corak Motif Tema (`src/theme_patterns.py` & `src/gui.py`)
Aplikasi desktop modern dengan CustomTkinter dan sistem ornamen **Corak Tema**:

#### 6 Motif Corak yang Tersedia
1. **🏛 Batik Kawung Nusantara** *(Default):* Pola 4-kelopak etnik Indonesia yang berwibawa, profesional, dan khas identitas kampus.
2. **📐 Grid Blueprint Modern:** Garis kisi-kisi teknis minimalis ala cetak biru perancangan perangkat lunak.
3. **⠶ Dot Matrix Halus:** Titik-titik mikro kontemporer yang bersih dan lega.
4. **⬡ Hexagon Isometrik:** Poligon sarang lebah geometris sains dan teknologi modern.
5. **〰 Gelombang Kontur Topografi:** Garis lengkung organik yang dinamis dan luwes.
6. **◻ Minimalis Polos:** Latar bersih tanpa tekstur untuk pengguna yang mengutamakan kesederhanaan.

#### Integrasi Ornamen Corak Menyeluruh (Full-Surface Pattern Coverage)
- **Wallpaper Latar Belakang Penuh (Main Window & Sidebar):** Seluruh area kerja aplikasi (area utama di belakang daftar proyek dan seluruh sidebar kiri) dilapisi wallpaper bermotif seamless yang berulang halus.
- **Hero Banner Card di Setiap Menu:** Setiap halaman utama (*Dashboard*, *Proyek & Website*, *Aktivitas Server*, dan *Pengaturan*) dilengkapi kartu hero modern dengan aksen visual corak tema aktif di sisi kanan.
- **Kartu Proyek (Project Card Accent Strip):** Setiap kartu proyek dalam daftar memiliki pita aksen dekoratif bermotif corak tema aktif pada bagian atas kartu.
- **Dukungan Dark & Light Mode:** Pola digenerate secara matematis dengan kontras warna yang harmonis pada tema gelap maupun terang.
- **Portal Web Gateway:** Diintegrasikan menggunakan SVG CSS modern pada latar belakang halaman web `http://localhost:8000/`.

---

## 6. Panduan Lengkap Pengaturan (Settings Reference)

Pengaturan aplikasi dapat diakses melalui menu **Pengaturan** di sidebar kiri atau tersimpan di `%APPDATA%\WinHost\config.json`:

```json
{
    "port": 8000,
    "token_encrypted": "DPAPI:AQAAANCMnd8BFdERjHoAwE...",
    "domain": "https://wahid.polgri.ac.id",
    "auto_firewall": true,
    "theme": "Dark",
    "corak": "batik",
    "cloudflared_path": "",
    "public_mode": "quick",
    "public_per_site": false,
    "auto_hosting": true
}
```

### Rincian Fungsi Setiap Pengaturan:

| Pengaturan | Tipe | Nilai Default | Penjelasan & Fungsi |
|---|---|---|---|
| **Port Gateway** | Integer | `8000` | Port pintu masuk utama HTTP di PC ini. Semua akses LAN dan tunnel akan diarahkan ke port ini. |
| **Mode Akses Publik** | Pilihan | `Quick Tunnel` | - `Quick Tunnel`: URL publik acak gratis dari `trycloudflare.com`.<br>- `LAN saja`: Hanya jaringan lokal, tunnel internet mati.<br>- `Custom Token`: Menggunakan domain kustom/institusi dengan token Cloudflare. |
| **Domain Utama** | String | `https://wahid.polgri.ac.id` | Domain kustom utama/portal hub (misal `onebest.my.id` atau `domain-anda.com`). Ditampilkan saat memilih mode Custom Token. |
| **Cloudflare Token** | Teks Terenkripsi | `""` | Token tunnel Cloudflare Zero Trust. Field ini disamarkan (`*`) dan disimpan aman dengan DPAPI. |
| **Multi-tunnel Per-Site** | Boolean | `false` | Jika dicentang, setiap proyek yang menyala akan dibuatkan URL publik Cloudflare sendiri-sendiri. |
| **Buka Firewall Otomatis** | Boolean | `true` | Otomatis mendaftarkan aturan Windows Firewall saat hosting dimulai (membutuhkan Administrator). |
| **Tema Aplikasi** | Pilihan | `Dark` | Pilihan tampilan aplikasi: **Dark** (gelap modern) atau **Light** (terang bersih). |
| **Corak Motif Tema** | Pilihan | `Batik Kawung` | Memilih 1 dari 6 motif visual (Batik, Grid, Dots, Hexagon, Waves, Polos). Dapat diubah instan via tombol `🎨 Corak Tema` di topbar. |
| **Saat Aplikasi Dibuka** | Boolean | `true` | Jika aktif, hosting gateway dan proyek-proyek akan otomatis dinyalakan sesaat setelah aplikasi dibuka. |
| **Folder Data** | Tombol Aksi | — | Tombol cepat untuk membuka direktori `%APPDATA%\WinHost` di Windows Explorer. |

---

## 7. Kebutuhan Non-Fungsional & Spesifikasi Sistem

| Aspek | Spesifikasi |
|---|---|
| **Sistem Operasi** | Windows 10 (Build 19041 ke atas), Windows 11 (64-bit) |
| **Kebutuhan RAM** | Min. 256 MB RAM kosong (overhead aplikasi < 80 MB saat seluruh tunnel aktif) |
| **Kebutuhan Disk** | ~150 MB (termasuk runtime dependencies dan binary `cloudflared.exe`) |
| **Hak Akses (Privilege)** | Mode Pengguna Standar (fitur firewall otomatis membutuhkan *Run as Administrator*) |
| **Konektivitas Jaringan** | Port outbound TCP/UDP 443 terbuka ke internet (standar Cloudflare Edge) |
| **Stabilitas & Reliabilitas**| Dilengkapi pencegah tabrakan instans (*Win32 Mutex*) dan pencatatan log error otomatis di `%APPDATA%\WinHost\crash.log` |

---

## 8. Struktur Berkas Proyek

```
WahidHostingDomain/
├── bin/
│   └── cloudflared.exe             # Binary tunnel Cloudflare official (AMD64)
├── src/
│   ├── assets/                     # Ikon aplikasi (app.ico, app.png)
│   ├── config_manager.py           # Pengelola config JSON + enkripsi DPAPI
│   ├── demo_server.py              # Server demo uji coba
│   ├── gateway_server.py           # Master reverse proxy, gateway, & WebSocket
│   ├── gui.py                      # Tampilan antarmuka CustomTkinter desktop
│   ├── network_manager.py          # Deteksi IP LAN, validasi port, Windows Firewall
│   ├── paths.py                    # Resolusi path file portabel & terpaket
│   ├── project_runner.py           # Auto-detector framework & process runner
│   ├── public_tunnel.py            # Multi-tunnel terisolasi per-proyek
│   ├── sites_manager.py            # Database konfigurasi website (sites.json)
│   ├── static_server.py            # Origin server untuk file statis HTML
│   ├── theme_patterns.py           # Generator 6 motif corak tema (Pillow & SVG)
│   └── tunnel_manager.py           # Tunnel runner Cloudflare tunggal
├── dist/
│   └── WinHost/                    # Hasil kompilasi aplikasi portabel siap jalan
├── build/
│   └── installer/                  # File setup installer Windows (.exe)
├── release/                        # Arsip installer dan file ZIP rilis v2.0.0
├── main.py                         # Entry point utama aplikasi desktop
├── test_core.py                    # Suite 22 smoke test komprehensif
├── WinHost.spec                    # Konfigurasi packaging PyInstaller
├── installer.iss                   # Skrip Inno Setup compiler
├── build_installer.bat             # Skrip batch kompilasi 1-klik
└── README.md                       # Dokumentasi repositori
```

---

## 9. Verifikasi Kualitas & Hasil Pengujian

Seluruh rangkaian pengujian fungsional dan integritas telah lulus 100%:

```text
[OK] Config + DPAPI token roundtrip
[OK] Detector PHP: php -S 127.0.0.1:{port} -t .
[OK] Detector Laravel: php artisan serve --host=127.0.0.1 --port {port}
[OK] Detector Node/Vite: npm run dev -- --host 127.0.0.1 --port {port}
[OK] Detector Go: go run .
[OK] Proxy GET: path prefix dibuang -> /hello?x=1
[OK] Proxy POST: body diteruskan
[OK] Redirect ditulis ulang: http://127.0.0.1:58442/app/dashboard
[OK] Aset absolut lewat Referer tetap ke proyek alias
[OK] Redirect dari aset Referer diberi prefix alias: http://127.0.0.1:58442/app/dashboard
[OK] Static site via alias
[OK] Directory traversal ditolak (403)
[OK] Root dilayani default site
[OK] Proyek lama tanpa command: php -S 127.0.0.1:8123 -t .
[OK] Detector Node/Express: npm run start
[OK] Static origin server port 58456 (+SPA fallback, no-store)
[OK] Detector Go memakai env PORT
[OK] Detector Go port hardcoded: 8080
[OK] Detector Go (gin) port: 9091
[OK] Detector Laravel: php artisan serve --host=127.0.0.1 --port 8124
[OK] Detector Laravel mengenali vendor siap
[OK] public/hot basi dihapus saat Vite dev mati
[OK] public/hot dipertahankan saat Vite dev hidup
[OK] Deteksi port listening
[OK] Generator 6 Corak Motif Tema (Dark & Light)
[OK] Injeksi SVG CSS pada Gateway Hub

=== SEMUA SMOKE TEST LULUS 100% ===
```

---

## 10. Roadmap Pengembangan Mendatang (v2.1+)

1. **Monitoring Utilisasi Resource Per-Proyek:** Grafik realtime penggunaan memori RAM dan CPU untuk tiap proses aplikasi.
2. **Dukungan Docker Containerized Projects:** Kemampuan mendeteksi file `docker-compose.yml` dan mengaitkan port kontainer secara otomatis ke gateway.
3. **Pemberitahuan Telegram/Discord Webhook:** Notifikasi otomatis ketika URL publik Cloudflare baru aktif atau saat layanan mengalami gangguan.
