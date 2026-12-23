# Product Requirement Document (PRD)
# Wahid VPS LinuxHost — Multi-Project Hosting Platform for Linux

---

## 1. Identitas & Metadata Dokumen

| Parameter | Keterangan |
|---|---|
| **Nama Produk** | **Wahid VPS LinuxHost** *(Multi-Project Hosting Edition for Linux)* |
| **Versi Produk** | **1.0.0 (Linux Edition Baseline)** |
| **Platform Target** | **Ubuntu (20.04 / 22.04 / 24.04 LTS)**, Debian 11/12, Fedora 38+, Arch Linux, CentOS/Rocky 9 |
| **Arsitektur CPU** | x86_64 / AMD64 & aarch64 / ARM64 (termasuk Raspberry Pi 4/5 & Oracle Cloud ARM) |
| **Mode Operasi** | **Dual-Mode:** Desktop GUI Mode (X11/Wayland) & Headless Server Daemon Mode (CLI/systemd) |
| **Teknologi Utama** | Python 3.10–3.12, CustomTkinter (X11/Wayland), Pillow, Cloudflared Linux, Systemd, AppImage |
| **Target Pengguna** | Developer Linux, Sysadmin Kampus/Lab, DevOps Engineer, Pengelola Server Mini PC / Homelab |
| **Status Dokumen** | **Approved / Ready for Development** |
| **Tanggal Terbit** | 26 November 2026 |

---

## 2. Ringkasan Eksekutif & Karakteristik Ekosistem Linux

### 2.1 Masalah & Kebutuhan di Lingkungan Linux
Di lingkungan Linux, pengguna terbagi menjadi dua segmen besar:
1. **Developer Workstation (Desktop):** Menggunakan Ubuntu/Fedora dengan antarmuka grafis (GNOME, KDE) yang ingin menguji banyak proyek web lokal secara instan.
2. **Homelab & Server Mini (Headless / Non-GUI):** Menggunakan Mini PC, Raspberry Pi, atau server VPS kampus tanpa monitor/layar (hanya akses SSH terminal).

Tantangan umum yang dihadapi:
- Menjalankan Nginx + PHP-FPM + Node.js secara manual membutuhkan puluhan baris konfigurasi file virtual host (*server block*).
- Server di balik router kampus atau Wi-Fi kos sering berada di balik CGNAT tanpa IP publik statis.
- Pengguna server headless membutuhkan service yang otomatis hidup saat komputer dinyalakan (*auto-boot via systemd*) tanpa perlu login sesi grafis.

### 2.2 Solusi: Wahid VPS LinuxHost
**Wahid VPS LinuxHost** menghadirkan fleksibilitas penuh untuk ekosistem Linux:
- **Mode Grafis (GUI):** Antarmuka modern CustomTkinter dengan font native **Ubuntu** / **DejaVu Sans** serta ornamen **6 Corak Motif Tema**.
- **Mode Headless (CLI Daemon):** Dapat dijalankan tanpa layar (`python main.py --headless`) dan dikelola melalui Web Hub Portal di port `8000/`.
- **Systemd Service Integration:** Disertai template unit `wahidvps.service` untuk auto-start saat boot sistem operasi.
- **Dukungan Multi-Arsitektur:** Siap berjalan di PC Intel/AMD (`x86_64`) maupun board ARM64 (`aarch64`) seperti Raspberry Pi.
- **Distribusi Fleksibel:** Tersedia dalam format **AppImage (1-klik jalan tanpa instalasi)** dan paket **Debian/Ubuntu (`.deb`)**.

---

## 3. Sasaran & Batasan Produk (Goals & Non-Goals)

### 3.1 Goals
- **Dual-Mode Execution:** Berjalan mulus di Linux Desktop (GUI) maupun server Linux murni berbasis teks (Headless/CLI).
- **Zero Sudo Deployment:** Seluruh server gateway dan runner berjalan pada port unprivileged (>1024) sehingga pengguna standar tidak memerlukan akses `sudo` / `root`.
- **Standar Direktori XDG:** Konfigurasi dan data disimpan rapi mengikuti standar freedesktop.org di `~/.config/wahidvps/`.
- **Multi-Arsitektur (x86_64 & ARM64):** Mendukung server VPS cloud (AWS Graviton, Oracle ARM) dan komputer desktop standar.
- **Firewall Cerdas:** Otomatis mendeteksi keberadaan UFW (Uncomplicated Firewall) dan membuka akses port lokal jika diminta.

