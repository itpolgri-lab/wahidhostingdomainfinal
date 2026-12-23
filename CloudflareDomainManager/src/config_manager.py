"""Penyimpanan konfigurasi Cloudflare Domain Manager.

Token API disimpan terenkripsi memakai Windows DPAPI (terikat ke akun Windows
pengguna), sama seperti projek induk Wahid VPS WinHost. Lokasi file:

    %APPDATA%\\CFDomainManager\\config.json
"""

import base64
import ctypes
import json
import os
from ctypes import wintypes
from pathlib import Path


class DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_byte)),
    ]


def _encrypt_dpapi(plain_text: str) -> str:
    """Enkripsi teks memakai Windows DPAPI (terikat ke pengguna Windows ini)."""
    if not plain_text:
        return ""
    try:
        data_bytes = plain_text.encode("utf-8")
        data_in = DATA_BLOB()
        data_in.cbData = len(data_bytes)
        data_in.pbData = ctypes.cast(
            ctypes.create_string_buffer(data_bytes), ctypes.POINTER(ctypes.c_byte)
        )

        data_out = DATA_BLOB()
        crypt32 = ctypes.windll.crypt32
        if crypt32.CryptProtectData(
            ctypes.byref(data_in),
            "CFDomainManagerToken",
            None,
            None,
            None,
            0,
            ctypes.byref(data_out),
        ):
            encrypted_bytes = ctypes.string_at(data_out.pbData, data_out.cbData)
            ctypes.windll.kernel32.LocalFree(data_out.pbData)
            return "DPAPI:" + base64.b64encode(encrypted_bytes).decode("ascii")
    except Exception:
        pass
    # Fallback bila DPAPI tidak tersedia (mis. non-Windows)
    return "B64:" + base64.b64encode(plain_text.encode("utf-8")).decode("ascii")


def _decrypt_dpapi(cipher_text: str) -> str:
    """Dekripsi teks yang pernah dienkripsi dengan _encrypt_dpapi."""
    if not cipher_text:
        return ""
    if cipher_text.startswith("DPAPI:"):
        try:
            encrypted_bytes = base64.b64decode(cipher_text[6:])
            data_in = DATA_BLOB()
            data_in.cbData = len(encrypted_bytes)
            data_in.pbData = ctypes.cast(
                ctypes.create_string_buffer(encrypted_bytes), ctypes.POINTER(ctypes.c_byte)
            )

            data_out = DATA_BLOB()
            crypt32 = ctypes.windll.crypt32
            if crypt32.CryptUnprotectData(
                ctypes.byref(data_in),
                None,
                None,
                None,
                None,
                0,
                ctypes.byref(data_out),
            ):
                decrypted_bytes = ctypes.string_at(data_out.pbData, data_out.cbData)
                ctypes.windll.kernel32.LocalFree(data_out.pbData)
                return decrypted_bytes.decode("utf-8")
        except Exception:
            return ""
    elif cipher_text.startswith("B64:"):
        try:
            return base64.b64decode(cipher_text[4:]).decode("utf-8")
        except Exception:
            return ""
    return cipher_text


class ConfigManager:
    """Konfigurasi aplikasi (token terenkripsi + preferensi UI)."""

    DEFAULT_CONFIG = {
        "token_encrypted": "",
        "theme": "Dark",
        "last_zone_id": "",
        "r2_account_id": "",
        "r2_access_key_id": "",
        "r2_secret_encrypted": "",
    }

    def __init__(self):
        app_data = os.getenv("APPDATA")
        if app_data:
            self.config_dir = Path(app_data) / "CFDomainManager"
        else:
            self.config_dir = Path.home() / ".cf_domain_manager"

        self.config_file = self.config_dir / "config.json"
        self.config = dict(self.DEFAULT_CONFIG)
        self.load()

    def load(self):
        try:
            if self.config_file.exists():
                with open(self.config_file, "r", encoding="utf-8") as f:
                    saved = json.load(f)
                    if isinstance(saved, dict):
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
    def token(self) -> str:
        return _decrypt_dpapi(self.config.get("token_encrypted", ""))

    @token.setter
    def token(self, val: str):
        self.config["token_encrypted"] = _encrypt_dpapi((val or "").strip())

    @property
    def theme(self) -> str:
        return self.config.get("theme", "Dark")

    @theme.setter
    def theme(self, val: str):
        self.config["theme"] = val

    @property
    def last_zone_id(self) -> str:
        return self.config.get("last_zone_id", "")

    @last_zone_id.setter
    def last_zone_id(self, val: str):
        self.config["last_zone_id"] = str(val or "")

    # --------------------------------------------------------------- kredensial R2
    @property
    def r2_credentials(self) -> dict:
        """Kredensial S3 R2: {'account_id', 'access_key_id', 'secret'} (terenkripsi)."""
        return {
            "account_id": str(self.config.get("r2_account_id", "") or "").strip(),
            "access_key_id": _decrypt_dpapi(str(self.config.get("r2_access_key_id", "") or "")),
            "secret": _decrypt_dpapi(str(self.config.get("r2_secret_encrypted", "") or "")),
        }

    @r2_credentials.setter
    def r2_credentials(self, val: dict):
        val = val or {}
        self.config["r2_account_id"] = str(val.get("account_id", "") or "").strip()
        self.config["r2_access_key_id"] = _encrypt_dpapi(
            str(val.get("access_key_id", "") or "").strip()
        )
        self.config["r2_secret_encrypted"] = _encrypt_dpapi(
            str(val.get("secret", "") or "").strip()
        )

    @property
    def has_r2_credentials(self) -> bool:
        creds = self.r2_credentials
        return bool(creds["account_id"] and creds["access_key_id"] and creds["secret"])
