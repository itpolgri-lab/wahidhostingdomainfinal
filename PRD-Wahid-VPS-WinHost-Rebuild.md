# PRD — Wahid VPS WinHost

**Dokumen:** Spesifikasi pembangunan ulang dan pengembangan produk  
**Versi PRD:** 1.0  
**Tanggal:** 14 Desember 2026  
**Produk saat ini:** Wahid VPS WinHost 2.x  
**Platform baseline:** Windows 10/11 x64  
**Status:** Draft siap ditinjau untuk perencanaan implementasi

---

## 1. Ringkasan produk

Wahid VPS WinHost adalah aplikasi desktop untuk mengelola beberapa aplikasi web dari satu komputer Windows. Pengguna memilih folder proyek, menjalankan runtime yang tersedia, dan mengakses aplikasi melalui satu gateway lokal. Gateway menyediakan routing berdasarkan hostname dan alias path. Pengguna dapat membagikan akses melalui LAN/QR code atau membuat tunnel Cloudflare.

Produk ini mengorkestrasi proses lokal. Ia bukan penyedia cloud hosting dan tidak menggantikan pengelolaan database, backup, keamanan aplikasi, atau kapasitas server. Runtime dan kebutuhan setiap proyek tetap harus dipasang serta dikelola pengguna.

### Nilai utama

- Memusatkan kontrol start/stop dan status banyak proyek.
- Mengurangi konfigurasi manual port, gateway, dan tunnel.
- Memberi akses LAN dan publik dari satu antarmuka.
- Membantu pengguna menguji atau mendemokan aplikasi dari PC yang berada di balik NAT.

## 2. Masalah dan peluang

Developer, staf IT, pengajar, dan tim kecil kerap perlu menjalankan beberapa aplikasi pada satu PC. Setiap proyek dapat memakai runtime dan port berbeda. Akses dari perangkat lain di jaringan lokal atau internet menambah konfigurasi firewall, reverse proxy, DNS, dan tunneling. WinHost menyatukan alur tersebut dalam aplikasi desktop dengan konfigurasi proyek yang tersimpan.

Peluang pengembangan paling besar adalah membuat perilaku start/stop dapat diprediksi, memberi informasi kesehatan yang jelas, dan menutup celah keamanan sebelum pengguna mempublikasikan aplikasi melalui jaringan atau tunnel.

## 3. Sasaran produk

1. Pengguna dapat menambah proyek dari folder yang sudah ada, meninjau hasil deteksi, lalu menyimpan konfigurasi yang dapat diedit.
2. Pengguna dapat menjalankan dan menghentikan satu atau banyak proyek tanpa mematikan proses aplikasi lain.
3. Semua proyek yang aktif dapat dijangkau lewat gateway, alias/domain, dan opsi tunnel yang dipilih.
4. Aplikasi menampilkan status, URL, log, serta alasan kegagalan yang dapat ditindaklanjuti.
5. Konfigurasi dan kredensial disimpan sesuai prinsip keamanan platform.
6. Aplikasi pulih secara aman dari restart, port konflik, dan proses yang berhenti.
7. Rilis memiliki jalur upgrade, uninstall, backup konfigurasi, dan migrasi data yang jelas.

## 4. Bukan sasaran

- Menjadi layanan hosting multi-tenant atau control plane jarak jauh.
- Menjalankan database, runtime, atau dependency installer proyek secara otomatis tanpa persetujuan pengguna.
- Menjamin uptime produksi, high availability, backup data proyek, atau proteksi DDoS aplikasi.
- Menggantikan Docker, Kubernetes, Nginx, Apache, atau panel VPS untuk deployment produksi.
- Mengubah router atau membuka port pada jaringan kampus/kantor.
- Menganggap tunnel sementara sebagai hosting produksi dengan SLA.

## 5. Pengguna dan skenario

