"""Antarmuka Cloudflare Domain Manager (CustomTkinter).

Tiga halaman utama:
1. Koneksi   - masukkan & verifikasi API token Cloudflare (tersimpan terenkripsi).
2. Domain    - daftar seluruh domain (zone) di akun + tambah domain baru.
3. DNS       - kelola record: domain utama (@) dan seluruh subdomain.
"""

import queue
import re
import threading
import webbrowser
from pathlib import Path
from typing import Optional

import customtkinter as ctk
from tkinter import BooleanVar, messagebox, simpledialog, ttk

from .cloudflare_api import (
    PRIORITY_TYPES,
    PROXIED_TYPES,
    RECORD_TYPES,
    TTL_OPTIONS,
    CloudflareClient,
    CloudflareError,
    build_record_payload,
    display_record_name,
    is_apex_record,
    ttl_label,
    ttl_value,
    validate_record,
)
from .config_manager import ConfigManager
from .r2_storage import R2Client, R2Error, format_size
from .winhost_sync import (
    KIND_SHORT,
    WEB_RECORD_TYPES,
    collect_winhost_domains,
    find_record,
    load_sites,
    load_winhost_token,
    match_zone,
    record_status_text,
    records_named,
    winhost_dir,
    winhost_token_note,
    zone_status_text,
)

COL = {
    "bg": ("#F2F5FA", "#0A1120"),
    "sidebar": ("#FFFFFF", "#0D1626"),
    "card": ("#FFFFFF", "#121D32"),
    "card_soft": ("#F7F9FC", "#0F1A2C"),
    "border": ("#E2E9F3", "#1E2C45"),
    "text": ("#0F172A", "#E8EEF9"),
    "muted": ("#64748B", "#8FA1BC"),
    "faint": ("#94A3B8", "#5C6E86"),
    "accent": "#3B82F6",
    "accent_hover": "#2563EB",
    "accent_soft": ("#E8F0FE", "#16294A"),
    "success": "#10B981",
    "warning": "#F59E0B",
    "danger": "#EF4444",
    "purple": "#8B5CF6",
    "orange": "#F97316",
}

PAGE_META = {
    "connection": ("Koneksi Akun", "Hubungkan token API Cloudflare untuk mengelola domain Anda."),
    "domains": ("Domain di Akun", "Semua domain (zone) yang terhubung ke akun Cloudflare."),
    "dns": ("DNS & Subdomain", "Kelola record: domain utama (@) dan seluruh subdomain."),
    "sync": ("Sinkron WinHost", "Samakan domain proyek Wahid VPS WinHost dengan DNS Cloudflare."),
    "workers": ("Workers & Pages", "Deteksi Worker, domain custom, proyek Pages, dan route per zone."),
    "kv": ("File Manager — Workers KV", "Jelajahi namespace KV: lihat, ubah, dan hapus key-value."),
    "r2": ("File Manager — R2 Storage", "Browser bucket R2: upload, download, dan hapus file."),
}

NAV_ITEMS = [
    ("connection", "🔗  Koneksi Akun"),
    ("domains", "🌐  Domain"),
    ("dns", "🧩  DNS & Subdomain"),
    ("sync", "🔁  Sinkron WinHost"),
    ("workers", "⚙️  Workers & Pages"),
    ("kv", "🗄️  Workers KV"),
    ("r2", "📦  R2 Storage"),
]

DASH_TOKEN_URL = "https://dash.cloudflare.com/profile/api-tokens"
DOMAIN_RE = re.compile(r"^(?!-)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$")

TYPE_HINTS = {
    "A": "Content: alamat IPv4, mis. 192.0.2.1",
    "AAAA": "Content: alamat IPv6, mis. 2001:db8::1",
    "CNAME": "Content: target FQDN, mis. target.example.net (tidak boleh menunjuk ke diri sendiri)",
    "TXT": "Content: teks bebas, mis. v=spf1 include:_spf.example.net ~all",
    "MX": "Content: nama server mail, mis. mail.example.com — wajib isi prioritas",
    "NS": "Content: nameserver, mis. ns1.example.net",
    "SRV": "Content: weight port target, mis. 5 5060 sip.example.com — wajib isi prioritas",
    "CAA": 'Content: 0 issue "letsencrypt.org"',
    "PTR": "Content: hostname, mis. host.example.net",
}


def font(size: int = 15, weight: str = "normal", family: str = "Segoe UI"):
    return ctk.CTkFont(family=family, size=size, weight=weight)


def _lbl(parent, text: str, size: int = 13, weight: str = "normal", color=None, **kw):
    return ctk.CTkLabel(
        parent,
        text=text,
        font=font(size, weight),
        text_color=color if color is not None else COL["muted"],
        **kw,
    )


class StatCard(ctk.CTkFrame):
    """Kartu statistik kecil (angka + keterangan)."""

    def __init__(self, master, title: str, value: str = "0", color: str = COL["accent"], **kw):
        super().__init__(
            master,
            fg_color=COL["card"],
            corner_radius=14,
            border_width=1,
            border_color=COL["border"],
            **kw,
        )
        self._value = _lbl(self, value, size=22, weight="bold", color=color)
        self._value.pack(anchor="w", padx=16, pady=(14, 0))
        self._title = _lbl(self, title, size=12)
        self._title.pack(anchor="w", padx=16, pady=(2, 14))

    def set(self, value, color: Optional[str] = None):
        kwargs = {"text": str(value)}
        if color:
            kwargs["text_color"] = color
        self._value.configure(**kwargs)


