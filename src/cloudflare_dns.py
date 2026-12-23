"""Integrasi DNS Cloudflare untuk subdomain otomatis per proyek.

Menggunakan API token Cloudflare (terpisah dari token tunnel) untuk membuat
record DNS CNAME per subdomain proyek, mengarahkan ke Named Tunnel.
"""

import json
import re
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import requests

API_BASE = "https://api.cloudflare.com/client/v4"


class CloudflareDNSError(Exception):
    pass


class CloudflareDNSManager:
    """Mengelola record DNS Cloudflare untuk subdomain otomatis per proyek."""

    def __init__(self, token: str, base_domain: str, log_callback: Optional[Callable[[str, str], None]] = None):
        self.token = (token or "").strip()
        self.base_domain = (base_domain or "").strip().lower()
        self._log = log_callback or (lambda msg, lvl="INFO": print(f"[{lvl}] {msg}"))
        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "User-Agent": "Wahid-WinHost-DNS/1.0",
        })
        self._zone_id: Optional[str] = None

    # ------------------------------------------------------------------ core
    def _request(self, method: str, path: str, params: Optional[dict] = None, body: Optional[dict] = None) -> dict:
        url = API_BASE + path
        try:
            resp = self.session.request(method, url, params=params, json=body, timeout=25)
        except requests.RequestException as ex:
            raise CloudflareDNSError(f"Gagal terhubung ke api.cloudflare.com: {ex}") from ex
        try:
            data = resp.json()
        except ValueError:
            raise CloudflareDNSError(f"Respons bukan JSON (HTTP {resp.status_code}).")
        if not data.get("success", False):
            errors = data.get("errors") or []
            msgs = "; ".join(e.get("message", str(e)) if isinstance(e, dict) else str(e) for e in errors[:5])
            raise CloudflareDNSError(msgs or f"Permintaan ditolak (HTTP {resp.status_code}).")
        return data

    # ----------------------------------------------------------- zone lookup
    def get_zone_id(self) -> Optional[str]:
        if self._zone_id:
            return self._zone_id
        try:
            data = self._request("GET", "/zones", params={"name": self.base_domain})
            results = data.get("result") or []
            if results:
                self._zone_id = results[0]["id"]
                return self._zone_id
        except CloudflareDNSError as ex:
            self._log(f"Gagal mencari zone {self.base_domain}: {ex}", "ERROR")
        return None

    # -------------------------------------------------------- DNS records
    def list_records(self, name: Optional[str] = None) -> List[dict]:
        zone_id = self.get_zone_id()
        if not zone_id:
            return []
        params: dict = {"per_page": 100}
        if name:
            params["name"] = name
        try:
            data = self._request("GET", f"/zones/{zone_id}/dns_records", params=params)
            return data.get("result") or []
        except CloudflareDNSError as ex:
            self._log(f"Gagal memuat record DNS: {ex}", "ERROR")
            return []

    def find_record(self, fqdn: str) -> Optional[dict]:
        records = self.list_records(name=fqdn.lower())
        for r in records:
            if (r.get("name") or "").lower() == fqdn.lower():
                return r
        return None

    def create_cname(self, subdomain: str, target: str, proxied: bool = True) -> dict:
        """Buat record CNAME: {subdomain}.{base_domain} -> target."""
        zone_id = self.get_zone_id()
        if not zone_id:
            raise CloudflareDNSError(f"Zone {self.base_domain} tidak ditemukan.")
        fqdn = f"{subdomain}.{self.base_domain}"
        existing = self.find_record(fqdn)
        payload = {
            "type": "CNAME",
            "name": fqdn,
            "content": target,
            "proxied": proxied,
            "ttl": 1 if proxied else 300,
        }
        if existing:
            if existing.get("type") == "CNAME" and existing.get("content") == target and existing.get("proxied") == proxied:
                return existing
            rec_id = existing["id"]
            self._log(f"Memperbarui record {fqdn}...", "INFO")
            data = self._request("PUT", f"/zones/{zone_id}/dns_records/{rec_id}", body=payload)
            return data.get("result") or {}
        self._log(f"Membuat record CNAME {fqdn} -> {target}...", "INFO")
        data = self._request("POST", f"/zones/{zone_id}/dns_records", body=payload)
        return data.get("result") or {}

    def delete_record(self, fqdn: str) -> bool:
        zone_id = self.get_zone_id()
        if not zone_id:
            return False
        existing = self.find_record(fqdn)
        if not existing:
            return False
        try:
            self._request("DELETE", f"/zones/{zone_id}/dns_records/{existing['id']}")
            self._log(f"Record {fqdn} dihapus.", "INFO")
            return True
        except CloudflareDNSError as ex:
            self._log(f"Gagal menghapus {fqdn}: {ex}", "ERROR")
            return False

    # ------------------------------------------------------- bulk sync
    def sync_projects(
        self,
        projects: List[Dict],
        tunnel_target: str = "",
        log_callback: Optional[Callable[[str, str], None]] = None,
    ) -> Tuple[int, int, int]:
        """Sinkronkan semua subdomain proyek ke DNS Cloudflare.

        Args:
            projects: daftar dict dengan key 'subdomain' dan 'name'
            tunnel_target: target CNAME (mis. <tunnel-id>.cfargotunnel.com)
            log_callback: callback log opsional

        Returns:
            Tuple (berhasil, dilewati, gagal)
        """
        log = log_callback or self._log
        if not self.token:
            log("Token API Cloudflare belum diatur. Lewati sinkronisasi DNS.", "WARN")
            return 0, 0, 0
        if not self.base_domain:
            log("Base domain belum diatur. Lewati sinkronisasi DNS.", "WARN")
            return 0, 0, 0

        zone_id = self.get_zone_id()
        if not zone_id:
            log(f"Zone {self.base_domain} tidak ditemukan di akun Cloudflare.", "ERROR")
            return 0, 0, len(projects)

        # Tentukan target CNAME default jika tidak diberikan
        if not tunnel_target:
            # Coba ambil dari tunnel config yang sudah ada
            tunnel_target = self._detect_tunnel_target()
        if not tunnel_target:
            log("Target tunnel tidak diketahui. Isi target CNAME secara manual.", "ERROR")
            return 0, 0, len(projects)

        ok, skip, fail = 0, 0, 0
        for proj in projects:
            sub = (proj.get("subdomain") or "").strip().lower()
            name = proj.get("name", sub)
            if not sub:
                skip += 1
                continue
            if not re.match(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?$", sub):
                log(f"Subdomain '{sub}' tidak valid untuk {name}. Lewati.", "WARN")
                fail += 1
                continue
            try:
                self.create_cname(sub, tunnel_target, proxied=True)
                log(f"✓ {name}: {sub}.{self.base_domain}", "SUCCESS")
                ok += 1
            except CloudflareDNSError as ex:
                log(f"✗ {name}: {ex}", "ERROR")
                fail += 1

        log(f"Sinkronisasi DNS selesai: {ok} berhasil, {skip} dilewati, {fail} gagal.", "INFO")
        return ok, skip, fail

    def _detect_tunnel_target(self) -> str:
        """Deteksi target tunnel dari file konfigurasi cloudflared."""
        # Coba cari di lokasi biasa
        candidates = []
        appdata = Path.home().parent / "AppData" / "Local" if Path.home().name else None
        # Cek di folder cloudflared yang umum
        for base in [Path.home() / ".cloudflared", Path.home() / ".cloudflared"]:
            cfg = base / "config.yml"
            if cfg.exists():
                candidates.append(cfg)
        for cfg in candidates:
            try:
                text = cfg.read_text(encoding="utf-8")
                # Cari tunnel ID dari konfigurasi
                match = re.search(r"tunnel:\s*([a-f0-9-]+)", text, re.IGNORECASE)
                if match:
                    tunnel_id = match.group(1)
                    return f"{tunnel_id}.cfargotunnel.com"
            except Exception:
                pass
        return ""

    def verify_token(self) -> bool:
        try:
            data = self._request("GET", "/user/tokens/verify")
            result = data.get("result") or {}
            return result.get("status") == "active"
        except CloudflareDNSError:
            return False