| Persona | Kebutuhan | Skenario utama |
|---|---|---|
| Developer individu | Menjalankan beberapa stack lokal | Tambah folder Laravel, Node, Python, Go, atau static; start gateway dan proyek |
| Pengajar/penguji | Membagikan demo sementara | Membuat Quick Tunnel, menyalin URL, lalu menghentikannya setelah demo |
| Staf IT kampus/kantor | Menampilkan beberapa portal dari satu PC | Mengatur hostname/domain, alias LAN, akses hub, dan auto-start |
| Operator komputer lab | Menyiapkan aplikasi dengan kemampuan teknis terbatas | Memakai deteksi proyek, pesan prasyarat, QR code, dan log diagnostik |

### Alur utama

1. Pengguna membuka WinHost dan melihat status gateway, proyek, tunnel, port, serta prasyarat runtime.
2. Pengguna memilih **Tambah Proyek**, memilih folder, lalu menjalankan deteksi.
3. WinHost menampilkan jenis proyek, perintah start, port, folder root, alias, hostname, serta peringatan yang ditemukan.
4. Pengguna menguji atau mengedit perintah dan menyimpan proyek.
5. Pengguna memilih mode akses dan menekan **Start Hosting** atau memulai proyek tertentu.
6. WinHost memulai proses, menunggu health check, mengaktifkan gateway/tunnel, lalu menampilkan status dan URL.
7. Pengguna membuka URL lokal, memindai QR code, atau membagikan URL publik.
8. Saat berhenti, WinHost hanya menghentikan proses yang dibuat/dikelolanya dan membersihkan sumber daya miliknya.

## 6. Ruang lingkup fitur

### P0 — wajib untuk pembangunan ulang

- Dashboard status dan aksi start/stop.
- CRUD proyek, pencarian/filter, enable/disable, default project.
- Deteksi proyek dan editor konfigurasi start command.
- Manajer proses dengan identitas proses dan penghentian process tree yang aman.
- Alokasi port dengan validasi serta penanganan konflik.
- Gateway HTTP reverse proxy dengan hostname dan alias path.
- Hosting file statis dengan batas root yang aman.
- Akses LAN yang opt-in, alamat yang benar, dan QR code.
- Tunnel Cloudflare Quick Tunnel dan named tunnel, dikelola hanya oleh instance WinHost.
- Log terpadu, health check, status per layanan, dan diagnosa yang dapat disalin.
- Simpan konfigurasi dengan validasi skema dan migrasi versi.
- Pengamanan admin/hub sebelum kontrol tersebut diekspos melalui LAN atau tunnel.
- Installer, upgrade, uninstall, dan dokumentasi keterbatasan.

### P1 — pengembangan penting

- Auto-restart dengan batas percobaan, cooldown, dan backoff.
- Log proyek yang dapat difilter, diekspor, dan dibatasi ukurannya.
- Backup/pemulihan konfigurasi dan ekspor/impor proyek.
- Dukungan proxy WebSocket yang teruji.
- Pengaturan portal hub, logo, tema, serta visibilitas proyek.
- Pemeriksaan kapasitas, pemakaian RAM/CPU per proses, dan peringatan sumber daya.
- Akses named tunnel ke banyak hostname melalui satu gateway.
- Pemetaan profil/lingkungan start command tanpa menyimpan rahasia dalam command line.

### P2 — eksplorasi setelah baseline stabil

- Paket Linux/macOS melalui adapter yang benar-benar diintegrasikan dan diuji.
- Integrasi service/boot di platform yang relevan.
- Auth aplikasi opsional atau integrasi Cloudflare Access; tidak menggantikan auth aplikasi.
- Template proyek, plugin detector, dan integrasi CI untuk release.

## 7. Kebutuhan fungsional

### FR-01 — Pengelolaan proyek