class CFDomainManagerApp(ctk.CTk):
    def __init__(self):
        super().__init__()

        self._ui_queue: "queue.Queue" = queue.Queue()
        self._closing = False
        self._busy_count = 0
        self._current_page = "connection"
        self._nav_buttons = {}
        self._dlg: Optional[dict] = None

        # Status data
        self.client: Optional[CloudflareClient] = None
        self.user_email = ""
        self.zones: list = []
        self.current_zone: Optional[dict] = None
        self.records: list = []
        self.sync_rows: list = []
        self._sync_records: dict = {}
        self._sync_loaded = False
        self._pending_sync = False
        self._bulk_summary = None

        # Status data Workers & Pages
        self.workers_rows: list = []
        self.routes_rows: list = []
        self._workers_loaded = False
        self._acc_id = ""

        # Status data Workers KV
        self.kv_namespaces: list = []
        self.kv_keys: list = []
        self.kv_ns_id = ""
        self._kv_loaded = False

        # Status data R2
        self.r2_buckets: list = []
        self.r2_prefix = ""
        self.r2_objects: list = []
        self.r2_prefixes: list = []
        self.r2_bucket = ""
        self._r2_loaded = False

        self.config_mgr = ConfigManager()
        ctk.set_appearance_mode(self.config_mgr.theme)
        ctk.set_default_color_theme("blue")

        self.title("Wahid Cloudflare Domain Manager")
        self._apply_icon()
        self.geometry("1280x860")
        self.minsize(1060, 720)
        self.configure(fg_color=COL["bg"])

        self._build_shell()
        self._apply_tree_style()
        self._render_connection_status()
        self._update_conn_pill()
        self._render_zones()
        self._refresh_dns_visibility()

        self.after(100, self._drain_queue)
        self._auto_connect()
        self.protocol("WM_DELETE_WINDOW", self._on_closing)

    # ------------------------------------------------------------ util dasar
    def _apply_icon(self):
        candidates = [
            Path(__file__).resolve().parent / "assets" / "app.ico",
            Path(__file__).resolve().parents[2] / "src" / "assets" / "app.ico",
        ]
        for icon in candidates:
            try:
                if icon.exists():
                    self.iconbitmap(str(icon))
                    return
            except Exception:
                pass

    def _post(self, fn, *args):
        self._ui_queue.put((fn, args))

    def _drain_queue(self):
        if self._closing:
            return
        while True:
            try:
                fn, args = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn(*args)
            except Exception:
                pass
        self.after(120, self._drain_queue)

    def _set_status(self, message: str, color=None):
        try:
            self.status_label.configure(
                text=message, text_color=color if color is not None else COL["muted"]
            )
        except Exception:
            pass

    def _begin_busy(self, message: str):
        self._busy_count += 1
        self._set_status(message)
        if self._busy_count == 1:
            try:
                self.progress.pack(side="right", padx=(0, 10), pady=9)
                self.progress.start(14)
            except Exception:
                pass

    def _end_busy(self):
        self._busy_count = max(0, self._busy_count - 1)
        if self._busy_count == 0:
            try:
                self.progress.stop()
                self.progress.pack_forget()
            except Exception:
                pass

    def _bg(self, work, on_ok, on_err=None, busy: str = "Menghubungi Cloudflare…"):
        """Jalankan pekerjaan API di thread terpisah, hasilnya dikirim ke UI thread."""
        self._begin_busy(busy)

        def runner():
            try:
                result = work()
            except Exception as ex:
                self._post(self._bg_error, ex, on_err)
                return
            self._post(self._bg_done, result, on_ok)

        threading.Thread(target=runner, daemon=True).start()

    def _bg_done(self, result, on_ok):
        self._end_busy()
        if self._closing:
            return
        try:
            on_ok(result)
        except Exception as ex:
            self._handle_error(ex)

    def _bg_error(self, ex, on_err):
        self._end_busy()
        if self._closing:
            return
        if on_err is not None:
            try:
                on_err(ex)
                return
            except Exception:
                pass
        self._handle_error(ex)

    def _handle_error(self, ex):
        msg = ex.message if isinstance(ex, CloudflareError) else str(ex)
        self._set_status(f"✕ {msg}", COL["danger"])
        try:
            messagebox.showerror("Kesalahan Cloudflare", msg, parent=self)
        except Exception:
            pass

    def _require_client(self) -> bool:
        if self.client is not None:
            return True
        self._show_page("connection")
        self._set_status("⚠ Belum terhubung. Masukkan API token Cloudflare terlebih dahulu.", COL["warning"])
        try:
            self.token_entry.focus_force()
        except Exception:
            pass
        return False

    # --------------------------------------------------------------- shell
    def _build_shell(self):
        self.grid_columnconfigure(0, minsize=248)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._build_sidebar()

        self.main = ctk.CTkFrame(self, fg_color=COL["bg"], corner_radius=0)
        self.main.grid(row=0, column=1, sticky="nsew")
        self.main.grid_columnconfigure(0, weight=1)
        self.main.grid_rowconfigure(1, weight=1)

        self._build_topbar()

        self.content = ctk.CTkFrame(self.main, fg_color="transparent")
        self.content.grid(row=1, column=0, padx=24, pady=(4, 16), sticky="nsew")
        self.content.grid_columnconfigure(0, weight=1)
        self.content.grid_rowconfigure(0, weight=1)

        self.pages = {
            "connection": self._build_connection_page(),
            "domains": self._build_domains_page(),
            "dns": self._build_dns_page(),
            "sync": self._build_sync_page(),
            "workers": self._build_workers_page(),
            "kv": self._build_kv_page(),
            "r2": self._build_r2_page(),
        }

        self._build_statusbar()
        self._show_page("connection")

    def _build_sidebar(self):
        sidebar = ctk.CTkFrame(self, fg_color=COL["sidebar"], corner_radius=0, width=248)
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.grid_propagate(False)

        head = ctk.CTkFrame(sidebar, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(24, 6))
        _lbl(head, "☁️ Wahid CF Manager", size=18, weight="bold", color=COL["text"]).pack(anchor="w")
        _lbl(head, "Cloudflare Domain Manager", size=12).pack(anchor="w", pady=(1, 0))

        self.conn_pill = ctk.CTkLabel(
            sidebar,
            text="○ Belum terhubung",
            font=font(12, "bold"),
            text_color=COL["faint"],
            fg_color=COL["accent_soft"],
            corner_radius=9,
            height=30,
            wraplength=200,
        )
        self.conn_pill.pack(fill="x", padx=20, pady=(10, 6))

        for key, label in NAV_ITEMS:
            btn = ctk.CTkButton(
                sidebar,
                text=label,
                anchor="w",
                height=42,
                corner_radius=10,
                font=font(14),
                fg_color="transparent",
                text_color=COL["muted"],
                hover_color=COL["accent_soft"],
                command=lambda k=key: self._show_page(k),
            )
            btn.pack(fill="x", padx=14, pady=3)
            self._nav_buttons[key] = btn

        filler = ctk.CTkFrame(sidebar, fg_color="transparent")
        filler.pack(fill="both", expand=True)

        self.theme_btn = ctk.CTkButton(
            sidebar,
            text="🌙  Mode Gelap",
            height=38,
            corner_radius=10,
            font=font(13),
            fg_color=COL["card_soft"],
            text_color=COL["text"],
            hover_color=COL["accent_soft"],
            command=self._toggle_theme,
        )
        self.theme_btn.pack(fill="x", padx=14, pady=(0, 6))

        ctk.CTkButton(
            sidebar,
            text="✕  Keluar",
            height=38,
            corner_radius=10,
            font=font(13),
            fg_color="transparent",
            text_color=COL["danger"],
            hover_color=("gray85", "gray20"),
            command=self._on_closing,
        ).pack(fill="x", padx=14, pady=(0, 18))

        self._update_theme_button()

    def _build_topbar(self):
        topbar = ctk.CTkFrame(self.main, fg_color="transparent")
        topbar.grid(row=0, column=0, sticky="ew", padx=24, pady=(20, 6))
        topbar.grid_columnconfigure(0, weight=1)

        left = ctk.CTkFrame(topbar, fg_color="transparent")
        left.grid(row=0, column=0, sticky="w")
        self.page_title = _lbl(left, "Koneksi Akun", size=24, weight="bold", color=COL["text"])
        self.page_title.pack(anchor="w")
        self.page_sub = _lbl(left, "", size=13)
        self.page_sub.pack(anchor="w", pady=(2, 0))

        self.refresh_btn = ctk.CTkButton(
            topbar,
            text="⟳  Muat Ulang",
            width=140,
            height=38,
            corner_radius=10,
            font=font(13),
            fg_color=COL["card"],
            text_color=COL["text"],
            border_width=1,
            border_color=COL["border"],
            hover_color=COL["accent_soft"],
            command=self._refresh_current_page,
        )
        self.refresh_btn.grid(row=0, column=1, padx=(12, 0), sticky="e")

    def _build_statusbar(self):
        bar = ctk.CTkFrame(self, fg_color=COL["sidebar"], corner_radius=0, height=36)
        bar.grid(row=1, column=0, columnspan=2, sticky="ew")
        bar.grid_propagate(False)

        _lbl(bar, "v1.0", size=11).pack(side="right", padx=16)
        self.progress = ctk.CTkProgressBar(bar, width=130, height=8, mode="indeterminate")
        self.status_label = _lbl(bar, "Siap.", size=12)
        self.status_label.pack(side="left", fill="x", expand=True, padx=16)

    def _show_page(self, key: str):
        self._current_page = key
        for name, frame in self.pages.items():
            if name == key:
                frame.grid()
            else:
                frame.grid_remove()

        title, sub = PAGE_META[key]
        self.page_title.configure(text=title)
        self.page_sub.configure(text=sub)

        for name, btn in self._nav_buttons.items():
            active = name == key
            btn.configure(
                fg_color=COL["accent"] if active else "transparent",
                text_color="#FFFFFF" if active else COL["muted"],
            )

        if key == "dns":
            self._refresh_dns_visibility()
        if key == "sync" and not self._sync_loaded:
            self._load_sync()
        if key == "workers" and not self._workers_loaded:
            self._load_workers()
        if key == "kv" and not self._kv_loaded:
            self._load_kv_namespaces()
        if key == "r2" and not self._r2_loaded:
            self._load_r2_buckets()

    def _refresh_current_page(self):
        if self._current_page == "connection":
            self._verify_token()
        elif self._current_page == "domains":
            self._load_zones()
        elif self._current_page == "sync":
            self._load_sync()
        elif self._current_page == "workers":
            self._load_workers()
        elif self._current_page == "kv":
            self._load_kv_namespaces()
        elif self._current_page == "r2":
            self._load_r2_buckets()
        else:
            if self.current_zone:
                self._load_records()
            else:
                self._set_status("Pilih domain dulu di halaman Domain.", COL["warning"])

    # ------------------------------------------------------- halaman koneksi
    def _build_connection_page(self):
        page = ctk.CTkFrame(self.content, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)

        # --- Kartu token ---
        card = ctk.CTkFrame(
            page, fg_color=COL["card"], corner_radius=16, border_width=1, border_color=COL["border"]
        )
        card.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="both", expand=True, padx=24, pady=22)

        _lbl(inner, "Hubungkan Akun Cloudflare", size=17, weight="bold", color=COL["text"]).pack(anchor="w")
        _lbl(
            inner,
            "Tempelkan API Token dari akun Cloudflare Anda. Token hanya disimpan terenkripsi "
            "(Windows DPAPI) di komputer ini dan dipakai untuk membaca daftar domain serta "
            "mengelola DNS-nya.",
            size=13,
            wraplength=820,
            justify="left",
        ).pack(anchor="w", pady=(4, 14))

        row = ctk.CTkFrame(inner, fg_color="transparent")
        row.pack(fill="x")
        row.grid_columnconfigure(0, weight=1)

        self.token_entry = ctk.CTkEntry(
            row,
            placeholder_text="tempel API token Cloudflare di sini…",
            height=42,
            font=font(14),
            show="*",
        )
        self.token_entry.grid(row=0, column=0, sticky="ew")
        self.token_entry.bind("<Return>", lambda _e: self._verify_token())

        self.token_show_var = BooleanVar(value=False)
        ctk.CTkCheckBox(
            row,
            text="Tampilkan",
            variable=self.token_show_var,
            font=font(12),
            command=self._toggle_token_visibility,
        ).grid(row=0, column=1, padx=(12, 0))

        ctk.CTkButton(
            row,
            text="Verifikasi & Simpan",
            width=190,
            height=42,
            font=font(14, "bold"),
            fg_color=COL["accent"],
            hover_color=COL["accent_hover"],
            command=self._verify_token,
        ).grid(row=0, column=2, padx=(12, 0))

        btn_row = ctk.CTkFrame(inner, fg_color="transparent")
        btn_row.pack(fill="x", pady=(12, 0))
        ctk.CTkButton(
            btn_row,
            text="🌐 Buka Halaman API Token",
            height=34,
            font=font(12),
            fg_color="transparent",
            text_color=COL["accent"],
            command=lambda: webbrowser.open(DASH_TOKEN_URL),
        ).pack(side="left")
        ctk.CTkButton(
            btn_row,
            text="🗑 Hapus Token Tersimpan",
            height=34,
            font=font(12),
            fg_color="transparent",
            text_color=COL["danger"],
            command=self._clear_saved_token,
        ).pack(side="left", padx=(16, 0))

        self.conn_status = _lbl(inner, "○ Belum terhubung", size=13, weight="bold", color=COL["faint"])
        self.conn_status.pack(anchor="w", pady=(14, 0))
        self.conn_detail = _lbl(
            inner,
            "Belum ada token yang tersimpan di komputer ini.",
            size=12,
            wraplength=820,
            justify="left",
        )
        self.conn_detail.pack(anchor="w", pady=(2, 0))

        # --- Kartu izin + kartu status ---
        duo = ctk.CTkFrame(page, fg_color="transparent")
        duo.grid(row=1, column=0, sticky="ew")
        duo.grid_columnconfigure(0, weight=3)
        duo.grid_columnconfigure(1, weight=2)

        perm = ctk.CTkFrame(
            duo, fg_color=COL["card"], corner_radius=16, border_width=1, border_color=COL["border"]
        )
        perm.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
        p_in = ctk.CTkFrame(perm, fg_color="transparent")
        p_in.pack(fill="both", expand=True, padx=22, pady=20)
        _lbl(p_in, "Izin Token yang Dibutuhkan", size=15, weight="bold", color=COL["text"]).pack(anchor="w")
        for line in (
            "•  Zone → Zone → Read   —   melihat daftar domain di akun",
            "•  Zone → DNS → Edit   —   tambah / ubah / hapus record & subdomain",
            "•  Zone → Zone → Edit   —   (opsional) tambah & jeda domain",
        ):
            _lbl(p_in, line, size=13).pack(anchor="w", pady=(7, 0))
        _lbl(
            p_in,
            "Cara membuat: Cloudflare Dashboard → My Profile → API Tokens → "
            "pilih template “Edit zone DNS” atau buat token kustom, lalu tempelkan di sini.",
            size=12,
            wraplength=520,
            justify="left",
        ).pack(anchor="w", pady=(12, 0))

        stat = ctk.CTkFrame(
            duo, fg_color=COL["card"], corner_radius=16, border_width=1, border_color=COL["border"]
        )
        stat.grid(row=0, column=1, sticky="nsew", padx=(7, 0))
        s_in = ctk.CTkFrame(stat, fg_color="transparent")
        s_in.pack(fill="both", expand=True, padx=22, pady=20)
        _lbl(s_in, "Status Koneksi", size=15, weight="bold", color=COL["text"]).pack(anchor="w")

        def kv(key: str):
            frame = ctk.CTkFrame(s_in, fg_color="transparent")
            frame.pack(fill="x", pady=(10, 0))
            _lbl(frame, key, size=12).pack(side="left")
            value = _lbl(frame, "—", size=12, weight="bold", color=COL["text"])
            value.pack(side="right")
            return value

        self.conn_email_lbl = kv("Email pemilik")
        self.conn_zone_lbl = kv("Jumlah domain")
        self.conn_saved_lbl = kv("Penyimpanan token")

        return page

    def _toggle_token_visibility(self):
        self.token_entry.configure(show="" if self.token_show_var.get() else "*")

    def _auto_connect(self):
        token = self.config_mgr.token
        if not token:
            self._set_status("Belum ada token. Tempel API token Cloudflare di halaman Koneksi.", COL["faint"])
            return
        self.token_entry.insert(0, token)
        self._verify_token()

    def _verify_token(self, switch_page: bool = True):
        token = self.token_entry.get().strip()
        if not token:
            messagebox.showwarning(
                "Token Kosong", "Tempelkan API token Cloudflare terlebih dahulu.", parent=self
            )
            return

        def work():
            client = CloudflareClient(token)
            verify = client.verify_token()
            try:
                user = client.current_user()
            except Exception:
                user = {}
            return client, verify, user

        def ok(result):
            client, verify, user = result
            status = (verify.get("status") or "").lower()
            if status and status != "active":
                self.client = None
                self._update_conn_pill()
                self.conn_status.configure(
                    text=f"✕ Token berstatus '{status}'", text_color=COL["danger"]
                )
                self.conn_detail.configure(
                    text="Token tidak aktif (expired/disabled). Buat token baru di halaman API Token Cloudflare."
                )
                self._set_status(f"Token berstatus '{status}', tidak bisa dipakai.", COL["danger"])
                return

            self.client = client
            self.user_email = user.get("email") or ""
            self.config_mgr.token = token
            self.config_mgr.save()
            self._sync_loaded = False  # akun bisa berbeda -> status sinkron harus dihitung ulang
            self._sync_gen = getattr(self, "_sync_gen", 0) + 1  # batalkan load lama
            self._render_connection_status()
            self._update_conn_pill()
            self._set_status("✓ Token terverifikasi. Memuat daftar domain…", COL["success"])
            self._load_zones(switch_page=switch_page)

        def err(ex):
            self.client = None
            self.user_email = ""
            self._update_conn_pill()
            self._render_connection_status()
            msg = ex.message if isinstance(ex, CloudflareError) else str(ex)
            # Token bukan API token Cloudflare (mis. token tunnel cloudflared yang diimpor) -> petunjuk ramah
            if isinstance(ex, CloudflareError) and re.search(
                r"6003|9109|invalid request headers|invalid access token|malformed", msg, re.I
            ):
                self._set_status(f"✕ {msg} — token bukan API token Cloudflare yang valid.", COL["danger"])
                messagebox.showerror(
                    "Token Ditolak Cloudflare",
                    f"Cloudflare menolak token ini:\n{msg}\n\n"
                    "Kemungkinan token-nya bukan API token Cloudflare "
                    "(misalnya token tunnel cloudflared yang disalin dari WinHost).\n\n"
                    "Ambil API token yang benar dari:\n"
                    "dash.cloudflare.com/profile/api-tokens\n"
                    "izin: Zone:Read + DNS:Edit (Edit zone DNS).",
                    parent=self,
                )
                return
            raise ex

        self._bg(work, ok, on_err=err, busy="Memverifikasi token Cloudflare…")

    def _clear_saved_token(self):
        if not messagebox.askyesno(
            "Hapus Token",
            "Hapus token tersimpan dari komputer ini?\n\nAnda perlu menempelkan token lagi untuk memakai aplikasi.",
            parent=self,
        ):
            return
        self.client = None
        self.user_email = ""
        self.zones = []
        self.records = []
        self.current_zone = None
        self.sync_rows = []
        self._sync_records = {}
        self._sync_loaded = False
        self._pending_sync = False
        self._sync_gen = getattr(self, "_sync_gen", 0) + 1  # batalkan load sinkron yang sedang jalan
        self.config_mgr.token = ""
        self.config_mgr.save()
        try:
            self.token_entry.delete(0, "end")
        except Exception:
            pass
        self._render_connection_status()
        self._update_conn_pill()
        self._render_zones()
        self._render_records()
        self._update_dns_stats()
        self._refresh_dns_visibility()
        self._render_sync()
        self._update_sync_stats()
        self._set_status("Token dihapus dari komputer ini.", COL["muted"])

    def _render_connection_status(self):
        if self.client:
            self.conn_status.configure(text="✓ Token aktif dan tersimpan", text_color=COL["success"])
            self.conn_email_lbl.configure(text=self.user_email or "—")
            self.conn_zone_lbl.configure(text=str(len(self.zones)))
            self.conn_saved_lbl.configure(text="Terenkripsi (DPAPI)")
            who = self.user_email or "akun Cloudflare"
            self.conn_detail.configure(
                text=f"Terhubung ke {who}. Halaman Domain menampilkan semua domain di akun ini."
            )
        else:
            saved = bool(self.config_mgr.token)
            self.conn_status.configure(
                text="○ Belum terhubung" if not saved else "○ Token tersimpan, belum diverifikasi",
                text_color=COL["faint"],
            )
            self.conn_email_lbl.configure(text="—")
            self.conn_zone_lbl.configure(text="—")
            self.conn_saved_lbl.configure(text="Ada" if saved else "Belum ada")
            self.conn_detail.configure(
                text="Token dipakai hanya untuk membaca daftar domain dan mengelola DNS-nya."
            )

    def _update_conn_pill(self):
        if self.client:
            email = self.user_email or "Cloudflare"
            if len(email) > 30:
                email = email[:27] + "…"
            self.conn_pill.configure(text=f"● Terhubung · {email}", text_color=COL["success"])
        else:
            self.conn_pill.configure(text="○ Belum terhubung", text_color=COL["faint"])

    # -------------------------------------------------------- halaman domain
    def _build_domains_page(self):
        page = ctk.CTkFrame(self.content, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(2, weight=1)

        # Toolbar
        tb = ctk.CTkFrame(page, fg_color="transparent")
        tb.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        tb.grid_columnconfigure(0, weight=1)

        self.dom_search = ctk.CTkEntry(
            tb, placeholder_text="Cari domain… (mis. polgri.ac.id)", height=40, font=font(14)
        )
        self.dom_search.grid(row=0, column=0, sticky="ew")
        self.dom_search.bind("<KeyRelease>", lambda _e: self._render_zones())

        ctk.CTkButton(
            tb,
            text="⟳ Muat Ulang",
            width=130,
            height=40,
            font=font(13),
            fg_color=COL["card"],
            text_color=COL["text"],
            border_width=1,
            border_color=COL["border"],
            hover_color=COL["accent_soft"],
            command=lambda: self._load_zones(),
        ).grid(row=0, column=1, padx=(12, 0))

        ctk.CTkButton(
            tb,
            text="＋ Tambah Domain",
            width=160,
            height=40,
            font=font(13, "bold"),
            fg_color=COL["accent"],
            hover_color=COL["accent_hover"],
            command=self._add_zone_dialog,
        ).grid(row=0, column=2, padx=(12, 0))

        # Statistik
        stats = ctk.CTkFrame(page, fg_color="transparent")
        stats.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        for i in range(4):
            stats.grid_columnconfigure(i, weight=1, uniform="domstat")
        self.stat_total = StatCard(stats, "Total Domain", "0", COL["accent"])
        self.stat_active = StatCard(stats, "Aktif", "0", COL["success"])
        self.stat_pending = StatCard(stats, "Menunggu", "0", COL["warning"])
        self.stat_paused = StatCard(stats, "Dijeda", "0", COL["purple"])
        for i, card in enumerate(
            (self.stat_total, self.stat_active, self.stat_pending, self.stat_paused)
        ):
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0))

        # Tabel domain
        tree_card = ctk.CTkFrame(
            page, fg_color=COL["card"], corner_radius=16, border_width=1, border_color=COL["border"]
        )
        tree_card.grid(row=2, column=0, sticky="nsew")
        tree_card.grid_columnconfigure(0, weight=1)
        tree_card.grid_rowconfigure(0, weight=1)

        self.dom_tree_box = ctk.CTkFrame(tree_card, fg_color="transparent")
        self.dom_tree_box.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 6))
        self.dom_tree_box.grid_columnconfigure(0, weight=1)
        self.dom_tree_box.grid_rowconfigure(0, weight=1)

        self.dom_tree = ttk.Treeview(
            self.dom_tree_box,
            columns=("domain", "status", "ns", "account"),
            show="headings",
            style="CF.Treeview",
            height=12,
        )
        dom_scroll = ttk.Scrollbar(self.dom_tree_box, orient="vertical", command=self.dom_tree.yview)
        self.dom_tree.configure(yscrollcommand=dom_scroll.set)
        self.dom_tree.grid(row=0, column=0, sticky="nsew")
        dom_scroll.grid(row=0, column=1, sticky="ns")

        self.dom_tree.column("domain", width=250, minwidth=150, stretch=True)
        self.dom_tree.column("status", width=120, minwidth=100, stretch=False)
        self.dom_tree.column("ns", width=320, minwidth=160, stretch=True)
        self.dom_tree.column("account", width=170, minwidth=120, stretch=False)
        self._attach_sort(self.dom_tree, [
            ("domain", "Domain"),
            ("status", "Status"),
            ("ns", "Nameserver"),
            ("account", "Akun"),
        ])
        self.dom_tree.bind("<<TreeviewSelect>>", self._on_zone_select)
        self.dom_tree.bind("<Double-1>", lambda _e: self._open_selected_zone())

        # Empty state
        self.dom_empty = ctk.CTkFrame(tree_card, fg_color=COL["card_soft"], corner_radius=12)
        self.dom_empty_lbl = _lbl(
            self.dom_empty, "Memuat domain…", size=14, wraplength=520, justify="center"
        )
        self.dom_empty_lbl.pack(padx=24, pady=(34, 6))
        self.dom_empty_btn = ctk.CTkButton(
            self.dom_empty, text="Muat Ulang", width=150, height=36, command=lambda: self._load_zones()
        )
        self.dom_empty_btn.pack(pady=(0, 34))

        # Aksi
        ab = ctk.CTkFrame(page, fg_color="transparent")
        ab.grid(row=3, column=0, sticky="ew", pady=(12, 0))
        self.btn_open_dns = ctk.CTkButton(
            ab,
            text="🧩 Kelola DNS & Subdomain",
            height=40,
            font=font(13, "bold"),
            fg_color=COL["accent"],
            hover_color=COL["accent_hover"],
            state="disabled",
            command=self._open_selected_zone,
        )
        self.btn_open_dns.pack(side="left")
        self.btn_copy_id = ctk.CTkButton(
            ab,
            text="Salin Zone ID",
            height=40,
            font=font(13),
            fg_color=COL["card"],
            text_color=COL["text"],
            border_width=1,
            border_color=COL["border"],
            hover_color=COL["accent_soft"],
            state="disabled",
            command=self._copy_zone_id,
        )
        self.btn_copy_id.pack(side="left", padx=(10, 0))
        self.btn_dash = ctk.CTkButton(
            ab,
            text="Buka di Dashboard",
            height=40,
            font=font(13),
            fg_color="transparent",
            text_color=COL["accent"],
            state="disabled",
            command=self._open_zone_dashboard,
        )
        self.btn_dash.pack(side="left", padx=(10, 0))
        self.btn_pause = ctk.CTkButton(
            ab,
            text="⏸ Jeda Zone",
            height=40,
            font=font(13),
            fg_color="transparent",
            text_color=COL["warning"],
            state="disabled",
            command=self._toggle_pause_zone,
        )
        self.btn_pause.pack(side="left", padx=(10, 0))

        _lbl(ab, "Double-klik baris untuk membuka DNS.", size=12).pack(side="right")

        return page

    def _selected_zone(self) -> Optional[dict]:
        sel = self.dom_tree.selection()
        if sel:
            zone = next((z for z in self.zones if z["id"] == sel[0]), None)
            if zone:
                return zone
        return None

    def _on_zone_select(self, _event=None):
        zone = self._selected_zone()
        has = zone is not None
        for btn in (self.btn_open_dns, self.btn_copy_id, self.btn_dash, self.btn_pause):
            btn.configure(state="normal" if has else "disabled")
        if zone:
            paused = bool(zone.get("paused"))
            self.btn_pause.configure(
                text="▶ Aktifkan Zone" if paused else "⏸ Jeda Zone"
            )

    def _load_zones(self, switch_page: bool = False):
        if not self._require_client():
            return

        def work():
            return list(self.client.iter_zones())

        def ok(zones):
            self.zones = sorted(zones, key=lambda z: (z.get("name") or "").lower())
            if self.current_zone:
                match = next((z for z in self.zones if z["id"] == self.current_zone["id"]), None)
                if match:
                    self.current_zone = match
                else:
                    self.current_zone = None
                    self.records = []
            if switch_page:
                self._show_page("domains")
            self._render_zones()
            self._update_zone_stats()
            self._render_connection_status()
            self._render_dns_header()
            self._render_records()
            self._update_dns_stats()
            self._refresh_dns_visibility()
            self._set_status(f"✓ {len(self.zones)} domain dimuat dari akun Cloudflare.", COL["success"])
            if self._pending_sync:
                self._pending_sync = False
                self._load_sync()

        self._bg(work, ok, busy="Memuat daftar domain dari Cloudflare…")

    def _render_zones(self):
        tree = self.dom_tree
        tree.delete(*tree.get_children())
        query = ""
        try:
            query = self.dom_search.get().strip().lower()
        except Exception:
            pass

        shown = 0
        for zone in self.zones:
            name = (zone.get("name") or "").lower()
            if query and query not in name:
                continue
            shown += 1
            ns = ", ".join(zone.get("name_servers") or []) or "—"
            account = (zone.get("account") or {}).get("name") or "—"
            tree.insert(
                "",
                "end",
                iid=zone["id"],
                values=(zone.get("name") or "", self._zone_status_text(zone), ns, account),
            )

        if shown == 0:
            self.dom_tree_box.grid_remove()
            self.dom_empty.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 12))
            if not self.client:
                self.dom_empty_lbl.configure(
                    text="Belum terhubung ke Cloudflare. Masukkan API token di halaman Koneksi."
                )
                self.dom_empty_btn.configure(
                    text="Hubungkan Sekarang", command=lambda: self._show_page("connection")
                )
                self.dom_empty_btn.pack()
            elif not self.zones:
                self.dom_empty_lbl.configure(
                    text="Tidak ada domain di akun Cloudflare ini. Tambahkan domain atau periksa izin token."
                )
                self.dom_empty_btn.configure(text="Muat Ulang", command=lambda: self._load_zones())
                self.dom_empty_btn.pack()
            else:
                self.dom_empty_lbl.configure(
                    text=f"Tidak ada domain yang cocok dengan “{query}”."
                )
                self.dom_empty_btn.pack_forget()
        else:
            self.dom_empty.grid_remove()
            self.dom_tree_box.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 6))

        # Pilih kembali zone terakhir bila masih ada
        last = self.config_mgr.last_zone_id
        if last and shown > 0 and not tree.selection():
            if tree.exists(last):
                tree.selection_set(last)
                tree.see(last)
        self._on_zone_select()

    @staticmethod
    def _zone_status_text(zone: dict) -> str:
        if zone.get("paused"):
            return "● Dijeda"
        status = (zone.get("status") or "").lower()
        return {
            "active": "● Aktif",
            "pending": "● Menunggu",
            "initializing": "● Inisialisasi",
            "moved": "● Pindah",
            "deactivated": "● Nonaktif",
        }.get(status, f"● {status or '—'}")

    def _update_zone_stats(self):
        total = len(self.zones)
        paused = sum(1 for z in self.zones if z.get("paused"))
        active = sum(
            1 for z in self.zones if not z.get("paused") and (z.get("status") or "") == "active"
        )
        pending = sum(
            1
            for z in self.zones
            if not z.get("paused") and (z.get("status") or "") in ("pending", "initializing")
        )
        self.stat_total.set(total, COL["accent"])
        self.stat_active.set(active, COL["success"])
        self.stat_pending.set(pending, COL["warning"])
        self.stat_paused.set(paused, COL["purple"])

    def _open_selected_zone(self):
        zone = self._selected_zone()
        if not zone:
            self._set_status("Pilih dulu salah satu domain di tabel.", COL["warning"])
            return
        self._open_zone(zone)

    def _open_zone(self, zone: dict):
        self.current_zone = zone
        self.config_mgr.last_zone_id = zone["id"]
        self.config_mgr.save()
        self._show_page("dns")
        self._render_dns_header()
        self._load_records()

    def _copy_zone_id(self):
        zone = self._selected_zone()
        if not zone:
            return
        self.clipboard_clear()
        self.clipboard_append(zone["id"])
        self._set_status(f"✓ Zone ID {zone['name']} disalin ke clipboard.", COL["success"])

    def _open_zone_dashboard(self):
        zone = self._selected_zone() or self.current_zone
        if not zone:
            return
        account_id = (zone.get("account") or {}).get("id") or ""
        url = f"https://dash.cloudflare.com/?to=/:{account_id}/:{zone['id']}/dns/records"
        webbrowser.open(url)

    def _toggle_pause_zone(self):
        zone = self._selected_zone()
        if not zone:
            return
        paused = bool(zone.get("paused"))
        action = "aktifkan kembali" if paused else "jeda"
        if not messagebox.askyesno(
            "Konfirmasi Zone",
            f"Anda akan {action} domain “{zone['name']}”.\n\n"
            + (
                "Saat dijeda, situs TIDAK dilayani Cloudflare (traffic langsung ke origin)."
                if not paused
                else "Setelah diaktifkan, traffic kembali lewat Cloudflare."
            ),
            parent=self,
        ):
            return

        def work():
            return self.client.set_zone_paused(zone["id"], not paused)

        def ok(_result):
            zone["paused"] = not paused
            self._render_zones()
            self._update_zone_stats()
            self._render_dns_header()
            self._set_status(
                f"✓ Zone {zone['name']} {'dijeda' if not paused else 'diaktifkan'}.",
                COL["success"],
            )

        self._bg(work, ok, busy="Mengubah status zone…")

    # ---------------------------------------------------- halaman DNS record
    def _build_dns_page(self):
        page = ctk.CTkFrame(self.content, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(3, weight=1)

        # Header zone
        hdr = ctk.CTkFrame(
            page, fg_color=COL["card"], corner_radius=16, border_width=1, border_color=COL["border"]
        )
        hdr.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        h_in = ctk.CTkFrame(hdr, fg_color="transparent")
        h_in.pack(fill="x", padx=18, pady=14)

        h_left = ctk.CTkFrame(h_in, fg_color="transparent")
        h_left.pack(side="left")
        ctk.CTkButton(
            h_left,
            text="← Semua Domain",
            height=32,
            font=font(12),
            fg_color="transparent",
            text_color=COL["accent"],
            command=lambda: self._show_page("domains"),
        ).pack(anchor="w")
        self.dns_zone_lbl = _lbl(h_left, "—", size=20, weight="bold", color=COL["text"])
        self.dns_zone_lbl.pack(anchor="w", pady=(6, 0))
        self.dns_status_lbl = _lbl(h_left, "Pilih domain di halaman Domain.", size=12)
        self.dns_status_lbl.pack(anchor="w", pady=(1, 0))

        h_right = ctk.CTkFrame(h_in, fg_color="transparent")
        h_right.pack(side="right")
        ctk.CTkButton(
            h_right,
            text="🌐 Dashboard Zone",
            height=36,
            font=font(13),
            fg_color=COL["card"],
            text_color=COL["text"],
            border_width=1,
            border_color=COL["border"],
            hover_color=COL["accent_soft"],
            command=lambda: self._open_zone_dashboard(),
        ).pack(side="right")
        ctk.CTkButton(
            h_right,
            text="⟳ Muat Ulang",
            height=36,
            font=font(13),
            fg_color="transparent",
            text_color=COL["accent"],
            command=lambda: self._load_records() if self.current_zone else None,
        ).pack(side="right", padx=(0, 10))

        # Statistik DNS
        stats = ctk.CTkFrame(page, fg_color="transparent")
        stats.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        for i in range(4):
            stats.grid_columnconfigure(i, weight=1, uniform="dnsstat")
        self.stat_records = StatCard(stats, "Total Record", "0", COL["accent"])
        self.stat_subdomains = StatCard(stats, "Subdomain Unik", "0", COL["purple"])
        self.stat_apex = StatCard(stats, "Domain Utama (@)", "0", COL["warning"])
        self.stat_proxied = StatCard(stats, "Ter-proxy Cloudflare", "0", COL["orange"])
        for i, card in enumerate(
            (self.stat_records, self.stat_subdomains, self.stat_apex, self.stat_proxied)
        ):
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0))

        # Toolbar
        tb = ctk.CTkFrame(page, fg_color="transparent")
        tb.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        tb.grid_columnconfigure(0, weight=1)

        self.dns_search = ctk.CTkEntry(
            tb, placeholder_text="Cari host atau nilai record…", height=40, font=font(14)
        )
        self.dns_search.grid(row=0, column=0, sticky="ew")
        self.dns_search.bind("<KeyRelease>", lambda _e: self._render_records())

        self.dns_type_filter = ctk.CTkOptionMenu(
            tb,
            values=["Semua"] + RECORD_TYPES,
            width=130,
            height=40,
            font=font(13),
            command=lambda _v: self._render_records(),
        )
        self.dns_type_filter.grid(row=0, column=1, padx=(12, 0))

        ctk.CTkButton(
            tb,
            text="＋ Tambah Record",
            width=170,
            height=40,
            font=font(13, "bold"),
            fg_color=COL["accent"],
            hover_color=COL["accent_hover"],
            command=lambda: self._record_dialog(),
        ).grid(row=0, column=2, padx=(12, 0))

        # Tabel record
        tree_card = ctk.CTkFrame(
            page, fg_color=COL["card"], corner_radius=16, border_width=1, border_color=COL["border"]
        )
        tree_card.grid(row=3, column=0, sticky="nsew")
        tree_card.grid_columnconfigure(0, weight=1)
        tree_card.grid_rowconfigure(0, weight=1)

        self.dns_tree_box = ctk.CTkFrame(tree_card, fg_color="transparent")
        self.dns_tree_box.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 4))
        self.dns_tree_box.grid_columnconfigure(0, weight=1)
        self.dns_tree_box.grid_rowconfigure(0, weight=1)

        self.dns_tree = ttk.Treeview(
            self.dns_tree_box,
            columns=("host", "type", "content", "ttl", "proxied", "priority"),
            show="headings",
            style="CF.Treeview",
            height=12,
        )
        dns_scroll = ttk.Scrollbar(self.dns_tree_box, orient="vertical", command=self.dns_tree.yview)
        self.dns_tree.configure(yscrollcommand=dns_scroll.set)
        self.dns_tree.grid(row=0, column=0, sticky="nsew")
        dns_scroll.grid(row=0, column=1, sticky="ns")

        self.dns_tree.column("host", width=240, minwidth=150, stretch=True)
        self.dns_tree.column("type", width=80, minwidth=70, stretch=False)
        self.dns_tree.column("content", width=330, minwidth=160, stretch=True)
        self.dns_tree.column("ttl", width=95, minwidth=80, stretch=False)
        self.dns_tree.column("proxied", width=95, minwidth=85, stretch=False)
        self.dns_tree.column("priority", width=95, minwidth=80, stretch=False)
        self._attach_sort(self.dns_tree, [
            ("host", "Host"),
            ("type", "Tipe"),
            ("content", "Nilai (Content)"),
            ("ttl", "TTL"),
            ("proxied", "Proxy"),
            ("priority", "Prioritas"),
        ])
        self.dns_tree.bind("<<TreeviewSelect>>", self._on_record_select)
        self.dns_tree.bind("<Double-1>", lambda _e: self._edit_record())
        self.dns_tree.bind("<Delete>", lambda _e: self._delete_record())
        self.dns_tree.bind("<Return>", lambda _e: self._edit_record())

        self.rec_empty_lbl = _lbl(
            tree_card, "Belum ada record.", size=13, justify="center", anchor="center"
        )

        # Placeholder bila belum ada zone dipilih
        self.dns_placeholder = ctk.CTkFrame(tree_card, fg_color=COL["card_soft"], corner_radius=12)
        _lbl(
            self.dns_placeholder,
            "Belum ada domain dipilih.\nBuka halaman Domain lalu pilih domain yang ingin dikelola DNS-nya.",
            size=14,
            justify="center",
        ).pack(padx=30, pady=(40, 8))
        ctk.CTkButton(
            self.dns_placeholder,
            text="Pilih Domain →",
            width=170,
            height=38,
            command=lambda: self._show_page("domains"),
        ).pack(pady=(0, 40))

        # Aksi record
        ab = ctk.CTkFrame(page, fg_color="transparent")
        ab.grid(row=4, column=0, sticky="ew", pady=(12, 0))
        self.btn_edit_rec = ctk.CTkButton(
            ab,
            text="✏️ Edit Record",
            height=40,
            font=font(13, "bold"),
            fg_color=COL["accent"],
            hover_color=COL["accent_hover"],
            state="disabled",
            command=self._edit_record,
        )
        self.btn_edit_rec.pack(side="left")
        self.btn_del_rec = ctk.CTkButton(
            ab,
            text="🗑 Hapus Record",
            height=40,
            font=font(13),
            fg_color="transparent",
            text_color=COL["danger"],
            state="disabled",
            command=self._delete_record,
        )
        self.btn_del_rec.pack(side="left", padx=(10, 0))
        _lbl(ab, "Double-klik untuk edit · tombol Del untuk hapus.", size=12).pack(side="right")

        return page

    @staticmethod
    def _attach_sort(tree: ttk.Treeview, columns):
        """Buat header kolom bisa diurutkan saat diklik."""
        for col, title in columns:
            state = {"desc": False}

            def make_sort(column=col, state=state):
                def sort():
                    rows = [(tree.set(i, column).lower(), i) for i in tree.get_children("")]
                    rows.sort(key=lambda item: item[0], reverse=state["desc"])
                    for pos, (_val, iid) in enumerate(rows):
                        tree.move(iid, "", pos)
                    state["desc"] = not state["desc"]

                return sort

            tree.heading(col, text=title, anchor="w", command=make_sort())

    def _refresh_dns_visibility(self):
        if self.current_zone:
            self.dns_tree_box.grid(
                row=0, column=0, sticky="nsew", padx=14, pady=(12, 4)
            )
            self.dns_placeholder.grid_remove()
            self.rec_empty_lbl.grid_forget()
            self._render_records()
        else:
            self.dns_tree_box.grid_remove()
            self.dns_placeholder.grid(
                row=0, column=0, sticky="nsew", padx=14, pady=(12, 12)
            )
            self.rec_empty_lbl.grid_forget()
            self.dns_zone_lbl.configure(text="—")
            self.dns_status_lbl.configure(text="Pilih domain di halaman Domain.")
            self.btn_edit_rec.configure(state="disabled")
            self.btn_del_rec.configure(state="disabled")

    def _render_dns_header(self):
        zone = self.current_zone
        if not zone:
            self.dns_zone_lbl.configure(text="—")
            self.dns_status_lbl.configure(text="Pilih domain di halaman Domain.")
            return
        self.dns_zone_lbl.configure(text=zone.get("name") or "—")
        self.dns_status_lbl.configure(
            text=f"{self._zone_status_text(zone)}  ·  Zone ID: {zone['id']}"
        )

    def _load_records(self):
        zone = self.current_zone
        if not zone or not self._require_client():
            return

        def work():
            return list(self.client.iter_dns_records(zone["id"]))

        def ok(records):
            zone_name = zone["name"]

            def sort_key(rec):
                name = (rec.get("name") or "").lower()
                return (0 if is_apex_record(name, zone_name) else 1, name, rec.get("type") or "")

            self.records = sorted(records, key=sort_key)
            self._render_records()
            self._update_dns_stats()
            self._set_status(
                f"✓ {len(self.records)} record DNS dimuat untuk {zone_name}.", COL["success"]
            )

        self._bg(work, ok, busy=f"Memuat DNS {zone['name']}…")

    def _render_records(self):
        tree = self.dns_tree
        tree.delete(*tree.get_children())
        zone = self.current_zone
        if not zone:
            return
        zone_name = zone["name"]

        query = ""
        try:
            query = self.dns_search.get().strip().lower()
        except Exception:
            pass
        try:
            type_filter = self.dns_type_filter.get().strip().upper()
        except Exception:
            type_filter = "SEMUA"

        shown = 0
        for rec in self.records:
            rtype = (rec.get("type") or "").upper()
            name = rec.get("name") or ""
            content = rec.get("content") or ""
            if type_filter and type_filter not in ("SEMUA", "ALL") and rtype != type_filter:
                continue
            if query and query not in name.lower() and query not in content.lower():
                continue
            shown += 1

            ttl = int(rec.get("ttl") or 1)
            ttl_txt = "Otomatis" if ttl == 1 else f"{ttl} dtk"
            if rtype in PROXIED_TYPES:
                prox_txt = "✓ Ya" if rec.get("proxied") else "Tidak"
            else:
                prox_txt = "—"
            priority = rec.get("priority")
            prio_txt = str(priority) if priority is not None else "—"
            tags = ("apex",) if is_apex_record(name, zone_name) else ()

            tree.insert(
                "",
                "end",
                iid=rec["id"],
                values=(
                    display_record_name(name, zone_name),
                    rtype,
                    content,
                    ttl_txt,
                    prox_txt,
                    prio_txt,
                ),
                tags=tags,
            )

        # Empty state di bawah tabel
        self.rec_empty_lbl.grid_forget()
        if shown == 0:
            if not self.records:
                text = "Belum ada record DNS di zone ini. Klik “Tambah Record” untuk memulai."
            else:
                text = f"Tidak ada record yang cocok dengan “{query}”."
            self.rec_empty_lbl.configure(text=text)
            self.rec_empty_lbl.grid(row=1, column=0, sticky="ew", padx=14, pady=(2, 12))
        self._on_record_select()

    def _update_dns_stats(self):
        zone = self.current_zone
        if not zone:
            for card, color in (
                (self.stat_records, COL["accent"]),
                (self.stat_subdomains, COL["purple"]),
                (self.stat_apex, COL["warning"]),
                (self.stat_proxied, COL["orange"]),
            ):
                card.set("0", color)
            return
        zone_name = zone["name"]
        names = { (r.get("name") or "").lower() for r in self.records }
        subdomains = {n for n in names if not is_apex_record(n, zone_name)}
        apex_count = sum(1 for r in self.records if is_apex_record(r.get("name") or "", zone_name))
        proxied = sum(1 for r in self.records if r.get("proxied"))
        self.stat_records.set(len(self.records), COL["accent"])
        self.stat_subdomains.set(len(subdomains), COL["purple"])
        self.stat_apex.set(apex_count, COL["warning"])
        self.stat_proxied.set(proxied, COL["orange"])

    def _selected_record_id(self) -> Optional[str]:
        sel = self.dns_tree.selection()
        return sel[0] if sel else None

    def _on_record_select(self, _event=None):
        has = bool(self._selected_record_id())
        state = "normal" if has else "disabled"
        self.btn_edit_rec.configure(state=state)
        self.btn_del_rec.configure(state=state)

    # ------------------------------------------------------- dialog record
    def _record_dialog(self, record: Optional[dict] = None):
        zone = self.current_zone
        if not zone:
            messagebox.showinfo(
                "Pilih Domain", "Pilih dulu domain di halaman Domain.", parent=self
            )
            return
        editing = record is not None
        zone_name = zone["name"]

        modal = ctk.CTkToplevel(self)
        modal.title("Edit Record DNS" if editing else "Tambah Record DNS")
        modal.geometry("640x660")
        modal.resizable(False, False)
        modal.transient(self)
        modal.configure(fg_color=COL["bg"])

        def focus_modal():
            try:
                modal.lift()
                modal.focus_force()
                modal.grab_set()
            except Exception:
                pass

        modal.after(60, focus_modal)

        wrap = ctk.CTkFrame(modal, fg_color="transparent")
        footer = ctk.CTkFrame(wrap, fg_color="transparent")
        footer.pack(side="bottom", fill="x", pady=(14, 0))
        wrap.pack(fill="both", expand=True, padx=26, pady=22)

        _lbl(
            wrap,
            "✏️ Edit Record" if editing else "＋ Tambah Record DNS",
            size=18,
            weight="bold",
            color=COL["text"],
        ).pack(anchor="w")
        _lbl(wrap, f"Zone: {zone_name}", size=13).pack(anchor="w", pady=(2, 14))

        # Tipe
        _lbl(wrap, "Tipe Record", size=13, weight="bold", color=COL["text"]).pack(anchor="w")
        type_values = list(RECORD_TYPES)
        initial_type = "A"
        if editing:
            initial_type = (record.get("type") or "A").upper()
            if initial_type not in type_values:
                type_values.insert(0, initial_type)
        type_menu = ctk.CTkOptionMenu(
            wrap, values=type_values, width=170, height=38, font=font(14),
            command=self._dlg_type_changed,
        )
        type_menu.set(initial_type)
        type_menu.pack(anchor="w", pady=(6, 0))

        # Nama
        _lbl(wrap, "Nama (Host)", size=13, weight="bold", color=COL["text"]).pack(
            anchor="w", pady=(14, 0)
        )
        name_entry = ctk.CTkEntry(
            wrap,
            height=40,
            font=font(14),
            placeholder_text=f"www   atau   @ untuk domain utama  —  zone: {zone_name}",
        )
        if editing:
            name_entry.insert(0, display_record_name(record.get("name") or "", zone_name))
        name_entry.pack(fill="x", pady=(6, 0))

        # Content
        _lbl(wrap, "Nilai (Content)", size=13, weight="bold", color=COL["text"]).pack(
            anchor="w", pady=(14, 0)
        )
        content_box = ctk.CTkTextbox(wrap, height=78, font=font(14))
        if editing and record.get("content"):
            content_box.insert("1.0", str(record.get("content")))
        content_box.pack(fill="x", pady=(6, 0))

        # TTL + prioritas
        mid = ctk.CTkFrame(wrap, fg_color="transparent")
        mid.pack(fill="x", pady=(14, 0))
        mid.grid_columnconfigure(0, weight=1)
        mid.grid_columnconfigure(1, weight=1)

        ttl_frame = ctk.CTkFrame(mid, fg_color="transparent")
        ttl_frame.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        _lbl(ttl_frame, "TTL", size=13, weight="bold", color=COL["text"]).pack(anchor="w")
        ttl_values = list(TTL_OPTIONS)
        initial_ttl_label = TTL_OPTIONS[0]
        if editing:
            ttl_int = int(record.get("ttl") or 1)
            initial_ttl_label = ttl_label(ttl_int)
            if initial_ttl_label == TTL_OPTIONS[0] and ttl_int != 1:
                initial_ttl_label = f"{ttl_int} dtk ({ttl_int})"
                ttl_values.insert(0, initial_ttl_label)
        ttl_menu = ctk.CTkOptionMenu(ttl_frame, values=ttl_values, height=38, font=font(13))
        ttl_menu.set(initial_ttl_label)
        ttl_menu.pack(fill="x", pady=(6, 0))

        prio_frame = ctk.CTkFrame(mid, fg_color="transparent")
        prio_frame.grid(row=0, column=1, sticky="ew", padx=(8, 0))
        _lbl(prio_frame, "Prioritas (MX/SRV)", size=13, weight="bold", color=COL["text"]).pack(anchor="w")
        prio_entry = ctk.CTkEntry(prio_frame, height=38, font=font(14), placeholder_text="mis. 10")
        if editing and record.get("priority") is not None:
            prio_entry.insert(0, str(record.get("priority")))
        prio_entry.pack(fill="x", pady=(6, 0))

        # Proxy
        proxied_var = BooleanVar(value=bool(editing and record.get("proxied")))
        proxied_chk = ctk.CTkCheckBox(
            wrap,
            text="Proxy Cloudflare (awan oranye) — direkomendasikan untuk situs web",
            variable=proxied_var,
            font=font(13),
            command=self._dlg_proxy_toggled,
        )
        proxied_chk.pack(anchor="w", pady=(16, 0))

        hint_lbl = _lbl(wrap, "", size=12, wraplength=560, justify="left")
        hint_lbl.pack(anchor="w", pady=(10, 0))
        error_lbl = _lbl(wrap, "", size=12, weight="bold", color=COL["danger"], wraplength=560)
        error_lbl.pack(anchor="w", pady=(8, 0))

        ctk.CTkButton(
            footer,
            text="Batal",
            width=110,
            height=42,
            fg_color="gray40",
            hover_color="gray50",
            command=modal.destroy,
        ).pack(side="right", padx=(10, 0))
        ctk.CTkButton(
            footer,
            text="💾 Simpan ke Cloudflare",
            width=220,
            height=42,
            font=font(14, "bold"),
            fg_color=COL["accent"],
            hover_color=COL["accent_hover"],
            command=lambda: self._save_record(modal, record),
        ).pack(side="right")

        self._dlg = {
            "modal": modal,
            "type": type_menu,
            "name": name_entry,
            "content": content_box,
            "ttl": ttl_menu,
            "prio_row": prio_frame,
            "priority": prio_entry,
            "proxied": proxied_chk,
            "proxied_var": proxied_var,
            "hint": hint_lbl,
            "error": error_lbl,
        }
        self._dlg_type_changed(initial_type)

    def _dlg_type_changed(self, rtype: str):
        d = self._dlg
        if not d:
            return
        rtype = (rtype or "A").upper()
        can_proxy = rtype in PROXIED_TYPES
        d["proxied"].configure(state="normal" if can_proxy else "disabled")
        if not can_proxy:
            try:
                d["proxied_var"].set(False)
            except Exception:
                pass
            d["ttl"].configure(state="normal")
        if rtype in PRIORITY_TYPES:
            d["prio_row"].grid(row=0, column=1, sticky="ew", padx=(8, 0))
        else:
            d["prio_row"].grid_remove()
        d["hint"].configure(text=TYPE_HINTS.get(rtype, ""))
        d["error"].configure(text="")

    def _dlg_proxy_toggled(self):
        d = self._dlg
        if not d:
            return
        try:
            proxied = bool(d["proxied_var"].get())
        except Exception:
            proxied = False
        if proxied:
            d["ttl"].set(TTL_OPTIONS[0])
            d["ttl"].configure(state="disabled")
        else:
            d["ttl"].configure(state="normal")

    def _save_record(self, modal, record: Optional[dict]):
        zone = self.current_zone
        d = self._dlg
        if not zone or not d:
            return

        rtype = d["type"].get().upper()
        name = d["name"].get()
        content = d["content"].get("1.0", "end").strip()
        priority = d["priority"].get().strip() if rtype in PRIORITY_TYPES else None
        try:
            proxied = bool(d["proxied_var"].get()) and rtype in PROXIED_TYPES
        except Exception:
            proxied = False

        error = validate_record(rtype, name, content, priority)
        if error:
            d["error"].configure(text=f"✕ {error}")
            return

        ttl = 1 if proxied else ttl_value(d["ttl"].get())
        payload = build_record_payload(
            rtype,
            name,
            content,
            zone["name"],
            ttl=ttl,
            proxied=proxied,
            priority=int(priority) if priority else None,
        )
        editing = record is not None

        def work():
            if editing:
                return self.client.update_dns_record(zone["id"], record["id"], payload)
            return self.client.create_dns_record(zone["id"], payload)

        def ok(_result):
            try:
                modal.destroy()
            except Exception:
                pass
            self._dlg = None
            self._set_status(
                f"✓ Record {'diubah' if editing else 'ditambahkan'}: "
                f"{payload['type']} {payload['name']}",
                COL["success"],
            )
            self._load_records()

        self._bg(work, ok, busy="Menyimpan record ke Cloudflare…")

    def _edit_record(self, _event=None):
        rid = self._selected_record_id()
        if not rid:
            return
        rec = next((r for r in self.records if r["id"] == rid), None)
        if rec:
            self._record_dialog(rec)

    def _delete_record(self, _event=None):
        rid = self._selected_record_id()
        if not rid:
            return
        zone = self.current_zone
        rec = next((r for r in self.records if r["id"] == rid), None)
        if not zone or not rec:
            return
        label = (
            f"{rec.get('type')}  {display_record_name(rec.get('name') or '', zone['name'])}"
            f"  →  {rec.get('content')}"
        )
        if not messagebox.askyesno(
            "Hapus Record DNS",
            f"Hapus record berikut?\n\n{label}\n\nPerubahan langsung berlaku di Cloudflare.",
            parent=self,
        ):
            return

        def work():
            return self.client.delete_dns_record(zone["id"], rec["id"])

        def ok(_result):
            self._set_status(f"✓ Record dihapus: {label}", COL["success"])
            self._load_records()

        self._bg(work, ok, busy="Menghapus record…")

    # ------------------------------------------------------- dialog zone baru
    def _add_zone_dialog(self):
        if not self._require_client():
            return

        def work():
            try:
                return self.client.list_accounts()
            except Exception:
                return []

        def ok(accounts):
            self._open_add_zone_dialog(accounts or [])

        self._bg(work, ok, busy="Memeriksa akun Cloudflare…")

    def _open_add_zone_dialog(self, accounts: list):
        modal = ctk.CTkToplevel(self)
        modal.title("Tambah Domain ke Cloudflare")
        modal.geometry("560x470")
        modal.resizable(False, False)
        modal.transient(self)
        modal.configure(fg_color=COL["bg"])

        def focus_modal():
            try:
                modal.lift()
                modal.focus_force()
                modal.grab_set()
            except Exception:
                pass

        modal.after(60, focus_modal)

        wrap = ctk.CTkFrame(modal, fg_color="transparent")
        footer = ctk.CTkFrame(wrap, fg_color="transparent")
        footer.pack(side="bottom", fill="x", pady=(14, 0))
        wrap.pack(fill="both", expand=True, padx=26, pady=22)

        _lbl(wrap, "＋ Tambah Domain", size=18, weight="bold", color=COL["text"]).pack(anchor="w")
        _lbl(
            wrap,
            "Domain harus sudah terdaftar di registrar Anda. Setelah zone dibuat, "
            "Cloudflare memberikan 2 nameserver yang harus diatur di registrar.",
            size=12,
            wraplength=480,
            justify="left",
        ).pack(anchor="w", pady=(4, 14))

        _lbl(wrap, "Nama Domain", size=13, weight="bold", color=COL["text"]).pack(anchor="w")
        name_entry = ctk.CTkEntry(
            wrap, height=40, font=font(14), placeholder_text="mis. example.com"
        )
        name_entry.pack(fill="x", pady=(6, 0))
        name_entry.bind("<Return>", lambda _e: save())

        jump_var = BooleanVar(value=True)
        ctk.CTkCheckBox(
            wrap, text="Impor record DNS yang sudah ada (jump start)", variable=jump_var, font=font(13)
        ).pack(anchor="w", pady=(14, 0))

        account_menu = None
        account_ids = []
        if len(accounts) > 1:
            _lbl(wrap, "Akun Tujuan", size=13, weight="bold", color=COL["text"]).pack(
                anchor="w", pady=(14, 0)
            )
            names = [a.get("name") or a.get("id") for a in accounts]
            account_ids = [a.get("id") for a in accounts]
            account_menu = ctk.CTkOptionMenu(wrap, values=names, height=38, font=font(13))
            account_menu.pack(fill="x", pady=(6, 0))

        error_lbl = _lbl(wrap, "", size=12, weight="bold", color=COL["danger"], wraplength=480)
        error_lbl.pack(anchor="w", pady=(12, 0))

        def save():
            name = name_entry.get().strip().lower().rstrip(".")
            if not DOMAIN_RE.match(name):
                error_lbl.configure(text="✕ Format domain tidak valid, mis. example.com")
                return
            account_id = None
            if account_menu is not None:
                try:
                    account_id = account_ids[account_menu.cget("values").index(account_menu.get())]
                except Exception:
                    account_id = None
            jump = bool(jump_var.get())

            def work():
                return self.client.create_zone(name, account_id=account_id, jump_start=jump)

            def ok_zone(_zone):
                try:
                    modal.destroy()
                except Exception:
                    pass
                self._set_status(
                    f"✓ Domain {name} ditambahkan. Status awal: menunggu (pending).",
                    COL["success"],
                )
                self._load_zones()

            self._bg(work, ok_zone, busy=f"Membuat zone {name}…")

        ctk.CTkButton(
            footer,
            text="Batal",
            width=110,
            height=42,
            fg_color="gray40",
            hover_color="gray50",
            command=modal.destroy,
        ).pack(side="right", padx=(10, 0))
        ctk.CTkButton(
            footer,
            text="＋ Tambahkan Domain",
            width=210,
            height=42,
            font=font(14, "bold"),
            fg_color=COL["accent"],
            hover_color=COL["accent_hover"],
            command=save,
        ).pack(side="right")

    # ------------------------------------------------- halaman sinkron WinHost
    def _build_sync_page(self):
        page = ctk.CTkFrame(self.content, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(3, weight=1)

        # Kartu sumber data WinHost
        card = ctk.CTkFrame(
            page, fg_color=COL["card"], corner_radius=16, border_width=1, border_color=COL["border"]
        )
        card.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="both", expand=True, padx=24, pady=18)

        _lbl(inner, "🔁 Sinkron dari Wahid VPS WinHost", size=17, weight="bold", color=COL["text"]).pack(anchor="w")
        _lbl(
            inner,
            "Membaca domain tiap proyek dari %APPDATA%\\WinHost\\sites.json (baca-saja, tidak mengubah "
            "WinHost), lalu mencocokkannya dengan zone & record DNS di akun Cloudflare ini. Domain yang "
            "belum punya record bisa dibuat langsung dari sini.",
            size=13,
            wraplength=880,
            justify="left",
        ).pack(anchor="w", pady=(4, 10))
        self.sync_source_lbl = _lbl(inner, "Membaca data WinHost…", size=12, weight="bold")
        self.sync_source_lbl.pack(anchor="w")

        btn_row = ctk.CTkFrame(inner, fg_color="transparent")
        btn_row.pack(fill="x", pady=(12, 0))
        ctk.CTkButton(
            btn_row,
            text="⟳ Muat Ulang Sinkron",
            height=36,
            font=font(13, "bold"),
            fg_color=COL["accent"],
            hover_color=COL["accent_hover"],
            command=self._load_sync,
        ).pack(side="left")
        ctk.CTkButton(
            btn_row,
            text="🔑 Impor Token dari WinHost",
            height=36,
            font=font(13),
            fg_color=COL["card"],
            text_color=COL["text"],
            border_width=1,
            border_color=COL["border"],
            hover_color=COL["accent_soft"],
            command=self._sync_import_token,
        ).pack(side="left", padx=(10, 0))
        ctk.CTkButton(
            btn_row,
            text="📁 Folder WinHost",
            height=36,
            font=font(13),
            fg_color="transparent",
            text_color=COL["accent"],
            command=lambda: webbrowser.open(str(winhost_dir())),
        ).pack(side="left", padx=(10, 0))

        # Statistik
        stats = ctk.CTkFrame(page, fg_color="transparent")
        stats.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        for i in range(4):
            stats.grid_columnconfigure(i, weight=1, uniform="syncstat")
        self.stat_sync_total = StatCard(stats, "Domain WinHost", "0", COL["accent"])
        self.stat_sync_ok = StatCard(stats, "Record Sudah Ada", "0", COL["success"])
        self.stat_sync_missing = StatCard(stats, "Belum Ada Record", "0", COL["warning"])
        self.stat_sync_nozone = StatCard(stats, "Zone Tidak Dikenal", "0", COL["danger"])
        for i, card_w in enumerate(
            (self.stat_sync_total, self.stat_sync_ok, self.stat_sync_missing, self.stat_sync_nozone)
        ):
            card_w.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0))

        # Pencarian
        tb = ctk.CTkFrame(page, fg_color="transparent")
        tb.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        tb.grid_columnconfigure(0, weight=1)
        self.sync_search = ctk.CTkEntry(
            tb, placeholder_text="Cari domain atau nama proyek WinHost…", height=40, font=font(14)
        )
        self.sync_search.grid(row=0, column=0, sticky="ew")
        self.sync_search.bind("<KeyRelease>", lambda _e: self._render_sync())

        # Tabel sinkron
        tree_card = ctk.CTkFrame(
            page, fg_color=COL["card"], corner_radius=16, border_width=1, border_color=COL["border"]
        )
        tree_card.grid(row=3, column=0, sticky="nsew")
        tree_card.grid_columnconfigure(0, weight=1)
        tree_card.grid_rowconfigure(0, weight=1)

        self.sync_tree_box = ctk.CTkFrame(tree_card, fg_color="transparent")
        self.sync_tree_box.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 6))
        self.sync_tree_box.grid_columnconfigure(0, weight=1)
        self.sync_tree_box.grid_rowconfigure(0, weight=1)

        self.sync_tree = ttk.Treeview(
            self.sync_tree_box,
            columns=("domain", "sites", "kind", "zone", "record"),
            show="headings",
            style="CF.Treeview",
            height=12,
        )
        sync_scroll = ttk.Scrollbar(self.sync_tree_box, orient="vertical", command=self.sync_tree.yview)
        self.sync_tree.configure(yscrollcommand=sync_scroll.set)
        self.sync_tree.grid(row=0, column=0, sticky="nsew")
        sync_scroll.grid(row=0, column=1, sticky="ns")

        self.sync_tree.column("domain", width=230, minwidth=150, stretch=True)
        self.sync_tree.column("sites", width=220, minwidth=140, stretch=True)
        self.sync_tree.column("kind", width=90, minwidth=80, stretch=False)
        self.sync_tree.column("zone", width=210, minwidth=140, stretch=True)
        self.sync_tree.column("record", width=300, minwidth=170, stretch=True)
        self._attach_sort(self.sync_tree, [
            ("domain", "Domain"),
            ("sites", "Proyek WinHost"),
            ("kind", "Jenis"),
            ("zone", "Zone Cloudflare"),
            ("record", "Record DNS"),
        ])
        self.sync_tree.bind("<<TreeviewSelect>>", self._on_sync_select)
        self.sync_tree.bind("<Double-1>", lambda _e: self._sync_open_zone())

        self.sync_empty = ctk.CTkFrame(tree_card, fg_color=COL["card_soft"], corner_radius=12)
        self.sync_empty_lbl = _lbl(
            self.sync_empty, "Memuat data WinHost…", size=14, wraplength=560, justify="center"
        )
        self.sync_empty_lbl.pack(padx=24, pady=(34, 6))
        self.sync_empty_btn = ctk.CTkButton(
            self.sync_empty, text="Muat Ulang", width=150, height=36, command=self._load_sync
        )
        self.sync_empty_btn.pack(pady=(0, 34))

        # Aksi
        ab = ctk.CTkFrame(page, fg_color="transparent")
        ab.grid(row=4, column=0, sticky="ew", pady=(12, 0))
        self.btn_sync_update = ctk.CTkButton(
            ab,
            text="🔁 Buat / Perbarui Record DNS",
            height=40,
            font=font(13, "bold"),
            fg_color=COL["accent"],
            hover_color=COL["accent_hover"],
            state="disabled",
            command=self._sync_record_dialog,
        )
        self.btn_sync_update.pack(side="left")
        self.btn_sync_zone = ctk.CTkButton(
            ab,
            text="🌐 Buka DNS Zone-nya",
            height=40,
            font=font(13),
            fg_color=COL["card"],
            text_color=COL["text"],
            border_width=1,
            border_color=COL["border"],
            hover_color=COL["accent_soft"],
            state="disabled",
            command=self._sync_open_zone,
        )
        self.btn_sync_zone.pack(side="left", padx=(10, 0))
        self.btn_sync_bulk = ctk.CTkButton(
            ab,
            text="⚡ Isi Semua Record yang Belum Ada",
            height=40,
            font=font(13, "bold"),
            fg_color=COL["accent_soft"],
            text_color=COL["accent"],
            hover_color=COL["card"],
            state="disabled",
            command=self._sync_bulk_dialog,
        )
        self.btn_sync_bulk.pack(side="left", padx=(10, 0))
        _lbl(ab, "Double-klik baris untuk membuka zone DNS-nya.", size=12).pack(side="right")

        return page

    def _selected_sync_row(self) -> Optional[dict]:
        sel = self.sync_tree.selection()
        if not sel:
            return None
        domain = sel[0]
        return next((r for r in self.sync_rows if r.get("domain") == domain), None)

    def _on_sync_select(self, _event=None):
        row = self._selected_sync_row()
        has = row is not None
        self.btn_sync_update.configure(state="normal" if (has and self.client) else "disabled")
        self.btn_sync_zone.configure(state="normal" if (has and row.get("zone")) else "disabled")

    def _load_sync(self):
        # Nomor generasi: hasil load lama yang selesai belakangan harus dibuang,
        # agar tidak menimpa data load yang lebih baru (mis. setelah ganti token).
        self._sync_gen = getattr(self, "_sync_gen", 0) + 1
        gen = self._sync_gen
        client = self.client  # snapshot: jangan baca ulang dari thread
        connected = client is not None
        zones_cached = list(self.zones)

        def work():
            entries = collect_winhost_domains()
            if not connected:
                for entry in entries:
                    entry["zone"] = None
                    entry["record"] = None
                return entries, [], False, {}

            zones = zones_cached
            zones_fetched = False
            if not zones:
                zones = list(client.iter_zones())
                zones_fetched = True

            records_map: dict = {}
            for entry in entries:
                zone = match_zone(entry["domain"], zones)
                entry["zone"] = zone
                if zone and zone["id"] not in records_map:
                    records_map[zone["id"]] = list(client.iter_dns_records(zone["id"]))
            for entry in entries:
                zone = entry.get("zone")
                entry["record"] = (
                    find_record(entry["domain"], records_map.get(zone["id"], [])) if zone else None
                )
            return entries, zones, zones_fetched, records_map

        def ok(result):
            if gen != self._sync_gen:
                return  # hasil basi — sudah ada proses sinkron yang lebih baru
            entries, zones, zones_fetched, records_map = result
            if zones_fetched and zones:
                self.zones = sorted(zones, key=lambda z: (z.get("name") or "").lower())
                self._render_zones()
                self._update_zone_stats()
                self._render_connection_status()
            self._sync_records = records_map
            self.sync_rows = entries
            self._sync_loaded = True
            self._render_sync()
            self._update_sync_stats()

            # Info sumber data
            sites = load_sites()
            token_note = winhost_token_note()
            self.sync_source_lbl.configure(
                text=f"📁 {winhost_dir()}  •  {len(sites)} proyek, {len(entries)} domain  •  {token_note}"
            )

            if not connected:
                self._set_status(
                    "Data WinHost dimuat — hubungkan token Cloudflare untuk melihat status DNS.",
                    COL["warning"],
                )
                return
            ready = sum(1 for e in entries if e.get("record"))
            if self._bulk_summary:
                # Ringkasan pembuatan massal lebih informatif — tampilkan itu
                msg, color = self._bulk_summary
                self._bulk_summary = None
                self._set_status(
                    f"{msg}  ({ready}/{len(entries)} domain kini punya record DNS.)", color
                )
            else:
                self._set_status(
                    f"✓ {len(entries)} domain WinHost disinkronkan — {ready} sudah punya record DNS.",
                    COL["success"],
                )

        self._bg(work, ok, busy="Menyinkronkan domain WinHost…")

    def _render_sync(self):
        tree = self.sync_tree
        tree.delete(*tree.get_children())
        query = ""
        try:
            query = self.sync_search.get().strip().lower()
        except Exception:
            pass
        connected = self.client is not None

        shown = 0
        for row in self.sync_rows:
            domain = row.get("domain") or ""
            haystack = (domain + " " + " ".join(row.get("sites") or [])).lower()
            if query and query not in haystack:
                continue
            shown += 1
            kind_raw = row.get("kind") or ""
            kind = KIND_SHORT.get(kind_raw, kind_raw.upper() or "-")
            tree.insert(
                "",
                "end",
                iid=domain,
                values=(
                    domain,
                    ", ".join(row.get("sites") or []) or "-",
                    kind,
                    zone_status_text(row.get("zone"), connected),
                    record_status_text(row.get("record"), connected),
                ),
            )

        if shown == 0:
            self.sync_tree_box.grid_remove()
            self.sync_empty.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 12))
            if self.sync_rows:
                self.sync_empty_lbl.configure(
                    text=f"Tidak ada domain yang cocok dengan “{query}”."
                )
                self.sync_empty_btn.pack_forget()
            else:
                winhost_sites = winhost_dir() / "sites.json"
                if not winhost_sites.exists():
                    self.sync_empty_lbl.configure(
                        text=f"Tidak menemukan data WinHost di:\n{winhost_dir()}\n\n"
                        "Jalankan Wahid VPS WinHost dulu dan simpan proyeknya, lalu muat ulang."
                    )
                else:
                    self.sync_empty_lbl.configure(
                        text="Belum ada proyek WinHost yang mengisi field Domain.\n"
                        "Isi domain proyek di WinHost lalu klik Muat Ulang."
                    )
                self.sync_empty_btn.configure(text="⟳ Muat Ulang", command=self._load_sync)
                self.sync_empty_btn.pack()
        else:
            self.sync_empty.grid_remove()
            self.sync_tree_box.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 6))
        self._on_sync_select()

    def _update_sync_stats(self):
        # Tombol bulk aktif bila terhubung dan masih ada domain tanpa record
        try:
            has_target = any(r.get("zone") and not r.get("record") for r in self.sync_rows)
            self.btn_sync_bulk.configure(
                state="normal" if (self.client and has_target) else "disabled"
            )
        except Exception:
            pass
        total = len(self.sync_rows)
        if not self.client:
            self.stat_sync_total.set(total, COL["accent"])
            self.stat_sync_ok.set("—")
            self.stat_sync_missing.set("—")
            self.stat_sync_nozone.set("—")
            return
        with_record = sum(1 for r in self.sync_rows if r.get("record"))
        no_zone = sum(1 for r in self.sync_rows if not r.get("zone"))
        self.stat_sync_total.set(total, COL["accent"])
        self.stat_sync_ok.set(with_record, COL["success"])
        self.stat_sync_missing.set(total - with_record, COL["warning"])
        self.stat_sync_nozone.set(no_zone, COL["danger"])

    def _sync_import_token(self):
        token = load_winhost_token()
        if not token:
            messagebox.showwarning(
                "API Token Cloudflare Tidak Ditemukan",
                f"Tidak menemukan API token Cloudflare di:\n{winhost_dir()}\\config.json\n\n"
                "WinHost umumnya hanya menyimpan token tunnel cloudflared "
                "(bukan API token), sehingga tidak bisa dipakai di sini.\n\n"
                "Solusi: salin API token Cloudflare dari\n"
                "dash.cloudflare.com/profile/api-tokens\n"
                "(izin: Zone:Read + DNS:Edit), lalu tempel di halaman Koneksi.",
                parent=self,
            )
            return
        self.token_entry.delete(0, "end")
        self.token_entry.insert(0, token)
        self._pending_sync = True
        self._set_status("Token WinHost diimpor — memverifikasi…", COL["muted"])
        self._verify_token(switch_page=False)

    def _sync_open_zone(self):
        row = self._selected_sync_row()
        if not row:
            self._set_status("Pilih dulu salah satu domain di tabel.", COL["warning"])
            return
        zone = row.get("zone")
        if not zone:
            parts = (row.get("domain") or "").split(".")
            guess = ".".join(parts[-2:]) if len(parts) >= 2 else row.get("domain") or ""
            messagebox.showinfo(
                "Zone Tidak Ada",
                f"Domain {row.get('domain')} tidak berada di dalam zone mana pun "
                f"di akun Cloudflare ini.\n\n"
                f"Tambahkan dulu zone induknya (mis. {guess}) lewat halaman Domain, "
                "lalu sinkronkan ulang.",
                parent=self,
            )
            return
        self._open_zone(zone)

    def _sync_record_dialog(self):
        row = self._selected_sync_row()
        if not row:
            self._set_status("Pilih dulu salah satu domain di tabel.", COL["warning"])
            return
        if not self.client:
            messagebox.showinfo("Belum Terhubung", "Hubungkan token Cloudflare dulu.", parent=self)
            return
        zone = row.get("zone")
        if not zone:
            self._sync_open_zone()  # tampilkan panduan zone tidak ada
            return

        existing = row.get("record")
        domain = row["domain"]
        modal = ctk.CTkToplevel(self)
        modal.title("Buat / Perbarui Record DNS")
        modal.geometry("620x590")
        modal.resizable(False, False)
        modal.transient(self)
        modal.configure(fg_color=COL["bg"])

        def focus_modal():
            try:
                modal.lift()
                modal.focus_force()
                modal.grab_set()
            except Exception:
                pass

        modal.after(60, focus_modal)

        wrap = ctk.CTkFrame(modal, fg_color="transparent")
        footer = ctk.CTkFrame(wrap, fg_color="transparent")
        footer.pack(side="bottom", fill="x", pady=(14, 0))
        wrap.pack(fill="both", expand=True, padx=26, pady=22)

        _lbl(wrap, "🔁 Sinkron DNS WinHost", size=18, weight="bold", color=COL["text"]).pack(anchor="w")
        _lbl(wrap, f"Domain: {domain}", size=14, weight="bold", color=COL["accent"]).pack(
            anchor="w", pady=(4, 0)
        )
        _lbl(wrap, f"Zone: {zone.get('name')}  •  proyek: {', '.join(row.get('sites') or [])}", size=12).pack(
            anchor="w", pady=(2, 12)
        )
        if existing:
            _lbl(
                wrap,
                f"Record sudah ada ({existing.get('type')} → {existing.get('content')}). "
                "Simpan untuk memperbaruinya.",
                size=12,
            ).pack(anchor="w", pady=(0, 8))

        _lbl(wrap, "Tipe Record (web)", size=13, weight="bold", color=COL["text"]).pack(anchor="w")
        type_values = list(WEB_RECORD_TYPES)
        initial_type = "A"
        if existing and (existing.get("type") or "").upper() in WEB_RECORD_TYPES:
            initial_type = (existing.get("type") or "A").upper()
        type_menu = ctk.CTkOptionMenu(wrap, values=type_values, width=170, height=38, font=font(14))
        type_menu.set(initial_type)
        type_menu.pack(anchor="w", pady=(6, 0))

        _lbl(wrap, "Nilai (Content)", size=13, weight="bold", color=COL["text"]).pack(
            anchor="w", pady=(14, 0)
        )
        content_box = ctk.CTkTextbox(wrap, height=74, font=font(14))
        if existing and existing.get("content"):
            content_box.insert("1.0", str(existing.get("content")))
        content_box.pack(fill="x", pady=(6, 0))

        mid = ctk.CTkFrame(wrap, fg_color="transparent")
        mid.pack(fill="x", pady=(14, 0))
        mid.grid_columnconfigure(0, weight=1)
        mid.grid_columnconfigure(1, weight=1)

        ttl_frame = ctk.CTkFrame(mid, fg_color="transparent")
        ttl_frame.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        _lbl(ttl_frame, "TTL", size=13, weight="bold", color=COL["text"]).pack(anchor="w")
        ttl_values = list(TTL_OPTIONS)
        initial_ttl_label = TTL_OPTIONS[0]
        if existing:
            ttl_int = int(existing.get("ttl") or 1)
            initial_ttl_label = ttl_label(ttl_int)
            if initial_ttl_label == TTL_OPTIONS[0] and ttl_int != 1:
                initial_ttl_label = f"{ttl_int} dtk ({ttl_int})"
                ttl_values.insert(0, initial_ttl_label)
        ttl_menu = ctk.CTkOptionMenu(ttl_frame, values=ttl_values, height=38, font=font(13))
        ttl_menu.set(initial_ttl_label)
        ttl_menu.pack(fill="x", pady=(6, 0))

        proxied_frame = ctk.CTkFrame(mid, fg_color="transparent")
        proxied_frame.grid(row=0, column=1, sticky="ew", padx=(8, 0))
        _lbl(proxied_frame, "Proxy Cloudflare", size=13, weight="bold", color=COL["text"]).pack(anchor="w")
        proxied_var = BooleanVar(value=bool(existing.get("proxied")) if existing else True)
        proxied_chk = ctk.CTkCheckBox(
            proxied_frame,
            text="Aktifkan (awan oranye)",
            variable=proxied_var,
            font=font(13),
        )
        proxied_chk.pack(anchor="w", pady=(10, 0))

        _lbl(
            wrap,
            "Contoh isi: A → IP server (mis. 192.0.2.1), CNAME → nama tunnel/domain lain "
            "(mis. wahid.polgri.ac.id). Arahkan ke origin yang dipakai WinHost.",
            size=12,
            wraplength=560,
            justify="left",
        ).pack(anchor="w", pady=(14, 0))
        error_lbl = _lbl(wrap, "", size=12, weight="bold", color=COL["danger"], wraplength=560)
        error_lbl.pack(anchor="w", pady=(8, 0))

        def save():
            rtype = type_menu.get().upper()
            content = content_box.get("1.0", "end").strip()
            proxied = bool(proxied_var.get())
            error = validate_record(rtype, domain, content, None)
            if error:
                error_lbl.configure(text=f"✕ {error}")
                return

            ttl = 1 if proxied else ttl_value(ttl_menu.get())
            payload = build_record_payload(rtype, domain, content, zone["name"], ttl, proxied, None)

            same_name = records_named(domain, self._sync_records.get(zone["id"], []))
            same_type = next(
                (r for r in same_name if (r.get("type") or "").upper() == rtype), None
            )
            if same_name and not same_type:
                types = ", ".join(sorted({(r.get("type") or "?").upper() for r in same_name}))
                error_lbl.configure(
                    text=f"✕ Record {domain} sudah ada bertipe {types}. Pilih tipe tersebut, "
                    f"atau hapus record lama lewat halaman DNS zone {zone['name']}."
                )
                return

            editing = same_type is not None

            def work():
                if editing:
                    return self.client.update_dns_record(zone["id"], same_type["id"], payload)
                return self.client.create_dns_record(zone["id"], payload)

            def ok(_result):
                try:
                    modal.destroy()
                except Exception:
                    pass
                self._set_status(
                    f"✓ Record {payload['type']} {payload['name']} "
                    f"{'diperbarui' if editing else 'dibuat'} untuk WinHost.",
                    COL["success"],
                )
                self._load_sync()
                if self.current_zone and self.current_zone.get("id") == zone["id"]:
                    self._load_records()

            self._bg(work, ok, busy="Menyimpan record ke Cloudflare…")

        ctk.CTkButton(
            footer,
            text="Batal",
            width=110,
            height=42,
            fg_color="gray40",
            hover_color="gray50",
            command=modal.destroy,
        ).pack(side="right", padx=(10, 0))
        ctk.CTkButton(
            footer,
            text="💾 Simpan ke Cloudflare",
            width=220,
            height=42,
            font=font(14, "bold"),
            fg_color=COL["accent"],
            hover_color=COL["accent_hover"],
            command=save,
        ).pack(side="right")
        self._sync_dlg_save = save  # referensi untuk pengujian

    # ------------------------------------------- isi massal record yang belum ada
    def _bulk_targets(self) -> list:
        """Domain WinHost yang zone-nya ada tetapi record-nya belum ada."""
        return [r for r in self.sync_rows if r.get("zone") and not r.get("record")]

    def _bulk_default(self):
        """Tipe + isi + proxy paling umum dari record web yang sudah ada (prefill)."""
        counts: dict = {}
        for row in self.sync_rows:
            rec = row.get("record")
            if not rec:
                continue
            rtype = (rec.get("type") or "").upper()
            if rtype not in WEB_RECORD_TYPES:
                continue
            key = (rtype, str(rec.get("content") or ""), bool(rec.get("proxied")))
            counts[key] = counts.get(key, 0) + 1
        if counts:
            return max(counts.items(), key=lambda kv: kv[1])[0]
        return ("A", "", True)

    def _sync_bulk_dialog(self):
        if not self.client:
            messagebox.showinfo("Belum Terhubung", "Hubungkan token Cloudflare dulu.", parent=self)
            return

        targets = self._bulk_targets()
        if not targets:
            no_zone = sum(1 for r in self.sync_rows if not r.get("zone"))
            if no_zone:
                messagebox.showinfo(
                    "Tidak Ada Target",
                    "Semua domain yang punya zone sudah punya record DNS.\n\n"
                    f"{no_zone} domain lain dilewati karena tidak punya zone di akun ini.",
                    parent=self,
                )
            else:
                messagebox.showinfo(
                    "Semua Sudah Lengkap", "Semua domain WinHost sudah punya record DNS. 🎉",
                    parent=self,
                )
            return

        zones = sorted({(r["zone"].get("name") or "?") for r in targets})
        skipped = len(self.sync_rows) - len(targets)
        def_type, def_content, def_proxied = self._bulk_default()

        modal = ctk.CTkToplevel(self)
        modal.title("Isi Semua Record yang Belum Ada")
        modal.geometry("640x660")
        modal.resizable(False, False)
        modal.transient(self)
        modal.configure(fg_color=COL["bg"])

        def focus_modal():
            try:
                modal.lift()
                modal.focus_force()
                modal.grab_set()
            except Exception:
                pass

        modal.after(60, focus_modal)

        wrap = ctk.CTkFrame(modal, fg_color="transparent")
        footer = ctk.CTkFrame(wrap, fg_color="transparent")
        footer.pack(side="bottom", fill="x", pady=(14, 0))
        wrap.pack(fill="both", expand=True, padx=26, pady=22)

        _lbl(wrap, "⚡ Isi Semua Record yang Belum Ada", size=18, weight="bold", color=COL["text"]).pack(
            anchor="w"
        )
        _lbl(
            wrap,
            f"{len(targets)} record akan dibuat sekaligus di zone: {', '.join(zones)}."
            + (f"  ({skipped} domain lain dilewati — sudah punya record / tanpa zone.)" if skipped else ""),
            size=13,
            wraplength=580,
            justify="left",
        ).pack(anchor="w", pady=(6, 10))

        _lbl(wrap, f"Daftar domain ({len(targets)}):", size=13, weight="bold", color=COL["text"]).pack(
            anchor="w"
        )
        preview = ctk.CTkTextbox(wrap, height=118, font=font(13))
        preview.insert("1.0", "\n".join(r["domain"] for r in targets[:30]))
        if len(targets) > 30:
            preview.insert("end", f"\n… dan {len(targets) - 30} domain lainnya")
        preview.configure(state="disabled")
        preview.pack(fill="x", pady=(6, 0))

        _lbl(
            wrap,
            "Isi record memakai SATU nilai yang sama untuk semua domain "
            "(A → IP server, CNAME → nama tunnel/domain tujuan).",
            size=12,
            wraplength=580,
            justify="left",
        ).pack(anchor="w", pady=(12, 0))

        _lbl(wrap, "Tipe Record (web)", size=13, weight="bold", color=COL["text"]).pack(anchor="w")
        type_menu = ctk.CTkOptionMenu(wrap, values=list(WEB_RECORD_TYPES), width=170, height=38, font=font(14))
        type_menu.set(def_type)
        type_menu.pack(anchor="w", pady=(6, 0))

        _lbl(wrap, "Nilai (Content) untuk semua domain", size=13, weight="bold", color=COL["text"]).pack(
            anchor="w", pady=(14, 0)
        )
        content_box = ctk.CTkTextbox(wrap, height=64, font=font(14))
        if def_content:
            content_box.insert("1.0", def_content)
        content_box.pack(fill="x", pady=(6, 0))
        if def_content:
            _lbl(
                wrap,
                "✓ Terisi otomatis dari record yang paling umum dipakai proyek WinHost lain.",
                size=12,
                color=COL["success"],
            ).pack(anchor="w", pady=(4, 0))

        mid = ctk.CTkFrame(wrap, fg_color="transparent")
        mid.pack(fill="x", pady=(14, 0))
        mid.grid_columnconfigure(0, weight=1)
        mid.grid_columnconfigure(1, weight=1)

        ttl_frame = ctk.CTkFrame(mid, fg_color="transparent")
        ttl_frame.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        _lbl(ttl_frame, "TTL", size=13, weight="bold", color=COL["text"]).pack(anchor="w")
        ttl_menu = ctk.CTkOptionMenu(ttl_frame, values=list(TTL_OPTIONS), height=38, font=font(13))
        ttl_menu.set(TTL_OPTIONS[0])
        ttl_menu.pack(fill="x", pady=(6, 0))

        proxied_frame = ctk.CTkFrame(mid, fg_color="transparent")
        proxied_frame.grid(row=0, column=1, sticky="ew", padx=(8, 0))
        _lbl(proxied_frame, "Proxy Cloudflare", size=13, weight="bold", color=COL["text"]).pack(anchor="w")
        proxied_var = BooleanVar(value=def_proxied)
        ctk.CTkCheckBox(
            proxied_frame, text="Aktifkan (awan oranye)", variable=proxied_var, font=font(13)
        ).pack(anchor="w", pady=(10, 0))

        error_lbl = _lbl(wrap, "", size=12, weight="bold", color=COL["danger"], wraplength=580)
        error_lbl.pack(anchor="w", pady=(10, 0))

        def save():
            rtype = type_menu.get().upper()
            content = content_box.get("1.0", "end").strip()
            proxied = bool(proxied_var.get())
            error = validate_record(rtype, targets[0]["domain"], content, None)
            if error:
                error_lbl.configure(text=f"✕ {error}")
                return
            ttl = 1 if proxied else ttl_value(ttl_menu.get())
            try:
                modal.destroy()
            except Exception:
                pass
            self._run_bulk_create(targets, rtype, content, ttl, proxied)

        ctk.CTkButton(
            footer,
            text="Batal",
            width=110,
            height=42,
            fg_color="gray40",
            hover_color="gray50",
            command=modal.destroy,
        ).pack(side="right", padx=(10, 0))
        ctk.CTkButton(
            footer,
            text=f"⚡ Buat {len(targets)} Record",
            width=240,
            height=42,
            font=font(14, "bold"),
            fg_color=COL["accent"],
            hover_color=COL["accent_hover"],
            command=save,
        ).pack(side="right")
        self._sync_bulk_save = save  # referensi untuk pengujian

    def _run_bulk_create(self, targets, rtype, content, ttl, proxied):
        """Buat record untuk banyak domain di thread terpisah, dengan progres di bilah status."""
        progress = {
            "done": 0,
            "total": len(targets),
            "created": 0,
            "updated": 0,
            "failed": 0,
            "errors": [],
            "current": "",
            "finished": False,
        }
        client = self.client  # snapshot
        sync_records = self._sync_records  # snapshot agar konsisten selama proses
        self.btn_sync_bulk.configure(state="disabled")

        def tick():
            if self._closing or progress["finished"]:
                return
            self._set_status(
                f"⚡ Membuat record {progress['done']}/{progress['total']}…  {progress['current']}",
                COL["muted"],
            )
            self.after(300, tick)

        def work():
            for row in targets:
                zone = row.get("zone") or {}
                domain = row.get("domain") or ""
                progress["current"] = domain
                try:
                    same_name = records_named(domain, sync_records.get(zone.get("id"), []))
                    same_type = next(
                        (r for r in same_name if (r.get("type") or "").upper() == rtype), None
                    )
                    payload = build_record_payload(
                        rtype, domain, content, zone.get("name") or "", ttl, proxied, None
                    )
                    if same_type:
                        client.update_dns_record(zone["id"], same_type["id"], payload)
                        progress["updated"] += 1
                    elif same_name:
                        types = ", ".join(sorted({(r.get("type") or "?").upper() for r in same_name}))
                        progress["failed"] += 1
                        progress["errors"].append(f"{domain}: sudah ada bertipe {types}")
                    else:
                        client.create_dns_record(zone["id"], payload)
                        progress["created"] += 1
                except Exception as ex:
                    progress["failed"] += 1
                    progress["errors"].append(f"{domain}: {ex}")
                progress["done"] += 1
            return progress

        def ok(result):
            progress["finished"] = True
            created, updated, failed = result["created"], result["updated"], result["failed"]
            summary = f"⚡ Selesai: {created} record dibuat, {updated} diperbarui"
            if failed:
                summary += f", {failed} gagal"
                preview = "\n".join(result["errors"][:8])
                more = f"\n… dan {len(result['errors']) - 8} error lainnya" if len(result["errors"]) > 8 else ""
                messagebox.showwarning(
                    "Sebagian Gagal",
                    f"{summary}.\n\nGagal:\n{preview}{more}",
                    parent=self,
                )
                self._bulk_summary = (summary + ".", COL["warning"])
            else:
                self._bulk_summary = (summary + ".", COL["success"])
            self._load_sync()  # status ringkasan dipakai ulang oleh _load_sync

        def err(ex):
            progress["finished"] = True
            self._bulk_summary = (f"✕ Gagal menjalankan pembuatan massal: {ex}", COL["danger"])

        self.after(300, tick)
        self._bg(work, ok, on_err=err, busy=f"Menyiapkan {len(targets)} record…")

    # --------------------------------------------------- halaman Workers & Pages
    def _build_workers_page(self):
        page = ctk.CTkFrame(self.content, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(2, weight=1)

        # Toolbar
        tb = ctk.CTkFrame(page, fg_color="transparent")
        tb.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        tb.grid_columnconfigure(0, weight=1)
        self.wrkr_search = ctk.CTkEntry(
            tb, placeholder_text="Cari worker / domain / route…", height=40, font=font(14)
        )
        self.wrkr_search.grid(row=0, column=0, sticky="ew")
        self.wrkr_search.bind("<KeyRelease>", lambda _e: self._render_workers())
        self.wrkr_reload_btn = ctk.CTkButton(
            tb,
            text="⟳ Muat Ulang",
            width=130,
            height=40,
            font=font(13),
            fg_color=COL["card"],
            text_color=COL["text"],
            border_width=1,
            border_color=COL["border"],
            hover_color=COL["accent_soft"],
            command=self._load_workers,
        )
        self.wrkr_reload_btn.grid(row=0, column=1, padx=(12, 0))
        ctk.CTkButton(
            tb,
            text="🌐 Dashboard Workers",
            width=190,
            height=40,
            font=font(13),
            fg_color=COL["card"],
            text_color=COL["text"],
            border_width=1,
            border_color=COL["border"],
            hover_color=COL["accent_soft"],
            command=self._open_workers_dash,
        ).grid(row=0, column=2, padx=(12, 0))

        # Statistik
        stats = ctk.CTkFrame(page, fg_color="transparent")
        stats.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        for i in range(4):
            stats.grid_columnconfigure(i, weight=1, uniform="wrkrstat")
        self.stat_workers = StatCard(stats, "Worker", "0", COL["accent"])
        self.stat_wdomains = StatCard(stats, "Domain Worker", "0", COL["success"])
        self.stat_pages = StatCard(stats, "Proyek Pages", "0", COL["purple"])
        self.stat_routes = StatCard(stats, "Route per Zone", "0", COL["warning"])
        for i, card in enumerate(
            (self.stat_workers, self.stat_wdomains, self.stat_pages, self.stat_routes)
        ):
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0))

        # Body: tabel Worker/Pages (atas) + tabel Route (bawah)
        body = ctk.CTkFrame(page, fg_color="transparent")
        body.grid(row=2, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=3)
        body.grid_rowconfigure(1, weight=2)

        # --- Tabel Worker & Pages
        card_a = ctk.CTkFrame(
            body, fg_color=COL["card"], corner_radius=16, border_width=1, border_color=COL["border"]
        )
        card_a.grid(row=0, column=0, sticky="nsew", pady=(0, 8))
        card_a.grid_columnconfigure(0, weight=1)
        card_a.grid_rowconfigure(0, weight=1)

        self.wrkr_tree_box = ctk.CTkFrame(card_a, fg_color="transparent")
        self.wrkr_tree_box.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 6))
        self.wrkr_tree_box.grid_columnconfigure(0, weight=1)
        self.wrkr_tree_box.grid_rowconfigure(0, weight=1)

        self.wrkr_tree = ttk.Treeview(
            self.wrkr_tree_box,
            columns=("name", "kind", "domains", "note"),
            show="headings",
            style="CF.Treeview",
            height=8,
        )
        wrkr_scroll = ttk.Scrollbar(self.wrkr_tree_box, orient="vertical", command=self.wrkr_tree.yview)
        self.wrkr_tree.configure(yscrollcommand=wrkr_scroll.set)
        self.wrkr_tree.grid(row=0, column=0, sticky="nsew")
        wrkr_scroll.grid(row=0, column=1, sticky="ns")

        self.wrkr_tree.column("name", width=230, minwidth=140, stretch=True)
        self.wrkr_tree.column("kind", width=90, minwidth=80, stretch=False)
        self.wrkr_tree.column("domains", width=330, minwidth=160, stretch=True)
        self.wrkr_tree.column("note", width=170, minwidth=110, stretch=False)
        self._attach_sort(self.wrkr_tree, [
            ("name", "Nama"),
            ("kind", "Jenis"),
            ("domains", "Domain"),
            ("note", "Keterangan"),
        ])

        self.wrkr_empty = ctk.CTkFrame(card_a, fg_color=COL["card_soft"], corner_radius=12)
        self.wrkr_empty_lbl = _lbl(
            self.wrkr_empty, "Memuat Worker & Pages…", size=14, wraplength=640, justify="center"
        )
        self.wrkr_empty_lbl.pack(padx=24, pady=(24, 6))
        self.wrkr_empty_btn = ctk.CTkButton(
            self.wrkr_empty, text="⟳ Muat Ulang", width=150, height=36, command=self._load_workers
        )
        self.wrkr_empty_btn.pack(pady=(0, 24))

        # --- Tabel Route per zone
        card_b = ctk.CTkFrame(
            body, fg_color=COL["card"], corner_radius=16, border_width=1, border_color=COL["border"]
        )
        card_b.grid(row=1, column=0, sticky="nsew")
        card_b.grid_columnconfigure(0, weight=1)
        card_b.grid_rowconfigure(0, weight=1)

        self.route_tree_box = ctk.CTkFrame(card_b, fg_color="transparent")
        self.route_tree_box.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 12))
        self.route_tree_box.grid_columnconfigure(0, weight=1)
        self.route_tree_box.grid_rowconfigure(0, weight=1)

        self.route_tree = ttk.Treeview(
            self.route_tree_box,
            columns=("zone", "pattern", "script"),
            show="headings",
            style="CF.Treeview",
            height=5,
        )
        route_scroll = ttk.Scrollbar(self.route_tree_box, orient="vertical", command=self.route_tree.yview)
        self.route_tree.configure(yscrollcommand=route_scroll.set)
        self.route_tree.grid(row=0, column=0, sticky="nsew")
        route_scroll.grid(row=0, column=1, sticky="ns")

        self.route_tree.column("zone", width=200, minwidth=130, stretch=True)
        self.route_tree.column("pattern", width=300, minwidth=160, stretch=True)
        self.route_tree.column("script", width=220, minwidth=130, stretch=True)
        self._attach_sort(self.route_tree, [
            ("zone", "Zone"),
            ("pattern", "Pattern Route"),
            ("script", "Worker"),
        ])
        return page

    def _open_workers_dash(self):
        account_id = getattr(self, "_acc_id", "") or ""
        if account_id:
            webbrowser.open(f"https://dash.cloudflare.com/{account_id}/workers-and-pages")
        else:
            webbrowser.open("https://dash.cloudflare.com/")

    def _load_workers(self):
        if not self.client:
            self.wrkr_empty.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 12))
            self.wrkr_tree_box.grid_remove()
            self.wrkr_empty_lbl.configure(
                text="Belum terhubung. Hubungkan token Cloudflare dulu di halaman Koneksi."
            )
            self.wrkr_empty_btn.pack_forget()
            self._set_status("Hubungkan token Cloudflare dulu.", COL["warning"])
            return

        # Tampilkan umpan balik di panel juga; status bar saja mudah terlewat,
        # sehingga klik Muat Ulang tampak tidak melakukan apa pun.
        self._workers_loaded = False
        self.wrkr_empty.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 12))
        self.wrkr_tree_box.grid_remove()
        self.wrkr_empty_lbl.configure(text="Memuat Worker, Pages, dan route dari Cloudflare…")
        self.wrkr_empty_btn.pack_forget()
        self.wrkr_reload_btn.configure(state="disabled", text="Memuat…")

        def work():
            account, scripts, domains, pages, routes = {}, [], [], [], []
            warnings = []
            accounts = self.client.list_accounts()
            account = accounts[0] if accounts else {}
            aid = account.get("id") or ""
            self._acc_id = aid
            if aid:
                # Tiap sumber daya dimuat terpisah agar izin kurang di satu
                # bagian tidak menggagalkan bagian lainnya.
                try:
                    scripts = list(self.client.iter_worker_scripts(aid))
                except CloudflareError as ex:
                    warnings.append(f"Worker: {ex.message}")
                try:
                    domains = list(self.client.iter_worker_domains(aid))
                except CloudflareError as ex:
                    warnings.append(f"Domain Worker: {ex.message}")
                try:
                    pages = list(self.client.iter_pages_projects(aid))
                except CloudflareError as ex:
                    warnings.append(f"Pages: {ex.message}")
            for zone in self.zones:
                try:
                    for route in self.client.iter_zone_workers_routes(zone["id"]):
                        routes.append(
                            {
                                "zone": zone.get("name") or "?",
                                "pattern": route.get("pattern") or "?",
                                "script": route.get("script") or route.get("script_name") or "—",
                            }
                        )
                except CloudflareError:
                    continue  # zone tanpa izin route -> lewati
            return account, scripts, domains, pages, routes, warnings

        def ok(result):
            account, scripts, domains, pages, routes, warnings = result
            self._workers_loaded = True
            self.wrkr_reload_btn.configure(state="normal", text="⟳ Muat Ulang")

            # Gabungkan domain custom dengan worker pemiliknya
            domains_by_script: dict = {}
            loose_domains = []
            for d in domains:
                host = (d.get("hostname") or "").strip()
                script = str(d.get("script") or d.get("script_name") or "").strip()
                if script:
                    domains_by_script.setdefault(script, []).append(host)
                elif host:
                    loose_domains.append(host)

            rows = []
            for s in scripts:
                sid = str(s.get("id") or s.get("name") or "?")
                rows.append(
                    {
                        "name": sid,
                        "kind": "Worker",
                        "domains": ", ".join(domains_by_script.get(sid, [])) or "—",
                        "note": str(s.get("modified_on") or "")[:10] or "—",
                    }
                )
            for host in loose_domains:
                rows.append(
                    {"name": host, "kind": "Domain", "domains": host, "note": "menempel ke worker"}
                )
            for p in pages:
                pds = []
                if p.get("subdomain"):
                    pds.append(str(p["subdomain"]))
                for dom in p.get("domains") or []:
                    pds.append(dom.get("name") if isinstance(dom, dict) else str(dom))
                source = p.get("source") if isinstance(p.get("source"), dict) else {}
                rows.append(
                    {
                        "name": str(p.get("name") or "?"),
                        "kind": "Pages",
                        "domains": ", ".join(pds) or "—",
                        "note": str(source.get("type") or "pages"),
                    }
                )

            self.workers_rows = rows
            self.routes_rows = routes
            self._wrkr_account = account
            self._render_workers()
            self.stat_workers.set(len(scripts), COL["accent"])
            self.stat_wdomains.set(len(domains), COL["success"])
            self.stat_pages.set(len(pages), COL["purple"])
            self.stat_routes.set(len(routes), COL["warning"])
            if warnings:
                self._set_status(
                    f"⚠ {len(scripts)} worker, {len(pages)} Pages, {len(routes)} route — "
                    f"{len(warnings)} bagian gagal (izin kurang).",
                    COL["warning"],
                )
            else:
                self._set_status(
                    f"✓ {len(scripts)} worker, {len(pages)} proyek Pages, {len(routes)} route dimuat.",
                    COL["success"],
                )

        def err(ex):
            self._workers_loaded = True
            self.wrkr_reload_btn.configure(state="normal", text="⟳ Muat Ulang")
            msg = ex.message if isinstance(ex, CloudflareError) else str(ex)
            if isinstance(ex, CloudflareError) and (
                ex.status_code == 403 or "izin" in msg.lower() or "permission" in msg.lower()
            ):
                hint = (
                    "Izin token belum cukup untuk halaman ini.\n\n"
                    "Tambahkan izin berikut saat membuat API token:\n"
                    "• Account → Account Settings → Read\n"
                    "• Workers Scripts → Read\n"
                    "• Workers Routes → Read\n"
                    "• Pages → Read\n\n"
                    f"Detail: {msg}"
                )
            else:
                hint = f"Gagal memuat Workers & Pages:\n{msg}"
            self.wrkr_empty.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 12))
            self.wrkr_tree_box.grid_remove()
            self.wrkr_empty_lbl.configure(text=hint)
            self._set_status(f"✕ {msg}", COL["danger"])

        self._bg(work, ok, on_err=err, busy="Memuat Workers & Pages…")

    def _render_workers(self):
        tree = self.wrkr_tree
        tree.delete(*tree.get_children())
        query = ""
        try:
            query = self.wrkr_search.get().strip().lower()
        except Exception:
            pass
        shown = 0
        for row in self.workers_rows:
            haystack = " ".join(
                str(row.get(k) or "") for k in ("name", "kind", "domains", "note")
            ).lower()
            if query and query not in haystack:
                continue
            shown += 1
            tree.insert(
                "",
                "end",
                values=(row.get("name"), row.get("kind"), row.get("domains"), row.get("note")),
            )

        rtree = self.route_tree
        rtree.delete(*rtree.get_children())
        routes_shown = 0
        for row in self.routes_rows:
            haystack = " ".join(str(row.get(k) or "") for k in ("zone", "pattern", "script")).lower()
            if query and query not in haystack:
                continue
            routes_shown += 1
            rtree.insert("", "end", values=(row.get("zone"), row.get("pattern"), row.get("script")))

        if shown == 0:
            self.wrkr_tree_box.grid_remove()
            self.wrkr_empty.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 12))
            if self.workers_rows:
                self.wrkr_empty_lbl.configure(text=f"Tidak ada yang cocok dengan “{query}”.")
                self.wrkr_empty_btn.pack_forget()
            else:
                self.wrkr_empty_lbl.configure(
                    text=(
                        "Belum ada Worker atau proyek Pages di akun ini.\n"
                        "Buat Worker pertama di dashboard Cloudflare, lalu muat ulang."
                    )
                )
                self.wrkr_empty_btn.pack(pady=(0, 24))
        else:
            self.wrkr_empty.grid_remove()
            self.wrkr_tree_box.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 6))

    # -------------------------------------------------------- halaman Workers KV
    def _build_kv_page(self):
        page = ctk.CTkFrame(self.content, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(2, weight=1)

        # Toolbar
        tb = ctk.CTkFrame(page, fg_color="transparent")
        tb.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        tb.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(tb, text="Namespace:", font=font(13), text_color=COL["muted"]).grid(
            row=0, column=0, padx=(0, 8)
        )
        self.kv_ns_menu = ctk.CTkOptionMenu(
            tb, width=260, height=40, font=font(13), command=self._on_kv_ns_change
        )
        self.kv_ns_menu.grid(row=0, column=1, sticky="w")
        self.kv_ns_menu.set("— pilih namespace —")

        self.kv_search = ctk.CTkEntry(
            tb, placeholder_text="Cari key…", height=40, font=font(14), width=240
        )
        self.kv_search.grid(row=0, column=2, padx=(12, 0))
        self.kv_search.bind("<KeyRelease>", lambda _e: self._render_kv_keys())

        ctk.CTkButton(
            tb,
            text="⟳ Muat Ulang",
            width=130,
            height=40,
            font=font(13),
            fg_color=COL["card"],
            text_color=COL["text"],
            border_width=1,
            border_color=COL["border"],
            hover_color=COL["accent_soft"],
            command=self._load_kv_namespaces,
        ).grid(row=0, column=3, padx=(12, 0))

        # Statistik
        stats = ctk.CTkFrame(page, fg_color="transparent")
        stats.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        for i in range(3):
            stats.grid_columnconfigure(i, weight=1, uniform="kvstat")
        self.stat_kv_ns = StatCard(stats, "Namespace", "0", COL["accent"])
        self.stat_kv_keys = StatCard(stats, "Key Ditampilkan", "0", COL["success"])
        self.stat_kv_sel = StatCard(stats, "Key Terpilih", "—", COL["purple"])
        for i, card in enumerate((self.stat_kv_ns, self.stat_kv_keys, self.stat_kv_sel)):
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0))

        # Body: tabel key (kiri) + panel value (kanan)
        body = ctk.CTkFrame(page, fg_color="transparent")
        body.grid(row=2, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=3)
        body.grid_columnconfigure(1, weight=2)
        body.grid_rowconfigure(0, weight=1)

        # --- Tabel key
        card_a = ctk.CTkFrame(
            body, fg_color=COL["card"], corner_radius=16, border_width=1, border_color=COL["border"]
        )
        card_a.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        card_a.grid_columnconfigure(0, weight=1)
        card_a.grid_rowconfigure(0, weight=1)

        self.kv_tree_box = ctk.CTkFrame(card_a, fg_color="transparent")
        self.kv_tree_box.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 6))
        self.kv_tree_box.grid_columnconfigure(0, weight=1)
        self.kv_tree_box.grid_rowconfigure(0, weight=1)

        self.kv_tree = ttk.Treeview(
            self.kv_tree_box,
            columns=("key", "size", "expiration"),
            show="headings",
            style="CF.Treeview",
            height=12,
        )
        kv_scroll = ttk.Scrollbar(self.kv_tree_box, orient="vertical", command=self.kv_tree.yview)
        self.kv_tree.configure(yscrollcommand=kv_scroll.set)
        self.kv_tree.grid(row=0, column=0, sticky="nsew")
        kv_scroll.grid(row=0, column=1, sticky="ns")

        self.kv_tree.column("key", width=320, minwidth=180, stretch=True)
        self.kv_tree.column("size", width=90, minwidth=70, stretch=False)
        self.kv_tree.column("expiration", width=140, minwidth=100, stretch=False)
        self._attach_sort(self.kv_tree, [
            ("key", "Key"),
            ("size", "Ukuran"),
            ("expiration", "Kedaluwarsa"),
        ])
        self.kv_tree.bind("<<TreeviewSelect>>", self._on_kv_select)

        # Aksi key
        kv_actions = ctk.CTkFrame(card_a, fg_color="transparent")
        kv_actions.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 12))
        ctk.CTkButton(
            kv_actions, text="＋ Key Baru", width=120, height=36, font=font(13),
            command=self._kv_new_key_dialog,
        ).pack(side="left")
        ctk.CTkButton(
            kv_actions, text="🗑 Hapus Key", width=120, height=36, font=font(13),
            fg_color=COL["danger"], hover_color="#b33a3a",
            command=self._kv_delete_key,
        ).pack(side="left", padx=(8, 0))
        ctk.CTkButton(
            kv_actions, text="⟳ Muat Key", width=120, height=36, font=font(13),
            fg_color=COL["card"], text_color=COL["text"], border_width=1,
            border_color=COL["border"], hover_color=COL["accent_soft"],
            command=lambda: self._load_kv_keys(),
        ).pack(side="left", padx=(8, 0))

        self.kv_empty = ctk.CTkFrame(card_a, fg_color=COL["card_soft"], corner_radius=12)
        self.kv_empty_lbl = _lbl(
            self.kv_empty, "Pilih namespace untuk melihat key.", size=14, wraplength=480, justify="center"
        )
        self.kv_empty_lbl.pack(padx=24, pady=(24, 24))

        # --- Panel value
        card_b = ctk.CTkFrame(
            body, fg_color=COL["card"], corner_radius=16, border_width=1, border_color=COL["border"]
        )
        card_b.grid(row=0, column=1, sticky="nsew")
        card_b.grid_columnconfigure(0, weight=1)
        card_b.grid_rowconfigure(1, weight=1)

        self.kv_val_title = _lbl(card_b, "Isi Key", size=14, weight="bold")
        self.kv_val_title.grid(row=0, column=0, sticky="w", padx=14, pady=(12, 6))

        self.kv_val_text = ctk.CTkTextbox(card_b, font=font(13), wrap="word")
        self.kv_val_text.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 6))
        self.kv_val_text.insert("1.0", "Pilih key di tabel untuk melihat isinya.")
        self.kv_val_text.configure(state="disabled")

        kv_val_actions = ctk.CTkFrame(card_b, fg_color="transparent")
        kv_val_actions.grid(row=2, column=0, sticky="ew", padx=14, pady=(0, 12))
        ctk.CTkButton(
            kv_val_actions, text="💾 Simpan Perubahan", width=170, height=36, font=font(13),
            command=self._kv_save_value,
        ).pack(side="left")
        ctk.CTkButton(
            kv_val_actions, text="📋 Salin", width=100, height=36, font=font(13),
            fg_color=COL["card"], text_color=COL["text"], border_width=1,
            border_color=COL["border"], hover_color=COL["accent_soft"],
            command=self._kv_copy_value,
        ).pack(side="left", padx=(8, 0))
        return page

    def _on_kv_ns_change(self, choice: str):
        ns = next((n for n in self.kv_namespaces if n.get("title") == choice), None)
        if ns:
            self.kv_ns_id = str(ns.get("id") or "")
            self._load_kv_keys()

    def _load_kv_namespaces(self):
        if not self.client:
            self.kv_empty.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 12))
            self.kv_tree_box.grid_remove()
            self.kv_empty_lbl.configure(
                text="Belum terhubung. Hubungkan token Cloudflare dulu di halaman Koneksi."
            )
            self._set_status("Hubungkan token Cloudflare dulu.", COL["warning"])
            return

        def work():
            if not self._acc_id:
                accounts = self.client.list_accounts()
                self._acc_id = accounts[0].get("id", "") if accounts else ""
            if not self._acc_id:
                return []
            return list(self.client.iter_kv_namespaces(self._acc_id))

        def ok(namespaces):
            self.kv_namespaces = namespaces
            self._kv_loaded = True
            self.stat_kv_ns.set(len(namespaces), COL["accent"])
            titles = [str(n.get("title") or n.get("id") or "?") for n in namespaces]
            if titles:
                self.kv_ns_menu.configure(values=titles)
                if not self.kv_ns_id or not any(str(n.get("id")) == self.kv_ns_id for n in namespaces):
                    self.kv_ns_id = str(namespaces[0].get("id") or "")
                    self.kv_ns_menu.set(titles[0])
                self._load_kv_keys()
            else:
                self.kv_ns_menu.set("— tidak ada namespace —")
                self.kv_empty.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 12))
                self.kv_tree_box.grid_remove()
                self.kv_empty_lbl.configure(
                    text=(
                        "Belum ada namespace Workers KV di akun ini.\n"
                        "Buat namespace di dashboard Cloudflare (Workers & Pages → KV), lalu muat ulang."
                    )
                )
            self._set_status(f"✓ {len(namespaces)} namespace KV dimuat.", COL["success"])

        def err(ex):
            self._kv_loaded = True
            msg = ex.message if isinstance(ex, CloudflareError) else str(ex)
            hint = msg
            if isinstance(ex, CloudflareError) and ex.status_code == 403:
                hint = (
                    "Izin token belum cukup untuk Workers KV.\n\n"
                    "Tambahkan izin: Workers KV Storage → Read dan Edit.\n\n"
                    f"Detail: {msg}"
                )
            self.kv_empty.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 12))
            self.kv_tree_box.grid_remove()
            self.kv_empty_lbl.configure(text=hint)
            self._set_status(f"✕ {msg}", COL["danger"])

        self._bg(work, ok, on_err=err, busy="Memuat namespace Workers KV…")

    def _load_kv_keys(self, prefix: str = ""):
        if not self.client or not self.kv_ns_id or not self._acc_id:
            return

        def work():
            return list(self.client.iter_kv_keys(self._acc_id, self.kv_ns_id, prefix=prefix))

        def ok(keys):
            self.kv_keys = keys
            self._render_kv_keys()
            self._set_status(f"✓ {len(keys)} key dimuat.", COL["success"])

        def err(ex):
            msg = ex.message if isinstance(ex, CloudflareError) else str(ex)
            self.kv_empty.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 12))
            self.kv_tree_box.grid_remove()
            self.kv_empty_lbl.configure(text=f"Gagal memuat key KV:\n{msg}")
            self._set_status(f"✕ {msg}", COL["danger"])

        self._bg(work, ok, on_err=err, busy="Memuat key KV…")

    def _render_kv_keys(self):
        tree = self.kv_tree
        tree.delete(*tree.get_children())
        query = ""
        try:
            query = self.kv_search.get().strip().lower()
        except Exception:
            pass
        shown = 0
        for k in self.kv_keys:
            key = str(k.get("name") or k.get("key") or "")
            if query and query not in key.lower():
                continue
            shown += 1
            expiration = str(k.get("expiration") or "—")
            if expiration != "—" and expiration.isdigit():
                import datetime as _dt

                try:
                    expiration = _dt.datetime.fromtimestamp(int(expiration)).strftime("%Y-%m-%d %H:%M")
                except Exception:
                    pass
            tree.insert("", "end", values=(key, format_size(int(k.get("size") or 0)), expiration))

        self.stat_kv_keys.set(shown, COL["success"])
        if shown == 0:
            self.kv_tree_box.grid_remove()
            self.kv_empty.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 12))
            if self.kv_keys:
                self.kv_empty_lbl.configure(text=f"Tidak ada key yang cocok dengan “{query}”.")
            else:
                self.kv_empty_lbl.configure(
                    text="Namespace ini kosong. Klik “＋ Key Baru” untuk menambah."
                )
        else:
            self.kv_empty.grid_remove()
            self.kv_tree_box.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 6))

    def _on_kv_select(self, _event=None):
        sel = self.kv_tree.selection()
        if not sel:
            return
        key = self.kv_tree.item(sel[0], "values")[0]
        self.stat_kv_sel.set(key[:30] + ("…" if len(key) > 30 else ""), COL["purple"])
        self.kv_val_title.configure(text=f"Isi: {key}")

        def work():
            return self.client.get_kv_value(self._acc_id, self.kv_ns_id, key)

        def ok(value):
            self.kv_val_text.configure(state="normal")
            self.kv_val_text.delete("1.0", "end")
            self.kv_val_text.insert("1.0", value)
            self.kv_val_text.configure(state="disabled")

        def err(ex):
            msg = ex.message if isinstance(ex, CloudflareError) else str(ex)
            self.kv_val_text.configure(state="normal")
            self.kv_val_text.delete("1.0", "end")
            self.kv_val_text.insert("1.0", f"Gagal membaca value:\n{msg}")
            self.kv_val_text.configure(state="disabled")

        self._bg(work, ok, on_err=err, busy=f"Membaca value “{key}”…")

    def _kv_save_value(self):
        sel = self.kv_tree.selection()
        if not sel:
            messagebox.showwarning("Key Belum Dipilih", "Pilih key di tabel dulu.", parent=self)
            return
        key = self.kv_tree.item(sel[0], "values")[0]
        value = self.kv_val_text.get("1.0", "end").rstrip("\n")

        def work():
            self.client.put_kv_value(self._acc_id, self.kv_ns_id, key, value)
            return key

        def ok(saved_key):
            self._set_status(f"✓ Value “{saved_key}” disimpan.", COL["success"])
            messagebox.showinfo("Tersimpan", f"Value “{saved_key}” berhasil disimpan.", parent=self)

        def err(ex):
            msg = ex.message if isinstance(ex, CloudflareError) else str(ex)
            messagebox.showerror("Gagal Menyimpan", f"Cloudflare menolak:\n{msg}", parent=self)

        self._bg(work, ok, on_err=err, busy="Menyimpan value KV…")

    def _kv_copy_value(self):
        value = self.kv_val_text.get("1.0", "end").rstrip("\n")
        if not value:
            messagebox.showinfo("Kosong", "Tidak ada isinya untuk disalin.", parent=self)
            return
        self.clipboard_clear()
        self.clipboard_append(value)
        self._set_status("✓ Value disalin ke clipboard.", COL["success"])

    def _kv_new_key_dialog(self):
        if not self.client or not self.kv_ns_id:
            messagebox.showwarning(
                "Belum Siap", "Pilih namespace KV dulu dan pastikan sudah terhubung.", parent=self
            )
            return
        modal = ctk.CTkToplevel(self)
        modal.title("Key KV Baru")
        modal.geometry("520x420")
        modal.grab_set()
        frm = ctk.CTkFrame(modal, fg_color="transparent")
        frm.pack(fill="both", expand=True, padx=20, pady=16)
        frm.grid_columnconfigure(0, weight=1)
        frm.grid_rowconfigure(3, weight=1)

        _lbl(frm, "Key:", size=13, weight="bold").grid(row=0, column=0, sticky="w")
        key_entry = ctk.CTkEntry(frm, height=38, font=font(14), placeholder_text="mis. config/app.json")
        key_entry.grid(row=1, column=0, sticky="ew", pady=(2, 10))

        _lbl(frm, "Value:", size=13, weight="bold").grid(row=2, column=0, sticky="w")
        val_box = ctk.CTkTextbox(frm, font=font(13), wrap="word")
        val_box.grid(row=3, column=0, sticky="nsew", pady=(2, 12))

        def save():
            key = key_entry.get().strip()
            if not key:
                messagebox.showwarning("Key Kosong", "Isi nama key-nya dulu.", parent=modal)
                return
            value = val_box.get("1.0", "end").rstrip("\n")

            def work():
                self.client.put_kv_value(self._acc_id, self.kv_ns_id, key, value)
                return key

            def ok(saved_key):
                modal.destroy()
                self._set_status(f"✓ Key “{saved_key}” dibuat.", COL["success"])
                self._load_kv_keys()

            def err(ex):
                msg = ex.message if isinstance(ex, CloudflareError) else str(ex)
                messagebox.showerror("Gagal Membuat Key", f"Cloudflare menolak:\n{msg}", parent=modal)

            self._bg(work, ok, on_err=err, busy="Membuat key KV…")

        btns = ctk.CTkFrame(frm, fg_color="transparent")
        btns.grid(row=4, column=0, sticky="ew")
        ctk.CTkButton(btns, text="💾 Simpan", width=130, height=38, command=save).pack(side="right")
        ctk.CTkButton(
            btns, text="Batal", width=90, height=38, fg_color=COL["card"],
            text_color=COL["text"], border_width=1, border_color=COL["border"],
            command=modal.destroy,
        ).pack(side="right", padx=(0, 8))

    def _kv_delete_key(self):
        sel = self.kv_tree.selection()
        if not sel:
            messagebox.showwarning("Key Belum Dipilih", "Pilih key di tabel dulu.", parent=self)
            return
        key = self.kv_tree.item(sel[0], "values")[0]
        if not messagebox.askyesno(
            "Hapus Key", f"Hapus key “{key}” beserta value-nya?\nTindakan ini tidak bisa dibatalkan.", parent=self
        ):
            return

        def work():
            self.client.delete_kv_value(self._acc_id, self.kv_ns_id, key)
            return key

        def ok(deleted_key):
            self._set_status(f"✓ Key “{deleted_key}” dihapus.", COL["success"])
            self.kv_val_title.configure(text="Isi Key")
            self.kv_val_text.configure(state="normal")
            self.kv_val_text.delete("1.0", "end")
            self.kv_val_text.insert("1.0", "Pilih key di tabel untuk melihat isinya.")
            self.kv_val_text.configure(state="disabled")
            self.stat_kv_sel.set("—", COL["purple"])
            self._load_kv_keys()

        def err(ex):
            msg = ex.message if isinstance(ex, CloudflareError) else str(ex)
            messagebox.showerror("Gagal Menghapus", f"Cloudflare menolak:\n{msg}", parent=self)

        self._bg(work, ok, on_err=err, busy="Menghapus key KV…")

    # ---------------------------------------------------------- halaman R2
    def _build_r2_page(self):
        page = ctk.CTkFrame(self.content, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(2, weight=1)

        # Kartu kredensial R2 (tampil bila belum diisi)
        self.r2_cred_card = ctk.CTkFrame(
            page, fg_color=COL["card"], corner_radius=16, border_width=1, border_color=COL["warning"]
        )
        self.r2_cred_card.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        self.r2_cred_card.grid_columnconfigure(1, weight=1)
        _lbl(
            self.r2_cred_card,
            "🔑 Kredensial R2 belum diisi. R2 memakai S3 API — buat token di "
            "dash.cloudflare.com → R2 → Manage R2 API Tokens (Object Read & Write), "
            "lalu isi di bawah.",
            size=13, wraplength=760,
        ).grid(row=0, column=0, columnspan=3, sticky="w", padx=16, pady=(12, 6))

        r2_fields = ctk.CTkFrame(self.r2_cred_card, fg_color="transparent")
        r2_fields.grid(row=1, column=0, columnspan=3, sticky="ew", padx=16, pady=(0, 6))
        r2_fields.grid_columnconfigure(1, weight=1)
        r2_fields.grid_columnconfigure(3, weight=1)

        _lbl(r2_fields, "Account ID:", size=12).grid(row=0, column=0, sticky="w", padx=(0, 6))
        self.r2_acc_entry = ctk.CTkEntry(r2_fields, height=36, font=font(13), width=280)
        self.r2_acc_entry.grid(row=0, column=1, sticky="ew", padx=(0, 16))

        _lbl(r2_fields, "Access Key ID:", size=12).grid(row=0, column=2, sticky="w", padx=(0, 6))
        self.r2_key_entry = ctk.CTkEntry(r2_fields, height=36, font=font(13), width=220)
        self.r2_key_entry.grid(row=0, column=3, sticky="ew")

        _lbl(r2_fields, "Secret Access Key:", size=12).grid(row=1, column=0, sticky="w", padx=(0, 6), pady=(8, 0))
        self.r2_sec_entry = ctk.CTkEntry(r2_fields, height=36, font=font(13), width=280, show="*")
        self.r2_sec_entry.grid(row=1, column=1, sticky="ew", padx=(0, 16), pady=(8, 0))

        ctk.CTkButton(
            r2_fields, text="💾 Simpan Kredensial", width=170, height=36, font=font(13),
            command=self._r2_save_credentials,
        ).grid(row=1, column=2, columnspan=2, sticky="w", pady=(8, 0))

        # Toolbar
        tb = ctk.CTkFrame(page, fg_color="transparent")
        tb.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        tb.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(tb, text="Bucket:", font=font(13), text_color=COL["muted"]).grid(
            row=0, column=0, padx=(0, 8)
        )
        self.r2_bucket_menu = ctk.CTkOptionMenu(
            tb, width=240, height=40, font=font(13), command=self._on_r2_bucket_change
        )
        self.r2_bucket_menu.grid(row=0, column=1, sticky="w")
        self.r2_bucket_menu.set("— pilih bucket —")

        self.r2_path_lbl = ctk.CTkLabel(tb, text="Path: /", font=font(13), text_color=COL["muted"])
        self.r2_path_lbl.grid(row=0, column=2, padx=(16, 0))

        ctk.CTkButton(
            tb, text="⬆ Upload", width=120, height=40, font=font(13),
            command=self._r2_upload_dialog,
        ).grid(row=0, column=3, padx=(12, 0))
        ctk.CTkButton(
            tb, text="📂 Folder Baru", width=130, height=40, font=font(13),
            fg_color=COL["card"], text_color=COL["text"], border_width=1,
            border_color=COL["border"], hover_color=COL["accent_soft"],
            command=self._r2_new_folder,
        ).grid(row=0, column=4, padx=(8, 0))
        ctk.CTkButton(
            tb, text="⟳ Muat Ulang", width=130, height=40, font=font(13),
            fg_color=COL["card"], text_color=COL["text"], border_width=1,
            border_color=COL["border"], hover_color=COL["accent_soft"],
            command=self._load_r2_buckets,
        ).grid(row=0, column=5, padx=(8, 0))

        # Statistik
        stats = ctk.CTkFrame(page, fg_color="transparent")
        stats.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        for i in range(3):
            stats.grid_columnconfigure(i, weight=1, uniform="r2stat")
        self.stat_r2_buckets = StatCard(stats, "Bucket", "0", COL["accent"])
        self.stat_r2_objects = StatCard(stats, "File Ditampilkan", "0", COL["success"])
        self.stat_r2_size = StatCard(stats, "Total Ukuran", "0 B", COL["purple"])
        for i, card in enumerate((self.stat_r2_buckets, self.stat_r2_objects, self.stat_r2_size)):
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0))

        # Body tabel object
        body = ctk.CTkFrame(page, fg_color="transparent")
        body.grid(row=3, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)

        card = ctk.CTkFrame(
            body, fg_color=COL["card"], corner_radius=16, border_width=1, border_color=COL["border"]
        )
        card.grid(row=0, column=0, sticky="nsew")
        card.grid_columnconfigure(0, weight=1)
        card.grid_rowconfigure(0, weight=1)

        self.r2_tree_box = ctk.CTkFrame(card, fg_color="transparent")
        self.r2_tree_box.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 6))
        self.r2_tree_box.grid_columnconfigure(0, weight=1)
        self.r2_tree_box.grid_rowconfigure(0, weight=1)

        self.r2_tree = ttk.Treeview(
            self.r2_tree_box,
            columns=("name", "size", "modified"),
            show="headings",
            style="CF.Treeview",
            height=14,
        )
        r2_scroll = ttk.Scrollbar(self.r2_tree_box, orient="vertical", command=self.r2_tree.yview)
        self.r2_tree.configure(yscrollcommand=r2_scroll.set)
        self.r2_tree.grid(row=0, column=0, sticky="nsew")
        r2_scroll.grid(row=0, column=1, sticky="ns")

        self.r2_tree.column("name", width=420, minwidth=220, stretch=True)
        self.r2_tree.column("size", width=110, minwidth=80, stretch=False)
        self.r2_tree.column("modified", width=180, minwidth=130, stretch=False)
        self._attach_sort(self.r2_tree, [
            ("name", "Nama"),
            ("size", "Ukuran"),
            ("modified", "Diubah"),
        ])
        self.r2_tree.bind("<Double-1>", self._on_r2_double_click)

        # Aksi
        r2_actions = ctk.CTkFrame(card, fg_color="transparent")
        r2_actions.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 12))
        ctk.CTkButton(
            r2_actions, text="⬇ Download", width=130, height=36, font=font(13),
            command=self._r2_download,
        ).pack(side="left")
        ctk.CTkButton(
            r2_actions, text="🗑 Hapus", width=110, height=36, font=font(13),
            fg_color=COL["danger"], hover_color="#b33a3a",
            command=self._r2_delete,
        ).pack(side="left", padx=(8, 0))
        ctk.CTkButton(
            r2_actions, text="⬆ Upload ke Sini", width=150, height=36, font=font(13),
            command=lambda: self._r2_upload_dialog(prefix=self.r2_prefix),
        ).pack(side="left", padx=(8, 0))
        ctk.CTkButton(
            r2_actions, text="⬆ Folder Induk", width=140, height=36, font=font(13),
            fg_color=COL["card"], text_color=COL["text"], border_width=1,
            border_color=COL["border"], hover_color=COL["accent_soft"],
            command=self._r2_go_up,
        ).pack(side="left", padx=(8, 0))

        self.r2_empty = ctk.CTkFrame(card, fg_color=COL["card_soft"], corner_radius=12)
        self.r2_empty_lbl = _lbl(
            self.r2_empty, "Masukkan kredensial R2 lalu pilih bucket.", size=14, wraplength=560, justify="center"
        )
        self.r2_empty_lbl.pack(padx=24, pady=(24, 24))
        return page

    def _r2_client(self):
        creds = self.config_mgr.r2_credentials
        if not (creds["account_id"] and creds["access_key_id"] and creds["secret"]):
            return None
        return R2Client(creds["account_id"], creds["access_key_id"], creds["secret"])

    def _r2_save_credentials(self):
        self.config_mgr.r2_credentials = {
            "account_id": self.r2_acc_entry.get().strip(),
            "access_key_id": self.r2_key_entry.get().strip(),
            "secret": self.r2_sec_entry.get().strip(),
        }
        self.config_mgr.save()
        self._set_status("✓ Kredensial R2 tersimpan (terenkripsi).", COL["success"])
        self._load_r2_buckets()

    def _r2_refresh_cred_ui(self):
        creds = self.config_mgr.r2_credentials
        has = bool(creds["account_id"] and creds["access_key_id"] and creds["secret"])
        if has:
            self.r2_cred_card.grid_remove()
        else:
            self.r2_cred_card.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        # Prefill bila kosong (jangan tampilkan secret)
        if not self.r2_acc_entry.get():
            self.r2_acc_entry.insert(0, creds["account_id"])
        if not self.r2_key_entry.get():
            self.r2_key_entry.insert(0, creds["access_key_id"])

    def _load_r2_buckets(self):
        self._r2_refresh_cred_ui()
        client = self._r2_client()
        if not client:
            self.r2_empty.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 12))
            self.r2_tree_box.grid_remove()
            self.r2_empty_lbl.configure(
                text="Isi kredensial R2 (Account ID, Access Key, Secret) di atas, lalu muat ulang."
            )
            self._set_status("Kredensial R2 belum diisi.", COL["warning"])
            return

        def work():
            return client.list_buckets()

        def ok(buckets):
            self.r2_buckets = buckets
            self._r2_loaded = True
            self.stat_r2_buckets.set(len(buckets), COL["accent"])
            names = [b.get("name") or "?" for b in buckets]
            if names:
                self.r2_bucket_menu.configure(values=names)
                if not self.r2_bucket or self.r2_bucket not in names:
                    self.r2_bucket = names[0]
                    self.r2_bucket_menu.set(names[0])
                self.r2_prefix = ""
                self._load_r2_objects()
            else:
                self.r2_bucket_menu.set("— tidak ada bucket —")
                self.r2_empty.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 12))
                self.r2_tree_box.grid_remove()
                self.r2_empty_lbl.configure(
                    text=(
                        "Belum ada bucket di R2.\n"
                        "Buat bucket di dashboard Cloudflare (R2 → Create Bucket), lalu muat ulang."
                    )
                )
            self._set_status(f"✓ {len(buckets)} bucket R2 dimuat.", COL["success"])

        def err(ex):
            self._r2_loaded = True
            msg = ex.message if isinstance(ex, R2Error) else str(ex)
            self.r2_empty.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 12))
            self.r2_tree_box.grid_remove()
            self.r2_empty_lbl.configure(text=f"Gagal memuat bucket R2:\n{msg}")
            self._set_status(f"✕ {msg}", COL["danger"])

        self._bg(work, ok, on_err=err, busy="Memuat bucket R2…")

    def _on_r2_bucket_change(self, name: str):
        self.r2_bucket = name
        self.r2_prefix = ""
        self._load_r2_objects()

    def _load_r2_objects(self):
        client = self._r2_client()
        if not client or not self.r2_bucket:
            return
        prefix = self.r2_prefix

        def work():
            page_data = client.list_objects(self.r2_bucket, prefix=prefix, delimiter="/")
            return page_data

        def ok(page_data):
            self.r2_objects = page_data.get("objects") or []
            self.r2_prefixes = page_data.get("prefixes") or []
            self.r2_path_lbl.configure(text=f"Path: /{prefix}")
            self._render_r2_objects()

        def err(ex):
            msg = ex.message if isinstance(ex, R2Error) else str(ex)
            self.r2_empty.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 12))
            self.r2_tree_box.grid_remove()
            self.r2_empty_lbl.configure(text=f"Gagal memuat isi bucket:\n{msg}")
            self._set_status(f"✕ {msg}", COL["danger"])

        self._bg(work, ok, on_err=err, busy=f"Memuat /{prefix} …")

    def _render_r2_objects(self):
        tree = self.r2_tree
        tree.delete(*tree.get_children())
        total_size = 0
        # Folder dulu
        for p in self.r2_prefixes:
            display = p[len(self.r2_prefix):] if p.startswith(self.r2_prefix) else p
            tree.insert("", "end", values=(f"📁 {display}", "—", "—"))
        # Lalu file
        for obj in self.r2_objects:
            key = obj.get("key") or ""
            display = key[len(self.r2_prefix):] if key.startswith(self.r2_prefix) else key
            if not display:
                continue  # skip placeholder folder object
            size = int(obj.get("size") or 0)
            total_size += size
            modified = str(obj.get("modified") or "")[:19].replace("T", " ")
            tree.insert("", "end", values=(f"📄 {display}", format_size(size), modified))

        shown = len(self.r2_prefixes) + len([o for o in self.r2_objects if o.get("key", "").replace(self.r2_prefix, "")])
        self.stat_r2_objects.set(shown, COL["success"])
        self.stat_r2_size.set(format_size(total_size), COL["purple"])

        if shown == 0 and not self.r2_prefixes:
            self.r2_tree_box.grid_remove()
            self.r2_empty.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 12))
            if self.r2_prefix:
                self.r2_empty_lbl.configure(
                    text=f"Folder “/{self.r2_prefix}” kosong. Klik “⬆ Folder Induk” untuk kembali."
                )
            else:
                self.r2_empty_lbl.configure(
                    text="Bucket ini kosong. Klik “⬆ Upload” untuk menambah file."
                )
        else:
            self.r2_empty.grid_remove()
            self.r2_tree_box.grid(row=0, column=0, sticky="nsew", padx=14, pady=(12, 6))

    def _r2_go_up(self):
        if not self.r2_prefix:
            return
        parts = self.r2_prefix.rstrip("/").split("/")
        self.r2_prefix = "/".join(parts[:-1]) + "/" if len(parts) > 1 else ""
        self._load_r2_objects()

    def _r2_selected(self):
        sel = self.r2_tree.selection()
        if not sel:
            return None, None
        raw = self.r2_tree.item(sel[0], "values")[0]
        name = raw[2:].strip() if raw[:2] in ("📁", "📄") else raw
        if raw.startswith("📁"):
            return "folder", name
        return "file", name

    def _on_r2_double_click(self, _event=None):
        kind, name = self._r2_selected()
        if kind == "folder":
            self.r2_prefix = self.r2_prefix + name if self.r2_prefix else name
            if not self.r2_prefix.endswith("/"):
                self.r2_prefix += "/"
            self._load_r2_objects()
        elif kind == "file":
            self._r2_download()

    def _r2_download(self):
        kind, name = self._r2_selected()
        if kind != "file":
            messagebox.showinfo("Pilih File", "Pilih satu file (📄) untuk didownload.", parent=self)
            return
        key = self.r2_prefix + name
        client = self._r2_client()
        if not client:
            return
        from tkinter import filedialog

        dest = filedialog.asksaveasfilename(
            parent=self, title="Simpan File R2", initialfile=name.split("/")[-1]
        )
        if not dest:
            return

        def work():
            data = client.get_object(self.r2_bucket, key)
            Path(dest).write_bytes(data)
            return len(data)

        def ok(nbytes):
            self._set_status(f"✓ Di-download: {name} ({format_size(nbytes)})", COL["success"])
            messagebox.showinfo("Berhasil", f"File disimpan ke:\n{dest}", parent=self)

        def err(ex):
            msg = ex.message if isinstance(ex, R2Error) else str(ex)
            messagebox.showerror("Gagal Download", f"R2 menolak:\n{msg}", parent=self)

        self._bg(work, ok, on_err=err, busy=f"Mendownload {name}…")

    def _r2_delete(self):
        kind, name = self._r2_selected()
        if not kind:
            messagebox.showwarning("Belum Dipilih", "Pilih file atau folder dulu.", parent=self)
            return
        client = self._r2_client()
        if not client:
            return
        if kind == "folder":
            prefix = self.r2_prefix + name + "/"
            if not messagebox.askyesno(
                "Hapus Folder",
                f"Hapus SELURUH isi folder “/{prefix}”?\nTindakan ini tidak bisa dibatalkan.",
                parent=self,
            ):
                return

            def work():
                return client.delete_prefix(self.r2_bucket, prefix)

            def ok(count):
                self._set_status(f"✓ {count} file di folder “/{prefix}” dihapus.", COL["success"])
                self._load_r2_objects()

            def err(ex):
                msg = ex.message if isinstance(ex, R2Error) else str(ex)
                messagebox.showerror("Gagal Menghapus", f"R2 menolak:\n{msg}", parent=self)

            self._bg(work, ok, on_err=err, busy=f"Menghapus folder {prefix}…")
        else:
            key = self.r2_prefix + name
            if not messagebox.askyesno(
                "Hapus File", f"Hapus file “{key}”?\nTindakan ini tidak bisa dibatalkan.", parent=self
            ):
                return

            def work():
                client.delete_object(self.r2_bucket, key)
                return key

            def ok(deleted):
                self._set_status(f"✓ {deleted} dihapus.", COL["success"])
                self._load_r2_objects()

            def err(ex):
                msg = ex.message if isinstance(ex, R2Error) else str(ex)
                messagebox.showerror("Gagal Menghapus", f"R2 menolak:\n{msg}", parent=self)

            self._bg(work, ok, on_err=err, busy="Menghapus file…")

    def _r2_upload_dialog(self, prefix: str = ""):
        client = self._r2_client()
        if not client or not self.r2_bucket:
            messagebox.showwarning(
                "Belum Siap", "Isi kredensial R2 dan pilih bucket dulu.", parent=self
            )
            return
        from tkinter import filedialog

        src = filedialog.askopenfilename(parent=self, title="Pilih File untuk Diupload")
        if not src:
            return
        file_path = Path(src)
        key = (prefix if prefix is not None else self.r2_prefix) + file_path.name

        import mimetypes

        ctype = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"

        def work():
            data = file_path.read_bytes()
            client.put_object(self.r2_bucket, key, data, content_type=ctype)
            return len(data)

        def ok(nbytes):
            self._set_status(f"✓ Upload {key} ({format_size(nbytes)}) berhasil.", COL["success"])
            self._load_r2_objects()

        def err(ex):
            msg = ex.message if isinstance(ex, R2Error) else str(ex)
            messagebox.showerror("Gagal Upload", f"R2 menolak:\n{msg}", parent=self)

        self._bg(work, ok, on_err=err, busy=f"Mengupload {file_path.name}…")

    def _r2_new_folder(self):
        if not self.r2_bucket:
            messagebox.showwarning("Pilih Bucket", "Pilih bucket dulu.", parent=self)
            return
        name = simpledialog.askstring(
            "Folder Baru", "Nama folder:", parent=self, initialvalue="folder-baru/"
        )
        if not name:
            return
        name = name.strip().strip("/")
        if not name:
            return
        prefix = self.r2_prefix + name + "/"
        client = self._r2_client()
        if not client:
            return

        def work():
            # S3: folder ditandai dengan object kosong berakhir "/"
            client.put_object(self.r2_bucket, prefix, b"", content_type="application/x-directory")
            return prefix

        def ok(created):
            self._set_status(f"✓ Folder “/{created}” dibuat.", COL["success"])
            self._load_r2_objects()

        def err(ex):
            msg = ex.message if isinstance(ex, R2Error) else str(ex)
            messagebox.showerror("Gagal Membuat Folder", f"R2 menolak:\n{msg}", parent=self)

        self._bg(work, ok, on_err=err, busy="Membuat folder…")

    # ------------------------------------------------------------- preferensi
    def _toggle_theme(self):
        new_theme = "Light" if ctk.get_appearance_mode() == "Dark" else "Dark"
        ctk.set_appearance_mode(new_theme)
        self.config_mgr.theme = new_theme
        self.config_mgr.save()
        self._apply_tree_style()
        self._update_theme_button()

    def _update_theme_button(self):
        try:
            if ctk.get_appearance_mode() == "Dark":
                self.theme_btn.configure(text="☀️  Mode Terang")
            else:
                self.theme_btn.configure(text="🌙  Mode Gelap")
        except Exception:
            pass

    def _apply_tree_style(self):
        dark = ctk.get_appearance_mode() == "Dark"
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except Exception:
            pass

        bg = "#121D32" if dark else "#FFFFFF"
        fg = "#E8EEF9" if dark else "#0F172A"
        head_bg = "#16294A" if dark else "#EEF2F8"
        sel_bg = "#2563EB"

        style.configure(
            "CF.Treeview",
            background=bg,
            foreground=fg,
            fieldbackground=bg,
            borderwidth=0,
            relief="flat",
            rowheight=32,
            font=("Segoe UI", 13),
        )
        style.configure(
            "CF.Treeview.Heading",
            background=head_bg,
            foreground=fg,
            font=("Segoe UI", 13, "bold"),
            relief="flat",
            padding=(8, 9),
        )
        style.map(
            "CF.Treeview",
            background=[("selected", sel_bg)],
            foreground=[("selected", "#FFFFFF")],
        )
        style.map("CF.Treeview.Heading", background=[("active", head_bg)])

        for tree in (self.dom_tree, self.dns_tree):
            tree.configure(style="CF.Treeview")
            tree.tag_configure("apex", font=("Segoe UI", 13, "bold"))

    def _on_closing(self):
        self._closing = True
        try:
            self.config_mgr.save()
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass
