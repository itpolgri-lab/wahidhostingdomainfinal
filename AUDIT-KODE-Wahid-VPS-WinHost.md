# Audit kode — Wahid VPS WinHost

**Tanggal pemeriksaan:** 14 Desember 2026  
**Cakupan:** pembacaan modul utama, konfigurasi, gateway, runner, tunnel, static server, dan platform adapter. Audit ini bukan penetration test atau jaminan bebas bug.

## Ringkasan

Smoke test yang tersedia lulus, begitu pula `python -m compileall -q main.py src`. Meski demikian, pemeriksaan statis menemukan beberapa masalah keamanan dan keandalan yang perlu dibereskan sebelum aplikasi dipakai untuk mengekspos service melalui LAN atau internet.

## Temuan prioritas

### P0 — Lock proyek hanya mengubah tampilan hub, tidak membatasi akses langsung

`is_locked` dipakai untuk menampilkan tombol PIN di hub. Namun routing proyek tetap dilakukan di `_resolve_site()` berdasarkan domain/alias tanpa pemeriksaan status lock atau autentikasi. Pengguna yang tahu URL proyek dapat langsung membuka `/{alias}/` atau hostname.

**Dampak:** fitur “terkunci” memberi rasa aman palsu; proyek dapat diakses tanpa PIN melalui LAN/tunnel.  
**Lokasi:** [gateway_server.py](/C:/Koding/WahidHostingDomain/src/gateway_server.py:106), [gateway_server.py](/C:/Koding/WahidHostingDomain/src/gateway_server.py:216), [gateway_server.py](/C:/Koding/WahidHostingDomain/src/gateway_server.py:598).  
**Perbaikan:** enforce auth pada setiap request route locked, termasuk aset/WebSocket, atau ubah nama fitur menjadi sekadar sembunyikan link dan hapus klaim proteksi.

### P0 — PIN admin default universal `1234`, tanpa throttling login

Default disetel di konfigurasi, form UI, endpoint login, serta fallback saat nilai kosong. Endpoint menerima percobaan PIN berulang dan tidak mencatat/menahan brute force.

**Dampak:** admin panel dapat ditebak, terutama jika gateway diteruskan melalui tunnel publik.  
**Lokasi:** [config_manager.py](/C:/Koding/WahidHostingDomain/src/config_manager.py:98), [gateway_server.py](/C:/Koding/WahidHostingDomain/src/gateway_server.py:1061), [gateway_server.py](/C:/Koding/WahidHostingDomain/src/gateway_server.py:1139), [gui.py](/C:/Koding/WahidHostingDomain/src/gui.py:2940).  
**Perbaikan:** tidak ada PIN default; wizard wajib membuat kredensial kuat; rate limit/lockout bertahap; bind/restrict admin; CSRF/origin defense; audit login.

### P0 — HTML hub merender input pengguna tanpa escaping konsisten

Nama proyek, domain, alias, PIN, judul/subjudul hub, dan beberapa nilai lain disisipkan langsung ke HTML/inline JavaScript. Nilai `hub_admin_pin` di form admin di-escape, tetapi pola itu tidak diterapkan konsisten pada semua konteks.

**Dampak:** stored/reflected XSS melalui konfigurasi proyek, yang dapat berjalan di browser pengunjung hub/admin. Jika hub dapat dicapai lewat tunnel, dampak meluas ke pengguna internet.  
**Lokasi:** [gateway_server.py](/C:/Koding/WahidHostingDomain/src/gateway_server.py:582), [gateway_server.py](/C:/Koding/WahidHostingDomain/src/gateway_server.py:618), [gateway_server.py](/C:/Koding/WahidHostingDomain/src/gateway_server.py:754).  
**Perbaikan:** template engine atau encoding khusus HTML-text, attribute, URL, dan JavaScript; jangan memasukkan data ke inline JS; tambahkan regression test payload XSS.

### P0 — Start/stop WinHost membunuh semua `cloudflared.exe`

Worker start dan stop menjalankan `taskkill /F /IM cloudflared.exe`, tanpa membedakan proses milik WinHost dan tunnel pengguna lain.

