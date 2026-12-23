"""Desktop and headless entry points."""
from __future__ import annotations

import argparse
import re
import signal
import shutil
import threading
import time
try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, simpledialog, ttk
except ImportError:  # Headless Ubuntu Server does not need the Tk runtime.
    tk = None
    filedialog = messagebox = simpledialog = ttk = None
from collections import deque
import uuid
import webbrowser
from pathlib import Path

from . import __version__
from .config import Config
from .cloudflare import CloudflareClient, CloudflareError
from .detector import detect
from .gateway import Gateway
from .instance import claim_instance
from .runner import Runner
from .secrets import SecretStore
from .tunnel import QuickTunnel


class ZafranApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title(f"Zafran VPS {__version__} — Multi Project Hosting")
        self.root.geometry("1020x680")
        self.config = Config()
        self.queue = deque(maxlen=3000)
        self.runner = Runner(self._log_threadsafe, self._on_project_port_update)
        self.gateway = Gateway(lambda: self.config.projects, int(self.config.settings.get("port", 8000)), bool(self.config.settings.get("lan_access")), self._log_threadsafe, self._reserved_project_ports())
        self.tunnel = QuickTunnel(self._log_threadsafe)
        self.site_tunnels = {}
        self.public_urls = {}
        self._tunnel_batch_active = False
        self._starting = set()
        self._manual_stopped = set()
        self._restart_count = {}
        self._last_restart = {}
        self._last_heal = 0.0
        self._build()
        self.refresh()
        self.root.after(150, self._drain)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        if self.config.settings.get("auto_start"):
            self.root.after(500, self.start_hosting)

    def _build(self):
        self.style = ttk.Style()
        try: self.style.theme_use("clam")
        except tk.TclError: pass
        outer = ttk.Frame(self.root, padding=16)
        outer.pack(fill="both", expand=True)
        header = ttk.Frame(outer)
        header.pack(fill="x")
        ttk.Label(header, text="Zafran VPS", font=("Ubuntu", 22, "bold")).pack(side="left")
        ttk.Label(header, text=" Ubuntu multi-project host manager").pack(side="left", padx=12, pady=(9, 0))
        ttk.Button(header, text="Ganti Tema", command=self.toggle_theme).pack(side="right")
        actions = ttk.Frame(outer)
        actions.pack(fill="x", pady=14)
        ttk.Button(actions, text="Tambah Proyek", command=self.add_project).pack(side="left")
        ttk.Button(actions, text="Start Hosting", command=self.start_hosting).pack(side="left", padx=8)
        ttk.Button(actions, text="Stop Hosting", command=self.stop_hosting).pack(side="left")
        ttk.Label(actions, text="Port:").pack(side="left", padx=(12, 3))
        self.port_var = tk.StringVar(value=str(self.config.settings.get("port", 8000)))
        ttk.Entry(actions, textvariable=self.port_var, width=7).pack(side="left")
        self.lan_var = tk.BooleanVar(value=bool(self.config.settings.get("lan_access")))
        ttk.Checkbutton(actions, text="Akses LAN (bind semua interface)", variable=self.lan_var, command=self._lan_changed).pack(side="left", padx=16)
        self.auto_start_var = tk.BooleanVar(value=bool(self.config.settings.get("auto_start")))
        ttk.Checkbutton(actions, text="Start otomatis", variable=self.auto_start_var, command=self._save_startup).pack(side="left")
        self.status_var = tk.StringVar(value="Berhenti")
        ttk.Label(actions, textvariable=self.status_var).pack(side="right")
        cols = ("name", "kind", "port", "alias", "status")
        self.tree = ttk.Treeview(outer, columns=cols, show="headings", height=13)
        for col, label, width in (("name", "Proyek", 230), ("kind", "Jenis", 110), ("port", "Port", 90), ("alias", "Alias", 180), ("status", "Status", 140)):
            self.tree.heading(col, text=label); self.tree.column(col, width=width)
        self.tree.pack(fill="both", expand=True)
        project_actions = ttk.Frame(outer); project_actions.pack(fill="x", pady=8)
        ttk.Button(project_actions, text="Start Proyek", command=self.start_selected).pack(side="left")
        ttk.Button(project_actions, text="Stop Proyek", command=self.stop_selected).pack(side="left", padx=6)
        ttk.Button(project_actions, text="Edit", command=self.edit_selected).pack(side="left")
        ttk.Button(project_actions, text="Hapus", command=self.delete_selected).pack(side="left", padx=6)
        ttk.Button(project_actions, text="Buka Gateway", command=lambda: webbrowser.open(f"http://127.0.0.1:{self.gateway.port}")).pack(side="right")
        ttk.Button(project_actions, text="QR Akses LAN", command=self.show_lan_qr).pack(side="right", padx=8)
        ttk.Button(project_actions, text="Quick Tunnel", command=self.start_tunnel).pack(side="right", padx=8)
        ttk.Button(project_actions, text="Named Tunnel", command=self.start_named_tunnel).pack(side="right", padx=8)
        ttk.Button(project_actions, text="Stop Tunnel", command=self.stop_tunnel).pack(side="right", padx=8)
        ttk.Button(project_actions, text="Tunnel per Proyek", command=self.start_project_tunnels).pack(side="right", padx=8)
        ttk.Button(project_actions, text="Buat Subdomain CF", command=self.publish_cloudflare).pack(side="right", padx=8)
        self.url_var = tk.StringVar(value="URL publik: —")
        ttk.Label(outer, textvariable=self.url_var).pack(anchor="w", pady=4)
        self.logs = tk.Text(outer, height=9, state="disabled", wrap="word")
        self.logs.pack(fill="both", expand=True, pady=(8, 0))
        self._apply_theme(self.config.settings.get("theme", "dark"))

    def _log_threadsafe(self, line: str, maybe_line: str | None = None):
        message = maybe_line if maybe_line is not None else line
        self.queue.append(str(message))

    def _drain(self):
        while self.queue:
            line = self.queue.popleft()
            self.logs.configure(state="normal"); self.logs.insert("end", line + "\n")
            if int(self.logs.index("end-1c").split(".")[0]) > 4000:
                self.logs.delete("1.0", "1000.0")
            self.logs.see("end"); self.logs.configure(state="disabled")
        if self.public_urls:
            self.url_var.set("URL proyek: " + " · ".join(f"{name}={url}" for name, url in self.public_urls.values()))
        elif self.tunnel.url:
            self.url_var.set("URL publik: " + self.tunnel.url)
        elif self.tunnel.mode == "named" and self.tunnel.process and self.tunnel.process.poll() is None:
            domain = self.config.settings.get("domain", "")
            self.url_var.set("Named Tunnel menghubungkan" + (f": https://{domain}" if domain else " (hostname diatur pada Cloudflare)"))
        elif self.tunnel.mode == "named" and self.tunnel.process and self.tunnel.process.poll() is not None and self.public_urls:
            self.public_urls.clear()
            self.url_var.set("Named Tunnel berhenti; hostname tetap dikonfigurasi di Cloudflare.")
        elif not self.public_urls:
            self.url_var.set("URL publik: —")
        self._heal_projects()
        self.refresh()
        self.root.after(300, self._drain)

    def toggle_theme(self):
        theme = "light" if self.config.settings.get("theme", "dark") == "dark" else "dark"
        self.config.settings["theme"] = theme
        self.config.save(); self._apply_theme(theme)

    def _apply_theme(self, theme: str):
        dark = theme == "dark"
        bg, fg = ("#0b1220", "#e8eef9") if dark else ("#f2f5fa", "#172033")
        panel, muted = ("#131e33", "#9fb0c9") if dark else ("#ffffff", "#526078")
        self.style.configure(".", background=bg, foreground=fg, font=("Ubuntu", 10))
        self.style.configure("TFrame", background=bg)
        self.style.configure("TLabel", background=bg, foreground=fg)
        self.style.configure("TButton", background=panel, foreground=fg, padding=(9, 5))
        self.style.map("TButton", background=[("active", "#315f9f" if dark else "#d7e5fb")])
        self.style.configure("TCheckbutton", background=bg, foreground=fg)
        self.style.configure("TEntry", fieldbackground=panel, foreground=fg)
        self.style.configure("Treeview", background=panel, fieldbackground=panel, foreground=fg, rowheight=28)
        self.style.configure("Treeview.Heading", background=bg, foreground=fg)
        self.logs.configure(background=panel, foreground=fg, insertbackground=fg)
        self.root.configure(background=bg)

    def refresh(self):
        if not hasattr(self, "tree"): return
        for iid in self.tree.get_children(): self.tree.delete(iid)
        for p in self.config.projects:
            status = "Aktif" if p.get("kind") == "static" and self.gateway.running else "Berjalan" if self.runner.running(str(p.get("id"))) else "Berhenti"
            self.tree.insert("", "end", iid=str(p["id"]), values=(p.get("name"), p.get("kind"), p.get("port"), "/" + p.get("alias", ""), status))
        self.status_var.set(f"Gateway {'aktif' if self.gateway.running else 'berhenti'} · {self.gateway.host}:{self.gateway.port}")

    def _reserved_project_ports(self):
        return [p.get("port") for p in self.config.projects if p.get("kind") not in ("static", "proxy") and p.get("port")]

    def _on_project_port_update(self, project_id: str, port: int):
        project = next((p for p in self.config.projects if str(p.get("id")) == str(project_id)), None)
        if project:
            project["port"] = int(port)
            self.config.save()
            self._log_threadsafe(f"{project.get('name')}: port internal sekarang {port}.")

    def add_project(self):
        folder = filedialog.askdirectory(title="Pilih folder proyek")
        if not folder: return
        info = detect(folder)
        name = Path(folder).name
        self._project_dialog({"id": str(uuid.uuid4())[:8], "name": name, "root": folder, "kind": info["kind"], "command": info["command"], "port": info["port"], "alias": name.lower().replace(" ", "-"), "domain": "", "enabled": True, "auto_start": True, "default": not self.config.projects, "spa": False}, info.get("note", ""))

    def edit_selected(self):
        p = self.selected()
        if p: self._project_dialog(dict(p), "Edit konfigurasi proyek")

    def _project_dialog(self, project: dict, note: str):
        win = tk.Toplevel(self.root); win.title("Konfigurasi Proyek"); win.transient(self.root); win.grab_set()
        fields = {}
        specs = (("name", "Nama"), ("root", "Folder"), ("kind", "Jenis"), ("command", "Perintah start"), ("port", "Port"), ("alias", "Alias URL"), ("domain", "Hostname (opsional)"))
        for row, (key, label) in enumerate(specs):
            ttk.Label(win, text=label).grid(row=row, column=0, sticky="w", padx=10, pady=5)
            ent = ttk.Entry(win, width=62); ent.insert(0, str(project.get(key, ""))); ent.grid(row=row, column=1, sticky="ew", padx=10, pady=5); fields[key] = ent
        default = tk.BooleanVar(value=bool(project.get("default")))
        enabled = tk.BooleanVar(value=bool(project.get("enabled", True)))
        auto_start = tk.BooleanVar(value=bool(project.get("auto_start", True)))
        spa = tk.BooleanVar(value=bool(project.get("spa", False)))
        options = ttk.Frame(win); options.grid(row=len(specs), column=1, sticky="w", padx=10)
        ttk.Checkbutton(options, text="Default", variable=default).pack(side="left")
        ttk.Checkbutton(options, text="Aktif", variable=enabled).pack(side="left", padx=8)
        ttk.Checkbutton(options, text="Auto-start", variable=auto_start).pack(side="left")
        ttk.Checkbutton(options, text="SPA fallback", variable=spa).grid(row=1, column=0, sticky="w")
        ttk.Label(win, text=note, wraplength=460).grid(row=len(specs)+1, column=0, columnspan=2, sticky="w", padx=10, pady=8)
        def save():
            try:
                project.update({k: v.get().strip() for k, v in fields.items()})
                project["port"] = int(project["port"] or 0)
                project.update({"default": default.get(), "enabled": enabled.get(), "auto_start": auto_start.get(), "spa": spa.get()})
                if not project["name"] or not Path(project["root"]).is_dir(): raise ValueError("Nama dan folder proyek harus valid.")
                if project["kind"] not in ("static", "php", "laravel", "node", "python", "go", "proxy"):
                    raise ValueError("Jenis proyek tidak dikenal.")
                if project["kind"] != "static" and not 1 <= project["port"] <= 65535: raise ValueError("Port harus 1–65535.")
                if project["kind"] not in ("static", "proxy") and self.gateway.running and project["port"] == self.gateway.port:
                    raise ValueError("Port internal tidak boleh sama dengan port gateway yang sedang aktif.")
                if project["kind"] not in ("static", "proxy") and any(p["id"] != project["id"] and p.get("kind") not in ("static", "proxy") and int(p.get("port") or 0) == project["port"] for p in self.config.projects):
                    raise ValueError("Port internal sudah dipakai proyek lain.")
                alias = project["alias"].strip("/").lower()
                if alias and not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", alias):
                    raise ValueError("Alias hanya boleh berisi huruf a-z, angka, dan tanda hubung.")
                project["alias"] = alias
                if alias and any(p["id"] != project["id"] and p.get("alias", "").strip("/").lower() == alias for p in self.config.projects):
                    raise ValueError("Alias sudah dipakai proyek lain.")
                domains = []
                for raw in project["domain"].replace(";", ",").split(","):
                    raw = raw.strip().lower()
                    if not raw: continue
                    host = raw.removeprefix("https://").removeprefix("http://").split("/", 1)[0].split(":", 1)[0].rstrip(".")
                    try: host = host.encode("idna").decode("ascii")
                    except UnicodeError as exc: raise ValueError(f"Hostname tidak valid: {raw}") from exc
                    if len(host) > 253 or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in host.split(".")):
                        raise ValueError(f"Hostname tidak valid: {raw}")
                    domains.append(host)
                domains = list(dict.fromkeys(domains))
                project["domain"] = ", ".join(domains)
                for other in self.config.projects:
                    if other["id"] == project["id"]: continue
                    other_domains = {d.strip().lower() for d in other.get("domain", "").replace(";", ",").split(",") if d.strip()}
                    if other_domains.intersection(domains): raise ValueError("Hostname sudah dipakai proyek lain.")
                if project["default"]:
                    for p in self.config.projects: p["default"] = False
                existing = next((i for i, p in enumerate(self.config.projects) if p["id"] == project["id"]), None)
                if existing is None: self.config.projects.append(project)
                else: self.config.projects[existing] = project
                self.config.save(); self.refresh(); win.destroy()
            except (ValueError, OSError) as exc:
                messagebox.showerror("Konfigurasi tidak valid", str(exc), parent=win)
        ttk.Button(win, text="Simpan", command=save).grid(row=len(specs)+2, column=1, sticky="e", padx=10, pady=12)

    def selected(self):
        ids = self.tree.selection()
        return next((p for p in self.config.projects if ids and str(p.get("id")) == ids[0]), None)

    def start_selected(self):
        p = self.selected()
        if p:
            self._manual_stopped.discard(str(p["id"]))
            self._restart_count[str(p["id"])] = 0
            threading.Thread(target=self._start_one, args=(p,), daemon=True).start()

    def _start_one(self, project, recovery: bool = False):
        pid = str(project.get("id"))
        if pid in self._starting: return
        self._starting.add(pid)
        try:
            reserved = (self.gateway.port,) if self.gateway.running else ()
            ok, msg = self.runner.start(project, reserved_ports=reserved)
            if ok and not recovery:
                self._restart_count[pid] = 0
            elif not ok and not recovery:
                self._restart_count[pid] = self._restart_count.get(pid, 0) + 1
            self._log_threadsafe(project.get("name", "Proyek"), msg if ok else "ERROR: " + msg)
        finally:
            self._starting.discard(pid)

    def _heal_projects(self):
        now = time.monotonic()
        if now - self._last_heal < 5: return
        self._last_heal = now
        if not self.gateway.running: return
        for project in self.config.projects:
            pid = str(project.get("id"))
            if (project.get("kind") in ("static", "proxy") or not project.get("enabled", True)
                    or not project.get("auto_start", True) or pid in self._manual_stopped
                    or pid in self._starting or self.runner.running(pid)):
                continue
            if self._restart_count.get(pid, 0) >= 3 or now - self._last_restart.get(pid, 0) < 30:
                continue
            self._last_restart[pid] = now
            self._restart_count[pid] = self._restart_count.get(pid, 0) + 1
            self._log_threadsafe(f"{project.get('name')}: proses berhenti; mencoba start ulang ({self._restart_count[pid]}/3).")
            threading.Thread(target=self._start_one, args=(project, True), daemon=True).start()

    def stop_selected(self):
        p = self.selected()
        if p:
            pid = str(p["id"])
            self._manual_stopped.add(pid)
            tunnel = self.site_tunnels.pop(pid, None)
            if tunnel: tunnel.stop()
            self.public_urls.pop(pid, None)
            self.runner.stop(pid); self._log_threadsafe(f"{p['name']} dihentikan.")

    def delete_selected(self):
        p = self.selected()
        if p and messagebox.askyesno("Hapus proyek", f"Hapus konfigurasi {p['name']}? Folder proyek tidak dihapus."):
            pid = str(p["id"])
            tunnel = self.site_tunnels.pop(pid, None)
            if tunnel: tunnel.stop()
            self.public_urls.pop(pid, None)
            self.runner.stop(pid); self.config.projects.remove(p); self.config.save(); self.refresh()

    def start_hosting(self, start_projects: bool = True):
        try:
            port = int(self.port_var.get())
            if not 1 <= port <= 65535: raise ValueError
        except ValueError:
            messagebox.showerror("Port tidak valid", "Port gateway harus 1–65535.")
            return
        desired_host = "0.0.0.0" if self.lan_var.get() else "127.0.0.1"
        if self.gateway.running and (self.gateway.port != port or self.gateway.host != desired_host):
            self.stop_tunnel()
            self.gateway.stop()
        self.config.settings["port"] = port
        self.config.settings["lan_access"] = self.lan_var.get()
        self.config.save()
        if not self.gateway.running:
            self.gateway = Gateway(lambda: self.config.projects, port, self.lan_var.get(), self._log_threadsafe, self._reserved_project_ports())
            ok, msg = self.gateway.start(); self._log_threadsafe(msg)
            if not ok: return
            self.port_var.set(str(self.gateway.port))
            self.config.settings["port"] = self.gateway.port
            self.config.save()
        if start_projects:
            self._manual_stopped.clear()
            self._restart_count.clear()
            for p in self.config.projects:
                if p.get("enabled", True) and p.get("auto_start", True):
                    threading.Thread(target=self._start_one, args=(p,), daemon=True).start()

    def stop_hosting(self):
        self.stop_tunnel(); self.runner.stop_all(); self.gateway.stop(); self._log_threadsafe("Hosting dihentikan.")

    def start_tunnel(self):
        if not self.gateway.running:
            messagebox.showwarning("Gateway belum aktif", "Mulai hosting sebelum membuat tunnel."); return
        ok, msg = self.tunnel.start(self.gateway.port); self._log_threadsafe(msg)

    def start_named_tunnel(self):
        if not self.gateway.running:
            messagebox.showwarning("Gateway belum aktif", "Mulai hosting sebelum membuat tunnel."); return
        domain = simpledialog.askstring("Named Tunnel", "Hostname publik yang sudah diarahkan ke gateway (opsional):",
                                        initialvalue=self.config.settings.get("domain", ""), parent=self.root)
        if domain is None: return
        token = simpledialog.askstring("Named Tunnel", "Masukkan token Cloudflare Tunnel:", show="*", parent=self.root)
        if not token: return
        self.config.settings["domain"] = domain.strip()
        self.config.save()
        ok, msg = self.tunnel.start(self.gateway.port, mode="named", token=token)
        self._log_threadsafe(msg)

    def publish_cloudflare(self):
        if not shutil.which("cloudflared"):
            messagebox.showerror("cloudflared tidak ditemukan", "Pasang cloudflared resmi dan pastikan ada di PATH sebelum mempublikasikan subdomain.")
            return
        projects = [p for p in self.config.projects if p.get("enabled", True)]
        if not projects:
            messagebox.showinfo("Belum ada proyek", "Tambahkan dan aktifkan proyek terlebih dahulu.")
            return
        settings = self.config.settings
        account = simpledialog.askstring("Cloudflare", "Account ID:", initialvalue=settings.get("cloudflare_account_id", ""), parent=self.root)
        if not account: return
        zone_id = simpledialog.askstring("Cloudflare", "Zone ID:", initialvalue=settings.get("cloudflare_zone_id", ""), parent=self.root)
        if not zone_id: return
        zone_name = simpledialog.askstring("Cloudflare", "Domain zone, contoh: example.com:", initialvalue=settings.get("cloudflare_zone_name", ""), parent=self.root)
        if not zone_name: return
        tunnel_id = simpledialog.askstring("Cloudflare", "UUID Tunnel yang sudah dibuat di Cloudflare:", initialvalue=settings.get("cloudflare_tunnel_id", ""), parent=self.root)
        if not tunnel_id: return
        api_token = SecretStore.get("api-token")
        if not api_token:
            api_token = simpledialog.askstring("Cloudflare API Token", "Token dengan izin DNS Write dan Cloudflare Tunnel Write:", show="*", parent=self.root)
        if not api_token: return
        tunnel_token = SecretStore.get("tunnel-token")
        if not tunnel_token and not (self.tunnel.mode == "named" and self.tunnel.process and self.tunnel.process.poll() is None):
            tunnel_token = simpledialog.askstring("Cloudflare Tunnel Token", "Token untuk menjalankan remotely-managed tunnel:", show="*", parent=self.root)
        if not tunnel_token and not (self.tunnel.mode == "named" and self.tunnel.process and self.tunnel.process.poll() is None): return
        try:
            managed = settings.get("cloudflare_managed_routes", {})
            preview = [CloudflareClient.hostname_for_project(p, zone_name, str(managed.get(str(p.get("id")), {}).get("hostname", ""))) for p in projects]
        except CloudflareError as exc:
            messagebox.showerror("Hostname tidak valid", str(exc), parent=self.root)
            return
        summary = "Zafran akan membuat atau memeriksa DNS dan mengubah ingress Tunnel untuk:\n\n" + "\n".join(preview) + "\n\nLanjutkan?"
        if not messagebox.askyesno("Publikasikan proyek ke Cloudflare", summary, parent=self.root): return
        settings.update({"cloudflare_account_id": account.strip(), "cloudflare_zone_id": zone_id.strip(),
                         "cloudflare_zone_name": zone_name.strip(), "cloudflare_tunnel_id": tunnel_id.strip()})
        self.config.save()
        if SecretStore.available() and messagebox.askyesno("Simpan token", "Simpan API token dan tunnel token ke Linux Secret Service agar tidak perlu dimasukkan lagi?", parent=self.root):
            for key, value, label in (("api-token", api_token, "Zafran VPS Cloudflare API token"), ("tunnel-token", tunnel_token or "", "Zafran VPS tunnel token")):
                if value:
                    ok, note = SecretStore.set(key, value, label)
                    if not ok: self._log_threadsafe(note)
        threading.Thread(target=self._publish_cloudflare_worker,
                         args=(projects, account.strip(), zone_id.strip(), zone_name.strip(), tunnel_id.strip(), api_token, tunnel_token or ""),
                         daemon=True).start()

    def _publish_cloudflare_worker(self, projects, account, zone_id, zone_name, tunnel_id, api_token, tunnel_token):
        try:
            if not self.gateway.running:
                self._log_threadsafe("Mengaktifkan gateway lokal...")
                port = int(self.config.settings.get("port", 8000))
                self.gateway = Gateway(lambda: self.config.projects, port, bool(self.config.settings.get("lan_access")),
                                       self._log_threadsafe, self._reserved_project_ports())
                ok, message = self.gateway.start()
                if not ok: raise CloudflareError(message)
                self.config.settings["port"] = self.gateway.port
                self.config.save()
            origins = {}
            for project in projects:
                pid = str(project["id"])
                if project.get("kind") == "static":
                    ok, port, message = self.runner.start_static_origin(project)
                    if not ok or not port: raise CloudflareError(f"{project.get('name')}: {message}")
                elif project.get("kind") == "proxy":
                    ok, message = self.runner.start(project)
                    if not ok: raise CloudflareError(f"{project.get('name')}: {message}")
                    port = int(project.get("port") or 0)
                else:
                    ok, message = self.runner.start(project, reserved_ports=(self.gateway.port,))
                    if not ok: raise CloudflareError(f"{project.get('name')}: {message}")
                    port = int(project.get("port") or 0)
                origins[pid] = int(port)
                self._log_threadsafe(f"Origin {project.get('name')} siap pada port {port}.")
            client = CloudflareClient(api_token)
            routes = client.publish_projects(account_id=account, zone_id=zone_id, zone_name=zone_name,
                                             tunnel_id=tunnel_id, projects=projects, origins=origins,
                                             previously_managed=self.config.settings.get("cloudflare_managed_routes", {}))
            for project in projects:
                item = routes.get(str(project["id"]))
                if item:
                    project["domain"] = item["hostname"]
                    self.public_urls[str(project["id"])] = (project.get("name", "Proyek"), "https://" + item["hostname"])
            self.config.settings["cloudflare_managed_routes"] = routes
            self.config.save()
            if tunnel_token and not (self.tunnel.mode == "named" and self.tunnel.process and self.tunnel.process.poll() is None):
                self.tunnel.stop()
                ok, message = self.tunnel.start(self.gateway.port, mode="named", token=tunnel_token)
                if not ok: raise CloudflareError(message)
            elif self.tunnel.mode != "named":
                raise CloudflareError("Rute DNS sudah dibuat, tetapi tunnel belum dijalankan. Masukkan Tunnel Token lalu jalankan Named Tunnel.")
            self._log_threadsafe(f"Cloudflare berhasil dikonfigurasi untuk {len(routes)} proyek.")
        except CloudflareError as exc:
            self._log_threadsafe(f"Publikasi Cloudflare gagal: {exc}")
        except Exception as exc:
            self._log_threadsafe(f"Publikasi Cloudflare gagal ({type(exc).__name__}). Periksa konfigurasi dan log.")
        finally:
            api_token = ""
            tunnel_token = ""

    def stop_tunnel(self):
        self.tunnel.stop()
        for tunnel in list(self.site_tunnels.values()): tunnel.stop()
        self.site_tunnels.clear(); self.public_urls.clear()
        self.url_var.set("URL publik: —")
        self._log_threadsafe("Tunnel dihentikan.")

    def start_project_tunnels(self):
        if self._tunnel_batch_active:
            self._log_threadsafe("Pembuatan tunnel per proyek sedang berjalan.")
            return
        if not self.gateway.running:
            self.start_hosting(start_projects=False)
            if not self.gateway.running: return
        self._tunnel_batch_active = True
        threading.Thread(target=self._start_project_tunnels_worker, daemon=True).start()

    def _start_project_tunnels_worker(self):
        try:
            for project in self.config.projects:
                if not project.get("enabled", True): continue
                pid = str(project.get("id"))
                old = self.site_tunnels.pop(pid, None)
                if old: old.stop()
                self.public_urls.pop(pid, None)
                if project.get("kind") == "static":
                    ok, port, msg = self.runner.start_static_origin(project)
                    if not ok or not port:
                        self._log_threadsafe(f"{project.get('name')}: {msg}"); continue
                else:
                    if project.get("kind") != "proxy" and not self.runner.running(pid):
                        reserved = (self.gateway.port,) if self.gateway.running else ()
                        ok, msg = self.runner.start(project, reserved_ports=reserved)
                        if not ok:
                            self._log_threadsafe(f"{project.get('name')}: {msg}"); continue
                    port = int(project.get("port") or 0)
                if not port:
                    self._log_threadsafe(f"{project.get('name')}: port belum tersedia."); continue
                name = str(project.get("name", pid))
                holder = {}
                def report(line, sid=pid, sname=name, target=holder):
                    self._site_tunnel_log(sid, sname, target.get("tunnel"), line)
                tunnel = QuickTunnel(report)
                holder["tunnel"] = tunnel
                self.site_tunnels[pid] = tunnel
                ok, msg = tunnel.start(port)
                self._log_threadsafe(f"{name}: {msg}")
                if not ok: self.site_tunnels.pop(pid, None)
        finally:
            self._tunnel_batch_active = False

    def _site_tunnel_log(self, project_id: str, name: str, tunnel: QuickTunnel | None, line: str):
        self._log_threadsafe(f"[{name} tunnel] {line}")
        if tunnel and self.site_tunnels.get(project_id) is tunnel and tunnel.url:
            self.public_urls[project_id] = (name, tunnel.url)
        elif self.site_tunnels.get(project_id) is tunnel:
            self.public_urls.pop(project_id, None)

    def _save_startup(self):
        self.config.settings["auto_start"] = self.auto_start_var.get()
        self.config.save()

    def show_lan_qr(self):
        if not self.gateway.running or not self.lan_var.get():
            messagebox.showinfo("Akses LAN", "Aktifkan Akses LAN dan Start Hosting terlebih dahulu.")
            return
        try:
            import qrcode
            from PIL import ImageTk
            import socket
            probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                probe.connect(("192.0.2.1", 80))
                address = probe.getsockname()[0]
            finally:
                probe.close()
            url = f"http://{address}:{self.gateway.port}/"
            image = qrcode.make(url).resize((260, 260))
            photo = ImageTk.PhotoImage(image)
            dialog = tk.Toplevel(self.root); dialog.title("QR Akses LAN")
            ttk.Label(dialog, text=url).pack(padx=14, pady=10)
            label = ttk.Label(dialog, image=photo); label.image = photo; label.pack(padx=14, pady=10)
            ttk.Button(dialog, text="Salin URL", command=lambda: (self.root.clipboard_clear(), self.root.clipboard_append(url))).pack(pady=(0, 12))
        except Exception as exc:
            messagebox.showerror("QR tidak tersedia", f"Gagal membuat QR: {exc}")

    def _lan_changed(self):
        self.config.settings["lan_access"] = self.lan_var.get(); self.config.save()
        if self.gateway.running:
            port = self.gateway.port
            self.stop_tunnel()
            self.gateway.stop(); self.gateway = Gateway(lambda: self.config.projects, port, self.lan_var.get(), self._log_threadsafe, self._reserved_project_ports())
            ok, msg = self.gateway.start(); self._log_threadsafe(msg)

    def close(self):
        self.stop_hosting(); self.root.destroy()