### 3.2 Non-Goals
- Tidak menggantikan web server skala enterprise cluster (misal: Kubernetes ingress controller atau HAProxy cluster).
- Tidak memodifikasi kernel Linux atau modul jaringan tingkat rendah.

---

## 4. Arsitektur Sistem Dual-Mode Linux

```mermaid
flowchart TD
    subgraph Clients["Perangkat Klien"]
        ExtInternet["Pengguna Luar (Internet)"]
        LocalLAN["Smartphone / PC di Jaringan Lokal"]
    end

    subgraph LinuxHostMachine["Host Linux (Ubuntu / Debian / ARM64)"]
        subgraph ModeSwitch["Deteksi Mode Operasi"]
            ArgCheck{"Flag --headless atau DISPLAY tersedia?"}
            GUIMode["Mode Desktop GUI (CustomTkinter)"]
            HeadlessMode["Mode Headless Server (systemd daemon)"]
        end

        subgraph CoreEngine["Master Gateway & Router (:8000)"]
            ProxyRouter["Reverse Proxy Core (Dual-Stack IPv4/IPv6)"]
            WebHub["Web Hub Portal (:8000/)"]
            LinuxAdapter["LinuxPlatformAdapter (src/platform_adapters/linux.py)"]
            TunnelLinux["TunnelManager (cloudflared-linux-amd64 / arm64)"]
        end

        subgraph LinuxOSIntegration["Integrasi Sistem Operasi Linux"]
            XDG["~/.config/wahidvps/ (sites.json & config.json)"]
            MachineID["/etc/machine-id Enkripsi Token"]
            UFWFirewall["UFW / iptables (ufw allow 8000/tcp)"]
            SystemdUnit["/etc/systemd/system/wahidvps.service"]
        end

        subgraph Runtimes["Multi-Runtime Proyek"]
            PHPApp["PHP Native / Laravel (:8123)"]
            NodeApp["Node.js / Vite (:3001)"]
            PythonApp["Python FastAPI / Flask (:8125)"]
            StaticApp["Web Statis HTML (:58428)"]
        end
    end

    ArgCheck -->|DISPLAY Ada| GUIMode
    ArgCheck -->|--headless / Server| HeadlessMode

    ExtInternet -->|HTTPS Cloudflare Tunnel| TunnelLinux
    TunnelLinux --> ProxyRouter
    LocalLAN -->|HTTP via IP LAN:8000| ProxyRouter

    ProxyRouter --> WebHub
    ProxyRouter --> PHPApp
    ProxyRouter --> NodeApp
    ProxyRouter --> PythonApp
    ProxyRouter --> StaticApp

    LinuxAdapter <--> XDG
    LinuxAdapter <--> MachineID
    LinuxAdapter <--> UFWFirewall
    SystemdUnit -.->|Auto-start| HeadlessMode
```

---

## 5. Rincian Modul & Adaptasi Spesifik Linux

### Modul 1: Platform Adapter Linux (`src/platform_adapters/linux.py`)
1. **Standar Direktori XDG:**
   - Path konfigurasi: `$XDG_CONFIG_HOME/wahidvps` atau `~/.config/wahidvps/`.
   - File yang disimpan: `config.json` dan `sites.json`.
2. **Keamanan Kredensial Berbasis Mesin:**
   - Token Cloudflare dienkripsi menggunakan kunci rahasia yang terikat dengan identitas unik Linux (`/etc/machine-id` atau `/var/lib/dbus/machine-id`) + algoritma masking base64 ber-prefix `LINUX:`.
3. **Single-Instance via POSIX File Lock:**
   - Menggunakan syscall `fcntl.flock` pada file lock `/tmp/WahidVPSLinuxHost.lock`.
4. **Shell Integration & Buka Folder:**
   - Menggunakan standar desktop freedesktop.org: `xdg-open <path>`.
