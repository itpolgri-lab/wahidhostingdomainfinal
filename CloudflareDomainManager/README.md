# Wahid Cloudflare Domain Manager

Aplikasi desktop Windows untuk **mengelola domain Cloudflare dari satu menu**: hubungkan akun lewat API Token, lalu semua domain (zone) yang terhubung ke akun otomatis tampil dan bisa dikelola — **domain utama (@) maupun seluruh subdomainnya**.

Projek ini adalah modul baru di dalam projek **Wahid VPS WinHost** (`WahidHostingDomain`), memakai UI CustomTkinter dan pola token terenkripsi yang sama dengan aplikasi induk.

---

## Fitur

- **Koneksi akun Cloudflare** — tempel API Token, verifikasi sekali klik, token disimpan **terenkripsi (Windows DPAPI)** di `%APPDATA%\CFDomainManager\config.json` (hanya bisa dibuka di akun Windows yang sama).
- **Menu Domain** — memuat semua domain (zone) di akun: status (aktif/menunggu/dijeda), nameserver, akun pemilik, pencarian, pengurutan per kolom, dan statistik.
- **Tambah Domain** — daftarkan domain baru ke akun Cloudflare langsung dari aplikasi (opsional impor record DNS / jump start).
- **Jeda / Aktifkan Zone** — pause zone Cloudflare tanpa membuka dashboard.
- **Menu DNS & Subdomain** — semua record per domain:
  - domain utama (`@`) ditandai **tebal**, subdomain tampil sebagai FQDN (`www.example.com`);
  - tambah / edit / hapus record (A, AAAA, CNAME, TXT, MX, NS, SRV, CAA, PTR);
  - proxy Cloudflare (awan oranye) dengan penguncian TTL otomatis;
  - prioritas otomatis muncul untuk MX/SRV;
  - pencarian host/nilai, filter per tipe, pengurutan per kolom;
  - statistik: total record, subdomain unik, domain utama, yang ter-proxy;
  - pintasan: **Double-klik** = edit, **Del** = hapus, **Enter** = edit.
- **Menu Sinkron WinHost** — mencocokkan domain proyek **Wahid VPS WinHost** dengan DNS Cloudflare:
  - membaca `%APPDATA%\WinHost\sites.json` (baca-saja, tidak pernah mengubah WinHost);
  - menampilkan status tiap domain: zone induk yang menaungi + record web (A/AAAA/CNAME) yang ada;
  - statistik: total domain, sudah punya record, belum ada record, zone tidak dikenal;
  - tombol **Buat / Perbarui Record DNS** untuk membuat record yang belum ada (atau memperbarui yang sudah ada) langsung dari tabel;
  - tombol **⚡ Isi Semua Record yang Belum Ada** — pembuatan **massal**: semua domain yang zone-nya sudah ada tetapi record-nya belum, diisi sekaligus dengan satu nilai (isi otomatis diisi dari record yang paling umum dipakai proyek lain), lengkap dengan progres di bilah status dan ringkasan sukses/gagal;
  - tombol **Impor Token dari WinHost** agar memakai akun Cloudflare yang sama dengan WinHost (memvalidasi bahwa itu API token asli, bukan token tunnel);
  - pencarian domain/nama proyek, pengurutan per kolom, double-klik = buka zone DNS-nya.
- **Menu Workers & Pages** — deteksi aset Workers Cloudflare:
  - daftar Worker di akun + tanggal modifikasi;
  - **domain custom yang menempel ke Worker** (`workers/domains`) — dicocokkan dengan pemiliknya;
  - proyek **Cloudflare Pages** beserta subdomain & domain customnya;
  - **route Worker per zone** (mis. `example.com/*` → nama worker);
  - subdomain `*.workers.dev` akun;
  - pintasan ke dashboard Workers & Pages.
- **File Manager — Workers KV** — jelajahi namespace KV:
  - pilih namespace → daftar key (nama, ukuran, kedaluwarsa) dengan pencarian;
  - klik key untuk melihat isinya; **ubah & simpan** langsung dari panel kanan;
  - tambah key baru, hapus key, salin value ke clipboard.
- **File Manager — R2 Storage** — browser bucket R2 (object storage seperti S3):
  - kartu kredensial R2 (Account ID + Access Key + Secret) — **terenkripsi DPAPI**;
  - daftar bucket → jelajahi folder/file (double-klik folder = masuk);
  - **upload** file (dari toolbar atau folder saat ini), **download** (pilih lokasi simpan), **hapus** file maupun seluruh folder;
  - buat folder baru; statistik jumlah file & total ukuran.
- **Mode gelap/terang** yang diingat, semua pekerjaan API berjalan di thread terpisah dengan indikator status di bilah bawah.

---

## Struktur