def run_headless():
    cfg = Config()
    reserved = [p.get("port") for p in cfg.projects if p.get("kind") not in ("static", "proxy") and p.get("port")]
    gateway = Gateway(lambda: cfg.projects, int(cfg.settings.get("port", 8000)), bool(cfg.settings.get("lan_access")), print, reserved)
    ok, msg = gateway.start(); print(msg)
    if not ok: raise SystemExit(1)
    def save_port(project_id, port):
        project = next((item for item in cfg.projects if str(item.get("id")) == project_id), None)
        if project:
            project["port"] = int(port)
            cfg.save()
    runner = Runner(lambda name, line: print(f"[{name}] {line}"), save_port)
    attempts = {}
    last_attempt = {}
    starting = set()
    def start_project(project, recovery=False):
        pid = str(project.get("id"))
        if pid in starting or runner.running(pid): return
        starting.add(pid)
        try:
            ok, message = runner.start(project, reserved_ports=(gateway.port,))
            print(f"{project.get('name')}: {message}")
            if not recovery:
                attempts[pid] = 0 if ok else attempts.get(pid, 0) + 1
                if not ok:
                    last_attempt[pid] = time.monotonic()
        finally:
            starting.discard(pid)
    for p in cfg.projects:
        if p.get("enabled", True) and p.get("auto_start", True): start_project(p)
    stopped = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stopped.set())
    try:
        while not stopped.wait(5):
            now = time.monotonic()
            for project in cfg.projects:
                pid = str(project.get("id"))
                if (not project.get("enabled", True) or not project.get("auto_start", True)
                        or project.get("kind") in ("static", "proxy") or runner.running(pid)
                        or pid in starting or attempts.get(pid, 0) >= 3
                        or now - last_attempt.get(pid, 0) < 30):
                    continue
                attempts[pid] = attempts.get(pid, 0) + 1
                last_attempt[pid] = now
                print(f"{project.get('name')}: proses berhenti; pemulihan {attempts[pid]}/3.")
                start_project(project, recovery=True)
    except KeyboardInterrupt: pass
    runner.stop_all(); gateway.stop()


def main():
    parser = argparse.ArgumentParser(description="Zafran VPS multi-project host manager")
    parser.add_argument("--headless", action="store_true", help="Jalankan gateway tanpa desktop GUI")
    args = parser.parse_args()
    lock_fd = claim_instance()
    if lock_fd is None:
        raise SystemExit("Zafran VPS sudah berjalan untuk pengguna ini.")
    if args.headless: run_headless(); return
    if tk is None:
        raise SystemExit("Tkinter tidak tersedia. Jalankan dengan --headless atau pasang paket python3-tk.")
    root = tk.Tk(); ZafranApp(root); root.mainloop()
