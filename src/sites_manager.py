import os
import json
import uuid
import socket
import urllib.parse
from pathlib import Path
from datetime import date
from typing import List, Dict, Optional

SITE_KINDS = ["static", "php", "laravel", "node", "python", "go", "proxy"]

KIND_LABELS = {
    "static": "Static (HTML/CSS/JS)",
    "php": "PHP Native",
    "laravel": "Laravel",
    "node": "Node.js",
    "python": "Python",
    "go": "Go (Golang)",
    "proxy": "Proxy Aplikasi Eksternal",
}


def _port_is_free(port: int) -> bool:
    if not (1 <= port <= 65535):
        return False
    # 1. Connection check (bila berhasil connect, berarti ada proses yang sedang listen)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.12)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return False
    except OSError:
        pass
    # 2. Bind check (tanpa SO_REUSEADDR agar Windows melaporkan bentrok jika port terpakai)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", port))
            return True
    except OSError:
        return False


def _slugify(text: str) -> str:
    clean = "".join(ch.lower() if ch.isalnum() else "-" for ch in text.strip())
    while "--" in clean:
        clean = clean.replace("--", "-")
    return clean.strip("-") or "site"


class SitesManager:
    """Menyimpan konfigurasi banyak website/aplikasi di %APPDATA%/WinHost/sites.json."""

    PORT_RANGE_START = 8101
    PORT_RANGE_END = 8999

    def __init__(self):
        app_data = os.getenv("APPDATA")
        if app_data:
            self.data_dir = Path(app_data) / "WinHost"
        else:
            self.data_dir = Path.home() / ".winhost"

        self.sites_file = self.data_dir / "sites.json"
        self.default_sites_dir = Path("C:/WinHost_Sites")

        try:
            self.default_sites_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            self.default_sites_dir = self.data_dir / "sites"
            self.default_sites_dir.mkdir(parents=True, exist_ok=True)

        self.sites: List[Dict] = []
        self.load()

    # ---------------- persistence ----------------
    def load(self):
        loaded = None
        if self.sites_file.exists():
            try:
                with open(self.sites_file, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
            except Exception as e:
                print(f"[SitesManager] Error loading sites: {e}")

        if loaded is None:
            self._init_default_sites()
        else:
            self.sites = [self._normalize(s) for s in loaded if isinstance(s, dict)]

        self._ensure_ports()
        self.save()

    def save(self):
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            with open(self.sites_file, "w", encoding="utf-8") as f:
                json.dump(self.sites, f, indent=4)
        except Exception as e:
            print(f"[SitesManager] Error saving sites: {e}")

    # ---------------- schema ----------------
    def _normalize(self, site: Dict) -> Dict:
        if not site.get("kind"):
            legacy = site.get("type", "static")
            site["kind"] = legacy if legacy in SITE_KINDS else "static"
        site.pop("type", None)

        if not site.get("internal_port"):
            site["internal_port"] = self._port_from_url(site.get("proxy_target", "")) or 0
        site.pop("proxy_target", None)

        site.setdefault("command", "")
        site.setdefault("spa_fallback", False)
        site.setdefault("auto_start", True)
        site.setdefault("enabled", True)
        site.setdefault("is_default", False)
        site.setdefault("domain", "")
        site.setdefault("subdomain", "")
        site.setdefault("path_alias", _slugify(site.get("name", "site")))
        site.setdefault("root_path", "")
        site.setdefault("created_at", date.today().isoformat())

        if site.get("kind") == "static":
            site["internal_port"] = 0
        return site

    @staticmethod
    def _port_from_url(url: str) -> int:
        if not url:
            return 0
        try:
            parsed = urllib.parse.urlparse(url if "//" in url else f"//{url}")
            return int(parsed.port or 0)
        except Exception:
            return 0

    def _ensure_ports(self):
        used = set()
        for site in self.sites:
            if site.get("kind") == "static":
                site["internal_port"] = 0
                continue
            port = int(site.get("internal_port") or 0)
            if port and port not in used:
                used.add(port)
                continue
            site["internal_port"] = self._allocate_port(used)
            used.add(site["internal_port"])

    def _allocate_port(self, used: Optional[set] = None, preferred: Optional[int] = None) -> int:
        used = used or set()
        # Bila preferred diberikan dan benar-benar kosong serta belum dipakai:
        if preferred and (1024 <= preferred <= 65535) and preferred not in used and _port_is_free(preferred):
            return preferred

        # Bila preferred bentrok, coba cari port alternatif terdekat (preferred+1 .. preferred+100)
        if preferred and (1024 <= preferred <= 65535):
            for port in range(preferred + 1, min(preferred + 100, 65535)):
                if port not in used and _port_is_free(port):
                    return port

        # Cari di rentang standar 8101..8999
        for port in range(self.PORT_RANGE_START, self.PORT_RANGE_END):
            if port in used:
                continue
            if _port_is_free(port):
                return port

        # Fallback alokasi port dinamis dari OS
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(("127.0.0.1", 0))
                return s.getsockname()[1]
        except Exception:
            return self.PORT_RANGE_START

    def allocate_port(self, exclude_id: Optional[str] = None, preferred: Optional[int] = None) -> int:
        used = {
            int(s.get("internal_port") or 0)
            for s in self.sites
            if s.get("id") != exclude_id and s.get("kind") != "static"
        }
        return self._allocate_port(used, preferred=preferred)

    # ---------------- default data ----------------
    def _init_default_sites(self):
        main_folder = self.default_sites_dir / "wahid_portal"
        main_folder.mkdir(parents=True, exist_ok=True)
        self._create_starter_file(main_folder, "Wahid Polgri Main Portal", "Portal Utama Institusi Polgri")

        self.sites = [
            {
                "id": str(uuid.uuid4())[:8],
                "name": "Wahid Polgri Portal",
                "domain": "wahid.polgri.ac.id",
                "path_alias": "portal",
                "kind": "static",
                "root_path": str(main_folder),
                "internal_port": 0,
                "command": "",
                "spa_fallback": False,
                "is_default": True,
                "enabled": True,
                "auto_start": True,
                "created_at": date.today().isoformat(),
            }
        ]

    def _create_starter_file(self, folder: Path, title: str, subtitle: str):
        index_html = folder / "index.html"
        if index_html.exists():
            return
        content = f"""<!DOCTYPE html>
<html lang="id">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{title}</title>
    <style>
        body {{
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            background: #0b1220;
            color: #e8eef9;
            display: flex;
            align-items: center;
            justify-content: center;
            min-height: 100vh;
            margin: 0;
            padding: 20px;
        }}
        .box {{
            background: #131e33;
            padding: 48px 40px;
            border-radius: 20px;
            max-width: 620px;
            width: 100%;
            text-align: center;
            border: 1px solid #1e2c45;
            box-shadow: 0 24px 60px -30px rgba(0,0,0,0.8);
        }}
        h1 {{ color: #60a5fa; margin: 12px 0; font-size: 1.9rem; }}
        p {{ color: #8fa1bc; font-size: 1.05rem; line-height: 1.6; }}
        .badge {{
            display: inline-block;
            background: rgba(16,185,129,0.12);
            color: #34d399;
            padding: 6px 16px;
            border-radius: 999px;
            font-size: 0.85rem;
            font-weight: 600;
        }}
        .path {{
            background: #0b1220;
            padding: 12px;
            border-radius: 10px;
            font-family: Consolas, monospace;
            color: #a5b4fc;
            margin-top: 24px;
            word-break: break-all;
            font-size: 0.9rem;
        }}
    </style>
</head>
<body>
    <div class="box">
        <div class="badge">Wahid VPS WinHost - Site Ready</div>
        <h1>{title}</h1>
        <p>{subtitle}</p>
        <div class="path">{folder}</div>
    </div>
</body>
</html>"""
        with open(index_html, "w", encoding="utf-8") as f:
            f.write(content)

    # ---------------- CRUD ----------------
    def get_all_sites(self) -> List[Dict]:
        return self.sites

    def get_enabled_sites(self) -> List[Dict]:
        return [s for s in self.sites if s.get("enabled", True)]

    def get_site_by_id(self, site_id: str) -> Optional[Dict]:
        for s in self.sites:
            if s.get("id") == site_id:
                return s
        return None

    def get_default_site(self) -> Optional[Dict]:
        for s in self.sites:
            if s.get("enabled", True) and s.get("is_default", False):
                return s
        return None

    def add_site(self, name: str, domain: str, path_alias: str, kind: str,
                 root_path: str, command: str = "", internal_port: int = 0,
                 is_default: bool = False, auto_start: bool = True,
                 spa_fallback: bool = False, show_in_hub: bool = True,
                 is_locked: bool = False, hub_pin: str = "", subdomain: str = "") -> Dict:
        site_id = str(uuid.uuid4())[:8]
        clean_alias = _slugify(path_alias or name)
        clean_domain = self._clean_domain(domain)
        clean_subdomain = _slugify(subdomain) if subdomain else ""

        if kind in ["static", "php", "laravel", "node", "python", "go"] and root_path:
            p = Path(root_path)
            p.mkdir(parents=True, exist_ok=True)
            if kind == "static":
                self._create_starter_file(p, name, f"Domain: {clean_domain or '-'} | Alias: /{clean_alias}")

        if is_default:
            for s in self.sites:
                s["is_default"] = False

        if kind == "static":
            internal_port = 0
        elif not internal_port:
            internal_port = self.allocate_port()

        new_site = {
            "id": site_id,
            "name": name.strip(),
            "domain": clean_domain,
            "subdomain": clean_subdomain,
            "path_alias": clean_alias,
            "kind": kind,
            "root_path": root_path.strip(),
            "internal_port": int(internal_port or 0),
            "command": command.strip(),
            "spa_fallback": bool(spa_fallback),
            "is_default": is_default,
            "enabled": True,
            "auto_start": auto_start,
            "show_in_hub": bool(show_in_hub),
            "is_locked": bool(is_locked),
            "hub_pin": str(hub_pin).strip(),
            "created_at": date.today().isoformat(),
        }
        self.sites.append(new_site)
        self.save()
        return new_site

    @staticmethod
    def _clean_domain(domain: str) -> str:
        if not domain:
            return ""
        parts = [p.strip() for p in domain.replace(";", ",").split(",") if p.strip()]
        cleaned = []
        for p in parts:
            c = (
                p.lower()
                .replace("https://", "")
                .replace("http://", "")
                .split("/")[0]
                .strip()
            )
            if c and c not in cleaned:
                cleaned.append(c)
        return ", ".join(cleaned)

    def update_site(self, site_id: str, **kwargs) -> bool:
        site = self.get_site_by_id(site_id)
        if not site:
            return False

        if kwargs.get("is_default"):
            for s in self.sites:
                s["is_default"] = False

        if "domain" in kwargs:
            kwargs["domain"] = self._clean_domain(kwargs["domain"])
        if "subdomain" in kwargs:
            kwargs["subdomain"] = _slugify(kwargs["subdomain"]) if kwargs["subdomain"] else ""
        if "path_alias" in kwargs:
            kwargs["path_alias"] = _slugify(kwargs["path_alias"] or kwargs.get("name", "site"))
        if "kind" in kwargs and kwargs["kind"] == "static":
            kwargs["internal_port"] = 0

        site.update(kwargs)
        if site.get("kind") != "static" and not site.get("internal_port"):
            site["internal_port"] = self.allocate_port(exclude_id=site_id)
        self.save()
        return True

    def delete_site(self, site_id: str) -> bool:
        initial_len = len(self.sites)
        self.sites = [s for s in self.sites if s.get("id") != site_id]
        if len(self.sites) < initial_len:
            self.save()
            return True
        return False

    def toggle_site(self, site_id: str) -> bool:
        site = self.get_site_by_id(site_id)
        if site:
            site["enabled"] = not site.get("enabled", True)
            self.save()
            return True
        return False

    @staticmethod
    def kind_label(kind: str) -> str:
        return KIND_LABELS.get(kind, kind.upper())
