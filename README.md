# Wahid VPS WinHost (Wahid Hosting Domain)

Aplikasi desktop Windows untuk mengubah satu PC menjadi server hosting multi-proyek dengan dukungan corak tema estetis (Batik Kawung, Grid Blueprint, Dot Matrix, Hexagon, Waves, Polos). Setiap proyek berjalan di port internalnya sendiri, lalu diakses lewat satu gateway pada port publik/LAN.

- **Jaringan lokal (Wi-Fi/LAN):** akses via `http://IP-Private:PORT` atau `http://IP-Private:PORT/alias` + QR Code.
- **Internet:** Quick Tunnel gratis (TryCloudflare), atau Named Tunnel `https://wahid.polgri.ac.id` dengan token Cloudflare.
- **URL publik per proyek:** setiap proyek yang menyala mendapat URL publiknya sendiri (mis. 10 proyek = 10 URL `https://*.trycloudflare.com`), bukan satu URL berisi path. Untuk domain tetap, isi URL publik proyek di dialog Edit lalu pakai mode Custom Token dan arahkan Public Hostname Cloudflare ke `http://localhost:8000`.
- **Subdomain otomatis per proyek:** setiap proyek bisa diberi subdomain (mis. `hris` → `hris.polgri.my.id`) yang otomatis di-route ke proyek yang sesuai. Sinkronisasi DNS otomatis via Cloudflare API.

---

## Fitur

- **Auto-start proyek:** saat aplikasi dibuka, gateway dan proyek dinyalakan otomatis (bisa dimatikan di Pengaturan); port bentrok dipindahkan otomatis, gateway/proyek yang berhenti tak terduga dinyalakan ulang, dan hanya satu instance WinHost yang boleh berjalan.
- **Multi-tunnel publik:** satu tunnel cloudflared terpisah untuk setiap proyek yang berjalan, sehingga URL publik masing-masing proyek berbeda. Proyek statis juga mendapat origin server sendiri agar bisa di-tunnel.
- **Reverse proxy multi-metode:** GET/POST/PUT/PATCH/DELETE/OPTIONS, redirect rewrite, streaming respons, dan WebSocket.
- **Routing ganda:** berdasarkan domain (`toko.polgri.ac.id`), subdomain otomatis (`hris.polgri.my.id`), dan path alias (`/toko`), dengan fallback ke proyek Default.
- **Subdomain otomatis per proyek:** isi field "Subdomain" di dialog proyek, lalu akses via `{subdomain}.{base_domain}`. Gateway otomatis me-route subdomain ke proyek yang sesuai.
- **Sinkronisasi DNS Cloudflare otomatis:** saat mode Named Tunnel aktif dan API token DNS diatur, aplikasi otomatis membuat record DNS CNAME per subdomain proyek.
- **Portal gateway:** halaman hub otomatis saat URL root diakses dan tidak ada proyek yang cocok.
- **Deteksi otomatis proyek** dari folder: `artisan`, `composer.json`, `package.json`, `go.mod`, `manage.py`, `requirements.txt`, `index.html`.
- **QR Code LAN & publik**, port availability checker, dan otomasi Windows Firewall via `netsh`.
- **Token Cloudflare terenkripsi** (Windows DPAPI) di `%APPDATA%\WinHost\config.json`.
- **UI modern** (CustomTkinter) dengan sidebar, kartu statistik, dan manajemen proyek.

---

## Struktur Proyek

```
WahidHostingDomain/
├── bin/                       # cloudflared.exe
├── src/
│   ├── assets/                # Ikon aplikasi (app.ico/app.png)
│   ├── paths.py               # Resolusi path saat jalan sebagai EXE (PyInstaller)
│   ├── config_manager.py      # Konfigurasi + enkripsi token DPAPI
│   ├── cloudflare_dns.py      # Integrasi DNS Cloudflare untuk subdomain otomatis
│   ├── network_manager.py     # Deteksi IP LAN, cek port, Windows Firewall
│   ├── tunnel_manager.py      # Cloudflare Quick/Named Tunnel (mode satu URL)
│   ├── public_tunnel.py       # Satu tunnel publik terpisah untuk tiap proyek
│   ├── static_server.py       # Origin server untuk proyek statis (agar bisa di-tunnel)
│   ├── sites_manager.py       # Data proyek (jenis, port internal, alias, subdomain, default)
│   ├── project_runner.py      # Auto-deteksi + menjalankan/menghentikan proyek
│   ├── gateway_server.py      # Reverse proxy + server statis + WebSocket
│   ├── theme_patterns.py      # Generator 6 corak motif tema (Batik, Grid, Dots, Hexagon, Waves, Polos)
│   └── gui.py                 # Antarmuka desktop CustomTkinter dengan dialog corak tema
├── main.py                    # Entrypoint aplikasi
├── WinHost.spec               # Konfigurasi PyInstaller (EXE)
├── installer.iss              # Skrip Inno Setup (installer Windows)
├── build_installer.bat        # Build EXE + installer 1 klik
├── packaging/                 # Metadata versi EXE
├── test_core.py               # Smoke test engine (detector, proxy, gateway)
├── download_bin.py            # Unduh cloudflared.exe
├── run.bat                    # Launcher 1-click (mode Python)
├── requirements.txt
└── PRD-Wahid-VPS-WinHost.md
```

---

## Cara Menjalankan

Klik dua kali `run.bat`, atau:

```bash
python -m pip install -r requirements.txt
python main.py
```

---

## Distribusi sebagai EXE / Installer

Aplikasi bisa dibungkus menjadi `WinHost.exe` (portable) dan installer Windows 10/11 64-bit.

### Membangun sekali di PC developer

Prasyarat: Python 3.11/3.12 64-bit, koneksi internet, dan Inno Setup 6 (sekali saja):

```bat
winget install --id JRSoftware.InnoSetup -e
```

Lalu jalankan:

```bat
build_installer.bat
```

Hasil build:

| Hasil | Lokasi | Keterangan |
|---|---|---|
| Portable | `dist\WinHost\WinHost.exe` | Bisa dijalankan langsung tanpa instalasi |
| Installer | `build\installer\Wahid-VPS-WinHost-Setup-2.1.0.exe` | Dipasang ke `Program Files\WinHost` |

`build_installer.bat` memasang dependensi, mengunduh `cloudflared.exe` bila belum ada, menjalankan PyInstaller, lalu mengompilasi installer. `cloudflared.exe` ikut dibundel di `_internal\bin`.