- Proyek memiliki ID stabil, nama, folder root, jenis, command, port, hostname/domain, alias path, enabled, auto-start, default, SPA fallback, dan metadata.
- Pengguna dapat menambah, melihat, mengubah, menduplikasi, enable/disable, dan menghapus konfigurasi proyek.
- Hapus konfigurasi tidak menghapus folder proyek. Konfirmasi menjelaskan dampaknya dan proses terkait dihentikan bila perlu.
- Validasi mencegah alias kosong/duplikat, domain bentrok, path tidak valid, port tidak sah, dan lebih dari satu default aktif.
- Perubahan konfigurasi disimpan secara atomik dan menghasilkan pesan jika gagal.

### FR-02 — Deteksi dan konfigurasi start

- Detector mengenali static HTML, PHP native, Laravel, Node.js (scripts), Django, Flask, FastAPI/Uvicorn, Go, dan proxy eksternal.
- Detector menunjukkan bukti yang dipakai (misalnya `artisan`, `package.json`, `manage.py`) dan confidence; hasil tidak langsung dieksekusi tanpa review pengguna.
- Command dapat diedit. Placeholder port/host dijelaskan. WinHost memeriksa executable dan dependency yang dibutuhkan.
- Command dijalankan dengan argumen yang aman dan working directory yang eksplisit; penggunaan shell hanya jika diperlukan dan ditampilkan sebagai opsi berisiko.
- Log stdout/stderr dibaca tanpa memblokir UI, dipotong/dibatasi, dan dipisahkan menurut proyek.

### FR-03 — Siklus hidup proses

- Status minimal: stopped, starting, healthy, degraded, stopping, failed, unknown/external.
- Start memiliki timeout yang dapat dikonfigurasi dan health check port/HTTP yang dipilih.
- Stop menghentikan hanya PID/process tree yang dimiliki sesi WinHost. Proses eksternal yang kebetulan memakai nama sama tidak boleh dihentikan.
- Saat aplikasi crash/restart, stale PID diverifikasi terhadap executable, command line, waktu mulai, dan direktori kerja sebelum tindakan.
- Restart otomatis memiliki batas percobaan dan jeda bertambah; penghentian manual menonaktifkan restart sampai pengguna memulai kembali.
- Perubahan port aktual disimpan dan ditampilkan, tidak disembunyikan dari pengguna.

### FR-04 — Port dan gateway

- Gateway bind ke loopback secara default; bind ke semua antarmuka hanya setelah pengguna memilih akses LAN/publik dan melihat konsekuensinya.
- Pemeriksaan port memakai bind/operasi socket yang mengurangi race, lalu menangani kegagalan bind sebagai kondisi otoritatif.
- Hostname dinormalisasi dan dipetakan ke proyek yang cocok; alias paling spesifik menang dan konflik ditolak saat simpan.
- Jika tidak ada route, gateway menampilkan hub atau 404 sesuai pengaturan.
- Proxy mempertahankan method, query, header yang diizinkan, body streaming, status, dan header respons dengan batas ukuran/timeouts.
- Header hop-by-hop dikelola sesuai protokol; `X-Forwarded-*` dibuat dengan aturan tepercaya dan tidak membiarkan input klien diperlakukan sebagai sumber tepercaya.
- WebSocket mendukung upgrade dan relay dua arah dengan timeout, cleanup, dan batas koneksi.
- URL redirect dan cookie/path aplikasi ditulis ulang hanya jika aturan routing mengharuskannya; perilaku tercatat dan dapat diuji.
- Endpoint administratif tidak boleh ikut diteruskan sebagai route aplikasi tanpa kebijakan yang jelas.

### FR-05 — Proyek statis

- Hanya GET dan HEAD diizinkan secara default; method lain memberi 405.
- Semua path setelah decode dinormalisasi, symlink diperiksa, dan file harus tetap berada di dalam root proyek.
- SPA fallback hanya berlaku untuk route yang bukan file yang ada.
- Ukuran file dapat di-stream; MIME type, cache policy, dan error status sesuai.
- Server origin statis terikat ke loopback dan hanya dibuka selama dibutuhkan.

### FR-06 — Akses LAN dan QR

