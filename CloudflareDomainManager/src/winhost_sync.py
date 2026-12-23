"""Membaca data WinHost VPS (sites.json + config.json) untuk sinkronisasi domain.

WinHost menyimpan:
    %APPDATA%\\WinHost\\sites.json   -> daftar proyek, field "domain" (boleh
                                        banyak, dipisah koma)
    %APPDATA%\\WinHost\\config.json  -> domain utama + token Cloudflare
                                        (terenkripsi DPAPI)

Modul ini HANYA membaca data WinHost — tidak pernah menulis atau mengubahnya.
Token WinHost didekripsi dengan fungsi DPAPI yang sama (CryptUnprotectData
tidak peduli dengan label deskripsi saat enkripsi, jadi aman lintas aplikasi).
"""

import json
import os
import re
from pathlib import Path
from typing import Dict, List, Optional

from .config_manager import _decrypt_dpapi

# Tipe record web yang wajib didukung halaman sinkron (WinHost = situs web).
WEB_RECORD_TYPES = ("A", "AAAA", "CNAME")

KIND_SHORT = {
    "static": "Statis",
    "php": "PHP",
    "laravel": "Laravel",
    "node": "Node.js",
    "python": "Python",
    "go": "Go",
    "proxy": "Proxy",
    "main": "Utama",
}


def winhost_dir() -> Path:
    """Folder konfigurasi WinHost VPS (%APPDATA%\\WinHost)."""
    appdata = os.getenv("APPDATA")
    if appdata:
        return Path(appdata) / "WinHost"
    return Path.home() / ".winhost"


def load_sites(path=None) -> List[Dict]:
    """Baca daftar proyek WinHost dari sites.json. Mengembalikan [] bila gagal."""
    target = Path(path) if path else winhost_dir() / "sites.json"
    try:
        if not target.exists():
            return []
        data = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            return []
        return [s for s in data if isinstance(s, dict)]
    except Exception:
        return []


