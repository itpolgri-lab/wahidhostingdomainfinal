import os
import queue
import re
import threading
import time
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional

import qrcode
import customtkinter as ctk
from tkinter import filedialog, messagebox

from .config_manager import ConfigManager
from .network_manager import NetworkManager
from .tunnel_manager import TunnelManager
from .sites_manager import SitesManager, KIND_LABELS
from .gateway_server import GatewayServer
from .public_tunnel import PublicTunnelManager
from .backup_manager import BackupManager
from .paths import resource_path
from .theme_patterns import DAFTAR_CORAK, CORAK_BY_ID, generate_pattern_image, generate_wallpaper_image
from .project_runner import (
    ProjectDetector,
    ProjectRunner,
    build_command,
    default_command,
    port_listening,
    port_owned_by_project,
    PORT_PLACEHOLDER,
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
}

MODE_OPTIONS = [
    ("quick", "Quick Tunnel (TryCloudflare) - gratis, tanpa token"),
    ("offline", "LAN saja (offline)"),
    ("named", "Custom Token (Cloudflare Named Tunnel)"),
]
MODE_LABEL = {key: label for key, label in MODE_OPTIONS}
MODE_KEY = {label: key for key, label in MODE_OPTIONS}
MODE_SHORT = {
    "quick": "Quick Tunnel",
    "offline": "LAN saja",
    "named": "Custom Token",
}

KIND_COLORS = {
    "static": "#38BDF8",
    "php": "#A78BFA",
    "laravel": "#FB7185",
    "node": "#34D399",
    "python": "#FBBF24",
    "go": "#22D3EE",
    "proxy": "#94A3B8",
}

PAGE_META = {
    "dashboard": ("Dashboard", "Status hosting, akses LAN, dan URL publik."),
    "projects": ("Proyek & Website", "Kelola aplikasi PHP, Laravel, Node.js, Python, dan Go."),
    "logs": ("Aktivitas", "Log aplikasi dan lalu lintas HTTP secara langsung."),
    "settings": ("Pengaturan", "Port gateway, mode akses publik, dan preferensi."),
}


def font(size: int = 15, weight: str = "normal", family: str = "Segoe UI"):
    return ctk.CTkFont(family=family, size=size, weight=weight)