- Pengguna dapat melihat alamat LAN yang aktif beserta adapter/interface sumber; alamat VPN/loopback tidak dipilih tanpa konteks.
- QR code mengikuti URL yang dapat dijangkau dari perangkat klien dan diperbarui saat IP/port berubah.
- Pembukaan firewall bersifat eksplisit, least privilege, diberi nama khusus produk, dan memiliki fungsi remove/cleanup.
- Jika firewall memerlukan elevasi, tampilkan alasan serta instruksi; aplikasi tidak boleh mengubah aturan diam-diam.

### FR-07 — Tunnel

- Mode: LAN only, Quick Tunnel, Named Tunnel.
- Token disimpan lewat secure storage OS (Windows DPAPI; Keychain macOS; secret service/keyring Linux bila ditargetkan); kegagalan enkripsi harus menggagalkan penyimpanan rahasia secara aman, bukan fallback ke Base64.
- Satu proses cloudflared yang dikelola WinHost dapat melayani banyak route bila konfigurasi mendukung; bila multi-process diperlukan, setiap PID dicatat dan dihentikan spesifik.
- URL ditandai sementara/permanen sesuai mode; status connecting, online, retrying, error, offline diperbarui dari health/status process.
- Retry dibatasi dan memberi alasan. Kuota layanan eksternal, konektivitas, dan batas tunnel ditampilkan sebagai kondisi eksternal.
- Start/stop WinHost tidak boleh menghentikan tunnel cloudflared pengguna lain.

### FR-08 — Hub/admin dan keamanan

- Hub hanya menampilkan data yang memang dipilih pengguna.
- Flag terkunci harus diberlakukan oleh gateway untuk akses route proyek; menyembunyikan tombol bukan kontrol akses.
- Admin memakai kredensial unik yang tidak memiliki default publik, hash PIN/password yang sesuai, sesi acak, kedaluwarsa, logout, dan proteksi brute force.
- Admin endpoint memeriksa autentikasi, metode HTTP, token CSRF/origin, ukuran body, dan rate limit.
- Cookie memakai HttpOnly, SameSite, dan Secure ketika HTTPS tersedia; HTTP lokal memiliki kebijakan eksplisit.
- HTML/JS escaping diterapkan sesuai konteks untuk semua nama, domain, teks, logo, alias, dan PIN.
- Portal admin tidak dibuka publik secara default dan dapat dibatasi ke localhost/LAN atau Cloudflare Access.
- Audit trail mencatat perubahan pengaturan tanpa merekam token atau rahasia.

### FR-09 — Log, diagnosa, dan konfigurasi

- Log mempunyai waktu, severity, sumber, site ID, session ID, dan pesan.
- Log disimpan bergilir dengan batas jumlah/ukuran dan tombol buka folder/ekspor.
- Konfigurasi JSON memiliki versi skema, validasi tipe/rentang, penulisan atomik, backup sebelum migrasi, dan pesan pemulihan.
- Aplikasi tidak menimpa file konfigurasi korup tanpa membuat salinan pemulihan.
- Tombol diagnosa menampilkan versi WinHost/runtime, port, binding, status tunnel, dan daftar dependency yang tidak ditemukan; rahasia disamarkan.

## 8. Kebutuhan non-fungsional