5. **Manajemen Firewall LAN:**
   - Menggunakan perintah CLI `ufw allow <port>/tcp`.

---

### Modul 2: Resolver Biner Cloudflare Linux
Mendeteksi arsitektur prosesor secara dinamis:

| Arsitektur Linux | Deteksi `platform.machine()` | URL Biner Resmi Cloudflare |
|---|---|---|
| **x86_64 (Intel / AMD 64-bit)** | `x86_64` / `amd64` | `https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64` |
| **ARM64 (Raspberry Pi 4/5 / ARM VPS)**| `aarch64` / `arm64` | `https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-arm64` |

- Biner disimpan di `~/.config/wahidvps/bin/cloudflared`.
- Otomatis diberikan hak akses eksekusi: `os.chmod(binary_path, 0o755)`.

---

### Modul 3: Dukungan Mode Headless (Server Tanpa GUI)
Bila aplikasi dijalankan dengan perintah:
```bash
python main.py --headless
```
- Sistem melewati inisialisasi antarmuka CustomTkinter (`gui.py`).
- Otomatis menyalakan Master Gateway pada port `8000` dan seluruh proyek yang bertanda `auto_start: true`.
- Pengguna dapat memantau status, melihat daftar URL proyek, dan mengakses dashboard melalui browser pada alamat `http://localhost:8000/`.

---

### Modul 4: Integrasi Systemd Daemon Auto-Start
File unit layanan **`wahidvps.service`** untuk server yang berjalan otomatis saat komputer booting:

```ini
[Unit]
Description=Wahid VPS LinuxHost Multi-Project Service
After=network.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/home/ubuntu/WahidHostingDomain
ExecStart=/usr/bin/python3 /home/ubuntu/WahidHostingDomain/main.py --headless
Restart=on-failure
RestartSec=5s
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
```

---

## 6. Format Packaging & Distribusi Linux

### 6.1 Format Universal AppImage
- Tidak memerlukan instalasi paket sistem.
- Berjalan di hampir semua distribusi Linux (Ubuntu, Debian, Fedora, Arch, OpenSUSE).
- Cara menjalankan oleh pengguna:
  ```bash
  chmod +x WahidVPS-LinuxHost-x86_64.AppImage
  ./WahidVPS-LinuxHost-x86_64.AppImage
  ```

### 6.2 Format Paket Debian/Ubuntu (.deb)
- Terintegrasi dengan menu aplikasi desktop GNOME / KDE:
  - File desktop shortcut: `/usr/share/applications/wahidvps.desktop`
  - Ikon aplikasi: `/usr/share/icons/hicolor/256x256/apps/wahidvps.png`
- Perintah instalasi pengguna:
  ```bash
  sudo dpkg -i wahidvps-linuxhost_1.0.0_amd64.deb
  ```

---

## 7. Spesifikasi Sistem & Persyaratan Minimum Linux

| Komponen | Spesifikasi Minimum | Rekomendasi |
|---|---|---|
| **Distribusi OS** | Ubuntu 20.04 LTS / Debian 11 | Ubuntu 22.04 LTS / 24.04 LTS |
| **Prosesor (CPU)** | 64-bit x86 Dual Core atau ARM Cortex-A72 | Quad Core x86_64 atau ARM64 |
| **Memori RAM** | 1 GB RAM (Mode Headless) / 2 GB RAM (Mode GUI) | 4 GB RAM atau lebih |
| **Penyimpanan Disk**| 150 MB ruang kosong | SSD / MicroSD Class 10 (Raspberry Pi) |
| **Dependensi GUI** | `python3-tk`, `libtk8.6` (hanya untuk mode GUI) | Terpasang default di distro desktop |

---

## 8. Rencana Rilis & Milestone Pengembangan
1. **Milestone 1:** Verifikasi `src/platform_adapters/linux.py` (Lulus 100%).
2. **Milestone 2:** Implementasi flag `--headless` pada `main.py` untuk server tanpa monitor.
3. **Milestone 3:** Pembuatan skrip build AppImage (`appimagetool`) dan paket `.deb`.
4. **Milestone 4:** Penyusunan template instalasi `systemd` 1-klik untuk server Ubuntu.