class WinHostApp(ctk.CTk):
    def __init__(self):
        super().__init__()

        self._ui_queue: "queue.Queue" = queue.Queue()
        self._closing = False
        self._session = 0
        self._tick = 0
        self._site_refs: Dict[str, dict] = {}
        self._site_errors: Dict[str, str] = {}
        self._external_sites: set = set()
        self._manual_stopped: set = set()
        self._starting_sites: set = set()
        self._last_restart: Dict[str, float] = {}
        self._bootstrapping = False
        self._site_public_urls: Dict[str, str] = {}
        self._site_public_status: Dict[str, str] = {}
        self._qr_images = []
        self._hosting_started_at: Optional[float] = None
        self._firewall_port: Optional[int] = None
        self._current_public_url: Optional[str] = None
        self._planned_public_url: Optional[str] = None
        self._last_lan_qr = None

        self.config_mgr = ConfigManager()
        self.network_mgr = NetworkManager()
        self.sites_mgr = SitesManager()
        self.backup_mgr = BackupManager(
            data_dir=self.config_mgr.config_dir,
            cloudflared_dir=Path.home() / ".cloudflared",
            log_callback=lambda msg, lvl="INFO": self._post(self._append_log, msg, lvl),
        )
        self.runner = ProjectRunner(self._runner_log, port_update_callback=self._on_project_port_changed)
        self.gateway = GatewayServer(
            port=self.config_mgr.port,
            sites_mgr=self.sites_mgr,
            log_callback=self._gateway_log,
            traffic_callback=self._gateway_traffic,
        )
        self.tunnel_mgr = TunnelManager(
            log_callback=self._tunnel_log,
            status_callback=self._tunnel_status,
        )
        self.public_tunnels = PublicTunnelManager(
            cloudflared_resolver=self._resolve_cloudflared,
            log_callback=self._site_tunnel_log,
            status_callback=self._site_tunnel_status,
        )

        self.is_hosting = False
        self.current_lan_ip = self.network_mgr.get_local_ip()

        ctk.set_appearance_mode(self.config_mgr.theme)
        ctk.set_default_color_theme("blue")

        self.title("Wahid VPS WinHost - Multi Project Hosting")
        try:
            icon = resource_path("assets", "app.ico")
            if icon.exists():
                self.iconbitmap(str(icon))
        except Exception:
            pass
        self.geometry("1240x860")
        self.minsize(1080, 740)
        self.configure(fg_color=COL["bg"])

        self._pattern_cache = []
        self._card_motif_labels = []
        self._main_wallpaper_ctk = None
        self._sidebar_wallpaper_ctk = None
        self._sidebar_pattern_ctk = None
        self._hero_pattern_ctk = None
        self._card_strip_pattern_ctk = None
        self._update_pattern_surfaces(refresh_widgets=False)

        self._build_shell()
        self._load_settings_into_ui()
        self._render_sites()
        self._refresh_dashboard()
        self._refresh_site_refs()

        self.after(100, self._drain_queue)
        self.after(1500, self._auto_start_hosting)
        self.after(3000, self._startup_auto_backup)
        self.after(6000, self._startup_subdomain_sync)
        self._periodic()
        self.protocol("WM_DELETE_WINDOW", self._on_closing)

    def _startup_auto_backup(self):
        """Backup otomatis pertama saat aplikasi dibuka (di thread terpisah)."""
        if self._closing:
            return
        threading.Thread(target=self._auto_backup_job, args=("startup",), daemon=True).start()

    def _startup_subdomain_sync(self):
        """Self-heal: pastikan semua subdomain proyek aktif saat aplikasi dibuka.
        Memperbaiki subdomain yang terlewat saat proyek ditambahkan."""
        if self._closing or self.config_mgr.public_mode != "named":
            return
        if not (self.config_mgr.base_domain or "").strip():
            return
        threading.Thread(target=self._sync_cloudflare_dns, daemon=True).start()

    # ---------------- shell ----------------
    def _build_shell(self):
        self.grid_columnconfigure(0, minsize=244)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._build_sidebar()

        self.main = ctk.CTkFrame(self, fg_color=COL["bg"], corner_radius=0)
        self.main.grid(row=0, column=1, sticky="nsew")
        self.main.grid_columnconfigure(0, weight=1)
        self.main.grid_rowconfigure(1, weight=1)

        # Full main background wallpaper with live theme motif
        self.main_pattern_lbl = ctk.CTkLabel(
            self.main,
            text="",
            image=self._main_wallpaper_ctk,
            fg_color="transparent",
            corner_radius=0,
        )
        self.main_pattern_lbl.place(x=0, y=0, relwidth=1, relheight=1)
        self.main_pattern_lbl.lower()

        self._build_topbar()

        self.content = ctk.CTkFrame(self.main, fg_color="transparent")
        self.content.grid(row=1, column=0, padx=24, pady=(4, 18), sticky="nsew")
        self.content.grid_columnconfigure(0, weight=1)
        self.content.grid_rowconfigure(0, weight=1)

        self.pages = {
            "dashboard": self._build_dashboard_page(),
            "projects": self._build_projects_page(),
            "logs": self._build_logs_page(),
            "settings": self._build_settings_page(),
        }
        self._show_page("dashboard")

    def _build_sidebar(self):
        sidebar = ctk.CTkFrame(self, fg_color=COL["sidebar"], corner_radius=0, width=244)
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.grid_propagate(False)

        # Full sidebar background wallpaper with live theme motif
        self.sidebar_pattern_lbl = ctk.CTkLabel(
            sidebar,
            text="",
            image=self._sidebar_wallpaper_ctk,
            fg_color="transparent",
            corner_radius=0,
            width=244,
        )
        self.sidebar_pattern_lbl.place(x=0, y=0, relwidth=1, relheight=1)
        self.sidebar_pattern_lbl.lower()

        self.brand_card = ctk.CTkFrame(
            sidebar,
            fg_color=COL["card"],
            border_width=1,
            border_color=COL["border"],
            corner_radius=16,
            height=90,
        )
        self.brand_card.pack(fill="x", padx=12, pady=(18, 14))
        self.brand_card.pack_propagate(False)

        # Background pattern image on brand card
        self.brand_pattern_lbl = ctk.CTkLabel(
            self.brand_card,
            text="",
            image=self._sidebar_pattern_ctk,
            fg_color="transparent",
            corner_radius=16,
        )
        self.brand_pattern_lbl.place(x=0, y=0, relwidth=1, relheight=1)

        # Brand content placed on top
        brand_inner = ctk.CTkFrame(self.brand_card, fg_color="transparent")
        brand_inner.place(relx=0.06, rely=0.5, anchor="w")

        title_row = ctk.CTkFrame(brand_inner, fg_color="transparent")
        title_row.pack(anchor="w")

        logo_badge = ctk.CTkLabel(
            title_row,
            text="W",
            font=font(16, "bold"),
            width=32,
            height=32,
            fg_color=COL["accent"],
            text_color="#FFFFFF",
            corner_radius=8,
        )
        logo_badge.pack(side="left", padx=(0, 9))

        title_text = ctk.CTkFrame(title_row, fg_color="transparent")
        title_text.pack(side="left")
        ctk.CTkLabel(title_text, text="Wahid VPS", font=font(17, "bold"), text_color=COL["text"]).pack(anchor="w")
        ctk.CTkLabel(title_text, text="WinHost Edition", font=font(11), text_color=COL["muted"]).pack(anchor="w")

        corak_name = CORAK_BY_ID.get(self.config_mgr.corak, DAFTAR_CORAK[0])["nama"]
        self.brand_corak_tag = ctk.CTkLabel(
            brand_inner,
            text=f"● {corak_name}",
            font=font(10, "bold"),
            text_color=COL["accent"],
        )
        self.brand_corak_tag.pack(anchor="w", pady=(3, 0))

        ctk.CTkFrame(sidebar, height=1, fg_color=COL["border"]).pack(fill="x", padx=18, pady=(0, 12))

        nav_items = [
            ("dashboard", "Dashboard"),
            ("projects", "Proyek"),
            ("logs", "Aktivitas"),
            ("settings", "Pengaturan"),
        ]
        self.nav_buttons = {}
        for key, label in nav_items:
            btn = ctk.CTkButton(
                sidebar,
                text=label,
                anchor="w",
                height=44,
                corner_radius=10,
                font=font(15),
                fg_color="transparent",
                text_color=COL["muted"],
                hover_color=COL["card_soft"],
                command=lambda k=key: self._show_page(k),
            )
            btn.pack(fill="x", padx=14, pady=3)
            self.nav_buttons[key] = btn

        bottom = ctk.CTkFrame(sidebar, fg_color="transparent")
        bottom.pack(side="bottom", fill="x", padx=18, pady=18)

        is_admin = self.network_mgr.is_admin()
        admin_text = "Administrator" if is_admin else "Mode pengguna"
        admin_color = COL["success"] if is_admin else COL["warning"]
        self.sidebar_admin = ctk.CTkLabel(
            bottom,
            text=f"●  {admin_text}",
            font=font(12, "bold"),
            text_color=admin_color,
            anchor="w",
        )
        self.sidebar_admin.pack(fill="x", pady=(0, 6))
        ctk.CTkLabel(
            bottom,
            text="Wahid VPS WinHost v2.1",
            font=font(12),
            text_color=COL["faint"],
            anchor="w",
        ).pack(fill="x")

    def _build_topbar(self):
        top = ctk.CTkFrame(self.main, fg_color="transparent")
        top.grid(row=0, column=0, padx=24, pady=(20, 10), sticky="ew")
        top.grid_columnconfigure(0, weight=1)

        left = ctk.CTkFrame(top, fg_color="transparent")
        left.grid(row=0, column=0, sticky="w")
        self.page_title = ctk.CTkLabel(left, text="Dashboard", font=font(24, "bold"), text_color=COL["text"])
        self.page_title.pack(anchor="w")
        self.page_sub = ctk.CTkLabel(left, text="", font=font(13), text_color=COL["muted"])
        self.page_sub.pack(anchor="w", pady=(2, 0))

        right = ctk.CTkFrame(top, fg_color="transparent")
        right.grid(row=0, column=1, sticky="e")

        self.hosting_chip = ctk.CTkLabel(
            right,
            text="●  Berhenti",
            font=font(12, "bold"),
            text_color=COL["muted"],
            fg_color=COL["card_soft"],
            corner_radius=8,
        )
        self.hosting_chip.pack(side="left", padx=(0, 10), ipadx=6, ipady=4)

        corak_meta = CORAK_BY_ID.get(self.config_mgr.corak, DAFTAR_CORAK[0])
        self.top_corak_btn = ctk.CTkButton(
            right,
            text=f"🎨 {corak_meta['nama'].split()[0]}",
            font=font(13, "bold"),
            height=40,
            corner_radius=10,
            fg_color=COL["card"],
            border_width=1,
            border_color=COL["border"],
            text_color=COL["text"],
            hover_color=COL["card_soft"],
            command=self._open_corak_modal,
        )
        self.top_corak_btn.pack(side="left", padx=(0, 10))

        self.top_btn = ctk.CTkButton(
            right,
            text="Start Hosting",
            font=font(14, "bold"),
            height=40,
            width=150,
            corner_radius=10,
            fg_color=COL["success"],
            hover_color="#059669",
            command=self._toggle_hosting,
        )
        self.top_btn.pack(side="left")

    def _show_page(self, key: str):
        if key not in self.pages:
            return
        for page in self.pages.values():
            page.grid_forget()
        self.pages[key].grid(row=0, column=0, sticky="nsew")
        title, subtitle = PAGE_META[key]
        self.page_title.configure(text=title)
        self.page_sub.configure(text=subtitle)
        for name, btn in self.nav_buttons.items():
            if name == key:
                btn.configure(fg_color=COL["accent_soft"], text_color=COL["accent"], font=font(15, "bold"))
            else:
                btn.configure(fg_color="transparent", text_color=COL["muted"], font=font(15))
        if key == "projects":
            self._render_sites(self.site_search.get().strip())

    # ---------------- dashboard ----------------
    def _build_dashboard_page(self):
        page = ctk.CTkFrame(self.content, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_columnconfigure(1, weight=1)
        page.grid_rowconfigure(3, weight=1)

        hero = ctk.CTkFrame(page, fg_color=COL["card"], border_width=1, border_color=COL["border"], corner_radius=18)
        hero.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 12))
        hero.grid_columnconfigure(0, weight=1)

        # Background decorative pattern overlay on hero
        self.hero_pattern_lbl = ctk.CTkLabel(
            hero,
            text="",
            image=self._hero_pattern_ctk,
            fg_color="transparent",
            corner_radius=18,
            width=320,
        )
        self.hero_pattern_lbl.place(relx=1.0, rely=0.5, anchor="e", relheight=1.0)
        self.hero_pattern_lbl.lower()

        hero_left = ctk.CTkFrame(hero, fg_color="transparent")
        hero_left.grid(row=0, column=0, sticky="w", padx=24, pady=22)
        ctk.CTkLabel(hero_left, text="STATUS HOSTING", font=font(11, "bold"), text_color=COL["accent"]).pack(anchor="w")
        self.hero_title = ctk.CTkLabel(hero_left, text="Hosting Berhenti", font=font(26, "bold"), text_color=COL["text"])
        self.hero_title.pack(anchor="w", pady=(4, 2))
        self.hero_sub = ctk.CTkLabel(
            hero_left,
            text="Tekan Start Hosting untuk menyalakan gateway dan proyek otomatis.",
            font=font(14),
            text_color=COL["muted"],
        )
        self.hero_sub.pack(anchor="w")

        self.hero_btn = ctk.CTkButton(
            hero,
            text="Start Hosting",
            font=font(15, "bold"),
            height=52,
            width=210,
            corner_radius=12,
            fg_color=COL["success"],
            hover_color="#059669",
            command=self._toggle_hosting,
        )
        self.hero_btn.grid(row=0, column=1, padx=24, pady=22)

        stats = ctk.CTkFrame(page, fg_color="transparent")
        stats.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 12))
        for i in range(4):
            stats.grid_columnconfigure(i, weight=1, uniform="stats")
        self.metric_sites = self._stat_card(stats, 0, "Proyek terdaftar", "0")
        self.metric_req = self._stat_card(stats, 1, "Request dilayani", "0")
        self.metric_uptime = self._stat_card(stats, 2, "Durasi hosting", "00:00:00")
        self.metric_mode = self._stat_card(stats, 3, "Mode publik", "LAN saja")

        lan_card = self._card(page)
        lan_card.grid(row=2, column=0, sticky="nsew", padx=(0, 6), pady=(0, 12))
        lan_top = ctk.CTkFrame(lan_card, fg_color="transparent")
        lan_top.pack(fill="x", padx=20, pady=(16, 6))
        ctk.CTkLabel(lan_top, text="Jaringan Lokal", font=font(15, "bold"), text_color=COL["text"]).pack(side="left")
        self.lan_badge = ctk.CTkLabel(lan_top, text="● Offline", font=font(12, "bold"), text_color=COL["muted"])
        self.lan_badge.pack(side="right")
        self.lan_url_lbl = ctk.CTkLabel(
            lan_card,
            text="",
            font=font(14, family="Consolas"),
            text_color=COL["accent"],
            anchor="w",
        )
        self.lan_url_lbl.pack(fill="x", padx=20)
        lan_btns = ctk.CTkFrame(lan_card, fg_color="transparent")
        lan_btns.pack(fill="x", padx=20, pady=(10, 16))
        ctk.CTkButton(lan_btns, text="Salin", width=80, height=30, font=font(12), command=self._copy_lan_url).pack(side="left", padx=(0, 6))
        ctk.CTkButton(lan_btns, text="Buka", width=80, height=30, font=font(12), fg_color="gray35", hover_color="gray45", command=self._open_lan_browser).pack(side="left")

        pub_card = self._card(page)
        pub_card.grid(row=2, column=1, sticky="nsew", padx=(6, 0), pady=(0, 12))
        pub_top = ctk.CTkFrame(pub_card, fg_color="transparent")
        pub_top.pack(fill="x", padx=20, pady=(16, 6))
        ctk.CTkLabel(pub_top, text="Akses Publik", font=font(15, "bold"), text_color=COL["text"]).pack(side="left")
        self.pub_badge = ctk.CTkLabel(pub_top, text="● Offline", font=font(12, "bold"), text_color=COL["muted"])
        self.pub_badge.pack(side="right")
        self.pub_url_lbl = ctk.CTkLabel(
            pub_card,
            text="Belum aktif",
            font=font(14, family="Consolas"),
            text_color=COL["purple"],
            anchor="w",
        )
        self.pub_url_lbl.pack(fill="x", padx=20)
        self.pub_hint = ctk.CTkLabel(
            pub_card,
            text="Setiap proyek punya URL publik sendiri.",
            font=font(12),
            text_color=COL["faint"],
            anchor="w",
        )
        self.pub_hint.pack(fill="x", padx=20, pady=(2, 0))
        pub_btns = ctk.CTkFrame(pub_card, fg_color="transparent")
        pub_btns.pack(fill="x", padx=20, pady=(10, 16))
        ctk.CTkButton(pub_btns, text="Salin", width=80, height=30, font=font(12), command=self._copy_pub_url).pack(side="left", padx=(0, 6))
        ctk.CTkButton(pub_btns, text="Buka", width=80, height=30, font=font(12), fg_color="gray35", hover_color="gray45", command=self._open_pub_browser).pack(side="left", padx=(0, 6))
        ctk.CTkButton(pub_btns, text="QR", width=60, height=30, font=font(12), fg_color="gray35", hover_color="gray45", command=self._show_public_qr).pack(side="left")

        qr_card = self._card(page)
        qr_card.grid(row=3, column=0, sticky="nsew", padx=(0, 6))
        ctk.CTkLabel(qr_card, text="QR Code Akses Cepat", font=font(15, "bold"), text_color=COL["text"]).pack(anchor="w", padx=20, pady=(16, 4))
        self.qr_label = ctk.CTkLabel(qr_card, text="", width=170, height=170)
        self.qr_label.pack(pady=4)
        self.qr_caption = ctk.CTkLabel(
            qr_card,
            text="Scan dari HP di Wi-Fi yang sama.",
            font=font(12),
            text_color=COL["muted"],
        )
        self.qr_caption.pack(pady=(0, 16))

        log_card = self._card(page)
        log_card.grid(row=3, column=1, sticky="nsew", padx=(6, 0))
        ctk.CTkLabel(log_card, text="Aktivitas Terbaru", font=font(15, "bold"), text_color=COL["text"]).pack(anchor="w", padx=20, pady=(16, 4))
        self.dash_log = ctk.CTkTextbox(log_card, font=font(12, family="Consolas"), wrap="word", height=170)
        self.dash_log.pack(fill="both", expand=True, padx=16, pady=(0, 16))

        self._configure_log_tags()
        return page

    def _stat_card(self, parent, column: int, title: str, value: str):
        card = ctk.CTkFrame(parent, fg_color=COL["card"], border_width=1, border_color=COL["border"], corner_radius=14)
        card.grid(row=0, column=column, sticky="nsew", padx=(0 if column == 0 else 5, 0 if column == 3 else 5))
        ctk.CTkLabel(card, text=title.upper(), font=font(10, "bold"), text_color=COL["muted"]).pack(anchor="w", padx=16, pady=(14, 2))
        value_lbl = ctk.CTkLabel(card, text=value, font=font(22, "bold"), text_color=COL["text"])
        value_lbl.pack(anchor="w", padx=16, pady=(0, 14))
        return value_lbl

    # ---------------- projects ----------------
    def _build_projects_page(self):
        page = ctk.CTkFrame(self.content, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(2, weight=1)

        # Hero Banner Card for Projects with live motif pattern
        proj_hero = ctk.CTkFrame(page, fg_color=COL["card"], border_width=1, border_color=COL["border"], corner_radius=18)
        proj_hero.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        proj_hero.grid_columnconfigure(0, weight=1)

        self.proj_pattern_lbl = ctk.CTkLabel(
            proj_hero,
            text="",
            image=self._hero_pattern_ctk,
            fg_color="transparent",
            corner_radius=18,
            width=320,
        )
        self.proj_pattern_lbl.place(relx=1.0, rely=0.5, anchor="e", relheight=1.0)
        self.proj_pattern_lbl.lower()

        proj_left = ctk.CTkFrame(proj_hero, fg_color="transparent")
        proj_left.grid(row=0, column=0, sticky="w", padx=24, pady=18)
        ctk.CTkLabel(proj_left, text="MULTI-PROJECT HOSTING", font=font(11, "bold"), text_color=COL["accent"]).pack(anchor="w")
        self.proj_hero_title = ctk.CTkLabel(proj_left, text="Daftar Proyek & Website", font=font(24, "bold"), text_color=COL["text"])
        self.proj_hero_title.pack(anchor="w", pady=(2, 2))
        self.proj_sub_lbl = ctk.CTkLabel(
            proj_left,
            text="Kelola aplikasi PHP, Laravel, Node.js, Python, dan Go.",
            font=font(13),
            text_color=COL["muted"],
        )
        self.proj_sub_lbl.pack(anchor="w")

        toolbar = ctk.CTkFrame(page, fg_color="transparent")
        toolbar.grid(row=1, column=0, sticky="ew")

        ctk.CTkButton(
            toolbar,
            text="+ Tambah Proyek",
            font=font(14, "bold"),
            height=38,
            corner_radius=10,
            fg_color=COL["accent"],
            hover_color=COL["accent_hover"],
            command=self._open_add_site_modal,
        ).pack(side="left")

        ctk.CTkButton(
            toolbar,
            text="Buka folder",
            font=font(12),
            height=38,
            fg_color="gray35",
            hover_color="gray45",
            command=self._open_sites_folder,
        ).pack(side="left", padx=(8, 6))

        ctk.CTkButton(
            toolbar,
            text="▶ Nyalakan Semua",
            font=font(12, "bold"),
            height=38,
            fg_color=("gray75", "gray28"),
            hover_color=("gray65", "gray35"),
            text_color=COL["text"],
            command=self._start_all_sites,
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            toolbar,
            text="⏹ Matikan Semua",
            font=font(12, "bold"),
            height=38,
            fg_color=("gray75", "gray28"),
            hover_color=("gray65", "gray35"),
            text_color=COL["text"],
            command=self._stop_all_sites,
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            toolbar,
            text="🌐 Kelola Halaman Utama",
            font=font(12, "bold"),
            height=38,
            corner_radius=10,
            fg_color=COL["card"],
            border_width=1,
            border_color=COL["border"],
            text_color=COL["text"],
            hover_color=COL["card_soft"],
            command=self._open_hub_settings_modal,
        ).pack(side="left")

        self.site_search = ctk.CTkEntry(toolbar, placeholder_text="Cari nama, domain, atau alias...", width=200, height=38)
        self.site_search.pack(side="right")
        self.site_search.bind("<KeyRelease>", lambda e: self._render_sites(self.site_search.get().strip()))

        cur_cols = getattr(self.config_mgr, "grid_columns", 2) or 2
        self.view_mode_seg = ctk.CTkOptionMenu(
            toolbar,
            values=["1 Kolom", "2 Kolom", "3 Kolom"],
            width=112,
            height=38,
            corner_radius=10,
            font=font(12, "bold"),
            fg_color=COL["card"],
            button_color=COL["card_soft"],
            button_hover_color=COL["accent"],
            text_color=COL["text"],
            dropdown_fg_color=COL["card"],
            dropdown_text_color=COL["text"],
            command=self._on_grid_columns_changed,
        )
        self.view_mode_seg.set(f"{cur_cols} Kolom")
        self.view_mode_seg.pack(side="right", padx=(8, 8))

        self.sites_scroll = ctk.CTkScrollableFrame(page, fg_color="transparent")
        self.sites_scroll.grid(row=2, column=0, sticky="nsew", pady=(12, 0))
        return page

    def _on_grid_columns_changed(self, value: str):
        try:
            col_num = int(value.split()[0])
        except Exception:
            col_num = 2
        self.config_mgr.grid_columns = col_num
        self.config_mgr.save()
        self._render_sites(self.site_search.get().strip() if hasattr(self, "site_search") else "")

    def _render_sites(self, filter_text: str = ""):
        if not hasattr(self, "sites_scroll"):
            return
        for child in self.sites_scroll.winfo_children():
            child.destroy()
        self._site_refs.clear()
        self._card_motif_labels.clear()

        sites = self.sites_mgr.get_all_sites()
        total_count = len(sites)
        running_count = len([s for s in sites if self.runner.is_running(s.get("id"))])
        if hasattr(self, "proj_sub_lbl"):
            self.proj_sub_lbl.configure(text=f"Total: {total_count} proyek terdaftar  •  {running_count} aktif berjalan  •  Port Gateway: {self.config_mgr.port}")

        if filter_text:
            needle = filter_text.lower()
            sites = [
                s for s in sites
                if needle in s.get("name", "").lower()
                or needle in s.get("domain", "").lower()
                or needle in s.get("path_alias", "").lower()
            ]

        cols = getattr(self.config_mgr, "grid_columns", 2) or 2
        if hasattr(self, "view_mode_seg"):
            expected = f"{cols} Kolom"
            if self.view_mode_seg.get() != expected:
                self.view_mode_seg.set(expected)

        for c in range(cols):
            self.sites_scroll.grid_columnconfigure(c, weight=1, uniform="site_card_col")
        for c in range(cols, 4):
            self.sites_scroll.grid_columnconfigure(c, weight=0, uniform="")

        if not sites:
            empty_lbl = ctk.CTkLabel(
                self.sites_scroll,
                text="Belum ada proyek. Klik '+ Tambah Proyek' untuk menambahkan folder proyek Anda.",
                font=font(14),
                text_color=COL["muted"],
            )
            empty_lbl.grid(row=0, column=0, columnspan=cols, pady=60)
            return

        for idx, site in enumerate(sites):
            row = idx // cols
            col = idx % cols
            self._create_site_card(site, row=row, col=col, cols=cols)

    def _create_site_card(self, site: dict, row: int = 0, col: int = 0, cols: int = 1):
        sid = site.get("id")
        kind = site.get("kind", "static")
        alias = site.get("path_alias", "")
        port = site.get("internal_port") or 0
        domain = site.get("domain") or "tanpa domain"
        command = (site.get("command") or "").strip() or (build_command(site) or "")
        is_locked = bool(site.get("is_locked", False))
        show_in_hub = bool(site.get("show_in_hub", True))

        card = ctk.CTkFrame(self.sites_scroll, fg_color=COL["card"], border_width=1, border_color=COL["border"], corner_radius=16)
        if cols == 1:
            card.grid(row=row, column=0, sticky="ew", padx=4, pady=(0, 12))
        else:
            card.grid(row=row, column=col, sticky="nsew", padx=6, pady=(0, 12))

        # Top decorative motif accent strip
        card_motif = ctk.CTkLabel(
            card,
            text="",
            image=self._card_strip_pattern_ctk,
            fg_color="transparent",
            height=14,
            corner_radius=16,
        )
        card_motif.pack(fill="x", padx=2, pady=(2, 0))
        self._card_motif_labels.append(card_motif)

        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=16 if cols > 1 else 20, pady=(12 if cols > 1 else 16, 4))

        chip_color = KIND_COLORS.get(kind, "#94A3B8")
        ctk.CTkLabel(
            head,
            text=f" {KIND_LABELS.get(kind, kind).upper()} ",
            font=font(10, "bold"),
            text_color="#08111F",
            fg_color=chip_color,
            corner_radius=5,
        ).pack(side="left", padx=(0, 8))

        name_font_size = 15 if cols >= 2 else 17
        title_txt = site.get("name", "Proyek")
        if cols >= 3 and len(title_txt) > 22:
            display_title = title_txt[:20] + ".."
        elif cols >= 2 and len(title_txt) > 30:
            display_title = title_txt[:28] + ".."
        else:
            display_title = title_txt

        ctk.CTkLabel(head, text=display_title, font=font(name_font_size, "bold"), text_color=COL["text"]).pack(side="left")

        if is_locked:
            ctk.CTkLabel(
                head, text=" 🔒 KUNCI ", font=font(10, "bold"), text_color="#FFFFFF",
                fg_color=("#D97706", "#B45309"), corner_radius=5,
            ).pack(side="left", padx=(6, 0))

        if not show_in_hub:
            ctk.CTkLabel(
                head, text=" 🚫 NO-HUB ", font=font(10, "bold"), text_color=COL["faint"],
                fg_color=COL["card_soft"], corner_radius=5,
            ).pack(side="left", padx=(6, 0))

        if site.get("is_default"):
            ctk.CTkLabel(
                head, text=" DEFAULT ", font=font(10, "bold"), text_color="#fff",
                fg_color=COL["success"], corner_radius=5,
            ).pack(side="left", padx=(6, 0))
        if site.get("auto_start"):
            ctk.CTkLabel(
                head, text=" AUTO ", font=font(10, "bold"), text_color=COL["accent"],
                fg_color=COL["accent_soft"], corner_radius=5,
            ).pack(side="left", padx=(6, 0))

        # Switch Aktif / Nonaktif per proyek
        is_enabled = bool(site.get("enabled", True))
        switch_var = ctk.BooleanVar(value=is_enabled)
        switch = ctk.CTkSwitch(
            head,
            text="Aktif" if is_enabled else "Nonaktif",
            variable=switch_var,
            font=font(11 if cols >= 2 else 12, "bold"),
            progress_color=COL["success"],
            button_color="#FFFFFF",
            button_hover_color="#E2E8F0",
        )
        switch.configure(command=lambda s=sid, v=switch_var, sw=switch: self._on_site_switch_toggled(s, v, sw))
        switch.pack(side="right", padx=(8, 0))

        status_lbl = ctk.CTkLabel(head, text="● Berhenti", font=font(11 if cols >= 2 else 12, "bold"), text_color=COL["muted"])
        status_lbl.pack(side="right", padx=(0, 4))

        meta_parts = [domain, f"/{alias}/"]
        if kind != "static" and port:
            meta_parts.append(f"port {port}")
        ctk.CTkLabel(
            card,
            text="   •   ".join(meta_parts),
            font=font(12 if cols >= 2 else 13),
            text_color=COL["muted"],
            anchor="w",
        ).pack(fill="x", padx=16 if cols > 1 else 20)

        lan_url = self._site_url(site)
        ctk.CTkLabel(
            card,
            text=f"LAN: {lan_url}",
            font=font(11 if cols >= 2 else 12, family="Consolas"),
            text_color=COL["faint"],
            anchor="w",
        ).pack(fill="x", padx=16 if cols > 1 else 20, pady=(3, 0))

        if kind != "static":
            max_cmd_len = 50 if cols >= 3 else (70 if cols >= 2 else 96)
            shown = command if len(command) <= max_cmd_len else command[:max_cmd_len - 3] + "..."
            ctk.CTkLabel(
                card,
                text=f"$ {shown or 'perintah belum diatur'}",
                font=font(11 if cols >= 2 else 12, family="Consolas"),
                text_color=COL["faint"],
                anchor="w",
            ).pack(fill="x", padx=16 if cols > 1 else 20, pady=(2, 0))

        public_lbl = ctk.CTkLabel(
            card,
            text="Publik: belum aktif",
            font=font(11 if cols >= 2 else 12, family="Consolas"),
            text_color=COL["faint"],
            anchor="w",
            cursor="hand2",
        )
        public_lbl.pack(fill="x", padx=16 if cols > 1 else 20, pady=(2, 0))
        public_lbl.bind("<Button-1>", lambda event, s=sid: self._copy_site_public_url(s))

        error_lbl = ctk.CTkLabel(
            card,
            text="",
            font=font(11 if cols >= 2 else 12),
            text_color=COL["danger"],
            anchor="w",
            justify="left",
            wraplength=340 if cols >= 3 else (460 if cols >= 2 else 560),
        )

        actions = ctk.CTkFrame(card, fg_color="transparent")
        actions.pack(fill="x", padx=16 if cols > 1 else 20, pady=(8, 12))

        action_btn = None
        if cols == 1:
            if kind != "static":
                action_btn = ctk.CTkButton(
                    actions,
                    text="▶ Nyalakan",
                    width=96,
                    height=32,
                    font=font(12, "bold"),
                    fg_color=COL["success"],
                    hover_color="#059669",
                    command=lambda s=sid: self._toggle_site_runtime(s),
                )
                action_btn.pack(side="left", padx=(0, 6))

            ctk.CTkButton(
                actions,
                text="Buka",
                width=68,
                height=32,
                font=font(12),
                fg_color="gray35",
                hover_color="gray45",
                command=lambda s=site: self._open_site(s),
            ).pack(side="left", padx=(0, 6))

            ctk.CTkButton(
                actions,
                text="QR",
                width=52,
                height=32,
                font=font(12),
                fg_color="gray35",
                hover_color="gray45",
                command=lambda s=site: self._show_qr(self._site_public_url(s) or self._site_url(s), s.get("name", "Proyek")),
            ).pack(side="left", padx=(0, 6))

            ctk.CTkButton(
                actions,
                text="Edit",
                width=60,
                height=32,
                font=font(12),
                fg_color="gray35",
                hover_color="gray45",
                command=lambda s=site: self._open_site_modal(s),
            ).pack(side="left", padx=(0, 6))

            # Hub Lock toggle
            lock_text = "🔒 Kunci" if is_locked else "🔓 Buka"
            lock_fg = ("#D97706", "#B45309") if is_locked else ("gray75", "gray28")
            ctk.CTkButton(
                actions,
                text=lock_text,
                width=76,
                height=32,
                font=font(11, "bold"),
                fg_color=lock_fg,
                hover_color="#92400E" if is_locked else "gray40",
                command=lambda s=sid: self._toggle_site_lock(s),
            ).pack(side="left", padx=(0, 6))

            # Hub Visibility toggle
            hub_text = "👁 Hub" if show_in_hub else "🚫 Hub"
            hub_fg = COL["accent_soft"] if show_in_hub else ("gray75", "gray28")
            hub_tc = COL["accent"] if show_in_hub else COL["muted"]
            ctk.CTkButton(
                actions,
                text=hub_text,
                width=70,
                height=32,
                font=font(11, "bold"),
                fg_color=hub_fg,
                text_color=hub_tc,
                hover_color=COL["accent_hover"] if show_in_hub else "gray40",
                command=lambda s=sid: self._toggle_site_hub_visibility(s),
            ).pack(side="left", padx=(0, 6))

            if not site.get("is_default"):
                ctk.CTkButton(
                    actions,
                    text="Jadikan default",
                    width=108,
                    height=32,
                    font=font(12),
                    fg_color="gray30",
                    hover_color="gray40",
                    command=lambda s=sid: self._set_default_site(s),
                ).pack(side="left", padx=(0, 6))

            ctk.CTkButton(
                actions,
                text="Hapus",
                width=64,
                height=32,
                font=font(12),
                fg_color="transparent",
                hover_color=("#FEE2E2", "#2A1520"),
                text_color=COL["danger"],
                border_width=1,
                border_color=("#FECACA", "#4A1D25"),
                command=lambda s=sid, n=site.get("name", "Proyek"): self._delete_site(s, n),
            ).pack(side="right")
        else:
            # 2 or 3 Columns grid card layout: clean 2-row structure
            act_r1 = ctk.CTkFrame(actions, fg_color="transparent")
            act_r1.pack(fill="x", pady=(0, 6))
            act_r2 = ctk.CTkFrame(actions, fg_color="transparent")
            act_r2.pack(fill="x")

            if kind != "static":
                action_btn = ctk.CTkButton(
                    act_r1,
                    text="▶ Nyalakan",
                    width=84 if cols == 2 else 74,
                    height=28,
                    font=font(11, "bold"),
                    fg_color=COL["success"],
                    hover_color="#059669",
                    command=lambda s=sid: self._toggle_site_runtime(s),
                )
                action_btn.pack(side="left", padx=(0, 4))

            ctk.CTkButton(
                act_r1,
                text="Buka",
                width=52 if cols == 2 else 46,
                height=28,
                font=font(11),
                fg_color="gray35",
                hover_color="gray45",
                command=lambda s=site: self._open_site(s),
            ).pack(side="left", padx=(0, 4))

            ctk.CTkButton(
                act_r1,
                text="QR",
                width=42 if cols == 2 else 36,
                height=28,
                font=font(11),
                fg_color="gray35",
                hover_color="gray45",
                command=lambda s=site: self._show_qr(self._site_public_url(s) or self._site_url(s), s.get("name", "Proyek")),
            ).pack(side="left", padx=(0, 4))

            ctk.CTkButton(
                act_r1,
                text="Edit",
                width=48 if cols == 2 else 42,
                height=28,
                font=font(11),
                fg_color="gray35",
                hover_color="gray45",
                command=lambda s=site: self._open_site_modal(s),
            ).pack(side="left", padx=(0, 4))

            ctk.CTkButton(
                act_r1,
                text="Hapus",
                width=52 if cols == 2 else 46,
                height=28,
                font=font(11),
                fg_color="transparent",
                hover_color=("#FEE2E2", "#2A1520"),
                text_color=COL["danger"],
                border_width=1,
                border_color=("#FECACA", "#4A1D25"),
                command=lambda s=sid, n=site.get("name", "Proyek"): self._delete_site(s, n),
            ).pack(side="right")

            # Row 2: Hub Visibility, Lock, Default
            lock_text = "🔒 Terkunci" if is_locked else "🔓 Bebas"
            lock_fg = ("#D97706", "#B45309") if is_locked else ("gray75", "gray28")
            ctk.CTkButton(
                act_r2,
                text=lock_text,
                width=76 if cols == 2 else 68,
                height=26,
                font=font(10, "bold"),
                fg_color=lock_fg,
                hover_color="#92400E" if is_locked else "gray40",
                command=lambda s=sid: self._toggle_site_lock(s),
            ).pack(side="left", padx=(0, 4))

            hub_text = "👁 Hub" if show_in_hub else "🚫 Hub"
            hub_fg = COL["accent_soft"] if show_in_hub else ("gray75", "gray28")
            hub_tc = COL["accent"] if show_in_hub else COL["muted"]
            ctk.CTkButton(
                act_r2,
                text=hub_text,
                width=64 if cols == 2 else 58,
                height=26,
                font=font(10, "bold"),
                fg_color=hub_fg,
                text_color=hub_tc,
                hover_color=COL["accent_hover"] if show_in_hub else "gray40",
                command=lambda s=sid: self._toggle_site_hub_visibility(s),
            ).pack(side="left", padx=(0, 4))

            if not site.get("is_default"):
                ctk.CTkButton(
                    act_r2,
                    text="Set Default",
                    width=74 if cols == 2 else 68,
                    height=26,
                    font=font(10),
                    fg_color="gray30",
                    hover_color="gray40",
                    command=lambda s=sid: self._set_default_site(s),
                ).pack(side="left", padx=(0, 4))

        self._site_refs[sid] = {
            "status": status_lbl,
            "action": action_btn,
            "site": site,
            "error": error_lbl,
            "actions": actions,
            "public": public_lbl,
            "switch": switch,
            "switch_var": switch_var,
        }

    # ---------------- logs ----------------
    def _build_logs_page(self):
        page = ctk.CTkFrame(self.content, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(2, weight=1)

        logs_hero = ctk.CTkFrame(page, fg_color=COL["card"], border_width=1, border_color=COL["border"], corner_radius=18)
        logs_hero.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        logs_hero.grid_columnconfigure(0, weight=1)

        self.logs_pattern_lbl = ctk.CTkLabel(
            logs_hero,
            text="",
            image=self._hero_pattern_ctk,
            fg_color="transparent",
            corner_radius=18,
            width=320,
        )
        self.logs_pattern_lbl.place(relx=1.0, rely=0.5, anchor="e", relheight=1.0)
        self.logs_pattern_lbl.lower()

        logs_hero_inner = ctk.CTkFrame(logs_hero, fg_color="transparent")
        logs_hero_inner.grid(row=0, column=0, sticky="w", padx=24, pady=18)
        ctk.CTkLabel(logs_hero_inner, text="LOGS & MONITORING", font=font(11, "bold"), text_color=COL["accent"]).pack(anchor="w")
        ctk.CTkLabel(logs_hero_inner, text="Aktivitas & Log Server", font=font(24, "bold"), text_color=COL["text"]).pack(anchor="w", pady=(2, 2))
        ctk.CTkLabel(
            logs_hero_inner,
            text="Memantau output console proses aplikasi dan lalu lintas HTTP gateway secara real-time.",
            font=font(13),
            text_color=COL["muted"],
        ).pack(anchor="w")

        top = ctk.CTkFrame(page, fg_color="transparent")
        top.grid(row=1, column=0, sticky="ew")

        self.auto_scroll = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            top, text="Auto-scroll", variable=self.auto_scroll, font=font(12),
            checkbox_width=20, checkbox_height=20,
        ).pack(side="right", padx=8)
        ctk.CTkButton(
            top, text="Hapus log", width=90, height=32, font=font(12),
            fg_color="gray35", hover_color="gray45", command=self._clear_logs,
        ).pack(side="right", padx=6)

        self.full_log = ctk.CTkTextbox(page, font=font(12, family="Consolas"), wrap="word")
        self.full_log.grid(row=2, column=0, sticky="nsew", pady=(10, 0))
        self._configure_log_tags()
        return page

    def _configure_log_tags(self):
        colors = {
            "SUCCESS": COL["success"],
            "ERROR": COL["danger"],
            "WARN": COL["warning"],
            "APP": "#8B9DB8",
            "INFO": "#8B9DB8",
            "TRAFFIC": COL["accent"],
        }
        for box in (getattr(self, "dash_log", None), getattr(self, "full_log", None)):
            if box is None:
                continue
            for tag, color in colors.items():
                try:
                    box.tag_config(tag, foreground=color)
                except Exception:
                    pass

    # ---------------- settings ----------------
    def _build_settings_page(self):
        page = ctk.CTkFrame(self.content, fg_color="transparent")
        body = ctk.CTkScrollableFrame(page, fg_color="transparent")
        body.pack(fill="both", expand=True)
        body.grid_columnconfigure(0, weight=1)

        settings_hero = ctk.CTkFrame(body, fg_color=COL["card"], border_width=1, border_color=COL["border"], corner_radius=18)
        settings_hero.pack(fill="x", pady=(0, 12))
        settings_hero.grid_columnconfigure(0, weight=1)

        self.settings_pattern_lbl = ctk.CTkLabel(
            settings_hero,
            text="",
            image=self._hero_pattern_ctk,
            fg_color="transparent",
            corner_radius=18,
            width=320,
        )
        self.settings_pattern_lbl.place(relx=1.0, rely=0.5, anchor="e", relheight=1.0)
        self.settings_pattern_lbl.lower()

        s_hero_inner = ctk.CTkFrame(settings_hero, fg_color="transparent")
        s_hero_inner.grid(row=0, column=0, sticky="w", padx=24, pady=18)
        ctk.CTkLabel(s_hero_inner, text="SERVER CONFIGURATION", font=font(11, "bold"), text_color=COL["accent"]).pack(anchor="w")
        ctk.CTkLabel(s_hero_inner, text="Pengaturan & Preferensi", font=font(24, "bold"), text_color=COL["text"]).pack(anchor="w", pady=(2, 2))
        ctk.CTkLabel(
            s_hero_inner,
            text="Konfigurasi port gateway, tunnel Cloudflare, otomatisasi firewall, dan corak tema.",
            font=font(13),
            text_color=COL["muted"],
        ).pack(anchor="w")

        network = self._card(body)
        network.pack(fill="x", pady=(0, 12))
        ctk.CTkLabel(network, text="Jaringan", font=font(16, "bold"), text_color=COL["text"]).pack(anchor="w", padx=20, pady=(16, 4))

        port_row = ctk.CTkFrame(network, fg_color="transparent")
        port_row.pack(fill="x", padx=20, pady=6)
        ctk.CTkLabel(port_row, text="Port gateway", font=font(13), text_color=COL["muted"], width=150, anchor="w").pack(side="left")
        self.set_port_entry = ctk.CTkEntry(port_row, width=100, height=36)
        self.set_port_entry.pack(side="left")
        self.set_port_status = ctk.CTkLabel(port_row, text="", font=font(12), text_color=COL["muted"])
        self.set_port_status.pack(side="left", padx=10)

        lan_row = ctk.CTkFrame(network, fg_color="transparent")
        lan_row.pack(fill="x", padx=20, pady=6)
        ctk.CTkLabel(lan_row, text="IP LAN terdeteksi", font=font(13), text_color=COL["muted"], width=150, anchor="w").pack(side="left")
        self.set_lan_info = ctk.CTkLabel(lan_row, text="", font=font(13, family="Consolas"), text_color=COL["accent"])
        self.set_lan_info.pack(side="left")

        firewall_row = ctk.CTkFrame(network, fg_color="transparent")
        firewall_row.pack(fill="x", padx=20, pady=(6, 16))
        ctk.CTkLabel(firewall_row, text="Buka firewall otomatis", font=font(13), text_color=COL["muted"], width=150, anchor="w").pack(side="left")
        self.set_firewall = ctk.CTkSwitch(firewall_row, text="", onvalue=True, offvalue=False)
        self.set_firewall.pack(side="left")
        ctk.CTkLabel(
            firewall_row,
            text="Membutuhkan mode Administrator.",
            font=font(12),
            text_color=COL["faint"],
        ).pack(side="left", padx=10)

        public_card = self._card(body)
        public_card.pack(fill="x", pady=(0, 12))
        ctk.CTkLabel(public_card, text="Akses Publik", font=font(16, "bold"), text_color=COL["text"]).pack(anchor="w", padx=20, pady=(16, 4))
        ctk.CTkLabel(
            public_card,
            text="Pilih bagaimana proyek default dibuka dari internet.",
            font=font(12),
            text_color=COL["muted"],
        ).pack(anchor="w", padx=20)

        self.set_mode = ctk.CTkOptionMenu(
            public_card,
            values=[label for _, label in MODE_OPTIONS],
            command=self._on_mode_change,
            height=38,
            font=font(13),
        )
        self.set_mode.pack(fill="x", padx=20, pady=(10, 6))

        self.set_per_site = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            public_card,
            text="Buat URL publik terpisah untuk setiap proyek (multi-tunnel)",
            variable=self.set_per_site,
            font=font(13),
        ).pack(anchor="w", padx=20, pady=(2, 2))
        ctk.CTkLabel(
            public_card,
            text="Setiap proyek dapat URL publik sendiri. Untuk domain tetap per proyek, isi URL publik di Edit proyek lalu pilih mode Custom Token. Mode Quick Tunnel memakai URL acak trycloudflare.com.",
            font=font(12),
            text_color=COL["faint"],
            wraplength=780,
            justify="left",
        ).pack(anchor="w", padx=20, pady=(0, 8))

        self.token_holder = ctk.CTkFrame(public_card, fg_color="transparent")
        self.token_holder.pack(fill="x")

        self.domain_row = ctk.CTkFrame(self.token_holder, fg_color="transparent")
        self.domain_row.pack(fill="x", padx=20, pady=(4, 6))
        ctk.CTkLabel(self.domain_row, text="Domain utama", font=font(13), text_color=COL["muted"], width=150, anchor="w").pack(side="left")
        self.set_domain_entry = ctk.CTkEntry(self.domain_row, placeholder_text="onebest.my.id atau domain-anda.com", height=36)
        self.set_domain_entry.pack(side="left", fill="x", expand=True)

        self.token_row = ctk.CTkFrame(self.token_holder, fg_color="transparent")
        self.token_row.pack(fill="x", padx=20, pady=(4, 6))
        ctk.CTkLabel(self.token_row, text="Cloudflare token", font=font(13), text_color=COL["muted"], width=150, anchor="w").pack(side="left")
        self.set_token_entry = ctk.CTkEntry(self.token_row, placeholder_text="eyJhIjoi...", show="*", height=36)
        self.set_token_entry.pack(side="left", fill="x", expand=True)

        # Base domain untuk subdomain otomatis per proyek
        self.base_domain_row = ctk.CTkFrame(self.token_holder, fg_color="transparent")
        self.base_domain_row.pack(fill="x", padx=20, pady=(4, 6))
        ctk.CTkLabel(self.base_domain_row, text="Base domain", font=font(13), text_color=COL["muted"], width=150, anchor="w").pack(side="left")
        self.set_base_domain_entry = ctk.CTkEntry(self.base_domain_row, placeholder_text="polgri.my.id", height=36)
        self.set_base_domain_entry.pack(side="left", fill="x", expand=True)

        # API token untuk DNS otomatis
        self.cf_api_row = ctk.CTkFrame(self.token_holder, fg_color="transparent")
        self.cf_api_row.pack(fill="x", padx=20, pady=(4, 6))
        ctk.CTkLabel(self.cf_api_row, text="API token DNS", font=font(13), text_color=COL["muted"], width=150, anchor="w").pack(side="left")
        self.set_cf_api_entry = ctk.CTkEntry(self.cf_api_row, placeholder_text="Token API Cloudflare (Zone:Read + DNS:Edit)", show="*", height=36)
        self.set_cf_api_entry.pack(side="left", fill="x", expand=True)

        # Tunnel name untuk auto-sync subdomain
        self.tunnel_name_row = ctk.CTkFrame(self.token_holder, fg_color="transparent")
        self.tunnel_name_row.pack(fill="x", padx=20, pady=(4, 6))
        ctk.CTkLabel(self.tunnel_name_row, text="Nama tunnel", font=font(13), text_color=COL["muted"], width=150, anchor="w").pack(side="left")
        self.set_tunnel_name_entry = ctk.CTkEntry(self.tunnel_name_row, placeholder_text="polgri-tunnel", height=36)
        self.set_tunnel_name_entry.pack(side="left", fill="x", expand=True)

        # Tombol sync manual semua subdomain
        sync_row = ctk.CTkFrame(self.token_holder, fg_color="transparent")
        sync_row.pack(fill="x", padx=20, pady=(6, 4))
        ctk.CTkLabel(sync_row, text="Sinkronisasi", font=font(13), text_color=COL["muted"], width=150, anchor="w").pack(side="left")
        ctk.CTkButton(
            sync_row,
            text="🔄 Sinkronkan Semua Subdomain Sekarang",
            width=320,
            height=36,
            font=font(13),
            fg_color=COL["accent"],
            hover_color=COL["accent_hover"],
            command=self._sync_all_subdomains_now,
        ).pack(side="left")

        ctk.CTkLabel(
            self.token_holder,
            text="Mode Custom Token mendukung satu atau banyak domain/subdomain kustom (misal: onebest.my.id, domain-kedua.com). "
                 "Arahkan Public Hostname di Cloudflare Zero Trust ke http://localhost:8000.\n"
                 "Base domain digunakan untuk subdomain otomatis per proyek (mis. proyek.polgri.my.id). "
                 "API token DNS digunakan untuk membuat record DNS otomatis.",
            font=font(12),
            text_color=COL["faint"],
            wraplength=780,
            justify="left",
        ).pack(anchor="w", padx=20, pady=(0, 16))

        system_card = self._card(body)
        system_card.pack(fill="x", pady=(0, 12))
        ctk.CTkLabel(system_card, text="Tampilan & Data", font=font(16, "bold"), text_color=COL["text"]).pack(anchor="w", padx=20, pady=(16, 4))

        theme_row = ctk.CTkFrame(system_card, fg_color="transparent")
        theme_row.pack(fill="x", padx=20, pady=6)
        ctk.CTkLabel(theme_row, text="Tema aplikasi", font=font(13), text_color=COL["muted"], width=150, anchor="w").pack(side="left")
        self.set_theme = ctk.CTkOptionMenu(theme_row, values=["Dark", "Light"], command=self._on_theme_change, width=130, height=34)
        self.set_theme.pack(side="left")

        corak_row = ctk.CTkFrame(system_card, fg_color="transparent")
        corak_row.pack(fill="x", padx=20, pady=6)
        ctk.CTkLabel(corak_row, text="Corak motif tema", font=font(13), text_color=COL["muted"], width=150, anchor="w").pack(side="left")
        self.set_corak = ctk.CTkOptionMenu(
            corak_row,
            values=[f"{c['icon']} {c['nama']}" for c in DAFTAR_CORAK],
            command=self._on_corak_change,
            width=260,
            height=34,
        )
        self.set_corak.pack(side="left")
        self.btn_preview_corak = ctk.CTkButton(
            corak_row,
            text="Pilih & Pratinjau",
            width=130,
            height=34,
            font=font(12),
            fg_color="gray35",
            hover_color="gray45",
            command=self._open_corak_modal,
        )
        self.btn_preview_corak.pack(side="left", padx=10)

        host_row = ctk.CTkFrame(system_card, fg_color="transparent")
        host_row.pack(fill="x", padx=20, pady=6)
        ctk.CTkLabel(host_row, text="Saat aplikasi dibuka", font=font(13), text_color=COL["muted"], width=150, anchor="w").pack(side="left")
        self.set_auto_hosting = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            host_row,
            text="Langsung nyalakan hosting & proyek otomatis",
            variable=self.set_auto_hosting,
            font=font(13),
        ).pack(side="left")

        data_row = ctk.CTkFrame(system_card, fg_color="transparent")
        data_row.pack(fill="x", padx=20, pady=(6, 16))
        ctk.CTkLabel(data_row, text="Folder data", font=font(13), text_color=COL["muted"], width=150, anchor="w").pack(side="left")
        ctk.CTkButton(
            data_row, text="Buka %APPDATA%\\WinHost", width=200, height=34, font=font(12),
            fg_color="gray35", hover_color="gray45", command=self._open_data_folder,
        ).pack(side="left")

        # ---------------- Backup & Restore ----------------
        backup_card = self._card(body)
        backup_card.pack(fill="x", pady=(0, 12))
        ctk.CTkLabel(backup_card, text="Backup & Pulihkan", font=font(16, "bold"), text_color=COL["text"]).pack(anchor="w", padx=20, pady=(16, 4))
        ctk.CTkLabel(
            backup_card,
            text="Amankan config.json, sites.json, dan konfigurasi Cloudflare tunnel secara otomatis.",
            font=font(12),
            text_color=COL["muted"],
        ).pack(anchor="w", padx=20)

        auto_row = ctk.CTkFrame(backup_card, fg_color="transparent")
        auto_row.pack(fill="x", padx=20, pady=(10, 6))
        self.set_backup_enabled = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            auto_row,
            text="Backup otomatis saat aplikasi dibuka & saat pengaturan disimpan",
            variable=self.set_backup_enabled,
            font=font(13),
        ).pack(anchor="w")

        interval_row = ctk.CTkFrame(backup_card, fg_color="transparent")
        interval_row.pack(fill="x", padx=20, pady=6)
        ctk.CTkLabel(interval_row, text="Interval backup", font=font(13), text_color=COL["muted"], width=180, anchor="w").pack(side="left")
        self.set_backup_interval = ctk.CTkOptionMenu(
            interval_row,
            values=["1 jam", "6 jam", "12 jam", "24 jam", "72 jam"],
            width=130, height=34, font=font(12),
        )
        self.set_backup_interval.pack(side="left")

        ctk.CTkLabel(interval_row, text="Simpan", font=font(13), text_color=COL["muted"], width=70, anchor="w").pack(side="left", padx=(20, 0))
        self.set_backup_retention = ctk.CTkOptionMenu(
            interval_row,
            values=["5", "10", "20", "30", "50"],
            width=80, height=34, font=font(12),
        )
        self.set_backup_retention.pack(side="left")
        ctk.CTkLabel(interval_row, text="backup terbaru", font=font(12), text_color=COL["faint"]).pack(side="left", padx=8)

        proj_row = ctk.CTkFrame(backup_card, fg_color="transparent")
        proj_row.pack(fill="x", padx=20, pady=(4, 6))
        self.set_backup_projects = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            proj_row,
            text="Sertakan file proyek (kode sumber) dalam backup",
            variable=self.set_backup_projects,
            font=font(13),
        ).pack(anchor="w")
        ctk.CTkLabel(
            proj_row,
            text="Tanpa centang: backup hanya konfigurasi (ringan). Dengan centang: ikut file proyek, kecuali node_modules/vendor/.git.",
            font=font(12),
            text_color=COL["faint"],
            wraplength=780,
            justify="left",
        ).pack(anchor="w", pady=(2, 0))

        action_row = ctk.CTkFrame(backup_card, fg_color="transparent")
        action_row.pack(fill="x", padx=20, pady=(8, 6))
        ctk.CTkButton(
            action_row, text="💾 Backup Sekarang", width=170, height=36, font=font(13, "bold"),
            fg_color=COL["success"], hover_color="#059669", command=self._backup_now,
        ).pack(side="left")
        ctk.CTkButton(
            action_row, text="♻️ Pulihkan Backup...", width=170, height=36, font=font(13),
            fg_color="gray35", hover_color="gray45", command=self._restore_backup_dialog,
        ).pack(side="left", padx=10)
        ctk.CTkButton(
            action_row, text="📁 Buka Folder Backup", width=170, height=36, font=font(13),
            fg_color="gray35", hover_color="gray45", command=self._open_backup_folder,
        ).pack(side="left")

        self.backup_status_lbl = ctk.CTkLabel(
            backup_card,
            text="Belum ada backup pada sesi ini.",
            font=font(12),
            text_color=COL["muted"],
        )
        self.backup_status_lbl.pack(anchor="w", padx=20, pady=(4, 16))

        save_row = ctk.CTkFrame(body, fg_color="transparent")
        save_row.pack(fill="x", pady=(0, 20))
        ctk.CTkButton(
            save_row,
            text="Simpan Pengaturan",
            width=200,
            height=42,
            corner_radius=10,
            font=font(14, "bold"),
            fg_color=COL["accent"],
            hover_color=COL["accent_hover"],
            command=self._save_settings,
        ).pack(side="right")

        return page

    def _card(self, parent):
        return ctk.CTkFrame(parent, fg_color=COL["card"], border_width=1, border_color=COL["border"], corner_radius=16)

    # ---------------- settings behaviour ----------------
    def _load_settings_into_ui(self):
        self.set_port_entry.insert(0, str(self.config_mgr.port))
        self.set_mode.set(MODE_LABEL.get(self.config_mgr.public_mode, MODE_LABEL["quick"]))
        if hasattr(self, "set_domain_entry"):
            self.set_domain_entry.delete(0, "end")
            clean_dom = (self.config_mgr.domain or "").replace("https://", "").replace("http://", "").strip("/")
            self.set_domain_entry.insert(0, clean_dom)
        if self.config_mgr.token:
            self.set_token_entry.insert(0, self.config_mgr.token)
        if hasattr(self, "set_base_domain_entry"):
            self.set_base_domain_entry.delete(0, "end")
            self.set_base_domain_entry.insert(0, self.config_mgr.base_domain)
        if hasattr(self, "set_cf_api_entry"):
            cf_api = self.config_mgr.cf_api_token
            if cf_api:
                self.set_cf_api_entry.insert(0, cf_api)
        if hasattr(self, "set_tunnel_name_entry"):
            self.set_tunnel_name_entry.delete(0, "end")
            self.set_tunnel_name_entry.insert(0, self.config_mgr.tunnel_name)
        self.set_firewall.select() if self.config_mgr.auto_firewall else self.set_firewall.deselect()
        self.set_per_site.set(self.config_mgr.public_per_site)
        self.set_theme.set(self.config_mgr.theme)
        corak_meta = CORAK_BY_ID.get(getattr(self.config_mgr, "corak", "batik"), DAFTAR_CORAK[0])
        if hasattr(self, "set_corak"):
            self.set_corak.set(f"{corak_meta['icon']} {corak_meta['nama']}")
        self.set_auto_hosting.set(self.config_mgr.auto_hosting)
        self.set_lan_info.configure(text=self.current_lan_ip)
        self._load_backup_settings_into_ui()
        self._on_mode_change(self.set_mode.get())

    def _load_backup_settings_into_ui(self):
        if not hasattr(self, "set_backup_enabled"):
            return
        self.set_backup_enabled.set(self.config_mgr.backup_enabled)
        hours = self.config_mgr.backup_interval_hours
        label = next((l for l in ("1 jam", "6 jam", "12 jam", "24 jam", "72 jam") if l.startswith(f"{hours} ")), "24 jam")
        self.set_backup_interval.set(label)
        self.set_backup_retention.set(str(self.config_mgr.backup_retention))
        self.set_backup_projects.set(self.config_mgr.backup_include_projects)
        self._refresh_backup_status()

    def _refresh_backup_status(self):
        lbl = getattr(self, "backup_status_lbl", None)
        if lbl is None:
            return
        try:
            backups = self.backup_mgr.list_backups()
            if not backups:
                lbl.configure(text="Belum ada backup. Klik \"Backup Sekarang\" untuk mulai.", text_color=COL["muted"])
                return
            latest = backups[0]
            age = time.time() - latest["mtime"]
            if age < 3600:
                when = f"{int(age / 60)} menit lalu"
            elif age < 86400:
                when = f"{int(age / 3600)} jam lalu"
            else:
                when = f"{int(age / 86400)} hari lalu"
            lbl.configure(
                text=f"Total {len(backups)} backup tersimpan • Terakhir: {latest['name']} ({when})",
                text_color=COL["success"],
            )
        except Exception:
            pass

    def _on_mode_change(self, choice: str):
        key = MODE_KEY.get(choice, "quick")
        if key == "named":
            self.token_holder.pack(fill="x")
        else:
            self.token_holder.pack_forget()
        self.config_mgr.public_mode = key
        self.config_mgr.save()
        self._refresh_dashboard()

    def _on_theme_change(self, choice: str):
        self.config_mgr.theme = choice
        self.config_mgr.save()
        ctk.set_appearance_mode(choice)
        self._update_pattern_surfaces()

    def _on_corak_change(self, choice: str):
        for c in DAFTAR_CORAK:
            if c["nama"] in choice or c["id"] == choice:
                self._apply_corak(c["id"])
                break

    def _apply_corak(self, corak_id: str):
        self.config_mgr.corak = corak_id
        self.config_mgr.save()
        self._update_pattern_surfaces()
        if hasattr(self, "gateway") and self.gateway:
            self.gateway.corak = corak_id
        meta = CORAK_BY_ID.get(corak_id, DAFTAR_CORAK[0])
        self._append_log(f"Corak tema diubah ke: {meta['nama']}", "INFO")

    def _update_pattern_surfaces(self, refresh_widgets: bool = True):
        corak_id = getattr(self.config_mgr, "corak", "batik") or "batik"

        # 1. Full window main area wallpaper (1600x1100)
        m_dark = generate_wallpaper_image(corak_id, 1600, 1100, is_dark=True)
        m_light = generate_wallpaper_image(corak_id, 1600, 1100, is_dark=False)
        self._main_wallpaper_ctk = ctk.CTkImage(light_image=m_light, dark_image=m_dark, size=(1600, 1100))
        self._pattern_cache.append(self._main_wallpaper_ctk)

        # 2. Full sidebar wallpaper (244x1000)
        sb_dark = generate_wallpaper_image(corak_id, 244, 1000, is_dark=True)
        sb_light = generate_wallpaper_image(corak_id, 244, 1000, is_dark=False)
        self._sidebar_wallpaper_ctk = ctk.CTkImage(light_image=sb_light, dark_image=sb_dark, size=(244, 1000))
        self._pattern_cache.append(self._sidebar_wallpaper_ctk)

        # 3. Sidebar brand card (220x90)
        b_dark = generate_pattern_image(corak_id, 240, 92, is_dark=True)
        b_light = generate_pattern_image(corak_id, 240, 92, is_dark=False)
        self._sidebar_pattern_ctk = ctk.CTkImage(light_image=b_light, dark_image=b_dark, size=(220, 90))
        self._pattern_cache.append(self._sidebar_pattern_ctk)

        # 4. Hero banners for Dashboard, Projects, Logs, and Settings (320x110)
        h_dark = generate_pattern_image(corak_id, 340, 120, is_dark=True)
        h_light = generate_pattern_image(corak_id, 340, 120, is_dark=False)
        self._hero_pattern_ctk = ctk.CTkImage(light_image=h_light, dark_image=h_dark, size=(320, 110))
        self._pattern_cache.append(self._hero_pattern_ctk)

        # 5. Project card top decorative accent strip (800x16)
        c_dark = generate_pattern_image(corak_id, 800, 24, is_dark=True)
        c_light = generate_pattern_image(corak_id, 800, 24, is_dark=False)
        self._card_strip_pattern_ctk = ctk.CTkImage(light_image=c_light, dark_image=c_dark, size=(800, 16))
        self._pattern_cache.append(self._card_strip_pattern_ctk)

        meta = CORAK_BY_ID.get(corak_id, DAFTAR_CORAK[0])

        if refresh_widgets:
            if hasattr(self, "main_pattern_lbl") and self.main_pattern_lbl:
                self.main_pattern_lbl.configure(image=self._main_wallpaper_ctk)
            if hasattr(self, "sidebar_pattern_lbl") and self.sidebar_pattern_lbl:
                self.sidebar_pattern_lbl.configure(image=self._sidebar_wallpaper_ctk)
            if hasattr(self, "brand_pattern_lbl") and self.brand_pattern_lbl:
                self.brand_pattern_lbl.configure(image=self._sidebar_pattern_ctk)
            if hasattr(self, "brand_corak_tag") and self.brand_corak_tag:
                self.brand_corak_tag.configure(text=f"● {meta['nama']}")
            if hasattr(self, "hero_pattern_lbl") and self.hero_pattern_lbl:
                self.hero_pattern_lbl.configure(image=self._hero_pattern_ctk)
            if hasattr(self, "proj_pattern_lbl") and self.proj_pattern_lbl:
                self.proj_pattern_lbl.configure(image=self._hero_pattern_ctk)
            if hasattr(self, "logs_pattern_lbl") and self.logs_pattern_lbl:
                self.logs_pattern_lbl.configure(image=self._hero_pattern_ctk)
            if hasattr(self, "settings_pattern_lbl") and self.settings_pattern_lbl:
                self.settings_pattern_lbl.configure(image=self._hero_pattern_ctk)
            if hasattr(self, "top_corak_btn") and self.top_corak_btn:
                self.top_corak_btn.configure(text=f"🎨 {meta['nama'].split()[0]}")
            if hasattr(self, "set_corak") and self.set_corak:
                self.set_corak.set(f"{meta['icon']} {meta['nama']}")
            if hasattr(self, "_card_motif_labels"):
                for lbl in self._card_motif_labels:
                    try:
                        lbl.configure(image=self._card_strip_pattern_ctk)
                    except Exception:
                        pass

    def _open_corak_modal(self):
        modal = ctk.CTkToplevel(self)
        modal.title("Pilih Corak & Nuansa Motif Tema")
        modal.geometry("640x560")
        modal.minsize(580, 500)
        modal.transient(self)
        modal.grab_set()
        modal.configure(fg_color=COL["bg"])
        modal.after(50, modal.lift)

        head = ctk.CTkFrame(modal, fg_color="transparent")
        head.pack(fill="x", padx=24, pady=(20, 10))
        ctk.CTkLabel(head, text="🎨 Pilih Corak Tema", font=font(20, "bold"), text_color=COL["text"]).pack(anchor="w")
        ctk.CTkLabel(
            head,
            text="Pilih corak nuansa motif untuk ornamen visual aplikasi dan portal gateway web.",
            font=font(13),
            text_color=COL["muted"],
        ).pack(anchor="w", pady=(2, 0))

        body = ctk.CTkScrollableFrame(modal, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=20, pady=10)

        current_corak = getattr(self.config_mgr, "corak", "batik") or "batik"

        def pilih(cid: str):
            self._apply_corak(cid)
            try:
                modal.destroy()
            except Exception:
                pass

        for c in DAFTAR_CORAK:
            cid = c["id"]
            is_active = (cid == current_corak)

            card = ctk.CTkFrame(
                body,
                fg_color=COL["card"],
                border_width=2 if is_active else 1,
                border_color=COL["accent"] if is_active else COL["border"],
                corner_radius=14,
            )
            card.pack(fill="x", pady=5)

            row = ctk.CTkFrame(card, fg_color="transparent")
            row.pack(fill="x", padx=14, pady=12)

            t_dark = generate_pattern_image(cid, 72, 48, is_dark=True)
            t_light = generate_pattern_image(cid, 72, 48, is_dark=False)
            t_ctk = ctk.CTkImage(light_image=t_light, dark_image=t_dark, size=(72, 48))
            self._pattern_cache.append(t_ctk)

            thumb_lbl = ctk.CTkLabel(row, text="", image=t_ctk, corner_radius=8)
            thumb_lbl.pack(side="left", padx=(0, 14))

            info = ctk.CTkFrame(row, fg_color="transparent")
            info.pack(side="left", fill="both", expand=True)

            t_text = f"{c['icon']}  {c['nama']}"
            ctk.CTkLabel(info, text=t_text, font=font(15, "bold"), text_color=COL["text"]).pack(anchor="w")
            ctk.CTkLabel(info, text=c["sub"], font=font(12), text_color=COL["muted"]).pack(anchor="w", pady=(2, 0))

            if is_active:
                badge = ctk.CTkLabel(
                    row,
                    text="✓ Aktif",
                    font=font(12, "bold"),
                    text_color=COL["success"],
                    fg_color=COL["card_soft"],
                    corner_radius=8,
                    width=78,
                    height=32,
                )
                badge.pack(side="right", padx=6)
            else:
                btn_pilih = ctk.CTkButton(
                    row,
                    text="Terapkan",
                    font=font(12, "bold"),
                    width=78,
                    height=32,
                    corner_radius=8,
                    fg_color=COL["accent"],
                    hover_color=COL["accent_hover"],
                    command=lambda k=cid: pilih(k),
                )
                btn_pilih.pack(side="right", padx=6)

        foot = ctk.CTkFrame(modal, fg_color="transparent")
        foot.pack(fill="x", padx=24, pady=(6, 18))
        ctk.CTkButton(
            foot,
            text="Tutup",
            width=100,
            height=36,
            corner_radius=8,
            fg_color="gray35",
            hover_color="gray45",
            command=modal.destroy,
        ).pack(side="right")

    def _save_settings(self):
        raw = self.set_port_entry.get().strip()
        try:
            port = int(raw)
            if not (1 <= port <= 65535):
                raise ValueError
        except ValueError:
            messagebox.showerror("Port tidak valid", "Port gateway harus berupa angka 1-65535.")
            return

        self.config_mgr.port = port
        self.config_mgr.public_mode = MODE_KEY.get(self.set_mode.get(), "quick")
        self.config_mgr.token = self.set_token_entry.get().strip()
        if hasattr(self, "set_domain_entry"):
            raw_dom = self.set_domain_entry.get().strip()
            if raw_dom:
                raw_dom = raw_dom.replace("https://", "").replace("http://", "").strip("/")
                self.config_mgr.domain = f"https://{raw_dom}"
            else:
                self.config_mgr.domain = ""
        if hasattr(self, "set_base_domain_entry"):
            raw_base = self.set_base_domain_entry.get().strip()
            if raw_base:
                raw_base = raw_base.replace("https://", "").replace("http://", "").strip("/")
                self.config_mgr.base_domain = raw_base
        if hasattr(self, "set_cf_api_entry"):
            raw_cf_api = self.set_cf_api_entry.get().strip()
            if raw_cf_api:
                self.config_mgr.cf_api_token = raw_cf_api
        if hasattr(self, "set_tunnel_name_entry"):
            raw_tunnel = self.set_tunnel_name_entry.get().strip()
            if raw_tunnel:
                self.config_mgr.tunnel_name = raw_tunnel
        self.config_mgr.auto_firewall = bool(self.set_firewall.get())
        self.config_mgr.public_per_site = bool(self.set_per_site.get())
        self.config_mgr.auto_hosting = bool(self.set_auto_hosting.get())
        self.config_mgr.theme = self.set_theme.get()
        if hasattr(self, "set_corak"):
            chosen_label = self.set_corak.get()
            for c in DAFTAR_CORAK:
                if c["nama"] in chosen_label or c["id"] == chosen_label:
                    self.config_mgr.corak = c["id"]
                    break
        # Pengaturan backup
        if hasattr(self, "set_backup_enabled"):
            self.config_mgr.backup_enabled = bool(self.set_backup_enabled.get())
            interval_label = self.set_backup_interval.get()
            hours = int(interval_label.split()[0])
            self.config_mgr.backup_interval_hours = hours
            self.config_mgr.backup_retention = int(self.set_backup_retention.get())
            self.config_mgr.backup_include_projects = bool(self.set_backup_projects.get())
        self.config_mgr.save()
        self._update_pattern_surfaces()

        # Backup otomatis setelah pengaturan disimpan
        if getattr(self, "config_mgr", None) and self.config_mgr.backup_auto_on_save and self.config_mgr.backup_enabled:
            threading.Thread(target=self._auto_backup_job, args=("simpan-pengaturan",), daemon=True).start()

        if self.is_hosting:
            self._append_log("Pengaturan disimpan. Port baru berlaku setelah Stop lalu Start Hosting.", "WARN")
        else:
            self._append_log("Pengaturan disimpan.", "SUCCESS")
        self._refresh_dashboard()
        if hasattr(self, "backup_status_lbl"):
            self._refresh_backup_status()

    def _open_data_folder(self):
        folder = Path(os.getenv("APPDATA") or Path.home()) / "WinHost"
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(str(folder))

    # ---------------- backup actions ----------------
    def _backup_project_roots(self):
        """Kumpulkan root_path semua proyek aktif."""
        roots = []
        for s in self.sites_mgr.get_all_sites():
            rp = (s.get("root_path") or "").strip()
            if rp and Path(rp).is_dir():
                roots.append(rp)
        return roots

    def _auto_backup_job(self, note: str = "auto"):
        """Jalankan backup otomatis di thread terpisah (aman untuk UI)."""
        try:
            created = self.backup_mgr.maybe_auto_backup(
                enabled=self.config_mgr.backup_enabled,
                interval_hours=self.config_mgr.backup_interval_hours,
                retention=self.config_mgr.backup_retention,
                include_projects=self.config_mgr.backup_include_projects,
                project_roots=self._backup_project_roots(),
                note=note,
            )
            if created:
                self._post(self._refresh_backup_status)
        except Exception as ex:
            self._post(self._append_log, f"Backup otomatis gagal: {ex}", "ERROR")

    def _backup_now(self):
        """Tombol Backup Sekarang."""
        if getattr(self, "_backup_running", False):
            self._append_log("Backup sedang berjalan...", "WARN")
            return
        self._backup_running = True
        btn_text = "Membuat backup..."

        def job():
            try:
                include = bool(self.set_backup_projects.get()) if hasattr(self, "set_backup_projects") else False
                path = self.backup_mgr.create_backup(
                    include_projects=include,
                    project_roots=self._backup_project_roots() if include else [],
                    note="manual",
                )
                if path:
                    self.backup_mgr.prune_backups(keep=self.config_mgr.backup_retention)
            finally:
                self._backup_running = False
                self._post(self._refresh_backup_status)

        threading.Thread(target=job, daemon=True).start()
        self._append_log(btn_text, "INFO")

    def _open_backup_folder(self):
        folder = self.backup_mgr.ensure_dir()
        os.startfile(str(folder))

    def _restore_backup_dialog(self):
        """Dialog pilih backup untuk dipulihkan."""
        backups = self.backup_mgr.list_backups()
        if not backups:
            messagebox.showinfo("Pulihkan Backup", "Belum ada backup tersimpan.")
            return

        modal = ctk.CTkToplevel(self)
        modal.title("Pulihkan Backup")
        modal.geometry("680x480")
        modal.grab_set()
        modal.configure(fg_color=COL["bg"])

        ctk.CTkLabel(
            modal, text="♻️ Pilih backup untuk dipulihkan",
            font=font(18, "bold"), text_color=COL["text"],
        ).pack(anchor="w", padx=20, pady=(18, 4))
        ctk.CTkLabel(
            modal,
            text="Konfigurasi saat ini akan dicadangkan dulu sebelum ditimpa. Aplikasi perlu restart setelah pemulihan.",
            font=font(12), text_color=COL["muted"], wraplength=620, justify="left",
        ).pack(anchor="w", padx=20, pady=(0, 10))

        list_frame = ctk.CTkScrollableFrame(modal, fg_color=COL["card"], corner_radius=12)
        list_frame.pack(fill="both", expand=True, padx=20, pady=(0, 12))

        selected = {"path": None}

        for b in backups:
            row = ctk.CTkFrame(list_frame, fg_color="transparent")
            row.pack(fill="x", padx=8, pady=4)

            def choose(p=b["path"], r=row):
                selected["path"] = p
                for child in list_frame.winfo_children():
                    for sub in child.winfo_children():
                        try:
                            sub.configure(border_width=0)
                        except Exception:
                            pass
                try:
                    r.configure(border_width=2, border_color=COL["accent"])
                except Exception:
                    pass

            when = datetime.fromtimestamp(b["mtime"]).strftime("%d %b %Y %H:%M")
            size_mb = b["size"] / (1024 * 1024)
            lbl = ctk.CTkLabel(
                row,
                text=f"{b['name']}\n{when} • {size_mb:.2f} MB" + (f" • {b['note']}" if b.get("note") else ""),
                font=font(12), text_color=COL["text"], anchor="w", justify="left",
            )
            lbl.pack(side="left", fill="x", expand=True, padx=10, pady=6)
            lbl.bind("<Button-1>", lambda e, fn=choose: fn())
            row.bind("<Button-1>", lambda e, fn=choose: fn())

        foot = ctk.CTkFrame(modal, fg_color="transparent")
        foot.pack(fill="x", padx=20, pady=(0, 18))

        def do_restore():
            if not selected["path"]:
                messagebox.showwarning("Pulihkan Backup", "Pilih satu backup terlebih dahulu.", parent=modal)
                return
            if not messagebox.askyesno(
                "Konfirmasi",
                "Konfigurasi saat ini akan ditimpa oleh backup terpilih. Lanjutkan?",
                parent=modal,
            ):
                return
            ok = self.backup_mgr.restore_backup(selected["path"])
            if ok:
                messagebox.showinfo(
                    "Berhasil",
                    "Backup dipulihkan. Aplikasi akan ditutup — buka kembali untuk memuat konfigurasi baru.",
                    parent=modal,
                )
                modal.destroy()
                self._on_closing_force()
            else:
                messagebox.showerror("Gagal", "Pemulihan backup gagal. Cek log Aktivitas.", parent=modal)

        ctk.CTkButton(
            foot, text="Pulihkan", width=140, height=38, font=font(13, "bold"),
            fg_color=COL["danger"], hover_color="#DC2626", command=do_restore,
        ).pack(side="right")
        ctk.CTkButton(
            foot, text="Batal", width=100, height=38, font=font(13),
            fg_color="gray35", hover_color="gray45", command=modal.destroy,
        ).pack(side="right", padx=10)

    def _on_closing_force(self):
        """Tutup aplikasi tanpa konfirmasi (untuk setelah restore)."""
        self._closing = True
        try:
            self._session += 1
            self.public_tunnels.stop_all()
            self.tunnel_mgr.stop_tunnel()
            self.runner.stop_all()
            self.gateway.stop()
            if self._firewall_port:
                self.network_mgr.remove_firewall_rule(self._firewall_port)
        except Exception:
            pass
        self.destroy()

    # ---------------- hosting lifecycle ----------------
    def _toggle_hosting(self):
        if self.is_hosting:
            self._stop_hosting()
        else:
            self._start_hosting()

    def _auto_start_hosting(self):
        if self._closing or self.is_hosting or not self.config_mgr.auto_hosting:
            return
        port = self.config_mgr.port
        if port_listening(port, timeout=0.2):
            _listening, owner = NetworkManager.check_port_status(port)
            self._append_log(
                f"Port gateway {port} dipakai {owner or 'proses lain'}. Auto-start mencari port alternatif...",
                "WARN",
            )
        self._append_log("Auto-start: menyalakan gateway dan seluruh proyek...", "INFO")
        self._start_hosting()

    def _heal_services(self):
        if not self.is_hosting or self._bootstrapping:
            return
        if not self.gateway.is_running or not port_listening(self.gateway.port, timeout=0.2):
            self._append_log("Gateway tidak merespons. Menyalakan ulang gateway...", "WARN")
            self.gateway.stop()
            if not self.gateway.start():
                _listening, owner = NetworkManager.check_port_status(self.gateway.port)
                self._append_log(
                    f"Gateway gagal dinyalakan ulang. Port {self.gateway.port} dipakai {owner or 'proses lain'}.",
                    "ERROR",
                )
                return
        for site in self.sites_mgr.get_all_sites():
            sid = site.get("id")
            kind = site.get("kind", "static")
            if kind in ("static", "proxy") or not site.get("enabled", True) or not site.get("auto_start", True):
                continue
            if sid in self._manual_stopped or sid in self._starting_sites:
                continue
            if self._site_running(site) or self._site_errors.get(sid):
                continue
            if time.time() - self._last_restart.get(sid, 0) < 60:
                continue
            self._last_restart[sid] = time.time()
            self._append_log(
                f"{site.get('name', 'Proyek')}: berhenti tak terduga. Menjalankan ulang otomatis...",
                "WARN",
            )
            threading.Thread(target=self._start_one_site, args=(site,), daemon=True).start()

    def _start_hosting(self):
        if self.is_hosting:
            return
        raw_port = self.set_port_entry.get().strip()
        try:
            port = int(raw_port)
            if not (1 <= port <= 65535):
                raise ValueError
        except ValueError:
            messagebox.showerror("Port tidak valid", "Isi port gateway yang valid di halaman Pengaturan.")
            self._show_page("settings")
            return

        self.config_mgr.port = port
        self.config_mgr.save()
        self.gateway.port = port

        if not self.gateway.start():
            # Cek apakah port diduduki proses lain dan tawarkan pemulihan instan
            proc_info = NetworkManager.get_port_process(port)
            killed = False
            if proc_info and proc_info.get("pid") and proc_info.get("pid") != os.getpid():
                pname = proc_info.get("name", "Tidak diketahui")
                pid = proc_info.get("pid")
                pcwd = proc_info.get("cwd") or "-"
                if messagebox.askyesno(
                    "Port Gateway Bentrok",
                    f"Port gateway {port} sedang digunakan oleh aplikasi lain:\n\n"
                    f"• Aplikasi : {pname}\n"
                    f"• PID        : {pid}\n"
                    f"• Direktori: {pcwd}\n\n"
                    f"Apakah Anda ingin MENGHENTIKAN proses tersebut sekarang agar Wahid VPS WinHost dapat menggunakan port {port}?",
                ):
                    self._append_log(f"Menghentikan proses bentrok {pname} (PID: {pid})...", "WARN")
                    NetworkManager.kill_process_by_pid(pid)
                    time.sleep(0.5)
                    if self.gateway.start():
                        killed = True
                        self._append_log(f"Gateway berhasil aktif di port {port} setelah menghentikan proses bentrok.", "SUCCESS")

            if not killed and not self.gateway.is_running:
                _listening, owner = NetworkManager.check_port_status(port)
                self._append_log(
                    f"Port gateway {port} sedang dipakai {owner or 'aplikasi lain'}. Mencari port alternatif otomatis...",
                    "WARN",
                )
                candidate_ports = [8000, 8080, 8001, 8888, 8088, 8090, 8081, 8082]
                if port not in candidate_ports:
                    candidate_ports.insert(0, port)
                for c in range(port + 1, port + 30):
                    if c not in candidate_ports and 1 <= c <= 65535:
                        candidate_ports.append(c)

                new_port = None
                for cand in candidate_ports:
                    if cand == port:
                        continue
                    if not port_listening(cand, timeout=0.1):
                        self.gateway.port = cand
                        if self.gateway.start():
                            new_port = cand
                            break

                if new_port:
                    port = new_port
                    self.config_mgr.port = port
                    self.config_mgr.save()
                    try:
                        self.set_port_entry.delete(0, "end")
                        self.set_port_entry.insert(0, str(port))
                    except Exception:
                        pass
                    self._append_log(
                        f"Gateway berhasil beralih otomatis ke port alternatif {port}.",
                        "SUCCESS",
                    )
                else:
                    detail = f"\n\nPort sedang dipakai oleh: {owner}." if owner else ""
                    messagebox.showerror(
                        "Gateway gagal menyala",
                        f"Port {port} tidak bisa dipakai.{detail}\n\n"
                        f"Tutup aplikasi tersebut lalu klik Start Hosting lagi, atau ubah port gateway di Pengaturan.",
                    )
                    return

        self.is_hosting = True
        self._hosting_started_at = time.time()
        self._session += 1
        self._manual_stopped.clear()
        self._last_restart.clear()
        session = self._session
        self._current_public_url = None
        self._planned_public_url = None
        self._site_public_urls.clear()
        self._site_public_status.clear()

        if self.config_mgr.auto_firewall:
            threading.Thread(target=self._apply_firewall, args=(port,), daemon=True).start()

        self._append_log(f"Hosting diaktifkan di port {port}.", "SUCCESS")
        self._apply_hosting_state()
        mode = self.config_mgr.public_mode
        token = self.set_token_entry.get().strip()
        threading.Thread(
            target=self._start_services_worker,
            args=(session, port, mode, token),
            daemon=True,
        ).start()

    def _apply_firewall(self, port: int):
        ok, message = self.network_mgr.add_firewall_rule(port)
        self._post(self._append_log, message, "SUCCESS" if ok else "WARN")
        if ok:
            self._firewall_port = port

    def _per_site_public_enabled(self) -> bool:
        return self.config_mgr.public_per_site and self.config_mgr.public_mode == "quick"

    def _start_services_worker(self, session: int, port: int, mode: str, token: str):
        try:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/F", "/IM", "cloudflared.exe"], capture_output=True, creationflags=0x08000000)
        except Exception:
            pass
        self._bootstrapping = True
        try:
            self._run_services(session, port, mode, token)
        finally:
            self._bootstrapping = False

    def _run_services(self, session: int, port: int, mode: str, token: str):
        per_site = self._per_site_public_enabled()
        if not per_site:
            self._start_tunnel(port, mode, token)
            self._post(self._refresh_dashboard)

        sites = [
            s for s in self.sites_mgr.get_all_sites()
            if s.get("enabled", True) and s.get("auto_start", True)
        ]
        for site in sites:
            if session != self._session:
                self.public_tunnels.stop_all()
                return
            site = self._auto_align_site(site)
            site = self._ensure_site_port(site)
            site_id = site.get("id")
            if site.get("kind") == "static":
                if not per_site:
                    continue
                ok, static_port, message = self.runner.start_static(site)
                self._site_errors[site_id] = None if ok else message
                self._post(self._append_log, f"{site.get('name', 'Proyek')}: {message}", "SUCCESS" if ok else "ERROR")
                if ok and session == self._session:
                    self.public_tunnels.start(site_id, site.get("name", "Proyek"), static_port, mode)
                continue

            tunnel_started = False
            if per_site and session == self._session:
                threading.Thread(target=self._start_public_tunnel, args=(site,), daemon=True).start()
                tunnel_started = True

            ok, message = self.runner.start(site, reserved_ports=(port,))
            self._site_errors[site_id] = None if ok else message
            if tunnel_started and not ok:
                self.public_tunnels.stop(site_id, quiet=True)
                self._site_public_status[site_id] = "error"
            if ok and site.get("kind") not in ("static", "proxy") and not self.runner.is_running(site_id):
                self._external_sites.add(site_id)
            self._post(self._append_log, f"{site.get('name', 'Proyek')}: {message}", "SUCCESS" if ok else "ERROR")
            self._post(self._refresh_site_refs)

        if session != self._session:
            self.public_tunnels.stop_all()
            return
        if per_site:
            self._post(self._append_log, "Mode publik per proyek aktif: setiap proyek punya URL publik sendiri.", "INFO")
        self._post(self._refresh_dashboard)
        self._post(self._refresh_site_refs)

    def _start_public_tunnel(self, site: dict):
        site_id = site.get("id")
        port = self.runner.static_port(site_id) if site.get("kind") == "static" else int(site.get("internal_port") or 0)
        if not port:
            self._site_public_status[site_id] = "error"
            self._post(self._append_log, f"{site.get('name')}: port internal belum siap, URL publik tidak dibuat.", "WARN")
            return
        self.public_tunnels.start(site_id, site.get("name", "Proyek"), port, "quick")

    def _resolve_cloudflared(self):
        try:
            return self.tunnel_mgr.find_cloudflared() or self.tunnel_mgr.ensure_cloudflared()
        except Exception as e:
            self._post(self._append_log, f"cloudflared gagal disiapkan: {e}", "ERROR")
            return None

    def _get_tunnel_auto(self):
        """Dapatkan instance TunnelAutoManager untuk sinkronisasi subdomain otomatis."""
        cf_path = self._resolve_cloudflared()
        if not cf_path:
            return None
        from .tunnel_auto import TunnelAutoManager
        tunnel_name = (self.config_mgr.tunnel_name or "").strip()
        if not tunnel_name:
            # Auto-deteksi dari config.yml
            import re as _re
            cfg = Path.home() / ".cloudflared" / "config.yml"
            if cfg.exists():
                m = _re.search(r"tunnel:\s*(\S+)", cfg.read_text(encoding="utf-8"))
                if m:
                    tid = m.group(1)
                    # Cari nama dari credentials file atau tunnel list
                    tunnel_name = tid  # fallback pakai ID
            if not tunnel_name:
                tunnel_name = "polgri-tunnel"
            self.config_mgr.tunnel_name = tunnel_name
            try:
                self.config_mgr.save()
            except Exception:
                pass
        return TunnelAutoManager(
            cloudflared_path=str(cf_path),
            tunnel_name=tunnel_name,
            log_callback=lambda msg, lvl="INFO": self._post(self._append_log, msg, lvl),
        )

    def _extract_subdomain(self, site: dict) -> str:
        """Ambil subdomain dari field 'subdomain' atau ekstrak dari field 'domain'."""
        sub = (site.get("subdomain") or "").strip().lower()
        if sub:
            return sub
        # Fallback: ekstrak subdomain pertama dari domain (mis. aset.polgri.my.id → aset)
        base = (self.config_mgr.base_domain or "").strip().lower()
        domain = (site.get("domain") or "").strip().lower()
        if base and domain.endswith(f".{base}"):
            prefix = domain[: -(len(base) + 1)]
            if prefix and "." not in prefix:
                return prefix
        return ""

    def _auto_sync_subdomain(self, subdomain: str, was_subdomain: str = "", site: Optional[dict] = None):
        """Sinkronkan subdomain ke Cloudflare Tunnel (otomatis)."""
        if self.config_mgr.public_mode != "named":
            return
        base = (self.config_mgr.base_domain or "").strip()
        if not base:
            # Auto-fill base_domain dari domain utama jika kosong
            dom = (self.config_mgr.domain or "").replace("https://", "").replace("http://", "").strip("/")
            if dom:
                self.config_mgr.base_domain = dom
                base = dom
                self._append_log(f"Base domain otomatis diisi: {dom}", "INFO")
            else:
                return
        ta = self._get_tunnel_auto()
        if not ta:
            return
        # Hapus subdomain lama jika berubah
        if was_subdomain and was_subdomain != subdomain:
            threading.Thread(
                target=ta.unsync_project, args=(was_subdomain, base), daemon=True
            ).start()
        # Tambah subdomain baru
        if subdomain:
            threading.Thread(
                target=ta.sync_project, args=(subdomain, base, True), daemon=True
            ).start()
            self._append_log(f"Subdomain '{subdomain}.{base}' otomatis disinkronkan.", "SUCCESS")

    def _sync_all_subdomains_now(self):
        """Tombol manual: sinkronkan semua subdomain proyek sekarang."""
        if self.config_mgr.public_mode != "named":
            messagebox.showinfo(
                "Sinkronisasi Subdomain",
                "Fitur ini hanya untuk mode Custom Token (Cloudflare Named Tunnel).\n"
                "Ubah mode akses publik di Pengaturan terlebih dahulu.",
            )
            return
        self._append_log("Sinkronisasi manual semua subdomain dimulai...", "INFO")
        threading.Thread(target=self._sync_cloudflare_dns, daemon=True).start()

    def _site_tunnel_log(self, name: str, message: str, level: str):
        self._post(self._append_log, f"{name}: {message}", level)

    def _site_tunnel_status(self, site_id: str, name: str, status: str, url: Optional[str]):
        self._post(self._apply_site_tunnel_status, site_id, name, status, url)

    def _apply_site_tunnel_status(self, site_id: str, name: str, status: str, url: Optional[str]):
        self._site_public_status[site_id] = status
        if status == "online" and url:
            self._site_public_urls[site_id] = url
        elif status in ("offline", "error"):
            self._site_public_urls.pop(site_id, None)
        self._refresh_site_refs()
        self._refresh_dashboard()

    def _start_tunnel(self, port: int, mode: str, token: str):
        if mode == "offline":
            self._post(self._append_log, "Mode offline: hanya akses LAN yang aktif.", "INFO")
            return

        if mode == "named":
            if not token:
                self._post(self._append_log, "Token Cloudflare kosong. Isi di Pengaturan untuk Custom Token.", "ERROR")
                return
            self.config_mgr.token = token
            self.config_mgr.save()
            self._planned_public_url = self._named_public_url()
            self._post(self._update_public_status, "Connecting...", None)
            self.tunnel_mgr.start_named_tunnel(token)
            # Sinkronisasi DNS otomatis untuk subdomain per proyek
            threading.Thread(target=self._sync_cloudflare_dns, daemon=True).start()
            return

        self._post(self._append_log, "Menyalakan Quick Tunnel (TryCloudflare)...", "INFO")
        self.tunnel_mgr.start_quick_tunnel(port)

    def _sync_cloudflare_dns(self):
        """Sinkronkan subdomain proyek ke DNS Cloudflare (otomatis via tunnel)."""
        try:
            self._sync_cloudflare_dns_inner()
        except Exception as ex:
            self._post(self._append_log, f"Sinkronisasi subdomain gagal: {ex}", "ERROR")

    def _sync_cloudflare_dns_inner(self):
        base_domain = self.config_mgr.base_domain
        if not base_domain:
            # Auto-fill dari domain utama
            dom = (self.config_mgr.domain or "").replace("https://", "").replace("http://", "").strip("/")
            if dom:
                self.config_mgr.base_domain = dom
                self.config_mgr.save()
                base_domain = dom
                self._post(self._append_log, f"Base domain otomatis diisi: {dom}", "INFO")
            else:
                self._post(self._append_log, "Base domain belum diatur. Lewati sinkronisasi subdomain.", "WARN")
                return

        # Kumpulkan subdomain dari SEMUA proyek (field subdomain atau domain)
        subdomains = []
        for s in self.sites_mgr.get_all_sites():
            if not s.get("enabled", True):
                continue
            sub = self._extract_subdomain(s)
            if sub:
                subdomains.append(sub)
        if not subdomains:
            self._post(self._append_log, "Tidak ada proyek dengan subdomain.", "INFO")
            return

        ta = self._get_tunnel_auto()
        if not ta:
            self._post(self._append_log, "cloudflared tidak tersedia untuk sinkronisasi subdomain.", "ERROR")
            return

        self._post(self._append_log, f"Sinkronisasi subdomain otomatis ke {base_domain}...", "INFO")
        count = ta.sync_all(subdomains, base_domain, restart=True)
        if count > 0:
            names = ", ".join(f"{s}.{base_domain}" for s in subdomains)
            self._post(self._append_log, f"{count} subdomain aktif: {names}", "SUCCESS")

    @staticmethod
    def _detect_cf_tunnel_target() -> str:
        """Deteksi target CNAME tunnel dari konfigurasi cloudflared."""
        import re as _re
        candidates = [
            Path.home() / ".cloudflared" / "config.yml",
            Path.home() / ".cloudflared" / "config.yaml",
        ]
        for cfg in candidates:
            try:
                if cfg.exists():
                    text = cfg.read_text(encoding="utf-8")
                    match = _re.search(r"tunnel:\s*([a-f0-9-]+)", text, _re.IGNORECASE)
                    if match:
                        return f"{match.group(1)}.cfargotunnel.com"
            except Exception:
                pass
        return ""

    def _stop_hosting(self):
        if not self.is_hosting:
            return

        self._session += 1
        self._append_log("Menghentikan hosting...", "INFO")
        try:
            self.public_tunnels.stop_all()
        except Exception:
            pass
        try:
            self.tunnel_mgr.stop_tunnel()
        except Exception:
            pass
        try:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/F", "/IM", "cloudflared.exe"], capture_output=True, creationflags=0x08000000)
        except Exception:
            pass
        try:
            self.runner.stop_all()
        except Exception:
            pass
        try:
            self.gateway.stop()
        except Exception:
            pass

        if self._firewall_port:
            try:
                self.network_mgr.remove_firewall_rule(self._firewall_port)
            except Exception:
                pass
            self._firewall_port = None

        self.is_hosting = False
        self._hosting_started_at = None
        self._current_public_url = None
        self._planned_public_url = None
        self._site_errors.clear()
        self._external_sites.clear()
        self._site_public_urls.clear()
        self._site_public_status.clear()
        self._apply_hosting_state()
        self._append_log("Hosting dihentikan.", "INFO")

    def _apply_hosting_state(self):
        if self.is_hosting:
            self.hero_title.configure(text="Hosting Aktif", text_color=COL["success"])
            self.hero_sub.configure(text="Gateway, proyek, dan tunnel berjalan. URL publik muncul saat tunnel siap.")
            self.hero_btn.configure(text="Stop Hosting", fg_color=COL["danger"], hover_color="#DC2626")
            self.top_btn.configure(text="Stop Hosting", fg_color=COL["danger"], hover_color="#DC2626")
            self.hosting_chip.configure(text="●  Aktif", text_color=COL["success"])
            self.lan_badge.configure(text="● Online", text_color=COL["success"])
        else:
            self.hero_title.configure(text="Hosting Berhenti", text_color=COL["text"])
            self.hero_sub.configure(text="Tekan Start Hosting untuk menyalakan gateway dan proyek otomatis.")
            self.hero_btn.configure(text="Start Hosting", fg_color=COL["success"], hover_color="#059669")
            self.top_btn.configure(text="Start Hosting", fg_color=COL["success"], hover_color="#059669")
            self.hosting_chip.configure(text="●  Berhenti", text_color=COL["muted"])
            self.lan_badge.configure(text="● Offline", text_color=COL["muted"])
            self.pub_badge.configure(text="● Offline", text_color=COL["muted"])
        self._refresh_dashboard()
        self._refresh_site_refs()

    # ---------------- per-site runtime ----------------
    def _auto_align_site(self, site: dict) -> dict:
        """Sesuaikan jenis/perintah proyek dengan isi foldernya sebelum start."""
        kind = site.get("kind", "static")
        root = site.get("root_path") or ""
        if not root or not Path(root).is_dir():
            return site
        port = int(site.get("internal_port") or 0)
        if kind == "proxy" and port and port_listening(port, timeout=0.1):
            return site

        info = ProjectDetector.detect(root)
        detected = info.get("kind")
        command = info.get("command") or ""
        has_index = (Path(root) / "index.html").exists()
        updates: Dict = {}

        if kind == "proxy":
            if detected in ("php", "laravel", "node", "python", "go") and command:
                updates = {"kind": detected, "command": command}
                if not port:
                    dport = int(info.get("port") or 0)
                    updates["internal_port"] = self.sites_mgr.allocate_port(site.get("id"), preferred=dport)
            elif detected == "static" and has_index:
                updates = {"kind": "static", "command": "", "internal_port": 0}
        elif kind == "static":
            runnable = detected in ("go", "laravel", "php") and command
            if runnable:
                updates = {"kind": detected, "command": command}
                dport = int(info.get("port") or 0)
                updates["internal_port"] = self.sites_mgr.allocate_port(site.get("id"), preferred=dport)
        elif kind in ("php", "laravel", "node", "python", "go"):
            if detected == "static" and has_index:
                updates = {"kind": "static", "command": "", "internal_port": 0}
            elif not (site.get("command") or "").strip() and command:
                updates = {"command": command}
                if not port:
                    dport = int(info.get("port") or 0)
                    updates["internal_port"] = self.sites_mgr.allocate_port(site.get("id"), preferred=dport)
            elif kind == "go" and detected == "go":
                dport = int(info.get("port") or 0)
                if dport and dport != port and PORT_PLACEHOLDER not in (site.get("command") or ""):
                    if self._port_available_for(site.get("id"), dport):
                        updates = {"internal_port": dport}

        if not updates:
            return site

        self.sites_mgr.update_site(site.get("id"), **updates)
        updated = self.sites_mgr.get_site_by_id(site.get("id")) or site
        label = KIND_LABELS.get(updated.get("kind"), updated.get("kind"))
        detail = f" -> {updated.get('command')}" if updated.get("command") else ""
        self._post(self._append_log, f"{site.get('name')}: dideteksi otomatis sebagai {label}{detail}", "INFO")
        self._post(lambda: self._render_sites(self.site_search.get().strip()))
        return updated

    def _ensure_site_port(self, site: dict) -> dict:
        """Pindahkan proyek ke port lain bila port internalnya bentrok."""
        kind = site.get("kind", "static")
        if kind in ("static", "proxy"):
            return site
        site_id = site.get("id")
        port = int(site.get("internal_port") or 0)
        gateway_port = int(self.gateway.port or 0)
        if (
            port
            and port != gateway_port
            and self._port_available_for(site_id, port)
            and (
                not port_listening(port, timeout=0.1)
                or port_owned_by_project(port, site.get("root_path", ""))
            )
        ):
            return site

        new_port = self.sites_mgr.allocate_port(exclude_id=site_id, preferred=port or 8101)
        if not new_port or new_port == gateway_port:
            self._post(
                self._append_log,
                f"{site.get('name', 'Proyek')}: tidak ada port kosong untuk pengganti.",
                "ERROR",
            )
            return site

        if port == gateway_port:
            reason = f"port {port} dipakai gateway"
        elif port and port_listening(port, timeout=0.1):
            reason = f"port {port} sedang dipakai aplikasi lain"
        else:
            reason = f"port {port} bentrok dengan proyek lain"

        self.sites_mgr.update_site(site_id, internal_port=new_port)
        self._post(
            self._append_log,
            f"{site.get('name', 'Proyek')}: {reason}. Pindah otomatis ke port {new_port}.",
            "WARN",
        )
        self._post(lambda: self._render_sites(self.site_search.get().strip()))
        return self.sites_mgr.get_site_by_id(site_id) or site

    def _port_available_for(self, site_id: str, port: int) -> bool:
        if not port or port == int(self.gateway.port or 0):
            return False
        for other in self.sites_mgr.get_all_sites():
            if other.get("id") == site_id or other.get("kind") == "static":
                continue
            if int(other.get("internal_port") or 0) == port:
                return False
        return True

    def _site_running(self, site: dict) -> bool:
        if site.get("kind", "static") == "static":
            return self.is_hosting
        if site.get("id") in self._external_sites:
            return port_listening(int(site.get("internal_port") or 0), timeout=0.1)
        if self.runner.is_running(site.get("id")):
            return True
        if site.get("kind") == "proxy":
            return port_listening(int(site.get("internal_port") or 0), timeout=0.1)
        return False

    def _on_site_switch_toggled(self, site_id: str, var: ctk.BooleanVar, switch: ctk.CTkSwitch):
        is_on = var.get()
        switch.configure(text="Aktif" if is_on else "Nonaktif")
        self.sites_mgr.update_site(site_id, enabled=is_on, auto_start=is_on)
        site = self.sites_mgr.get_site_by_id(site_id)
        if not site:
            return
        name = site.get("name", "Proyek")

        if is_on:
            self._manual_stopped.discard(site_id)
            self._site_errors.pop(site_id, None)
            self._append_log(f"{name}: diaktifkan.", "SUCCESS")
            if self.is_hosting:
                if site.get("kind") != "static":
                    threading.Thread(target=self._start_one_site, args=(site,), daemon=True).start()
                else:
                    self._refresh_site_refs()
            else:
                self._refresh_site_refs()
        else:
            self._manual_stopped.add(site_id)
            self._append_log(f"{name}: dimatikan (hosting dinonaktifkan untuk proyek ini).", "INFO")
            if site.get("kind") != "static":
                self.runner.stop(site_id)
            self.public_tunnels.stop(site_id)
            self._site_public_urls.pop(site_id, None)
            self._site_public_status.pop(site_id, None)
            self._site_errors.pop(site_id, None)
            self._refresh_site_refs()

    def _start_all_sites(self):
        for s in self.sites_mgr.get_all_sites():
            self.sites_mgr.update_site(s.get("id"), enabled=True, auto_start=True)
        self._append_log("Mengaktifkan semua proyek...", "INFO")
        if not self.is_hosting:
            self._start_hosting()
        else:
            for s in self.sites_mgr.get_all_sites():
                sid = s.get("id")
                if s.get("kind") != "static" and not self._site_running(s):
                    threading.Thread(target=self._start_one_site, args=(s,), daemon=True).start()
        self._refresh_site_refs()

    def _stop_all_sites(self):
        for s in self.sites_mgr.get_all_sites():
            sid = s.get("id")
            self.sites_mgr.update_site(sid, enabled=False, auto_start=False)
            self._manual_stopped.add(sid)
            if s.get("kind") != "static":
                self.runner.stop(sid)
            self.public_tunnels.stop(sid)
            self._site_public_urls.pop(sid, None)
            self._site_public_status.pop(sid, None)
            self._site_errors.pop(sid, None)
        self._append_log("Semua proyek telah dimatikan.", "WARN")
        self._refresh_site_refs()

    def _toggle_site_runtime(self, site_id: str):
        site = self.sites_mgr.get_site_by_id(site_id)
        if not site:
            return
        if self._site_running(site):
            self._manual_stopped.add(site_id)
            self.public_tunnels.stop(site_id)
            self._site_public_urls.pop(site_id, None)
            self._site_public_status.pop(site_id, None)
            if site_id in self._external_sites:
                self._external_sites.discard(site_id)
                self._site_errors.pop(site_id, None)
                port = int(site.get("internal_port") or 0)
                self._append_log(
                    f"{site.get('name')}: dilepas. Aplikasi eksternal di port {port} tetap berjalan.",
                    "WARN",
                )
            else:
                self.runner.stop(site_id)
                self._site_errors.pop(site_id, None)
                self._append_log(f"{site.get('name')}: dimatikan.", "INFO")
            self.sites_mgr.update_site(site_id, enabled=False, auto_start=False)
            if site_id in self._site_refs:
                sw_var = self._site_refs[site_id].get("switch_var")
                sw = self._site_refs[site_id].get("switch")
                if sw_var:
                    sw_var.set(False)
                if sw:
                    sw.configure(text="Nonaktif")
            self._refresh_site_refs()
        else:
            self._manual_stopped.discard(site_id)
            self._site_errors.pop(site_id, None)
            self.sites_mgr.update_site(site_id, enabled=True, auto_start=True)
            if site_id in self._site_refs:
                sw_var = self._site_refs[site_id].get("switch_var")
                sw = self._site_refs[site_id].get("switch")
                if sw_var:
                    sw_var.set(True)
                if sw:
                    sw.configure(text="Aktif")
            if not self.is_hosting:
                self._append_log(f"Menyalakan Gateway hosting untuk melayani {site.get('name')}...", "INFO")
                self._start_hosting()
            else:
                threading.Thread(target=self._start_one_site, args=(site,), daemon=True).start()
            self._refresh_site_refs()

    def _start_one_site(self, site: dict):
        sid = site.get("id")
        self._starting_sites.add(sid)
        try:
            site = self._auto_align_site(site)
            site = self._ensure_site_port(site)
            ok, message = self.runner.start(site, reserved_ports=(self.gateway.port,))
            if not ok:
                self._site_errors[sid] = message
            elif site.get("kind") not in ("static", "proxy") and not self.runner.is_running(sid):
                self._external_sites.add(sid)
            self._post(self._append_log, f"{site.get('name', 'Proyek')}: {message}", "SUCCESS" if ok else "ERROR")
            if ok and self.is_hosting and self._per_site_public_enabled():
                self._start_public_tunnel(site)
            self._post(self._refresh_site_refs)
        finally:
            self._starting_sites.discard(sid)

    def _refresh_site_refs(self):
        for sid, ref in list(self._site_refs.items()):
            site = self.sites_mgr.get_site_by_id(sid)
            if not site:
                continue
            kind = site.get("kind", "static")
            running = self._site_running(site)
            error = self._site_errors.get(sid)
            enabled = bool(site.get("enabled", True))

            sw = ref.get("switch")
            sw_var = ref.get("switch_var")
            if sw_var is not None and sw_var.get() != enabled:
                sw_var.set(enabled)
            if sw is not None:
                sw.configure(text="Aktif" if enabled else "Nonaktif")

            if kind == "static":
                if not enabled:
                    text, color = "Dinonaktifkan", COL["muted"]
                else:
                    text = "Dilayani gateway" if running else "Menunggu gateway"
                    color = COL["success"] if running else COL["muted"]
            elif running:
                if sid in self._external_sites:
                    text, color = "Berjalan (luar)", COL["success"]
                else:
                    text, color = "Berjalan", COL["success"]
            elif error:
                text, color = "Gagal", COL["danger"]
            elif not enabled:
                text, color = "Dimatikan", COL["muted"]
            else:
                text, color = "Berhenti", COL["muted"]

            try:
                ref["status"].configure(text=f"● {text}", text_color=color)
                err_lbl = ref.get("error")
                if err_lbl is not None:
                    if error:
                        err_lbl.configure(text=f"⚠ {error}")
                        if not err_lbl.winfo_manager():
                            err_lbl.pack(fill="x", padx=20, pady=(6, 0), before=ref.get("actions"))
                    elif err_lbl.winfo_manager():
                        err_lbl.pack_forget()
                btn = ref.get("action")
                if btn is not None:
                    if running:
                        btn.configure(
                            text="⏹ Matikan" if sid not in self._external_sites else "Lepas",
                            fg_color=COL["danger"] if sid not in self._external_sites else ("gray85", "gray28"),
                            hover_color="#DC2626" if sid not in self._external_sites else ("gray75", "gray35"),
                            text_color="#FFFFFF" if sid not in self._external_sites else COL["text"],
                        )
                    else:
                        btn.configure(
                            text="▶ Nyalakan",
                            fg_color=COL["success"],
                            hover_color="#059669",
                            text_color="#FFFFFF",
                        )
                pub_lbl = ref.get("public")
                if pub_lbl is not None:
                    url = self._site_public_url(site)
                    live = bool(self._site_public_urls.get(sid)) or bool(self._current_public_url and enabled)
                    status = self._site_public_status.get(sid)
                    if live and url:
                        pub_lbl.configure(text=f"Publik: {url}  (klik untuk salin)", text_color=COL["purple"])
                    elif status == "connecting":
                        pub_lbl.configure(text="Publik: menghubungkan tunnel...", text_color=COL["warning"])
                    elif status == "error":
                        pub_lbl.configure(text=f"Publik: tunnel gagal  |  domain: {url}" if url else "Publik: tunnel gagal", text_color=COL["danger"])
                    elif url:
                        pub_lbl.configure(text=f"Publik: {url}  (klik untuk salin)", text_color=COL["muted"])
                    else:
                        pub_lbl.configure(text="Publik: belum aktif", text_color=COL["faint"])
            except Exception:
                pass

    def _site_public_url(self, site: dict) -> str:
        url = self._site_public_urls.get(site.get("id"))
        if url:
            return url
        if self.config_mgr.public_mode == "named":
            # Cek subdomain otomatis dulu
            sub = (site.get("subdomain") or "").strip()
            base = (self.config_mgr.base_domain or "").strip()
            if sub and base:
                return f"https://{sub}.{base}"
            domain = (site.get("domain") or "").replace("https://", "").replace("http://", "").strip("/")
            if domain:
                first_dom = [d.strip() for d in domain.replace(";", ",").split(",") if d.strip()]
                if first_dom:
                    return f"https://{first_dom[0]}"
        if self._current_public_url:
            alias = (site.get("path_alias") or "").strip("/")
            if site.get("is_default") or not alias:
                return f"{self._current_public_url.rstrip('/')}/"
            return f"{self._current_public_url.rstrip('/')}/{alias}/"
        return ""

    def _copy_site_public_url(self, site_id: str):
        site = self.sites_mgr.get_site_by_id(site_id) or {}
        url = self._site_public_url(site)
        if not url:
            self._append_log("URL publik proyek ini belum aktif.", "WARN")
            return
        self.clipboard_clear()
        self.clipboard_append(url)
        self._append_log(f"URL publik disalin: {url}", "SUCCESS")

    # ---------------- dashboard refresh ----------------
    def _refresh_dashboard(self):
        port = self.config_mgr.port
        lan_url = f"http://{self.current_lan_ip}:{port}"
        self.lan_url_lbl.configure(text=lan_url)
        self.set_lan_info.configure(text=self.current_lan_ip)
        self.metric_sites.configure(text=str(len(self.sites_mgr.get_all_sites())))
        self.metric_mode.configure(text=MODE_SHORT.get(self.config_mgr.public_mode, "-"))

        if self.is_hosting:
            self.lan_badge.configure(text="● Online", text_color=COL["success"])
        else:
            self.lan_badge.configure(text="● Offline", text_color=COL["muted"])

        per_site = self._per_site_public_enabled()
        if per_site:
            online = self.public_tunnels.count_online()
            default_site = self.sites_mgr.get_default_site()
            default_url = self._site_public_urls.get(default_site.get("id")) if default_site else None
            self.pub_hint.configure(text="Setiap proyek punya URL publik sendiri. Klik URL di kartu Proyek untuk menyalin.")
            if default_url:
                self.pub_url_lbl.configure(text=default_url)
                self.pub_badge.configure(text="● Online", text_color=COL["success"])
            elif online:
                self.pub_url_lbl.configure(text=f"{online} URL publik aktif")
                self.pub_badge.configure(text="● Online", text_color=COL["success"])
            elif self.is_hosting and self.config_mgr.public_mode != "offline":
                self.pub_url_lbl.configure(text="Menghubungkan tunnel per proyek...")
                self.pub_badge.configure(text="● Menghubungkan...", text_color=COL["warning"])
            else:
                self.pub_url_lbl.configure(text="Belum aktif")
                self.pub_badge.configure(text="● Offline", text_color=COL["muted"])
        elif self._current_public_url:
            self.pub_hint.configure(text="URL publik tunggal membuka proyek yang ditandai Default.")
            self.pub_url_lbl.configure(text=self._current_public_url)
            self.pub_badge.configure(text="● Online", text_color=COL["success"])
        elif self.is_hosting and self.config_mgr.public_mode != "offline":
            self.pub_hint.configure(text="URL publik tunggal membuka proyek yang ditandai Default.")
            placeholder = self._planned_public_url or "Menunggu URL publik..."
            self.pub_url_lbl.configure(text=placeholder)
            self.pub_badge.configure(text="● Menghubungkan...", text_color=COL["warning"])
        else:
            self.pub_hint.configure(text="URL publik tunggal membuka proyek yang ditandai Default.")
            self.pub_url_lbl.configure(text="Belum aktif")
            self.pub_badge.configure(text="● Offline", text_color=COL["muted"])

        self._update_lan_qr(lan_url)

    def _update_lan_qr(self, url: str):
        if self._last_lan_qr == url:
            return
        self._last_lan_qr = url
        try:
            image = self._make_qr(url, 165)
            self._qr_images.append(image)
            if len(self._qr_images) > 8:
                self._qr_images = self._qr_images[-8:]
            self.qr_label.configure(image=image, text="")
        except Exception:
            pass

    def _make_qr(self, data: str, size: int):
        qr = qrcode.QRCode(version=None, box_size=6, border=2, error_correction=qrcode.constants.ERROR_CORRECT_M)
        qr.add_data(data)
        qr.make(fit=True)
        pil_image = qr.make_image(fill_color="#0F172A", back_color="white").get_image()
        return ctk.CTkImage(light_image=pil_image, dark_image=pil_image, size=(size, size))

    def _uptime_text(self) -> str:
        if not self._hosting_started_at:
            return "00:00:00"
        seconds = int(time.time() - self._hosting_started_at)
        return f"{seconds // 3600:02d}:{(seconds % 3600) // 60:02d}:{seconds % 60:02d}"

    def _periodic(self):
        if self._closing:
            return
        self._tick += 1
        try:
            self.metric_req.configure(text=f"{self.gateway.total_requests:,}".replace(",", "."))
            self.metric_uptime.configure(text=self._uptime_text())
        except Exception:
            pass

        if self._tick % 5 == 0:
            new_ip = self.network_mgr.get_local_ip()
            if new_ip != self.current_lan_ip:
                self.current_lan_ip = new_ip
                self._refresh_dashboard()

        try:
            if self.is_hosting:
                self.set_port_status.configure(text="Gateway aktif", text_color=COL["success"])
            elif port_listening(self.config_mgr.port, timeout=0.1):
                self.set_port_status.configure(text="Port dipakai proses lain", text_color=COL["warning"])
            else:
                self.set_port_status.configure(text="Port siap", text_color=COL["accent"])
        except Exception:
            pass

        self._refresh_site_refs()
        if self._tick % 10 == 0:
            self._heal_services()
        # Cek backup otomatis berkala (maybe_auto_backup mengatur interval sendiri)
        if self._tick % 900 == 0 and self._tick > 0:
            threading.Thread(target=self._auto_backup_job, args=("periodic",), daemon=True).start()
        self.after(2000, self._periodic)

    # ---------------- site URLs / actions ----------------
    def _site_url(self, site: dict) -> str:
        port = self.config_mgr.port
        alias = site.get("path_alias") or ""
        if self.is_hosting:
            return f"http://{self.current_lan_ip}:{port}/{alias}/"
        if site.get("kind", "static") == "static":
            return f"http://{self.current_lan_ip}:{port}/{alias}/"
        internal = site.get("internal_port") or 0
        return f"http://{self.current_lan_ip}:{internal}/"

    def _open_site(self, site: dict):
        if site.get("kind", "static") == "static" and not self.is_hosting:
            index = Path(site.get("root_path", "")) / "index.html"
            if index.is_file():
                webbrowser.open(index.as_uri())
                return
            self._open_sites_folder()
            return
        webbrowser.open(self._site_url(site))

    def _show_qr(self, url: str, title: str):
        modal = ctk.CTkToplevel(self)
        modal.title(f"QR - {title}")
        modal.geometry("360x460")
        modal.transient(self)
        modal.configure(fg_color=COL["bg"])
        modal.after(50, modal.lift)

        ctk.CTkLabel(modal, text=title, font=font(16, "bold"), text_color=COL["text"]).pack(pady=(20, 4))
        ctk.CTkLabel(modal, text=url, font=font(11, family="Consolas"), text_color=COL["accent"], wraplength=300).pack(padx=16)
        try:
            image = self._make_qr(url, 230)
            self._qr_images.append(image)
            label = ctk.CTkLabel(modal, image=image, text="")
            label.pack(pady=16)
            modal._qr_image = image
        except Exception as e:
            ctk.CTkLabel(modal, text=f"Gagal membuat QR: {e}", text_color=COL["danger"]).pack(pady=20)
        ctk.CTkButton(modal, text="Tutup", width=100, command=modal.destroy).pack(pady=8)

    def _show_public_qr(self):
        url = self._displayed_public_url()
        if not url:
            messagebox.showinfo("URL publik belum aktif", "Jalankan hosting dengan mode publik terlebih dahulu.")
            return
        self._show_qr(url, "Akses Publik")

    def _set_default_site(self, site_id: str):
        self.sites_mgr.update_site(site_id, is_default=True)
        self._render_sites(self.site_search.get().strip())
        site = self.sites_mgr.get_site_by_id(site_id)
        self._append_log(f"{site.get('name', 'Proyek')} sekarang menjadi situs default.", "SUCCESS")
        self._refresh_site_refs()

    def _delete_site(self, site_id: str, name: str):
        site = self.sites_mgr.get_site_by_id(site_id) or {}
        if not messagebox.askyesno("Hapus proyek", f"Hapus konfigurasi proyek '{name}'?\nFile proyek tidak akan dihapus."):
            return
        self.runner.stop(site_id)
        try:
            self.public_tunnels.stop(site_id, quiet=True)
        except Exception:
            pass
        # Auto-unsync subdomain sebelum hapus
        old_sub = self._extract_subdomain(site)
        if old_sub and self.config_mgr.public_mode == "named":
            base = (self.config_mgr.base_domain or "").strip()
            ta = self._get_tunnel_auto()
            if ta and base:
                threading.Thread(target=ta.unsync_project, args=(old_sub, base), daemon=True).start()
                self._append_log(f"Subdomain '{old_sub}.{base}' dihapus dari DNS.", "INFO")
        self.sites_mgr.delete_site(site_id)
        self._site_refs.pop(site_id, None)
        self._site_errors.pop(site_id, None)
        self._site_public_urls.pop(site_id, None)
        self._site_public_status.pop(site_id, None)
        self._external_sites.discard(site_id)
        self._render_sites(self.site_search.get().strip())
        self._refresh_dashboard()
        self._refresh_site_refs()
        self._append_log(f"Proyek '{name}' dihapus dari daftar.", "INFO")

    def _open_sites_folder(self):
        folder = self.sites_mgr.default_sites_dir
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(str(folder))

    # ---------------- add / edit modal ----------------
    def _open_add_site_modal(self):
        self._open_site_modal(None)

    def _open_site_modal(self, site: Optional[dict]):
        editing = site is not None
        modal = ctk.CTkToplevel(self)
        modal.title("Edit Proyek" if editing else "Tambah Proyek")
        modal.geometry("660x800")
        modal.transient(self)
        modal.grab_set()
        modal.configure(fg_color=COL["bg"])
        modal.after(50, modal.lift)

        header = ctk.CTkFrame(modal, fg_color="transparent")
        header.pack(fill="x", padx=24, pady=(20, 8))
        ctk.CTkLabel(
            header,
            text="Edit Proyek" if editing else "Tambah Proyek Baru",
            font=font(20, "bold"),
            text_color=COL["text"],
        ).pack(anchor="w")
        ctk.CTkLabel(
            header,
            text="Pilih folder proyek, lalu gunakan Deteksi Otomatis.",
            font=font(13),
            text_color=COL["muted"],
        ).pack(anchor="w", pady=(2, 0))

        body = ctk.CTkScrollableFrame(modal, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=16, pady=4)

        def field_label(text: str, top: int = 12):
            ctk.CTkLabel(body, text=text, font=font(13), text_color=COL["muted"], anchor="w").pack(
                fill="x", padx=8, pady=(top, 4)
            )

        field_label("Nama proyek", 8)
        name_entry = ctk.CTkEntry(body, height=38, placeholder_text="Contoh: Sistem Ujian CBT")
        name_entry.pack(fill="x", padx=8)

        field_label("Folder proyek")
        folder_row = ctk.CTkFrame(body, fg_color="transparent")
        folder_row.pack(fill="x", padx=8)
        folder_entry = ctk.CTkEntry(folder_row, height=38, placeholder_text="D:/Proyek/laravel-saya")
        folder_entry.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(folder_row, text="Pilih", width=64, height=38, fg_color="gray35", hover_color="gray45", command=lambda: pick_folder()).pack(side="left", padx=(6, 0))
        ctk.CTkButton(folder_row, text="Deteksi", width=78, height=38, fg_color=COL["accent"], hover_color=COL["accent_hover"], command=lambda: run_detection()).pack(side="left", padx=(6, 0))

        detect_note = ctk.CTkLabel(body, text="", font=font(12), text_color=COL["faint"], wraplength=560, justify="left", anchor="w")
        detect_note.pack(fill="x", padx=8, pady=(6, 0))

        field_label("Jenis proyek")
        kind_keys = list(KIND_LABELS.keys())
        kind_labels = [KIND_LABELS[k] for k in kind_keys]
        label_to_kind = {KIND_LABELS[k]: k for k in kind_keys}
        kind_menu = ctk.CTkOptionMenu(body, values=kind_labels, height=38, font=font(13))
        kind_menu.pack(fill="x", padx=8)

        runtime = ctk.CTkFrame(body, fg_color="transparent")
        runtime.pack(fill="x", padx=8)

        cmd_frame = ctk.CTkFrame(runtime, fg_color="transparent")
        ctk.CTkLabel(cmd_frame, text="Perintah start (kosongkan = otomatis)", font=font(13), text_color=COL["muted"], anchor="w").pack(fill="x", pady=(12, 4))
        command_entry = ctk.CTkEntry(cmd_frame, height=38, placeholder_text="php artisan serve --host=127.0.0.1 --port {port}")
        command_entry.pack(fill="x")

        port_frame = ctk.CTkFrame(runtime, fg_color="transparent")
        ctk.CTkLabel(port_frame, text="Port internal proyek", font=font(13), text_color=COL["muted"], anchor="w").pack(fill="x", pady=(12, 4))
        port_entry = ctk.CTkEntry(port_frame, height=38, placeholder_text="8101")
        port_entry.pack(fill="x")
        ctk.CTkLabel(
            port_frame,
            text="Port ini dipakai aplikasi Anda. Harus sama dengan port di dalam perintah start.",
            font=font(12),
            text_color=COL["faint"],
            anchor="w",
        ).pack(fill="x", pady=(4, 0))

        static_note = ctk.CTkLabel(
            runtime,
            text="Website statis tidak memerlukan proses tambahan. Gateway menyajikan file langsung.",
            font=font(12),
            text_color=COL["faint"],
            wraplength=560,
            justify="left",
            anchor="w",
        )

        field_label("Domain publik proyek (bisa >1, pisahkan koma)", 16)
        domain_entry = ctk.CTkEntry(body, height=38, placeholder_text="dora.onebest.my.id, web.domain-kedua.com")
        domain_entry.pack(fill="x", padx=8)
        ctk.CTkLabel(
            body,
            text="Domain/subdomain publik untuk proyek ini. Bisa lebih dari 1 domain custom (pisahkan dengan koma). "
                 "Di Cloudflare Zero Trust, arahkan Public Hostname masing-masing domain ke http://localhost:8000.",
            font=font(12),
            text_color=COL["faint"],
            wraplength=560,
            justify="left",
            anchor="w",
        ).pack(fill="x", padx=8, pady=(4, 0))

        field_label("Subdomain otomatis (opsional)")
        subdomain_entry = ctk.CTkEntry(body, height=38, placeholder_text="hris (akan menjadi hris.polgri.my.id)")
        subdomain_entry.pack(fill="x", padx=8)
        ctk.CTkLabel(
            body,
            text="Isi nama subdomain untuk akses otomatis via base domain. "
                 "Contoh: 'hris' → hris.polgri.my.id. Kosongkan jika tidak perlu.",
            font=font(12),
            text_color=COL["faint"],
            wraplength=560,
            justify="left",
            anchor="w",
        ).pack(fill="x", padx=8, pady=(4, 0))

        field_label("Alias akses LAN")
        alias_entry = ctk.CTkEntry(body, height=38, placeholder_text="cbt")
        alias_entry.pack(fill="x", padx=8)
        ctk.CTkLabel(
            body,
            text="Akses LAN: http://IP-LAN:PORT/alias/",
            font=font(12),
            text_color=COL["faint"],
            anchor="w",
        ).pack(fill="x", padx=8, pady=(4, 0))

        options = ctk.CTkFrame(body, fg_color="transparent")
        options.pack(fill="x", padx=8, pady=(14, 0))
        default_var = ctk.BooleanVar(value=bool(site.get("is_default")) if editing else False)
        auto_var = ctk.BooleanVar(value=bool(site.get("auto_start", True)) if editing else True)
        spa_var = ctk.BooleanVar(value=bool(site.get("spa_fallback", False)) if editing else False)
        hub_var = ctk.BooleanVar(value=bool(site.get("show_in_hub", True)) if editing else True)
        lock_var = ctk.BooleanVar(value=bool(site.get("is_locked", False)) if editing else False)

        ctk.CTkCheckBox(options, text="Jadikan situs default", variable=default_var, font=font(13), checkbox_width=20, checkbox_height=20).pack(anchor="w", pady=3)
        ctk.CTkCheckBox(options, text="Jalankan otomatis saat Start Hosting", variable=auto_var, font=font(13), checkbox_width=20, checkbox_height=20).pack(anchor="w", pady=3)
        spa_check = ctk.CTkCheckBox(options, text="SPA fallback (arahkan rute tak dikenal ke index.html)", variable=spa_var, font=font(13), checkbox_width=20, checkbox_height=20)
        spa_check.pack(anchor="w", pady=3)
        ctk.CTkCheckBox(options, text="Tampilkan di Halaman Utama Web (Hub)", variable=hub_var, font=font(13), checkbox_width=20, checkbox_height=20).pack(anchor="w", pady=3)

        lock_row = ctk.CTkFrame(options, fg_color="transparent")
        lock_row.pack(fill="x", pady=3)
        ctk.CTkCheckBox(lock_row, text="Kunci proyek dengan PIN di Web Hub", variable=lock_var, font=font(13), checkbox_width=20, checkbox_height=20).pack(side="left")
        pin_entry = ctk.CTkEntry(lock_row, width=170, height=30, placeholder_text="PIN khusus (opsional)")
        pin_entry.pack(side="left", padx=(12, 0))
        if editing and site.get("hub_pin"):
            pin_entry.insert(0, str(site.get("hub_pin")))

        def current_kind() -> str:
            return label_to_kind.get(kind_menu.get(), "static")

        def update_runtime_visibility(*_):
            kind = current_kind()
            if kind == "static":
                cmd_frame.pack_forget()
                port_frame.pack_forget()
                static_note.pack(fill="x", pady=(12, 0))
                spa_check.pack(anchor="w", pady=3)
            elif kind == "proxy":
                cmd_frame.pack_forget()
                static_note.pack_forget()
                port_frame.pack(fill="x")
                spa_check.pack_forget()
            else:
                static_note.pack_forget()
                cmd_frame.pack(fill="x")
                port_frame.pack(fill="x")
                spa_check.pack_forget()

        def safe_port(suggested: int) -> int:
            return self.sites_mgr.allocate_port((site or {}).get("id"), preferred=suggested)

        def run_detection():
            folder = folder_entry.get().strip()
            info = ProjectDetector.detect(folder)
            kind_menu.set(KIND_LABELS.get(info["kind"], KIND_LABELS["static"]))
            update_runtime_visibility()
            command_entry.delete(0, "end")
            if info.get("command"):
                command_entry.insert(0, info["command"])
            if info["kind"] != "static":
                suggested = int(info.get("port") or 0)
                if PORT_PLACEHOLDER in (info.get("command") or "") or info["kind"] == "proxy" or not suggested:
                    suggested = safe_port(suggested)
                port_entry.delete(0, "end")
                port_entry.insert(0, str(suggested))
            else:
                port_entry.delete(0, "end")
            note = info.get("note", "")
            detect_note.configure(text=note)

        def pick_folder():
            initial = folder_entry.get().strip() or str(Path.home())
            chosen = filedialog.askdirectory(title="Pilih folder proyek", initialdir=initial)
            if chosen:
                folder_entry.delete(0, "end")
                folder_entry.insert(0, chosen)
                run_detection()

        kind_menu.configure(command=update_runtime_visibility)

        if editing:
            name_entry.insert(0, site.get("name", ""))
            folder_entry.insert(0, site.get("root_path", ""))
            kind_menu.set(KIND_LABELS.get(site.get("kind", "static"), KIND_LABELS["static"]))
            command_entry.insert(0, site.get("command", ""))
            if site.get("internal_port"):
                port_entry.insert(0, str(site.get("internal_port")))
            domain_entry.insert(0, site.get("domain", ""))
            subdomain_entry.insert(0, site.get("subdomain", ""))
            alias_entry.insert(0, site.get("path_alias", ""))
        update_runtime_visibility()

        footer = ctk.CTkFrame(modal, fg_color="transparent")
        footer.pack(fill="x", padx=24, pady=(8, 18))

        def save_site():
            name = name_entry.get().strip()
            kind = current_kind()
            root_path = folder_entry.get().strip()
            domain = domain_entry.get().strip()
            subdomain = subdomain_entry.get().strip()
            alias = alias_entry.get().strip()
            command = command_entry.get().strip()
            port_raw = port_entry.get().strip()

            if not name:
                messagebox.showerror("Data belum lengkap", "Nama proyek wajib diisi.", parent=modal)
                return
            if kind != "proxy" and not root_path:
                messagebox.showerror("Data belum lengkap", "Folder proyek wajib diisi.", parent=modal)
                return
            if kind in ("php", "laravel", "node", "python", "go") and not command:
                command = default_command(kind, root_path) or ""
            if kind in ("php", "laravel", "node", "python", "go") and not command:
                messagebox.showerror(
                    "Perintah start belum bisa dideteksi",
                    "Klik Deteksi Otomatis pada folder proyek, atau isi perintah start secara manual.",
                    parent=modal,
                )
                return

            port = 0
            if kind != "static":
                if not port_raw:
                    port = self.sites_mgr.allocate_port((site or {}).get("id"))
                else:
                    try:
                        port = int(port_raw)
                        if not (1 <= port <= 65535):
                            raise ValueError
                    except ValueError:
                        messagebox.showerror("Port tidak valid", "Port internal harus angka 1-65535.", parent=modal)
                        return

                gateway_port = int(self.gateway.port or self.config_mgr.port or 0)
                bentrok = (port == gateway_port)
                bentrok_reason = f"port {port} dipakai oleh Gateway Hosting" if bentrok else ""
                if not bentrok:
                    for other in self.sites_mgr.get_all_sites():
                        if other.get("id") == (site or {}).get("id"):
                            continue
                        if other.get("kind", "static") != "static" and int(other.get("internal_port") or 0) == port:
                            bentrok = True
                            bentrok_reason = f"port {port} sudah dipakai proyek '{other.get('name')}'"
                            break

                if bentrok:
                    old_port = port
                    port = self.sites_mgr.allocate_port((site or {}).get("id"), preferred=old_port)
                    self._append_log(
                        f"Peringatan port: {bentrok_reason}. Otomatis dialihkan ke port {port}.",
                        "WARN",
                    )

            if not alias:
                alias = name

            try:
                if editing:
                    self.sites_mgr.update_site(
                        site.get("id"),
                        name=name,
                        domain=domain,
                        subdomain=subdomain,
                        path_alias=alias,
                        kind=kind,
                        root_path=root_path,
                        command=command,
                        internal_port=port,
                        is_default=default_var.get(),
                        auto_start=auto_var.get(),
                        spa_fallback=spa_var.get(),
                        show_in_hub=hub_var.get(),
                        is_locked=lock_var.get(),
                        hub_pin=pin_entry.get().strip(),
                    )
                    saved_site = self.sites_mgr.get_site_by_id(site.get("id")) or {}
                else:
                    saved_site = self.sites_mgr.add_site(
                        name=name,
                        domain=domain,
                        subdomain=subdomain,
                        path_alias=alias,
                        kind=kind,
                        root_path=root_path,
                        command=command,
                        internal_port=port,
                        is_default=default_var.get(),
                        auto_start=auto_var.get(),
                        spa_fallback=spa_var.get(),
                        show_in_hub=hub_var.get(),
                        is_locked=lock_var.get(),
                        hub_pin=pin_entry.get().strip(),
                    ) or {}
            except Exception as e:
                messagebox.showerror("Gagal menyimpan", str(e), parent=modal)
                return

            self._render_sites(self.site_search.get().strip())
            self._refresh_dashboard()
            self._refresh_site_refs()
            self._append_log(
                f"Proyek '{name}' {'diperbarui' if editing else 'ditambahkan'}.",
                "SUCCESS",
            )
            # Auto-sync subdomain ke Cloudflare Tunnel (saved_site = data tersimpan,
            # termasuk proyek baru — sebelumnya lookup kosong sehingga sync dilewati)
            new_sub = self._extract_subdomain(saved_site) or (subdomain or "").strip().lower()
            old_sub = self._extract_subdomain(site) if editing else ""
            if new_sub:
                self._auto_sync_subdomain(new_sub, old_sub, saved_site)
            else:
                self._append_log(
                    "Proyek tanpa domain/subdomain — sinkronisasi Cloudflare dilewati. "
                    "Isi field Domain (mis. hris.polgri.my.id) agar URL publik aktif otomatis.",
                    "WARN",
                )
            if self.runner.is_running((site or {}).get("id")):
                self._append_log("Proyek sedang berjalan. Stop lalu Start ulang agar perubahan diterapkan.", "WARN")
            modal.destroy()

        ctk.CTkButton(
            footer,
            text="Simpan Proyek",
            height=44,
            corner_radius=10,
            font=font(15, "bold"),
            fg_color=COL["success"],
            hover_color="#059669",
            command=save_site,
        ).pack(side="right", padx=(8, 0))
        ctk.CTkButton(
            footer,
            text="Batal",
            height=44,
            width=100,
            corner_radius=10,
            font=font(13),
            fg_color="gray35",
            hover_color="gray45",
            command=modal.destroy,
        ).pack(side="right")

        if editing:
            def delete_from_modal():
                modal.destroy()
                self._delete_site(site.get("id"), site.get("name", "Proyek"))

            ctk.CTkButton(
                footer,
                text="Hapus Proyek",
                height=44,
                width=132,
                corner_radius=10,
                font=font(13, "bold"),
                fg_color="transparent",
                hover_color=("#FEE2E2", "#2A1520"),
                text_color=COL["danger"],
                border_width=1,
                border_color=COL["danger"],
                command=delete_from_modal,
            ).pack(side="left")

        if editing:
            detect_note.configure(text="Ubah hanya bila perlu. Setelah edit, Stop lalu Start ulang proyek.")

    def _toggle_site_lock(self, site_id: str):
        site = self.sites_mgr.get_site_by_id(site_id)
        if not site:
            return
        new_val = not bool(site.get("is_locked", False))
        self.sites_mgr.update_site(site_id, is_locked=new_val)
        status_text = "TERKUNCI 🔒" if new_val else "DIBUKA 🔓"
        self._append_log(f"Proyek '{site.get('name')}' sekarang {status_text} di Halaman Web Hub.", "INFO")
        self._render_sites(self.site_search.get().strip() if hasattr(self, "site_search") else "")

    def _toggle_site_hub_visibility(self, site_id: str):
        site = self.sites_mgr.get_site_by_id(site_id)
        if not site:
            return
        new_val = not bool(site.get("show_in_hub", True))
        self.sites_mgr.update_site(site_id, show_in_hub=new_val)
        status_text = "DITAMPILKAN 👁" if new_val else "DISEMBUNYIKAN 🚫"
        self._append_log(f"Proyek '{site.get('name')}' sekarang {status_text} dari Halaman Web Hub.", "INFO")
        self._render_sites(self.site_search.get().strip() if hasattr(self, "site_search") else "")

    def _open_hub_settings_modal(self):
        modal = ctk.CTkToplevel(self)
        modal.title("Pengaturan Halaman Utama Web (Hub) & Akses Proyek")
        modal.geometry("780x820")
        modal.transient(self)
        modal.grab_set()
        modal.configure(fg_color=COL["bg"])
        modal.after(50, modal.lift)

        header = ctk.CTkFrame(modal, fg_color="transparent")
        header.pack(fill="x", padx=24, pady=(20, 8))
        ctk.CTkLabel(
            header,
            text="🌐 Pengaturan Halaman Utama Web (Hub)",
            font=font(20, "bold"),
            text_color=COL["text"],
        ).pack(anchor="w")
        ctk.CTkLabel(
            header,
            text="Kelola tampilan portal web (port 8000), judul, logo, PIN admin, dan atur proyek mana yang ditampilkan/dikunci.",
            font=font(13),
            text_color=COL["muted"],
        ).pack(anchor="w", pady=(2, 0))

        body = ctk.CTkScrollableFrame(modal, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=16, pady=4)

        def sec_header(title: str, sub: str = ""):
            f = ctk.CTkFrame(body, fg_color="transparent")
            f.pack(fill="x", padx=8, pady=(16, 6))
            ctk.CTkLabel(f, text=title, font=font(14, "bold"), text_color=COL["accent"]).pack(anchor="w")
            if sub:
                ctk.CTkLabel(f, text=sub, font=font(12), text_color=COL["muted"]).pack(anchor="w", pady=(1, 0))

        # --- Section 1: Branding ---
        sec_header("1. Branding & Identitas Portal Web", "Pengaturan teks dan logo yang tampil di halaman http://localhost:8000/")

        def field_label(text: str, top: int = 8):
            ctk.CTkLabel(body, text=text, font=font(12, "bold"), text_color=COL["text"], anchor="w").pack(
                fill="x", padx=8, pady=(top, 4)
            )

        field_label("Eyebrow / Label Atas")
        eyebrow_entry = ctk.CTkEntry(body, height=36, placeholder_text="WAHID VPS WINHOST")
        eyebrow_entry.insert(0, getattr(self.config_mgr, "hub_eyebrow", "WAHID VPS WINHOST") or "WAHID VPS WINHOST")
        eyebrow_entry.pack(fill="x", padx=8)

        field_label("Judul Utama Halaman")
        title_entry = ctk.CTkEntry(body, height=36, placeholder_text="Pusat Website")
        title_entry.insert(0, getattr(self.config_mgr, "hub_title", "Pusat Website") or "Pusat Website")
        title_entry.pack(fill="x", padx=8)

        field_label("Subjudul / Deskripsi")
        sub_entry = ctk.CTkEntry(body, height=36, placeholder_text="Semua proyek yang aktif di PC ini...")
        sub_entry.insert(0, getattr(self.config_mgr, "hub_subtitle", "") or "Semua proyek yang aktif di PC ini. Gunakan tautan LAN untuk perangkat di Wi-Fi yang sama.")
        sub_entry.pack(fill="x", padx=8)

        field_label("Logo Halaman Web (URL atau File Gambar)")
        logo_row = ctk.CTkFrame(body, fg_color="transparent")
        logo_row.pack(fill="x", padx=8)
        logo_entry = ctk.CTkEntry(logo_row, height=36, placeholder_text="Contoh: /hub-logo.png atau https://... atau D:/logo.png")
        logo_entry.insert(0, getattr(self.config_mgr, "hub_logo_url", "") or "")
        logo_entry.pack(side="left", fill="x", expand=True)

        def pick_logo_file():
            chosen = filedialog.askopenfilename(
                title="Pilih Gambar Logo Portal",
                filetypes=[("File Gambar", "*.png;*.jpg;*.jpeg;*.svg;*.ico;*.webp"), ("Semua File", "*.*")]
            )
            if chosen:
                logo_entry.delete(0, "end")
                logo_entry.insert(0, chosen)

        ctk.CTkButton(logo_row, text="Pilih Gambar...", width=110, height=36, fg_color="gray35", hover_color="gray45", command=pick_logo_file).pack(side="left", padx=(6, 0))

        field_label("Favicon Website Utama")
        favicon_row = ctk.CTkFrame(body, fg_color="transparent")
        favicon_row.pack(fill="x", padx=8)
        favicon_entry = ctk.CTkEntry(favicon_row, height=36, placeholder_text="Pilih file .ico/.png atau URL gambar")
        favicon_entry.insert(0, getattr(self.config_mgr, "hub_favicon", "") or "")
        favicon_entry.pack(side="left", fill="x", expand=True)

        def pick_favicon_file():
            chosen = filedialog.askopenfilename(
                title="Pilih Favicon Website Utama",
                filetypes=[("Favicon / gambar", "*.ico;*.png;*.svg;*.jpg;*.jpeg;*.webp"), ("Semua File", "*.*")]
            )
            if chosen:
                favicon_entry.delete(0, "end")
                favicon_entry.insert(0, chosen)

        ctk.CTkButton(favicon_row, text="Pilih Favicon...", width=120, height=36, fg_color="gray35", hover_color="gray45", command=pick_favicon_file).pack(side="left", padx=(6, 0))
        ctk.CTkButton(favicon_row, text="Hapus", width=64, height=36, fg_color="gray35", hover_color="gray45", command=lambda: favicon_entry.delete(0, "end")).pack(side="left", padx=(6, 0))

        field_label("Domain Website Utama yang Dikelola / Dikunci")
        domain_entry = ctk.CTkEntry(body, height=36, placeholder_text="onebest.my.id")
        current_domain = (getattr(self.config_mgr, "domain", "") or "").replace("https://", "").replace("http://", "").strip("/")
        domain_entry.insert(0, current_domain)
        domain_entry.pack(fill="x", padx=8)

        gate_enabled_var = ctk.BooleanVar(value=bool(getattr(self.config_mgr, "hub_gate_enabled", False)))
        ctk.CTkCheckBox(
            body,
            text="Aktifkan gerbang kata sandi untuk seluruh halaman pada domain utama",
            variable=gate_enabled_var,
            font=font(13, "bold"),
            checkbox_width=20,
            checkbox_height=20,
        ).pack(anchor="w", padx=8, pady=(14, 4))
        ctk.CTkLabel(
            body,
            text="Kata sandi diperiksa oleh server. Sesi berlaku 12 jam. Gunakan Cloudflare Access juga untuk perlindungan akun yang lebih kuat.",
            font=font(12), text_color=COL["muted"], wraplength=700, justify="left",
        ).pack(anchor="w", padx=8, pady=(0, 4))
        gate_password_entry = ctk.CTkEntry(body, height=36, show="*", placeholder_text="Kata sandi baru (minimal 10 karakter; kosongkan untuk tetap memakai yang lama)")
        gate_password_entry.pack(fill="x", padx=8, pady=(4, 6))
        gate_password_confirm_entry = ctk.CTkEntry(body, height=36, show="*", placeholder_text="Ulangi kata sandi baru")
        gate_password_confirm_entry.pack(fill="x", padx=8, pady=(0, 8))

        field_label("PIN Keamanan Portal (Admin & Buka Proyek Terkunci)")
        pin_row = ctk.CTkFrame(body, fg_color="transparent")
        pin_row.pack(fill="x", padx=8)
        admin_pin_entry = ctk.CTkEntry(pin_row, height=36, placeholder_text="1234", width=200)
        admin_pin_entry.insert(0, getattr(self.config_mgr, "hub_admin_pin", "1234") or "1234")
        admin_pin_entry.pack(side="left")
        ctk.CTkLabel(pin_row, text="PIN untuk masuk ke /hub-admin & membuka proyek terkunci di web.", font=font(12), text_color=COL["faint"]).pack(side="left", padx=(10, 0))

        # Shortcuts to open web hub and web admin panel
        quick_btns = ctk.CTkFrame(body, fg_color="transparent")
        quick_btns.pack(fill="x", padx=8, pady=(10, 0))
        gw_port = self.config_mgr.port or 8000
        ctk.CTkButton(
            quick_btns,
            text="🌐 Buka Portal Web Hub",
            height=32,
            font=font(12),
            fg_color="gray35",
            hover_color="gray45",
            command=lambda: webbrowser.open(f"http://localhost:{gw_port}/"),
        ).pack(side="left", padx=(0, 8))
        ctk.CTkButton(
            quick_btns,
            text="🔐 Buka Web Admin Panel (/hub-admin)",
            height=32,
            font=font(12),
            fg_color="gray35",
            hover_color="gray45",
            command=lambda: webbrowser.open(f"http://localhost:{gw_port}/hub-admin"),
        ).pack(side="left")

        # --- Section 2: Desktop Layout ---
        sec_header("2. Tampilan Kotak Proyek di Aplikasi Desktop", "Pilih tata letak kolom daftar proyek di aplikasi ini.")
        grid_row = ctk.CTkFrame(body, fg_color="transparent")
        grid_row.pack(fill="x", padx=8)
        cur_cols = getattr(self.config_mgr, "grid_columns", 2) or 2
        grid_seg = ctk.CTkOptionMenu(
            grid_row,
            values=["1 Kolom", "2 Kolom", "3 Kolom"],
            width=140,
            height=36,
            corner_radius=10,
            font=font(12, "bold"),
            fg_color=COL["card"],
            button_color=COL["card_soft"],
            button_hover_color=COL["accent"],
            text_color=COL["text"],
            dropdown_fg_color=COL["card"],
            dropdown_text_color=COL["text"],
        )
        grid_seg.set(f"{cur_cols} Kolom")
        grid_seg.pack(side="left")

        # --- Section 3: Project Checklist ---
        sec_header("3. Visibilitas & Kunci Proyek (Checklist)", "Atur proyek mana yang tampil di Web Hub dan mana yang dikunci dengan PIN.")

        # Batch actions
        batch_row = ctk.CTkFrame(body, fg_color="transparent")
        batch_row.pack(fill="x", padx=8, pady=(4, 8))

        all_sites = self.sites_mgr.get_all_sites()
        site_widgets = {}

        def batch_set_hub(val: bool):
            for item in site_widgets.values():
                item["hub_var"].set(val)

        def batch_set_lock(val: bool):
            for item in site_widgets.values():
                item["lock_var"].set(val)

        ctk.CTkButton(batch_row, text="✓ Tampilkan Semua", height=28, font=font(11), fg_color="gray30", hover_color="gray40", command=lambda: batch_set_hub(True)).pack(side="left", padx=(0, 6))
        ctk.CTkButton(batch_row, text="🚫 Sembunyikan Semua", height=28, font=font(11), fg_color="gray30", hover_color="gray40", command=lambda: batch_set_hub(False)).pack(side="left", padx=(0, 6))
        ctk.CTkButton(batch_row, text="🔒 Kunci Semua", height=28, font=font(11), fg_color="gray30", hover_color="gray40", command=lambda: batch_set_lock(True)).pack(side="left", padx=(0, 6))
        ctk.CTkButton(batch_row, text="🔓 Buka Semua", height=28, font=font(11), fg_color="gray30", hover_color="gray40", command=lambda: batch_set_lock(False)).pack(side="left")

        # Table container
        table_container = ctk.CTkFrame(body, fg_color=COL["card"], border_width=1, border_color=COL["border"], corner_radius=12)
        table_container.pack(fill="x", padx=8, pady=(4, 12))

        # Table Header
        tbl_hdr = ctk.CTkFrame(table_container, fg_color=COL["card_soft"], height=36, corner_radius=10)
        tbl_hdr.pack(fill="x", padx=6, pady=6)
        ctk.CTkLabel(tbl_hdr, text="Nama Proyek", font=font(12, "bold"), text_color=COL["text"], width=220, anchor="w").pack(side="left", padx=6)
        ctk.CTkLabel(tbl_hdr, text="Tampil di Web Hub", font=font(12, "bold"), text_color=COL["text"], width=140, anchor="center").pack(side="left", padx=6)
        ctk.CTkLabel(tbl_hdr, text="Kunci Proyek", font=font(12, "bold"), text_color=COL["text"], width=120, anchor="center").pack(side="left", padx=6)
        ctk.CTkLabel(tbl_hdr, text="PIN Khusus", font=font(12, "bold"), text_color=COL["text"], anchor="w").pack(side="left", fill="x", expand=True, padx=6)

        # Scrollable list for table items
        tbl_scroll = ctk.CTkScrollableFrame(table_container, fg_color="transparent", height=260)
        tbl_scroll.pack(fill="both", expand=True, padx=6, pady=(0, 6))

        for site in all_sites:
            sid = site.get("id")
            sname = site.get("name", "Proyek")
            skind = site.get("kind", "static")
            is_show = bool(site.get("show_in_hub", True))
            is_lck = bool(site.get("is_locked", False))
            spin = str(site.get("hub_pin", "") or "")

            row_f = ctk.CTkFrame(tbl_scroll, fg_color="transparent")
            row_f.pack(fill="x", pady=2)

            name_box = ctk.CTkFrame(row_f, fg_color="transparent", width=220, height=30)
            name_box.pack(side="left", padx=6)
            name_box.pack_propagate(False)
            ctk.CTkLabel(name_box, text=f"{sname} ({skind.upper()})", font=font(12), text_color=COL["text"], anchor="w").pack(fill="x")

            # Catatan: frame harus dibuat SEBELUM checkbox yang di-pack di dalamnya.
            # Di Tk, widget yang dibuat belakangan menumpuk di atas saudaranya -
            # jika checkbox dibuat dulu, frame-nya (yang belakangan) menutupinya.
            hub_v = ctk.BooleanVar(value=is_show)
            hub_chk_box = ctk.CTkFrame(row_f, fg_color="transparent", width=140, height=30)
            hub_chk_box.pack(side="left", padx=6)
            hub_chk_box.pack_propagate(False)
            hub_chk = ctk.CTkCheckBox(row_f, text="", variable=hub_v, width=24, checkbox_width=20, checkbox_height=20)
            hub_chk.pack(in_=hub_chk_box, anchor="center")

            lock_v = ctk.BooleanVar(value=is_lck)
            lock_chk_box = ctk.CTkFrame(row_f, fg_color="transparent", width=120, height=30)
            lock_chk_box.pack(side="left", padx=6)
            lock_chk_box.pack_propagate(False)
            lock_chk = ctk.CTkCheckBox(row_f, text="", variable=lock_v, width=24, checkbox_width=20, checkbox_height=20)
            lock_chk.pack(in_=lock_chk_box, anchor="center")

            pin_ent = ctk.CTkEntry(row_f, height=28, placeholder_text="Default", width=110)
            if spin:
                pin_ent.insert(0, spin)
            pin_ent.pack(side="left", padx=6)

            site_widgets[sid] = {
                "hub_var": hub_v,
                "lock_var": lock_v,
                "pin_entry": pin_ent,
            }

        # Footer
        footer = ctk.CTkFrame(modal, fg_color="transparent")
        footer.pack(fill="x", padx=24, pady=(10, 18))

        def save_all():
            try:
                raw_domain = domain_entry.get().strip().replace("https://", "").replace("http://", "").strip("/")
                domain_items = [item.strip().rstrip(".") for item in raw_domain.replace(";", ",").split(",") if item.strip()]
                for domain_item in domain_items:
                    labels = domain_item.split(".")
                    if len(labels) < 2 or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label.lower()) for label in labels):
                        raise ValueError(f"Domain utama tidak valid: {domain_item}")
                raw_domain = ", ".join(domain_items)
                new_admin_pin = admin_pin_entry.get().strip() or "1234"
                if gate_enabled_var.get() and new_admin_pin == "1234":
                    raise ValueError("Ganti PIN Admin default 1234 sebelum mengaktifkan gerbang website.")
                favicon_value = favicon_entry.get().strip()
                if favicon_value and not favicon_value.startswith(("https://", "http://", "data:image/")):
                    favicon_file = Path(favicon_value).expanduser()
                    if not favicon_file.is_file():
                        raise ValueError("File favicon tidak ditemukan.")
                    if favicon_file.stat().st_size > 1024 * 1024:
                        raise ValueError("Ukuran favicon maksimal 1 MB.")
                    if favicon_file.suffix.lower() not in (".ico", ".png", ".svg", ".jpg", ".jpeg", ".webp"):
                        raise ValueError("Format favicon harus .ico, .png, .svg, .jpg, .jpeg, atau .webp.")
                new_gate_password = gate_password_entry.get()
                confirm_gate_password = gate_password_confirm_entry.get()
                if new_gate_password or confirm_gate_password:
                    if len(new_gate_password) < 10:
                        raise ValueError("Kata sandi gerbang minimal 10 karakter.")
                    if new_gate_password != confirm_gate_password:
                        raise ValueError("Kata sandi gerbang dan konfirmasinya tidak sama.")
                if gate_enabled_var.get() and not (self.config_mgr.has_hub_gate_password or new_gate_password):
                    raise ValueError("Buat kata sandi gerbang sebelum mengaktifkannya.")
                if gate_enabled_var.get() and not raw_domain:
                    raise ValueError("Isi domain utama, misalnya onebest.my.id, sebelum mengaktifkan gerbang.")

                # Save config
                self.config_mgr.hub_eyebrow = eyebrow_entry.get().strip() or "WAHID VPS WINHOST"
                self.config_mgr.hub_title = title_entry.get().strip() or "Pusat Website"
                self.config_mgr.hub_subtitle = sub_entry.get().strip()
                self.config_mgr.hub_logo_url = logo_entry.get().strip()
                self.config_mgr.hub_favicon = favicon_value
                self.config_mgr.domain = f"https://{raw_domain}" if raw_domain else ""
                if new_gate_password:
                    self.config_mgr.set_hub_gate_password(new_gate_password)
                self.config_mgr.hub_gate_enabled = gate_enabled_var.get()
                self.config_mgr.hub_admin_pin = new_admin_pin

                try:
                    c_num = int(grid_seg.get().split()[0])
                except Exception:
                    c_num = 2
                self.config_mgr.grid_columns = c_num
                self.config_mgr.save()

                # Save each site's hub & lock settings
                for sid, w in site_widgets.items():
                    h_val = w["hub_var"].get()
                    l_val = w["lock_var"].get()
                    p_val = w["pin_entry"].get().strip()
                    self.sites_mgr.update_site(sid, show_in_hub=h_val, is_locked=l_val, hub_pin=p_val)

                if hasattr(self, "view_mode_seg"):
                    self.view_mode_seg.set(f"{c_num} Kolom")
                self._render_sites(self.site_search.get().strip() if hasattr(self, "site_search") else "")
                self._append_log("Pengaturan Halaman Utama Web (Hub) & Akses Proyek berhasil disimpan.", "SUCCESS")
                messagebox.showinfo("Berhasil", "Pengaturan Halaman Utama dan Proyek berhasil disimpan!", parent=modal)
                modal.destroy()
            except Exception as ex:
                messagebox.showerror("Gagal Menyimpan", f"Terjadi kesalahan: {ex}", parent=modal)

        ctk.CTkButton(
            footer,
            text="Batal",
            width=90,
            height=40,
            fg_color="gray35",
            hover_color="gray45",
            command=modal.destroy,
        ).pack(side="right", padx=(8, 0))

        ctk.CTkButton(
            footer,
            text="💾 Simpan Semua Pengaturan",
            font=font(13, "bold"),
            height=40,
            fg_color=COL["accent"],
            hover_color=COL["accent_hover"],
            command=save_all,
        ).pack(side="right")

    # ---------------- log + UI queue ----------------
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

    def _gateway_log(self, message: str, level: str = "INFO"):
        self._post(self._append_log, message, level)

    def _gateway_traffic(self, data: dict):
        self._post(self._append_traffic, data)

    def _tunnel_log(self, message: str, level: str = "INFO"):
        self._post(self._append_log, message, level)

    def _tunnel_status(self, status: str, url: Optional[str] = None):
        self._post(self._update_public_status, status, url)

    def _runner_log(self, site_name: str, message: str, level: str = "APP"):
        self._post(self._append_log, f"[{site_name}] {message}", "APP")

    def _on_project_port_changed(self, site_id: str, new_port: int):
        self.sites_mgr.update_site(site_id, internal_port=new_port)
        self._post(lambda: self._render_sites(self.site_search.get().strip()))

    def _update_public_status(self, status: str, url: Optional[str] = None):
        if status == "Online":
            if url:
                self._current_public_url = url
            elif self.config_mgr.public_mode == "named":
                self._current_public_url = self._planned_public_url or self._named_public_url()
            self.pub_badge.configure(text="● Online", text_color=COL["success"])
            self.pub_url_lbl.configure(text=self._current_public_url or "Online")
            self.qr_caption.configure(text="Scan untuk membuka akses publik di HP.")
            self._refresh_site_refs()
        elif status == "Connecting...":
            self.pub_badge.configure(text="● Menghubungkan...", text_color=COL["warning"])
            if self.is_hosting:
                self.pub_url_lbl.configure(text=self._planned_public_url or "Menunggu URL publik...")
        elif status == "Error":
            self.pub_badge.configure(text="● Gagal", text_color=COL["danger"])
            self.pub_url_lbl.configure(text="Gagal terhubung ke Cloudflare")
        else:
            self.pub_badge.configure(text="● Offline", text_color=COL["muted"])
            if not self.is_hosting:
                self.pub_url_lbl.configure(text="Belum aktif")
                self._current_public_url = None

    def _append_log(self, message: str, level: str = "INFO"):
        levels = {"SUCCESS", "ERROR", "WARN", "APP", "INFO"}
        tag = level if level in levels else "INFO"
        line = f"[{time.strftime('%H:%M:%S')}] {message}\n"
        for box in (getattr(self, "full_log", None), getattr(self, "dash_log", None)):
            if box is None:
                continue
            try:
                box.insert("end", line, tag)
                if self.auto_scroll.get():
                    box.see("end")
                self._trim_box(box)
            except Exception:
                pass

    def _append_traffic(self, data: dict):
        line = (
            f"[{data.get('time')}] {data.get('client')}  {data.get('method')} "
            f"{data.get('path')}  ->  {data.get('site')}  ({data.get('latency')})\n"
        )
        box = getattr(self, "full_log", None)
        if box is None:
            return
        try:
            box.insert("end", line, "TRAFFIC")
            if self.auto_scroll.get():
                box.see("end")
            self._trim_box(box)
        except Exception:
            pass

    def _trim_box(self, box, max_lines: int = 4000):
        try:
            lines = int(box.index("end-1c").split(".")[0])
            if lines > max_lines:
                box.delete("1.0", f"{lines - max_lines + 500}.0")
        except Exception:
            pass

    def _clear_logs(self):
        for box in (getattr(self, "full_log", None), getattr(self, "dash_log", None)):
            if box is not None:
                try:
                    box.delete("1.0", "end")
                except Exception:
                    pass

    # ---------------- misc ----------------
    def _copy(self, value: str):
        if not value:
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(value)
        except Exception:
            pass

    def _copy_lan_url(self):
        self._copy(self.lan_url_lbl.cget("text"))

    def _open_lan_browser(self):
        url = self.lan_url_lbl.cget("text")
        if url.startswith("http"):
            webbrowser.open(url)

    def _displayed_public_url(self) -> str:
        if self._per_site_public_enabled():
            default_site = self.sites_mgr.get_default_site()
            url = self._site_public_urls.get(default_site.get("id")) if default_site else None
            if url:
                return url
            if self._site_public_urls:
                return next(iter(self._site_public_urls.values()))
        text = self.pub_url_lbl.cget("text")
        return text if text.startswith("http") else ""

    def _copy_pub_url(self):
        url = self._displayed_public_url()
        if url:
            self._copy(url)
        else:
            self._append_log("Belum ada URL publik aktif.", "WARN")

    def _open_pub_browser(self):
        url = self._displayed_public_url()
        if url:
            webbrowser.open(url)

    def _named_public_url(self) -> str:
        default = self.sites_mgr.get_default_site()
        raw = (default or {}).get("domain") or self.config_mgr.domain
        domain = (raw or "").replace("https://", "").replace("http://", "").strip("/")
        if domain:
            first_d = [d.strip() for d in domain.replace(";", ",").split(",") if d.strip()]
            if first_d:
                return f"https://{first_d[0]}"
        return ""

    def _on_closing(self):
        if self._closing:
            return
        if self.is_hosting:
            if not messagebox.askyesno(
                "Keluar",
                "Hosting sedang aktif. Hentikan semua proyek dan tutup aplikasi?",
            ):
                return
        self._closing = True
        try:
            self._session += 1
            self.public_tunnels.stop_all()
            self.tunnel_mgr.stop_tunnel()
            self.runner.stop_all()
            self.gateway.stop()
            if self._firewall_port:
                self.network_mgr.remove_firewall_rule(self._firewall_port)
        except Exception:
            pass
        self.destroy()