| Area | Target awal |
|---|---|
| OS baseline | Windows 10 22H2 x64 dan Windows 11 x64; versi OS yang didukung ditinjau tiap release |
| Respons UI | Aksi UI tidak menunggu proses jaringan atau proses proyek; update UI hanya pada thread GUI |
| Stabilitas | Tidak ada proses WinHost yang tertinggal setelah stop normal; restart tidak membuat duplikasi proses |
| Resource | Overhead aplikasi idle diukur pada build rilis; dokumentasikan RAM/CPU WinHost terpisah dari runtime dan tunnel |
| Kapasitas | Batas proyek/koneksi ditentukan lewat pengukuran; backpressure dan batas koneksi tersedia |
| Keamanan | Threat model, audit route admin, escaping, secret handling, least privilege, dan release dependency review |
| Privasi | Tidak ada telemetry tanpa opt-in; path, log, token, dan URL privat tidak dikirim ke layanan eksternal kecuali pengguna memilih tunnel |
| Aksesibilitas | Skala UI, navigasi keyboard, kontras dan label status yang tidak hanya mengandalkan warna |
| Maintainability | Pemisahan UI, domain/use-case, process supervisor, gateway, platform services, dan persistence |
| Release | Build reproducible, checksum, versi semantik, changelog, dependency lock, dan penandatanganan bila tersedia |

## 9. UX dan halaman

1. **Dashboard:** status hosting, gateway port/URL, proyek sehat/gagal, akses LAN/QR, tunnel, uptime, RAM/CPU, aksi start/stop.
2. **Proyek:** daftar, filter, kartu status, port, hostname/alias, start/stop, edit, log proyek, quick URL.
3. **Tambah/Edit proyek:** folder picker, detector evidence, command editor, runtime check, port, routing, health check, auto-start, preview URL, validasi konflik.
4. **Log/Aktivitas:** filter waktu/severity/proyek, cari, copy/export, batas retensi.
5. **Pengaturan:** gateway/binding, tunnel, firewall, startup, tema, hub, keamanan/admin, data dan backup.
6. **Diagnostik:** port owner, executable/runtime ditemukan, network interface, proses terkelola, versi biner, konfigurasi yang disamarkan.

### Prinsip pesan UI

- Bedakan aplikasi lokal gagal start dari gateway gagal bind dan tunnel gagal terhubung.
- Selalu sebut nama proyek, port, alasan, serta langkah pemulihan.
- Menawarkan kill process harus menyebut identitas proses dan meminta tindakan eksplisit; default-nya jangan kill.
- Status “online” hanya setelah health check berhasil, bukan hanya setelah proses dibuat.

## 10. Model data yang disarankan

```text
AppConfig
  schema_version, gateway_port, bind_mode, public_mode, auto_start,
  firewall_policy, theme, hub_settings, secret_reference

Project
  id, name, kind, root_path, command_template, working_directory,
  internal_port, hostnames[], path_alias, enabled, auto_start,
  is_default, spa_fallback, health_check, environment_profile_id,
  created_at, updated_at

ManagedProcess
  project_id, pid, process_start_time, executable, command_fingerprint,
  working_directory, port, state, started_at, last_exit, session_id

Tunnel
  id, mode, project_routes[], pid, state, public_urls[], retry_count,
  started_at, last_error

LogEvent
  timestamp, severity, source, project_id, session_id, message
```

Rahasia disimpan di secure storage OS dan hanya referensinya yang masuk konfigurasi. Jika multi-user Windows didukung, konfigurasi dan proses dipisahkan per akun pengguna.

## 11. Arsitektur target pembangunan ulang

```mermaid
flowchart LR
  UI[Desktop UI] --> UC[Use-case / Application Service]
  UC --> PM[Process Supervisor]
  UC --> GW[Gateway & Reverse Proxy]
  UC --> TM[Tunnel Adapter]
  UC --> CFG[Config Repository]
  UC --> OS[Platform Services]
  GW --> PR[Project Routes]
  PR --> APP[Local Project Processes]
  TM --> CF[Cloudflare Tunnel]
  OS --> SS[Secret Store / Firewall / Startup]
```

Komponen inti tidak boleh mengakses widget UI secara langsung. Worker mengirim event/status ke UI melalui queue/event bus. Adapter platform menjadi satu-satunya tempat untuk API OS. Gateway, process supervisor, persistence, dan UI memiliki interface yang dapat diuji terpisah.

### Keputusan teknis yang perlu disetujui saat desain rinci