```
CloudflareDomainManager/
├── main.py                  # Entrypoint (DPI awareness + crash log)
├── run.bat                  # Launcher 1 klik
├── requirements.txt
├── test_cf_manager.py       # Unit test (40 kasus, tanpa jaringan)
├── build_exe.bat            # Build EXE Windows (PyInstaller)
├── CFDomainManager.spec     # Konfigurasi PyInstaller (onedir + ikon + versi)
├── assets/                  # Ikon aplikasi (app.ico/app.png)
├── packaging/               # version_info.txt untuk EXE
└── src/
    ├── cloudflare_api.py    # Client API Cloudflare v4 (zone + DNS + Workers + KV)
    ├── config_manager.py    # Penyimpanan token terenkripsi DPAPI + preferensi + kredensial R2
    ├── winhost_sync.py      # Pembaca data WinHost (sites.json) + pencocokan zone/record
    ├── r2_storage.py        # Klien S3 R2 (SigV4, stdlib) untuk object storage
    └── gui.py               # Antarmuka CustomTkinter (7 halaman + dialog)
```

---

## Cara Menjalankan

```bash
cd CloudflareDomainManager
python -m pip install -r requirements.txt
python main.py
```

Atau klik dua kali `run.bat`.

---

## Cara Menyiapkan API Token

1. Buka [Cloudflare Dashboard → My Profile → API Tokens](https://dash.cloudflare.com/profile/api-tokens) (tombol di halaman **Koneksi** aplikasi membuka halaman ini).
2. Pilih template **Edit zone DNS**, atau **Create Token** dengan izin:
   - `Zone → Zone → Read` — melihat daftar domain;
   - `Zone → DNS → Edit` — mengelola record/subdomain;
   - `Zone → Zone → Edit` — (opsional) menambah & menjeda domain.
3. **(Opsional) Untuk halaman Workers & Pages**, tambahkan izin:
   - `Account → Account Settings → Read`
   - `Workers Scripts → Read`
   - `Workers Routes → Read`
   - `Pages → Read`
4. **(Opsional) Untuk halaman Workers KV**, tambahkan izin:
   - `Workers KV Storage → Read` dan `Workers KV Storage → Edit`
5. **(Opsional) Untuk halaman R2 Storage**, buat **token R2 terpisah** di dashboard R2 (bukan API token Cloudflare):
   - Buka dash.cloudflare.com → R2 → **Manage R2 API Tokens** → **Create API Token**
   - Pilih **Object Read & Write**, lalu salin **Access Key ID** dan **Secret Access Key**
   - Isi di form kredensial R2 di halaman **R2 Storage** aplikasi (tersimpan terenkripsi)
6. Salin token, tempelkan di halaman **Koneksi** aplikasi → **Verifikasi & Simpan**.
7. Semua domain di akun langsung tampil di halaman **Domain**.

---

## Cara Pakai

1. **Koneksi** — tempel token, klik *Verifikasi & Simpan*.
2. **Domain** — pilih domain → klik *Kelola DNS & Subdomain* (atau double-klik).
3. **DNS & Subdomain** — kelola record:
   - domain utama: isi `@` atau kosongkan kolom nama;
   - subdomain: isi `www` (otomatis menjadi `www.example.com`) atau FQDN penuh;
   - aktifkan **Proxy Cloudflare** untuk situs web agar mendapat proteksi/CDN.
4. Tombol **＋ Tambah Domain** untuk mendaftarkan domain baru ke akun Cloudflare.
5. **Sinkron WinHost** — buka halaman *Sinkron WinHost* untuk melihat domain proyek Wahid VPS WinHost beserta status DNS-nya di Cloudflare:
   - klik **⟳ Muat Ulang Sinkron** setelah mengubah domain proyek di WinHost;
   - baris **✗ Belum ada record** → pilih lalu klik **🔁 Buat / Perbarui Record DNS** untuk membuatnya;
   - atau klik **⚡ Isi Semua Record yang Belum Ada** untuk mengisi banyak domain sekaligus (satu nilai untuk semua, mis. CNAME ke tunnel yang sama) — periksa dulu daftarnya di dialog, lalu klik *Buat N Record*;
   - klik **🔑 Impor Token dari WinHost** bila aplikasi memakai akun Cloudflare berbeda dari WinHost.

---

## Pengujian

```bash
python -m py_compile main.py src\cloudflare_api.py src\config_manager.py src\winhost_sync.py src\r2_storage.py src\gui.py
python test_cf_manager.py
```

`test_cf_manager.py` menguji normalisasi nama record, validasi IPv4/IPv6, payload record (TTL proxied, prioritas MX), validasi form, enkripsi token DPAPI, pemecahan domain & pencocokan zone/record WinHost, validasi token (menolak token tunnel), serta klien S3 R2 (tanda tangan SigV4, parsing XML, kredensial terenkripsi) — semuanya tanpa jaringan.

---

## Build EXE Windows

```bash
build_exe.bat
```

Menguji dulu (40 unit test), lalu build dengan PyInstaller (windowed, onedir, ikon + info versi). Hasilnya: `dist\CFDomainManager\CFDomainManager.exe`.

---

## Catatan

- Token bersifat rahasia; jangan bagikan. Di aplikasi ini hanya disimpan terenkripsi per-pengguna Windows.
- Menghapus token dari aplikasi hanya menghapus salinan di komputer ini, buan menonaktifkan token di Cloudflare (nonaktifkan dari dashboard bila perlu).
- Semua perubahan DNS langsung berlaku di Cloudflare; beberapa perubahan DNS butuh beberapa detik untuk propagate.
