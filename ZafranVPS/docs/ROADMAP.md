# Roadmap Zafran VPS

## Baseline 0.2

- Linux-native Python/Tkinter desktop dan mode headless.
- XDG config, instance lock, detector dasar, editor proyek, theme toggle, startup preference.
- Process group lifecycle, bounded threaded HTTP gateway, static origin, redirect rewriting, WebSocket proxy.
- Root project hub, LAN/QR, named Quick Tunnel gateway, Quick Tunnel per proyek, log/status, limited process restart.
- Ubuntu install launcher dan systemd user service helper.
- Publikasi subdomain Cloudflare: pemeriksaan konflik DNS, pembuatan CNAME proxied, dan pembaruan ingress remotely-managed Tunnel dengan mempertahankan rule lain.
- Secret Service opsional untuk token; simulasi unit test Cloudflare dan validasi UUID Tunnel.
- Headless tanpa dependensi Tkinter wajib, status JSON read-only, dan pemulihan proyek auto-start dengan batas percobaan.

Pengujian dasar sudah lulus pada lingkungan development saat ini. Native Ubuntu belum diverifikasi.

## P0 yang masih harus selesai sebelum rilis luas

- Request body chunked saat ini ditolak; implementasikan streaming chunked request atau dokumentasikan batasnya secara tegas.
- Uji health-check berbasis HTTP (saat ini listener TCP), recovery process group, race start/stop, dan persistensi proses headless.
- Tambah retry/backoff terbatas untuk tunnel yang gagal, serta status per proyek yang menandai tunnel offline.
- Uji Secret Service/libsecret native Ubuntu; jika tidak tersedia, token tetap diminta tiap sesi dan hanya token Tunnel ditulis sementara ke file `0600`.
- Tambah test autentikasi jika fitur kunci/admin ditambahkan; saat ini belum ada panel admin web jarak jauh.
- Tambah uji keamanan khusus symlink static origin, request/response oversized, host header, cookie rewrite, dan loop WebSocket.
- Audit installer systemd, UFW, konfigurasi korup, migrasi versi, dan multi-user Ubuntu.
- Uji end-to-end pada Ubuntu Desktop dan Server sebelum menyatakan dukungan native.

## P1

- Installer `.deb` dan/atau AppImage; upgrade/migrasi/backup.
- Dashboard web status read-only yang lebih lengkap atau UI CLI untuk mengelola server headless (endpoint JSON saat ini hanya ringkasan status).
- Secret store, diagnostic bundle, banyak hostname named tunnel.
- Health checks HTTP, monitor RAM/CPU, dan project profiles.

## Kriteria dukungan Ubuntu

Uji pada Ubuntu Desktop LTS dan Ubuntu Server LTS, termasuk Wayland/X11, user tanpa root, direktori dengan spasi/Unicode, restart service, sleep/network reconnect, dan runtime executable yang tidak tersedia.