- Tetap menggunakan Python desktop atau migrasi ke stack desktop lain.
- Library HTTP server/reverse proxy yang mendukung streaming, WebSocket, timeout, dan batas koneksi dengan benar.
- JSON tervalidasi atau SQLite untuk proyek/log; konfigurasi kecil bisa tetap JSON.
- Sistem command: template args terstruktur versus command string shell.
- Model named tunnel: satu tunnel per host atau satu tunnel dengan banyak route.
- Batas dukungan OS: stabilkan Windows dahulu sebelum mempromosikan Linux/macOS.

## 12. Aturan routing

Urutan rekomendasi: hostname exact match → alias path dengan prefix terpanjang → default project → hub/404. Hostname dan alias bentrok ditolak saat konfigurasi disimpan. Route berdasarkan Referer hanya boleh menjadi fallback kompatibilitas yang dapat dinonaktifkan; ia bukan mekanisme isolasi atau otorisasi. Header Host dan forwarded headers tidak dipercaya dari klien internet tanpa normalisasi dan allowlist.

## 13. Persyaratan keamanan dan threat model

### Aset yang dilindungi

- Token Cloudflare dan konfigurasi tunnel.
- File dalam folder proyek dan file lokal yang tidak dimaksudkan untuk dipublikasikan.
- Endpoint admin dan perubahan routing.
- Proses lain pada komputer pengguna.

### Ancaman utama

- Akses internet/LAN tidak sah melalui binding gateway atau tunnel.
- Bypass lock proyek dengan memanggil alias/domain secara langsung.
- PIN lemah/default dan brute force ke portal admin.
- Reflected/stored XSS dari nilai proyek atau pengaturan yang dimasukkan pengguna.
- Path traversal atau symlink keluar dari root file statis.
- Proxy request/response besar membuat konsumsi memori/worker tidak terkendali.
- Penghentian cloudflared atau proses lain yang tidak dimiliki aplikasi.
- Kebocoran kredensial akibat fallback encoding yang bukan enkripsi.

Setiap release publik harus melewati review khusus terhadap threat model ini. Quick Tunnel berarti service yang diarahkan dapat diakses publik; aplikasi menampilkan peringatan dan menyediakan cara cepat untuk mematikan eksposur.

## 14. Kriteria penerimaan

### Project lifecycle

- Tambah/edit/hapus proyek tersimpan konsisten dan tidak menghapus file proyek.
- Port duplikat dan alias/domain bentrok ditolak atau diberi pilihan koreksi yang jelas.
- Start salah runtime menampilkan executable yang hilang; stop tidak menghentikan aplikasi lain.
- Auto-restart tidak mengabaikan stop manual dan tidak melakukan restart tanpa batas.

### Gateway

- Hostname, alias, default, query string, method, dan redirect diuji melalui fixture server.
- Static route menolak traversal dan symlink di luar root.
- Transfer file besar dan respons streaming tidak ditampung seluruhnya ke RAM.
- WebSocket dapat connect, relay data dua arah, dan berhenti bersih.
- Request tak dikenal memberi respons konsisten tanpa trace/internal detail.

### Tunnel dan jaringan

- Start/stop tunnel milik WinHost hanya memengaruhi PID yang dicatat.
- LAN URL/QR berasal dari interface yang dipilih dan diperbarui saat berubah.
- Kegagalan firewall/tunnel tidak membuat dashboard menandai seluruh hosting gagal jika gateway masih sehat.

### Keamanan

- Default install tidak memakai PIN universal.
- Project lock memblokir akses direct route ketika aktif.
- Admin endpoints menolak request tanpa sesi, CSRF, atau metode yang sah.
- Payload HTML dan JavaScript berisi karakter khusus tidak dapat menjalankan script.
- Secret store tidak pernah menyimpan token sebagai Base64/plaintext fallback.

### Operasional

