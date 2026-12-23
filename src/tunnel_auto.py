"""Otomasi Cloudflare Tunnel: subdomain per proyek.

Saat proyek ditambah/dihapus dengan subdomain, otomatis:
1. Update ingress rules di ~/.cloudflared/config.yml
2. Buat/hapus DNS CNAME via `cloudflared tunnel route dns`
3. Restart tunnel agar config baru aktif

Tidak perlu buka dashboard Cloudflare atau jalankan perintah manual.
"""

import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, List, Optional

CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


class TunnelAutoManager:
    """Mengelola tunnel config + DNS record otomatis per subdomain."""

    def __init__(
        self,
        cloudflared_path: str,
        tunnel_name: str,
        log_callback: Optional[Callable[[str, str], None]] = None,
    ):
        self.cloudflared = cloudflared_path
        self.tunnel_name = tunnel_name
        self._log = log_callback or (lambda msg, lvl="INFO": print(f"[{lvl}] {msg}"))
        self._lock = threading.Lock()
        self._tunnel_process: Optional[subprocess.Popen] = None

    # ---------------------------------------------------------- paths
    @property
    def config_dir(self) -> Path:
        return Path.home() / ".cloudflared"

    @property
    def config_file(self) -> Path:
        return self.config_dir / "config.yml"

    # ---------------------------------------------------------- config.yml
    def read_ingress_hosts(self) -> List[str]:
        """Baca daftar hostname yang ada di ingress rules."""
        if not self.config_file.exists():
            return []
        try:
            text = self.config_file.read_text(encoding="utf-8")
            return re.findall(r"hostname:\s*(\S+)", text)
        except Exception:
            return []

    def add_hostname(self, hostname: str) -> bool:
        """Tambah hostname ke ingress rules config.yml."""
        hostname = hostname.strip().lower()
        if not hostname:
            return False
        with self._lock:
            hosts = self.read_ingress_hosts()
            if hostname in hosts:
                return True  # sudah ada

            self.config_dir.mkdir(parents=True, exist_ok=True)

            if not self.config_file.exists():
                # Buat config baru dari awal
                self._write_new_config(hostname)
                return True

            # Sisipkan sebelum baris `service: http_status:404`
            text = self.config_file.read_text(encoding="utf-8")
            new_entry = f"  - hostname: {hostname}\n    service: http://localhost:8000\n"

            if "http_status:404" in text:
                text = text.replace(
                    "  - service: http_status:404",
                    new_entry + "  - service: http_status:404",
                )
            else:
                text = text.rstrip("\n") + "\n" + new_entry + "  - service: http_status:404\n"

            self.config_file.write_text(text, encoding="utf-8")
            self._log(f"Ingress ditambahkan: {hostname} → localhost:8000", "INFO")
            return True

    def remove_hostname(self, hostname: str) -> bool:
        """Hapus hostname dari ingress rules config.yml."""
        hostname = hostname.strip().lower()
        if not hostname or not self.config_file.exists():
            return False
        with self._lock:
            text = self.config_file.read_text(encoding="utf-8")
            pattern = rf"  - hostname: {re.escape(hostname)}\n    service: [^\n]+\n"
            new_text = re.sub(pattern, "", text)
            if new_text == text:
                return False
            self.config_file.write_text(new_text, encoding="utf-8")
            self._log(f"Ingress dihapus: {hostname}", "INFO")
            return True

    def _write_new_config(self, hostname: str):
        """Buat file config.yml baru."""
        # Cari tunnel ID dari credentials
        tunnel_id = self._find_tunnel_id()
        cred_file = ""
        if tunnel_id:
            cred = self.config_dir / f"{tunnel_id}.json"
            if cred.exists():
                cred_file = str(cred)

        lines = []
        if tunnel_id:
            lines.append(f"tunnel: {tunnel_id}")
        if cred_file:
            lines.append(f"credentials-file: {cred_file}")
        lines.append("")
        lines.append("ingress:")
        lines.append(f"  - hostname: {hostname}")
        lines.append("    service: http://localhost:8000")
        lines.append("  - service: http_status:404")

        self.config_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self._log(f"Config tunnel dibuat: {hostname} → localhost:8000", "INFO")

    def _find_tunnel_id(self) -> str:
        """Cari tunnel ID dari file credentials."""
        if not self.config_dir.exists():
            return ""
        for f in self.config_dir.glob("*.json"):
            if f.stem != "config":
                return f.stem
        return ""

    # ---------------------------------------------------------- DNS route
    def route_dns(self, hostname: str) -> bool:
        """Buat DNS CNAME: hostname → tunnel (via cloudflared CLI)."""
        hostname = hostname.strip().lower()
        if not hostname or not self.cloudflared:
            return False
        try:
            result = subprocess.run(
                [self.cloudflared, "tunnel", "route", "dns", self.tunnel_name, hostname],
                capture_output=True, text=True, timeout=30,
                creationflags=CREATE_NO_WINDOW,
            )
            output = (result.stdout or "") + (result.stderr or "")
            if "Added CNAME" in output or "already exists" in output.lower() or "CNAME already" in output:
                self._log(f"DNS CNAME aktif: {hostname}", "SUCCESS")
                return True
            self._log(f"DNS route {hostname}: {output.strip()[:200]}", "WARN")
            return False
        except Exception as ex:
            self._log(f"DNS route gagal {hostname}: {ex}", "ERROR")
            return False

    def remove_dns(self, hostname: str) -> bool:
        """Hapus DNS CNAME (best effort)."""
        hostname = hostname.strip().lower()
        if not hostname or not self.cloudflared:
            return False
        try:
            subprocess.run(
                [self.cloudflared, "tunnel", "route", "dns", "--overwrite-dns", self.tunnel_name, hostname],
                capture_output=True, text=True, timeout=15,
                creationflags=CREATE_NO_WINDOW,
            )
            return True
        except Exception:
            return False

    # ---------------------------------------------------------- tunnel run
    def start_tunnel(self) -> bool:
        """Jalankan tunnel (restart jika sudah berjalan)."""
        self.stop_tunnel()
        if not self.cloudflared or not Path(self.cloudflared).exists():
            self._log("cloudflared tidak ditemukan.", "ERROR")
            return False
        try:
            self._tunnel_process = subprocess.Popen(
                [self.cloudflared, "tunnel", "run", self.tunnel_name],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, bufsize=1, encoding="utf-8", errors="replace",
                creationflags=CREATE_NO_WINDOW,
            )
            self._log(f"Tunnel '{self.tunnel_name}' dijalankan.", "SUCCESS")
            threading.Thread(target=self._watch_tunnel, daemon=True).start()
            return True
        except Exception as ex:
            self._log(f"Gagal menjalankan tunnel: {ex}", "ERROR")
            return False

    def stop_tunnel(self):
        if self._tunnel_process and self._tunnel_process.poll() is None:
            try:
                if sys.platform == "win32":
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(self._tunnel_process.pid)],
                        capture_output=True, creationflags=CREATE_NO_WINDOW,
                    )
                else:
                    self._tunnel_process.terminate()
            except Exception:
                pass
        self._tunnel_process = None
        # Juga kill proses cloudflared lama (milik WinHost sebelumnya)
        try:
            subprocess.run(
                ["taskkill", "/F", "/IM", "cloudflared.exe"],
                capture_output=True, creationflags=CREATE_NO_WINDOW,
            )
        except Exception:
            pass

    def _watch_tunnel(self):
        proc = self._tunnel_process
        if not proc:
            return
        try:
            for line in iter(proc.stdout.readline, ""):
                if not line:
                    break
                clean = line.strip()
                if not clean:
                    continue
                lowered = clean.lower()
                if "registered tunnel connection" in lowered or "connindex" in lowered:
                    self._log("Tunnel terhubung ke Cloudflare Edge.", "SUCCESS")
                elif "err" in lowered:
                    self._log(clean, "ERROR")
                elif "warn" in lowered:
                    self._log(clean, "WARN")
        except Exception:
            pass

    # ---------------------------------------------------------- public API
    def sync_project(self, subdomain: str, domain_base: str, restart: bool = True) -> bool:
        """Sinkronkan satu proyek: tambah hostname + DNS route."""
        sub = (subdomain or "").strip().lower()
        base = (domain_base or "").strip().lower()
        if not sub or not base:
            return False

        fqdn = f"{sub}.{base}"
        self.add_hostname(fqdn)
        self.route_dns(fqdn)

        if restart:
            self._log(f"Restart tunnel untuk {fqdn}...", "INFO")
            time.sleep(0.5)
            self.start_tunnel()

        return True

    def unsync_project(self, subdomain: str, domain_base: str) -> bool:
        """Hapus sinkronisasi satu proyek."""
        sub = (subdomain or "").strip().lower()
        base = (domain_base or "").strip().lower()
        if not sub or not base:
            return False
        fqdn = f"{sub}.{base}"
        self.remove_hostname(fqdn)
        self.remove_dns(fqdn)
        return True

    def sync_all(self, subdomains: List[str], domain_base: str, restart: bool = True) -> int:
        """Sinkronkan semua subdomain sekaligus. Return jumlah berhasil."""
        base = (domain_base or "").strip().lower()
        if not base:
            self._log("Base domain kosong, skip sync.", "WARN")
            return 0

        before = set(self.read_ingress_hosts())
        count = 0
        for sub in subdomains:
            sub = (sub or "").strip().lower()
            if not sub:
                continue
            fqdn = f"{sub}.{base}"
            self.add_hostname(fqdn)
            self.route_dns(fqdn)
            count += 1

        # Restart hanya bila ingress benar-benar bertambah
        # (agar startup self-heal tidak mematikan tunnel yang sudah benar)
        after = set(self.read_ingress_hosts())
        changed = after - before
        if restart and count > 0 and changed:
            self._log(f"Restart tunnel untuk {len(changed)} subdomain baru...", "INFO")
            time.sleep(1)
            self.start_tunnel()
        elif changed:
            self._log(f"{len(changed)} ingress baru ditambahkan tanpa restart.", "INFO")

        return count
