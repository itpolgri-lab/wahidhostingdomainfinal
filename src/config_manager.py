import os
import json
import base64
import ctypes
import hashlib
import hmac
import secrets
from ctypes import wintypes
from pathlib import Path

class DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ('cbData', wintypes.DWORD),
        ('pbData', ctypes.POINTER(ctypes.c_byte))
    ]

def _encrypt_dpapi(plain_text: str) -> str:
    """Encrypts text using Windows DPAPI (tied to current Windows user)."""
    if not plain_text:
        return ""
    try:
        data_bytes = plain_text.encode('utf-8')
        data_in = DATA_BLOB()
        data_in.cbData = len(data_bytes)
        data_in.pbData = ctypes.cast(ctypes.create_string_buffer(data_bytes), ctypes.POINTER(ctypes.c_byte))
        
        data_out = DATA_BLOB()
        
        crypt32 = ctypes.windll.crypt32
        if crypt32.CryptProtectData(
            ctypes.byref(data_in),
            "WinHostRelayToken",
            None,
            None,
            None,
            0,
            ctypes.byref(data_out)
        ):
            encrypted_bytes = ctypes.string_at(data_out.pbData, data_out.cbData)
            kernel32 = ctypes.windll.kernel32
            kernel32.LocalFree(data_out.pbData)
            return "DPAPI:" + base64.b64encode(encrypted_bytes).decode('ascii')
    except Exception:
        pass
    # Fallback obfuscation if DPAPI fails
    return "B64:" + base64.b64encode(plain_text.encode('utf-8')).decode('ascii')

def _decrypt_dpapi(cipher_text: str) -> str:
    """Decrypts text previously encrypted with DPAPI."""
    if not cipher_text:
        return ""
    if cipher_text.startswith("DPAPI:"):
        try:
            raw_b64 = cipher_text[6:]
            encrypted_bytes = base64.b64decode(raw_b64)
            data_in = DATA_BLOB()
            data_in.cbData = len(encrypted_bytes)
            data_in.pbData = ctypes.cast(ctypes.create_string_buffer(encrypted_bytes), ctypes.POINTER(ctypes.c_byte))
            
            data_out = DATA_BLOB()
            crypt32 = ctypes.windll.crypt32
            if crypt32.CryptUnprotectData(
                ctypes.byref(data_in),
                None,
                None,
                None,
                None,
                0,
                ctypes.byref(data_out)
            ):
                decrypted_bytes = ctypes.string_at(data_out.pbData, data_out.cbData)
                kernel32 = ctypes.windll.kernel32
                kernel32.LocalFree(data_out.pbData)
                return decrypted_bytes.decode('utf-8')
        except Exception:
            return ""
    elif cipher_text.startswith("B64:"):
        try:
            return base64.b64decode(cipher_text[4:]).decode('utf-8')
        except Exception:
            return ""
    return cipher_text