def load_winhost_config(path=None) -> Dict:
    """Baca config.json WinHost (domain utama + token terenkripsi)."""
    target = Path(path) if path else winhost_dir() / "config.json"
    try:
        if not target.exists():
            return {}
        data = json.loads(target.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def split_domains(raw) -> List[str]:
    """Pisahkan field domain WinHost ('a.com, b.com' / 'a.com; b.com') -> list.

    Sekaligus membersihkan protokol, path, dan titik di akhir.
    """
    if not raw:
        return []
    out: List[str] = []
    for part in re.split(r"[,;\n]+", str(raw)):
        domain = part.strip().lower()
        domain = re.sub(r"^https?://", "", domain)
        domain = domain.split("/")[0].strip().rstrip(".")
        if domain and domain not in out:
            out.append(domain)
    return out


def load_main_domain() -> str:
    """Domain utama dari config WinHost (mis. 'https://wahid.polgri.ac.id')."""
    cfg = load_winhost_config()
    domains = split_domains(cfg.get("domain", ""))
    return domains[0] if domains else ""


def _try_decrypt(value) -> str:
    raw = str(value or "")
    if not raw:
        return ""
    if not (raw.startswith("DPAPI:") or raw.startswith("B64:")):
        return raw  # disimpan polos, pakai apa adanya (validasi tetap di penerima)
    try:
        return _decrypt_dpapi(raw)
    except Exception:
        return ""


# Field config WinHost yang mungkin berisi API token Cloudflare (diurutkan prioritas)
_CF_TOKEN_KEYS = (
    "cf_api_token_encrypted",
    "cloudflare_api_token_encrypted",
    "api_token_encrypted",
    "token_encrypted",
)


def looks_like_cf_api_token(token: str) -> bool:
    """True bila string layak menjadi API token Cloudflare.

    Menolak:
    - token tunnel cloudflared (base64 JSON {"a":..,"s":..,"t":..})
    - JWT (diawali 'eyJ' atau 3 bagian bertitik)
    - string dengan spasi/karakter kontrol/non-ASCII, atau terlalu pendek/panjang
    """
    t = (token or "").strip()
    if not (20 <= len(t) <= 64):
        return False
    if any(not (33 <= ord(c) <= 126) for c in t):
        return False
    if t.startswith("eyJ") or t.count(".") >= 2:
        return False
    # Token tunnel cloudflared berupa base64 JSON berisi "a" (account), "s" (secret), "t" (tunnel)
    try:
        import base64

        decoded = base64.urlsafe_b64decode(t + "=" * (-len(t) % 4)).decode("ascii")
        if decoded.startswith("{") and '"t"' in decoded and '"a"' in decoded:
            return False
    except Exception:
        pass
    return True


def load_winhost_token(path=None) -> str:
    """Ambil API token Cloudflare milik WinHost dari config-nya.

    WinHost memakai field 'token_encrypted' untuk token tunnel cloudflared —
    karena itu tiap kandidat divalidasi dulu dengan looks_like_cf_api_token().
    Mengembalikan "" bila tidak ada API token Cloudflare yang tersimpan.
    """
    cfg = load_winhost_config(path)
    for key in _CF_TOKEN_KEYS:
        value = _try_decrypt(cfg.get(key)).strip()
        if value and looks_like_cf_api_token(value):
            return value
    return ""


def winhost_token_note(path=None) -> str:
    """Catatan status token WinHost untuk ditampilkan di UI sinkron."""
    if load_winhost_token(path):
        return "token CF WinHost: ada"
    cfg = load_winhost_config(path)
    if any(_try_decrypt(cfg.get(key)) for key in _CF_TOKEN_KEYS):
        return "token CF WinHost: tidak ada (WinHost hanya menyimpan token tunnel)"
    return "token CF WinHost: tidak ada"


def collect_winhost_domains(sites_path=None, config_path=None) -> List[Dict]:
    """Kumpulkan semua domain WinHost (tiap proyek + domain utama).

    Mengembalikan list entri:
        {"domain", "sites": [nama proyek], "kind", "alias",
         "is_default", "source": "project"|"main"}
    Domain yang sama dari banyak proyek digabung jadi satu entri.
    """
    entries: Dict[str, Dict] = {}

    for site in load_sites(sites_path):
        name = (site.get("name") or "-").strip()
        for domain in split_domains(site.get("domain", "")):
            entry = entries.get(domain)
            if entry is None:
                entries[domain] = {
                    "domain": domain,
                    "sites": [name],
                    "kind": site.get("kind") or "",
                    "alias": site.get("path_alias") or "",
                    "is_default": bool(site.get("is_default")),
                    "source": "project",
                }
            else:
                if name not in entry["sites"]:
                    entry["sites"].append(name)
                if site.get("is_default"):
                    entry["is_default"] = True

    # Domain utama dari config WinHost (bila belum terwakili proyek mana pun)
    cfg = load_winhost_config(config_path)
    main_domains = split_domains(cfg.get("domain", ""))
    if main_domains:
        main = main_domains[0]
        if main not in entries:
            entries[main] = {
                "domain": main,
                "sites": ["Domain Utama WinHost"],
                "kind": "main",
                "alias": "",
                "is_default": True,
                "source": "main",
            }

    return sorted(entries.values(), key=lambda e: e["domain"])


def match_zone(domain: str, zones: List[Dict]) -> Optional[Dict]:
    """Cari zone induk paling panjang yang menaungi domain.

    'wahid.polgri.ac.id' cocok dengan zone 'polgri.ac.id' (bukan zone
    lain yang lebih pendek). Mengembalikan None bila tidak ada zone cocok.
    """
    needle = (domain or "").strip().rstrip(".").lower()
    if not needle:
        return None
    best: Optional[Dict] = None
    best_len = -1
    for zone in zones:
        zone_name = (zone.get("name") or "").strip().rstrip(".").lower()
        if not zone_name:
            continue
        if needle == zone_name or needle.endswith("." + zone_name):
            if len(zone_name) > best_len:
                best = zone
                best_len = len(zone_name)
    return best


def records_named(domain: str, records: List[Dict]) -> List[Dict]:
    """Semua record dengan nama persis domain (bukan sekadar subdomain)."""
    needle = (domain or "").strip().rstrip(".").lower()
    out = []
    for rec in records or []:
        name = (rec.get("name") or "").strip().rstrip(".").lower()
        if name == needle:
            out.append(rec)
    return out


def find_record(domain: str, records: List[Dict]) -> Optional[Dict]:
    """Record web (A/AAAA/CNAME) untuk domain; fallback ke record apa pun."""
    matches = records_named(domain, records)
    for rec in matches:
        if (rec.get("type") or "").upper() in WEB_RECORD_TYPES:
            return rec
    return matches[0] if matches else None


def record_status_text(record: Optional[Dict], connected: bool) -> str:
    """Teks kolom status record untuk tabel sinkron."""
    if not connected:
        return "—"
    if not record:
        return "✗ Belum ada record"
    rtype = (record.get("type") or "?").upper()
    content = str(record.get("content") or "")
    if len(content) > 36:
        content = content[:33] + "…"
    proxy = " ☁" if record.get("proxied") else ""
    return f"✓ {rtype} → {content}{proxy}"


def zone_status_text(zone: Optional[Dict], connected: bool) -> str:
    """Teks kolom status zone untuk tabel sinkron."""
    if not connected:
        return "—"
    if not zone:
        return "✗ Tidak ada zone di akun"
    return f"✓ {zone.get('name')}"