**Dampak:** aplikasi dapat memutus tunnel Cloudflare lain yang sedang dipakai di komputer.  
**Lokasi:** [gui.py](/C:/Koding/WahidHostingDomain/src/gui.py:1771), [gui.py](/C:/Koding/WahidHostingDomain/src/gui.py:1883).  
**Perbaikan:** simpan Popen/PID setiap proses yang dibuat WinHost dan hentikan hanya process tree tersebut. Hindari pembersihan global berdasarkan nama executable.

### P1 — Fallback secret DPAPI berupa Base64 bukan enkripsi

Jika DPAPI gagal, konfigurasi token disimpan sebagai `B64:`; Base64 dapat dibalik tanpa kunci. Adapter Linux memakai XOR dengan kunci yang dibentuk dari data mesin; itu bukan penyimpanan secret kriptografis yang layak.

**Dampak:** token dapat diambil dari file konfigurasi jika fallback terjadi atau file dapat dibaca pihak lain.  
**Lokasi:** [config_manager.py](/C:/Koding/WahidHostingDomain/src/config_manager.py:14), [config_manager.py](/C:/Koding/WahidHostingDomain/src/config_manager.py:40), [windows.py](/C:/Koding/WahidHostingDomain/src/platform_adapters/windows.py:54), [linux.py](/C:/Koding/WahidHostingDomain/src/platform_adapters/linux.py:55).  
**Perbaikan:** gunakan secure store OS; kegagalan harus menolak penyimpanan token atau meminta pengguna memakai mode tanpa token. Jangan fallback ke encoding atau cipher buatan sendiri.

### P1 — Jalur static origin belum membatasi symlink ke root

Gateway static memakai `resolve()` dan `commonpath`, tetapi `_StaticHandler` pada server origin menggunakan `SimpleHTTPRequestHandler` langsung dengan `directory=root`. Handler standar mengikuti symlink yang berada di dalam folder.

**Dampak:** proyek static yang memiliki symlink dapat mengekspos file di luar root melalui tunnel.  
**Lokasi:** [static_server.py](/C:/Koding/WahidHostingDomain/src/static_server.py:8), [static_server.py](/C:/Koding/WahidHostingDomain/src/static_server.py:46).  
**Perbaikan:** override resolusi file dan validasi `resolve()` berada di bawah root untuk setiap request; uji symlink traversal di Windows.

### P1 — Respons proxy tanpa `Content-Length` dibaca seluruhnya ke RAM

Jika upstream tidak memberi content length, `_proxy_http()` memanggil `response.read()` sebelum mengirim body.

**Dampak:** respons besar atau streaming dapat menambah penggunaan memori tanpa batas dan memperlambat/menggantung client.  
**Lokasi:** [gateway_server.py](/C:/Koding/WahidHostingDomain/src/gateway_server.py:391).  
**Perbaikan:** stream bertahap dan gunakan framing HTTP yang valid (chunked atau close-delimited) dengan timeout/batas ukuran.

### P1 — Proses WinHost lain dihentikan dengan pencocokan nama/command line yang longgar

`_terminate_other_winhost_instances()` mematikan semua proses bernama `winhost.exe` dan proses Python yang command line-nya cocok sebagian. Ini berjalan saat pengguna memilih recovery.

**Dampak:** proses lain yang kebetulan bernama sama atau command-line mirip dapat dihentikan.  
**Lokasi:** [main.py](/C:/Koding/WahidHostingDomain/main.py:67), [main.py](/C:/Koding/WahidHostingDomain/main.py:124).  
**Perbaikan:** identifikasi instance melalui mutex + metadata PID/executable/path yang dibuat WinHost; konfirmasi dengan detail lengkap; jangan kill berdasarkan nama umum.

### P1 — Validasi alias/domain dan duplikasi routing belum kuat

`_clean_domain()` membersihkan protokol/path, tetapi tidak memvalidasi hostname secara menyeluruh; alias di-slugify, dan tidak terlihat validasi uniqueness di CRUD manager. `_resolve_site()` mengembalikan match pertama.