Paket 2.1.0 siap distribusi tersedia di `release\`: installer, portable ZIP, panduan, dan checksum SHA256 versi tersebut.

### Perilaku installer

- Default memasang untuk semua pengguna di `Program Files\WinHost` (butuh Administrator) dan menambah izin Windows Firewall untuk port gateway `8000`.
- Jika tidak ada hak Administrator, installer menawarkan **Install for me only** ke `%LOCALAPPDATA%\Programs\WinHost`. Pada mode ini aturan firewall tidak ditambahkan; tambahkan manual atau jalankan aplikasi sebagai Administrator saat memakai port selain 8000.
- Membuat shortcut Start Menu dan Desktop, serta opsi **jalankan otomatis saat login** (cocok untuk PC server).
- Konfigurasi proyek **per pengguna Windows** tetap di `%APPDATA%\WinHost` dan tidak dihapus saat uninstall.
- Runtime proyek seperti **PHP, Node.js, Python, dan Go tidak dibundel** — instal dulu di tiap PC sesuai proyek yang akan dihosting.
- Upgrade cukup jalankan installer versi baru; konfigurasi dan daftar proyek tetap tersimpan.

### Gerbang akses dan favicon website utama

Di tab **Proyek**, klik **Kelola Halaman Utama**. Atur domain utama (misalnya `onebest.my.id`), pilih favicon `.ico`/gambar atau URL gambar, lalu aktifkan **gerbang kata sandi** dan masukkan kata sandi minimal 10 karakter beserta konfirmasi. PIN Admin default `1234` harus diganti sebelum gerbang dapat diaktifkan. Kata sandi gerbang disimpan sebagai hash, sesi akses berlaku 12 jam, dan gerbang memeriksa permintaan di server untuk domain utama tersebut.

Gerbang ini melindungi domain yang diatur pada dialog. Untuk perlindungan identitas dan kebijakan akses yang lebih kuat, aktifkan Cloudflare Access pada hostname utama juga.

### Pemasangan massal (banyak PC)

Installer mendukung mode senyap, misalnya lewat GPO/Intune atau skrip:

```bat
Wahid-VPS-WinHost-Setup-2.1.0.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /TASKS="desktopicon,autostart"
```

Untuk pemasangan per pengguna tanpa Administrator, tambahkan `/CURRENTUSER` dan sesuaikan folder tujuan bila perlu.

### Catatan SmartScreen

Installer belum ditandatangani sertifikat code-signing, jadi Windows SmartScreen bisa menampilkan peringatan pada PC lain. Pilih **More info → Run anyway**, atau tanda tangani installer dengan sertifikat organisasi sebelum didistribusikan luas.

---

## Panduan Penggunaan

1. **Tambah proyek** di halaman **Proyek** → **Tambah Proyek**.
2. Pilih **folder proyek**, lalu klik **Deteksi**.
   - Jenis proyek, perintah jalan, dan port internal terisi otomatis.
   - Contoh: Laravel → `php artisan serve`, Node/Vite → `npm run dev`, Go → `go run .`, Django → `python manage.py runserver`.
   - Perintah start boleh dikosongkan saat menyimpan; aplikasi menyusun perintah otomatis dari jenis proyek dan isi folder.
3. Tentukan **domain** (opsional), **subdomain otomatis** (opsional), dan **alias** (mis. `cbt` → `http://IP:PORT/cbt`).
   - **Subdomain otomatis:** isi nama subdomain (mis. `hris`), maka proyek bisa diakses via `hris.polgri.my.id` (base domain diatur di Pengaturan).
4. Tandai **Default** pada proyek utama. Pada mode satu URL (Named Token), URL publik membuka proyek Default; pada mode per proyek, Default hanya dipakai untuk akses root gateway/LAN.
5. Atur **port gateway**, **mode publik**, **base domain**, dan **API token DNS** di halaman **Pengaturan**, lalu klik **Start Hosting**.
6. Bagikan URL LAN/QR atau URL publik yang muncul di dashboard dan di kartu tiap proyek.

**Menghapus proyek:** tombol merah **Hapus** ada di ujung kanan kartu proyek, dan juga di dalam dialog **Edit**. Yang dihapus hanya konfigurasinya; file proyek di folder tidak disentuh. Jika proyek sedang berjalan, proses dan tunnel publiknya ikut dihentikan.

### Subdomain otomatis per proyek

Fitur ini memungkinkan setiap proyek memiliki subdomain unik di base domain Anda (mis. `polgri.my.id`):

1. **Prasyarat:**
   - Named Tunnel Cloudflare sudah dikonfigurasi dengan wildcard `*.polgri.my.id` → `http://localhost:8000` di Zero Trust Dashboard.
   - Base domain diisi di **Pengaturan** (mis. `polgri.my.id`).
   - API token DNS (Zone:Read + DNS:Edit) diisi di **Pengaturan** untuk sinkronisasi DNS otomatis.

2. **Cara pakai:**
   - Saat menambah/edit proyek, isi field **Subdomain** (mis. `hris`).
   - Klik **Start Hosting** — aplikasi otomatis:
     - Membuat record DNS CNAME `hris.polgri.my.id` → tunnel Cloudflare.
     - Gateway me-route `hris.polgri.my.id` ke proyek yang sesuai.
   - URL publik proyek otomatis tampil di kartu proyek.

3. **Contoh:**
   | Proyek | Subdomain | URL Publik |
   |---|---|---|
   | HRIS Kampus | `hris` | `https://hris.polgri.my.id` |
   | Portal PMB | `pmb` | `https://pmb.polgri.my.id` |
   | Web Prodi | `prodi` | `https://prodi.polgri.my.id` |

