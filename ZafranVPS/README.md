# Zafran VPS

Aplikasi desktop native Linux untuk menjalankan beberapa proyek web dari satu komputer Ubuntu. Zafran mengelola proses proyek, gateway lokal, akses LAN, dan Cloudflare Tunnel. Nama folder proyek: **ZafranVPS**.

> Status: baseline pengembangan 0.2.0. Alur publikasi Cloudflare dan tes API tiruan sudah ditambahkan; Ubuntu native belum diuji. Belum direkomendasikan untuk hosting produksi atau mengekspos aplikasi sensitif ke internet.

## Fitur awal

- GUI Python/Tkinter; mode headless tersedia melalui `--headless`.
- Mode headless otomatis memulihkan proyek auto-start yang berhenti dengan batas tiga percobaan; endpoint status read-only tersedia di `/__zafran/api/status`.
- Proyek statis dan command proyek yang dapat dikonfigurasi; auto-deteksi dasar untuk Laravel, PHP, Node/Vite/Next, Django, Python, Go, dan proxy.
- Gateway dengan routing hostname/alias, root hub, proxy HTTP, WebSocket, redirect rewrite, dan batas request dasar.
- Status proses, log, start/stop, restart terbatas, serta penghentian process group yang dibuat Zafran.
- Akses LAN opsional; default gateway hanya bind ke `127.0.0.1`.
- QR code untuk akses LAN.
- Quick Tunnel gateway dan tunnel terpisah per proyek, termasuk static origin, jika `cloudflared` tersedia di PATH.
- Named Tunnel dengan token yang dimasukkan saat dijalankan; token hanya ditulis sementara ke file permission `0600` untuk cloudflared.
- Tombol **Buat Subdomain CF** untuk memeriksa/membuat CNAME proxied dan mengatur ingress remotely-managed Tunnel per proyek; hostname default memakai alias/nama proyek.
- Pilihan tema gelap/terang, konfigurasi startup, port gateway dengan auto-fallback, dan file-lock single-instance.
- Data pengguna mengikuti XDG: `~/.config/zafran-vps/`.
- Tidak memakai Wine dan tidak memakai API Windows.

## Ubuntu

Instalasi sekaligus menjalankan aplikasi:

```bash
cd ZafranVPS
bash install.sh
```

Installer mungkin meminta kata sandi Ubuntu untuk memasang paket sistem. Mode `--headless` hanya memasang kebutuhan Python/venv dan tidak membutuhkan Tkinter. Untuk langsung menjalankan mode server tanpa GUI:

```bash
bash install.sh --headless
```

Setelah instalasi, aplikasi juga dapat dijalankan lagi dengan `bash run.sh` atau `python3 zafran-vps.py`.

Mode server tanpa desktop:

```bash
python -m zafran_vps --headless
```

Saat gateway aktif, status JSON read-only dapat dibaca dari `http://127.0.0.1:8000/__zafran/api/status` (gunakan port gateway yang sedang dikonfigurasi). Respons hanya berisi nama, jenis, dan status proyek aktif. Endpoint ini tidak menyediakan kontrol start/stop proyek.

Untuk membuat unit **systemd user** (tanpa memasang service sistem/root), jalankan `bash scripts/install-user-service.sh`, kemudian ikuti perintah `systemctl --user` yang dicetak script. Aktifkan lingering dengan `loginctl enable-linger "$USER"` hanya jika memang ingin service tetap hidup setelah logout. Ini service pada level akun pengguna; belum menjadi system service administrator.

Opsional: instal Cloudflare Tunnel dari paket/repository Cloudflare resmi sehingga perintah `cloudflared` tersedia di PATH. Zafran tidak mengunduh executable secara diam-diam.

### Cloudflare dan subdomain otomatis

Siapkan dahulu zone domain aktif dan **remotely-managed Tunnel** di dashboard Cloudflare. Saat tombol **Buat Subdomain CF** digunakan, masukkan Account ID, Zone ID, nama zone, UUID Tunnel, API token, dan Tunnel token. Token API perlu izin **DNS Write** pada zone tersebut dan **Cloudflare Tunnel Write** pada account. Batasi token ke zone/account yang diperlukan.

Zafran membuat hostname dari alias (atau nama proyek) seperti `my-app.example.com`, membuat CNAME proxied menuju `<TUNNEL-UUID>.cfargotunnel.com`, lalu menambahkan aturan ingress untuk origin lokal proyek. Isi kolom domain proyek jika ingin memakai subdomain tertentu di zone yang sama. DNS yang sudah ada dengan isi berbeda tidak akan ditimpa; perbaiki konflik secara manual. Aturan ingress Tunnel lain dan catch-all dipertahankan. Sebelum menerapkan perubahan, aplikasi menampilkan daftar hostname untuk ditinjau.

API token dan Tunnel token tidak disimpan di file konfigurasi. Bila Linux Secret Service dan `secret-tool` tersedia, keduanya dapat disimpan di Secret Service; jika tidak, token diminta lagi saat diperlukan. Token Tunnel sementara diberikan ke `cloudflared` melalui file permission `0600`.

Prasyarat token-file di named mode adalah cloudflared **2025.4.0 atau lebih baru**. Membuat DNS/ingress tidak membuat Tunnel dari nol: Tunnel harus sudah ada dan tokennya harus cocok. Jika API berhasil tetapi proses `cloudflared` gagal mulai, hostname dan ingress sudah tersimpan di Cloudflare; jalankan kembali Named Tunnel setelah memperbaiki penyebabnya.

## Penggunaan

Tambahkan proyek dari GUI. Periksa perintah yang terdeteksi dan sesuaikan port yang benar-benar dipakai aplikasi. Untuk website statis, pilih folder yang berisi `index.html`. Tombol **Akses LAN** mengubah bind gateway ke semua interface; firewall Ubuntu tetap perlu dikonfigurasi oleh administrator secara sadar.

Konfigurasi dan daftar proyek berada di `~/.config/zafran-vps/`. Log sesi ditampilkan di GUI/terminal. Folder proyek tidak disalin, dipindah, ataupun dihapus.

## Batasan baseline

- HTTP saja di gateway lokal; TLS eksternal disediakan oleh Cloudflare Tunnel. Jangan kirim kredensial sensitif melalui LAN HTTP.
- Cloudflare Quick Tunnel menghasilkan URL sementara dan mungkin membatasi jumlah tunnel.
- Named Tunnel perlu dibuat terlebih dahulu di Cloudflare. Fitur publikasi mengatur CNAME dan ingress untuk port origin proyek; konfigurasi Tunnel yang sudah ada di luar rule Zafran dipertahankan.
- Tidak ada database manager, autentikasi aplikasi, TLS lokal, installer `.deb`/AppImage, atau pemasangan service systemd otomatis.
- Command start diparse sebagai argumen executable (`shlex`), bukan shell script; command kompleks dapat perlu dibungkus script executable sendiri.
- Mode LAN membuka service ke jaringan yang terhubung. Atur firewall UFW secara manual sesuai kebijakan jaringan.
- Pengujian saat ini belum dijalankan pada Ubuntu; UI, desktop integration, systemd, dan versi `cloudflared` harus diverifikasi native sebelum release.

## Pengembangan

```bash
python -m unittest discover -s tests -v
```

Lihat [docs/ROADMAP.md](docs/ROADMAP.md) untuk rencana lanjutan.