class ConfigManager:
    DEFAULT_CONFIG = {
        "port": 8000,
        "token_encrypted": "",
        "domain": "https://onebest.my.id",
        "base_domain": "polgri.my.id",
        "cf_api_token_encrypted": "",
        "auto_firewall": True,
        "theme": "Dark",
        "corak": "batik",
        "cloudflared_path": "",
        "public_mode": "quick",
        "public_per_site": False,
        "auto_hosting": True,
        "grid_columns": 2,
        "hub_title": "Pusat Website",
        "hub_subtitle": "Semua proyek yang aktif di PC ini. Gunakan tautan LAN untuk perangkat di Wi-Fi yang sama.",
        "hub_eyebrow": "WAHID VPS WINHOST",
        "hub_logo_url": "",
        "hub_favicon": "",
        "hub_gate_enabled": False,
        "hub_gate_salt": "",
        "hub_gate_password_hash": "",
        "hub_admin_pin": "1234",
        "backup_enabled": True,
        "backup_interval_hours": 24,
        "backup_retention": 10,
        "backup_include_projects": False,
        "backup_auto_on_save": True,
    }

    def __init__(self):
        # AppData\Roaming\WinHost\config.json
        app_data = os.getenv("APPDATA")
        if app_data:
            self.config_dir = Path(app_data) / "WinHost"
        else:
            self.config_dir = Path.home() / ".winhost"
        
        self.config_file = self.config_dir / "config.json"
        self.config = dict(self.DEFAULT_CONFIG)
        self.load()

    def load(self):
        try:
            if self.config_file.exists():
                with open(self.config_file, "r", encoding="utf-8") as f:
                    saved = json.load(f)
                    self.config.update(saved)
        except Exception as e:
            print(f"[Config] Error loading config: {e}")

    def save(self):
        try:
            self.config_dir.mkdir(parents=True, exist_ok=True)
            with open(self.config_file, "w", encoding="utf-8") as f:
                json.dump(self.config, f, indent=4)
        except Exception as e:
            print(f"[Config] Error saving config: {e}")

    @property
    def port(self) -> int:
        return int(self.config.get("port", 8000))

    @port.setter
    def port(self, val: int):
        self.config["port"] = int(val)

    @property
    def domain(self) -> str:
        return self.config.get("domain", "https://onebest.my.id")

    @domain.setter
    def domain(self, val: str):
        self.config["domain"] = val.strip()

    @property
    def base_domain(self) -> str:
        """Base domain untuk wildcard routing (mis. polgri.my.id)."""
        return self.config.get("base_domain", "polgri.my.id").strip()

    @base_domain.setter
    def base_domain(self, val: str):
        self.config["base_domain"] = val.strip()

    @property
    def cf_api_token(self) -> str:
        """Token API Cloudflare untuk DNS management (terpisah dari token tunnel)."""
        encrypted = self.config.get("cf_api_token_encrypted", "")
        return _decrypt_dpapi(encrypted)

    @cf_api_token.setter
    def cf_api_token(self, val: str):
        self.config["cf_api_token_encrypted"] = _encrypt_dpapi(val.strip())

    @property
    def tunnel_name(self) -> str:
        """Nama tunnel Cloudflare (untuk auto-sync subdomain)."""
        return self.config.get("tunnel_name", "polgri-tunnel").strip()

    @tunnel_name.setter
    def tunnel_name(self, val: str):
        self.config["tunnel_name"] = val.strip()

    @property
    def token(self) -> str:
        encrypted = self.config.get("token_encrypted", "")
        return _decrypt_dpapi(encrypted)

    @token.setter
    def token(self, val: str):
        self.config["token_encrypted"] = _encrypt_dpapi(val.strip())

    @property
    def auto_firewall(self) -> bool:
        return bool(self.config.get("auto_firewall", True))

    @auto_firewall.setter
    def auto_firewall(self, val: bool):
        self.config["auto_firewall"] = bool(val)

    @property
    def theme(self) -> str:
        return self.config.get("theme", "Dark")

    @theme.setter
    def theme(self, val: str):
        self.config["theme"] = val

    @property
    def corak(self) -> str:
        return self.config.get("corak", "batik")

    @corak.setter
    def corak(self, val: str):
        self.config["corak"] = val

    @property
    def public_mode(self) -> str:
        mode = self.config.get("public_mode", "quick")
        if mode == "pinggy":
            # Pinggy anonim (a.pinggy.io) sudah tidak menerima koneksi tanpa login.
            return "quick"
        return mode

    @public_mode.setter
    def public_mode(self, val: str):
        self.config["public_mode"] = val

    @property
    def public_per_site(self) -> bool:
        return bool(self.config.get("public_per_site", False))

    @public_per_site.setter
    def public_per_site(self, val: bool):
        self.config["public_per_site"] = bool(val)

    @property
    def auto_hosting(self) -> bool:
        return bool(self.config.get("auto_hosting", True))

    @auto_hosting.setter
    def auto_hosting(self, val: bool):
        self.config["auto_hosting"] = bool(val)

    @property
    def grid_columns(self) -> int:
        val = int(self.config.get("grid_columns", 2) or 2)
        return val if val in (1, 2, 3) else 2

    @grid_columns.setter
    def grid_columns(self, val: int):
        self.config["grid_columns"] = int(val) if int(val) in (1, 2, 3) else 2

    @property
    def hub_title(self) -> str:
        return self.config.get("hub_title", "Pusat Website")

    @hub_title.setter
    def hub_title(self, val: str):
        self.config["hub_title"] = str(val).strip()

    @property
    def hub_subtitle(self) -> str:
        return self.config.get("hub_subtitle", "Semua proyek yang aktif di PC ini. Gunakan tautan LAN untuk perangkat di Wi-Fi yang sama.")

    @hub_subtitle.setter
    def hub_subtitle(self, val: str):
        self.config["hub_subtitle"] = str(val).strip()

    @property
    def hub_eyebrow(self) -> str:
        return self.config.get("hub_eyebrow", "WAHID VPS WINHOST")

    @hub_eyebrow.setter
    def hub_eyebrow(self, val: str):
        self.config["hub_eyebrow"] = str(val).strip()

    @property
    def hub_logo_url(self) -> str:
        return self.config.get("hub_logo_url", "")

    @hub_logo_url.setter
    def hub_logo_url(self, val: str):
        self.config["hub_logo_url"] = str(val).strip()

    @property
    def hub_favicon(self) -> str:
        return str(self.config.get("hub_favicon", "") or "")

    @hub_favicon.setter
    def hub_favicon(self, val: str):
        self.config["hub_favicon"] = str(val).strip()

    @property
    def hub_gate_enabled(self) -> bool:
        return bool(self.config.get("hub_gate_enabled", False))

    @hub_gate_enabled.setter
    def hub_gate_enabled(self, val: bool):
        self.config["hub_gate_enabled"] = bool(val)

    @property
    def has_hub_gate_password(self) -> bool:
        return bool(self.config.get("hub_gate_salt") and self.config.get("hub_gate_password_hash"))

    def set_hub_gate_password(self, password: str):
        salt = secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 310_000)
        self.config["hub_gate_salt"] = base64.b64encode(salt).decode("ascii")
        self.config["hub_gate_password_hash"] = base64.b64encode(digest).decode("ascii")

    def verify_hub_gate_password(self, password: str) -> bool:
        try:
            salt = base64.b64decode(self.config.get("hub_gate_salt", ""), validate=True)
            expected = base64.b64decode(self.config.get("hub_gate_password_hash", ""), validate=True)
            if len(salt) != 16 or len(expected) != 32:
                return False
            actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 310_000)
            return hmac.compare_digest(actual, expected)
        except (ValueError, TypeError):
            return False

    @property
    def hub_admin_pin(self) -> str:
        return self.config.get("hub_admin_pin", "")

    @hub_admin_pin.setter
    def hub_admin_pin(self, val: str):
        self.config["hub_admin_pin"] = str(val).strip()

    # ---------------- backup ----------------
    @property
    def backup_enabled(self) -> bool:
        """Backup otomatis aktif atau tidak."""
        return bool(self.config.get("backup_enabled", True))

    @backup_enabled.setter
    def backup_enabled(self, val: bool):
        self.config["backup_enabled"] = bool(val)

    @property
    def backup_interval_hours(self) -> int:
        """Interval backup otomatis dalam jam."""
        val = int(self.config.get("backup_interval_hours", 24) or 24)
        return max(1, min(val, 720))

    @backup_interval_hours.setter
    def backup_interval_hours(self, val: int):
        self.config["backup_interval_hours"] = max(1, min(int(val), 720))

    @property
    def backup_retention(self) -> int:
        """Jumlah backup terbaru yang disimpan."""
        val = int(self.config.get("backup_retention", 10) or 10)
        return max(1, min(val, 100))

    @backup_retention.setter
    def backup_retention(self, val: int):
        self.config["backup_retention"] = max(1, min(int(val), 100))

    @property
    def backup_include_projects(self) -> bool:
        """Sertakan file proyek dalam backup."""
        return bool(self.config.get("backup_include_projects", False))

    @backup_include_projects.setter
    def backup_include_projects(self, val: bool):
        self.config["backup_include_projects"] = bool(val)

    @property
    def backup_auto_on_save(self) -> bool:
        """Backup otomatis setiap kali pengaturan/proyek disimpan."""
        return bool(self.config.get("backup_auto_on_save", True))

    @backup_auto_on_save.setter
    def backup_auto_on_save(self, val: bool):
        self.config["backup_auto_on_save"] = bool(val)