### URL publik per proyek

Di **Pengaturan**, opsi **"Buat URL publik terpisah untuk setiap proyek (multi-tunnel)"** aktif secara default untuk mode **Quick Tunnel**:

- Setiap proyek yang `auto_start` dan menyala akan membuat tunnel sendiri; URL-nya tampil di kartu proyek (`Publik: https://...`, klik untuk menyalin). Tunnel mulai disiapkan bersamaan dengan aplikasi dijalankan, jadi URL biasanya muncul dalam 5–15 detik.
- Proyek statis otomatis dijalankan di origin server lokal (port acak) agar punya URL publik sendiri.
- Jika tidak ada URL dalam 45 detik, tunnel ditandai gagal (bukan "menghubungkan" terus-menerus) dan dicoba ulang maksimal 3 kali.
- **Batas layanan gratis:** TryCloudflare membatasi jumlah tunnel bersamaan (praktisnya beberapa proyek sekaligus, bukan tak terbatas). Jika tunnel gagal dengan pesan rate limit, kurangi proyek yang menyala atau gunakan Custom Token.
- **URL berubah setiap Start Hosting** pada Quick Tunnel. Untuk URL tetap, gunakan **Custom Token (Named Tunnel)**: satu hostname dengan path `/alias`, mis. `https://wahid.polgri.ac.id/hrispolgri`.
- DNS di jaringan pengakses bisa butuh hingga ±1 menit saat pertama kali URL baru dibuat; buka ulang setelah satu menit bila sempat gagal.
- Aplikasi tetap harus mengikuti port internal yang diberikan: baca `PORT` dari environment, atau samakan port di kode dengan port internal proyek.

### Catatan per jenis proyek

| Jenis | Prasyarat | Catatan |
|---|---|---|
| PHP native | `php` di PATH | Server bawaan PHP (`php -S`), folder `public/` otomatis dipakai bila ada |
| Laravel | `php` + `vendor/` | `composer install` sekali di folder proyek. Port diatur otomatis lewat `php artisan serve --port`. Jika `public/hot` menunjuk Vite yang tidak aktif, file itu dihapus otomatis saat Start agar memakai aset hasil build |
| Node.js / Vite / Next | Node.js + `npm install` | Vite perlu `server.allowedHosts` untuk host publik. Aset absolut (`/_next/...`) dan link internal Next.js tetap diarahkan ke proyek yang benar lewat alias |
| Python Django | Python + dependensi | Jalankan `migrate` dulu |
| Python Flask | Python + dependensi | Port di `app.py` harus sama dengan port internal, atau baca `PORT` dari env |
| Python FastAPI | Python + `uvicorn` | Module `main:app` dideteksi otomatis |
| Go | Go toolchain | `go run .`. Jika kode memakai `os.Getenv("PORT")` port dialokasikan otomatis; jika hardcoded (`:8080`, `r.Run(":9090")`) port itu yang dipakai |
| Proxy | Aplikasi sudah jalan sendiri | Isi port internal aplikasi; aplikasi tidak di-auto-start |

Akses lewat alias (`/nama-proyek/`) juga mengarahkan aset absolut (`/build/...`, `/storage/...`, `/_next/...`) kembali ke proyek asal berdasarkan header `Referer`. Untuk aplikasi berat, URL publik per proyek tetap lebih andal karena aset dimuat langsung dari port proyek.

Proyek statis (HTML/CSS/JS) tidak butuh runtime. Saat hosting menyala, proyek statis dilayani origin server lokal agar tetap bisa diakses lewat gateway dan mendapat URL publiknya sendiri.

---

## Pengujian

```bash
python -m py_compile main.py src/*.py
python test_core.py
```

`test_core.py` menguji enkripsi token, deteksi proyek, proxy GET/POST, rewrite redirect, proteksi directory traversal, origin server statis (SPA fallback + no-store), dan port check.