**Dampak:** typo, domain/alias bentrok, atau format berbahaya dapat memetakan request ke proyek yang salah/hasil tidak konsisten.  
**Lokasi:** [sites_manager.py](/C:/Koding/WahidHostingDomain/src/sites_manager.py:341), [sites_manager.py](/C:/Koding/WahidHostingDomain/src/sites_manager.py:358), [gateway_server.py](/C:/Koding/WahidHostingDomain/src/gateway_server.py:216).  
**Perbaikan:** validasi format, normalisasi case/IDNA, uniqueness constraint, dan route precedence eksplisit.

### P2 — Platform adapter belum tampak terintegrasi end-to-end

Adapter Windows/Linux/macOS tersedia, tetapi entrypoint dan sejumlah modul masih memakai `ctypes`, `os.startfile`, `%APPDATA%`, `taskkill`, serta asumsi Windows secara langsung. Hasil test adapter di Windows membuktikan fungsi kontrak tertentu, bukan bahwa produk berjalan penuh di Linux/macOS.

**Dampak:** dokumen Linux/Mac dapat memberi ekspektasi dukungan yang belum dibuktikan oleh aplikasi end-to-end.  
**Lokasi:** [main.py](/C:/Koding/WahidHostingDomain/main.py:1), [gui.py](/C:/Koding/WahidHostingDomain/src/gui.py:1597), [gui.py](/C:/Koding/WahidHostingDomain/src/gui.py:1771), [config_manager.py](/C:/Koding/WahidHostingDomain/src/config_manager.py:101).  
**Perbaikan:** gunakan adapter secara konsisten, lalu jalankan build dan acceptance suite native di setiap OS; sampai itu selesai, dokumentasikan Windows sebagai platform didukung.

### P2 — Reuse HTTP server menerima metode static yang tidak sesuai

Gateway meneruskan setiap method ke `_serve_static()` untuk proyek static, sementara handler mengirim file tanpa membatasi ke GET/HEAD.

**Dampak:** POST/PUT/DELETE ke static route berpotensi mendapat respons file yang tidak sesuai semantik dan membingungkan klien/cache.  
**Lokasi:** [gateway_server.py](/C:/Koding/WahidHostingDomain/src/gateway_server.py:166), [gateway_server.py](/C:/Koding/WahidHostingDomain/src/gateway_server.py:262).  
**Perbaikan:** allowlist GET/HEAD, balas 405 untuk method lain.

## Catatan audit tambahan

- `ThreadingMixIn`/`ThreadingHTTPServer` melayani request dengan thread; perlu batas koneksi/backpressure untuk mencegah kehabisan resource.
- Body chunked client dibaca ke memory penuh sebelum diteruskan; perlu streaming dan batas ukuran.
- Login PIN dibandingkan dengan constant-time compare, tetapi itu tidak menggantikan rate limiting, CSRF, atau kredensial kuat.
- Bind gateway/firewall harus ditinjau sebagai keputusan eksposur jaringan dan dibuat opt-in dengan informasi yang jelas.
- README/PRD yang ada menyatakan klaim kualitas/kapasitas tertentu; angka seperti overhead RAM dan status “production ready” perlu pengukuran ulang pada build release.
- `run_gateway.py` berisi perubahan site khusus dengan ID/path/port yang tertanam. Skrip tersebut berisiko memodifikasi data pengguna secara tak terduga jika dipakai sebagai utilitas umum.

## Pemeriksaan yang dijalankan

- `python -m compileall -q main.py src` — lulus.
- `python test_core.py` — seluruh smoke test yang disediakan lulus.
- `python test_platform_adapters.py` — seluruh pemeriksaan adapter yang tersedia lulus di host Windows ini; ini bukan pengujian native Linux/macOS.

Perintah compile awal memakai wildcard PowerShell yang tidak diterima oleh `py_compile`; kemudian diganti dengan `compileall` dan berhasil. Tidak dilakukan pengujian manual UI, uji beban, atau penetration test.