- Upgrade mempertahankan konfigurasi; migrasi dapat rollback dari backup.
- Uninstall menjelaskan pilihan menyimpan/menghapus konfigurasi dan membersihkan aturan firewall milik aplikasi.
- Crash log tidak mencatat token atau nilai rahasia.
- Uji RAM/CPU dilakukan pada kondisi idle, satu proyek statis, beberapa proyek runtime, dan tunnel aktif.

## 15. Strategi pengujian

- Unit: detector, validasi config/schema, allocator, normalisasi hostname/path, escaping, secret adapter.
- Integrasi: gateway ke fixture server; static server dan symlink; process start/stop; tunnel dengan fake executable.
- Keamanan: brute force throttle, admin auth/CSRF, XSS contexts, traversal, symlink, oversized body/response, host-header abuse.
- Platform: Windows user-standard, elevated firewall action, paths Unicode/spaces, runtime path spaces, sleep/resume/network switch.
- Regression: mempertahankan smoke tests saat ini dan memperluasnya ke semua bug P0/P1 yang diperbaiki.
- Manual release: installer baru, upgrade dari versi sebelumnya, portable, uninstall, reboot, DPI, dark/light.

## 16. Rencana implementasi

1. **P0 Security & correctness:** otorisasi route proyek, hapus default admin PIN, rate limit/CSRF, escaping HTML, per-process tunnel cleanup, secure secret storage, symlink/root checks, proxy streaming.
2. **P0 lifecycle:** process supervisor berbasis PID/session, stop aman, validasi port/routing, status state machine, penanganan race dan stale process.
3. **P0 architecture:** pisahkan UI dari service; konsolidasikan platform adapter; skema konfigurasi dan migrasi.
4. **P0 gateway:** binding aman, HTTP/WebSocket, timeouts, body/connection limits, observability.
5. **P1 UX:** diagnosis dependency, log management, backup/restore, health checks, resource indicators.
6. **P1 release:** installer/upgrade, signing, changelog, dependency inventory, regression matrix.
7. **P2 platform expansion:** Linux/macOS hanya setelah service/platform interface diimplementasikan end-to-end dan acceptance test tersedia.

## 17. Metrik keberhasilan

- Persentase start berhasil per jenis runtime dan alasan gagal yang terklasifikasi.
- Jumlah proses yatim setelah stop normal atau aplikasi ditutup.
- Waktu dari Start Hosting sampai gateway/proyek healthy.
- Jumlah konflik route/port yang tertangani sebelum start.
- Jumlah insiden eksposur admin atau penghentian proses yang tidak dikelola.
- RAM/CPU idle dan per proyek runtime berdasarkan pengukuran build rilis.
- Keberhasilan upgrade dan pemulihan konfigurasi.

## 18. Asumsi dan dependensi

- Pengguna menginstal runtime dan dependency proyek.
- Cloudflare dan koneksi internet berada di luar kontrol WinHost; mode LAN tetap harus bekerja tanpa internet.
- Quick Tunnel URL dapat berubah dan memiliki batas eksternal.
- Windows Firewall dapat memerlukan privilege administrator.
- Host machine harus tetap menyala dan tidak sleep agar akses tetap tersedia.
- Domain bernama memerlukan konfigurasi DNS/Cloudflare yang benar.

---

## Lampiran A — Baseline implementasi yang dibaca

- UI desktop: Python + CustomTkinter/Tkinter.
- Gambar/tema: Pillow.
- QR: qrcode.
- Gateway/reverse proxy: implementasi Python berbasis `http.server`, `http.client`, socket, dan threading.
- Tunnel: proses eksternal `cloudflared`.
- Project runner: subprocess; deteksi PHP/Laravel, Node, Python, Go, static, dan proxy.
- Persistence: JSON di `%APPDATA%\\WinHost` pada Windows.
- Secret: DPAPI implementasi lama; tersedia juga platform-adapter layer.
- Packaging: PyInstaller dan Inno Setup.

Ini deskripsi baseline dari kode saat ini. PRD tidak menyatakan bahwa semua adapter Linux/macOS sudah menjadi produk siap pakai.
