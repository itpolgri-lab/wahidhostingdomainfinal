"""
Windows Platform Adapter Module
Implements BasePlatformAdapter for Windows 10 (Build 19041+) and Windows 11.
Encapsulates Win32 APIs, DPAPI token cryptography, Windows Defender Firewall (netsh),
Win32 Mutex single-instance handling, and Windows shell integration.
"""

import base64
import ctypes
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .base import BasePlatformAdapter

if sys.platform == "win32":
    from ctypes import wintypes

    class _DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_byte)),
        ]
else:
    _DATA_BLOB = None


class WindowsPlatformAdapter(BasePlatformAdapter):
    """Concrete implementation for Windows OS."""

    @property
    def os_name(self) -> str:
        return "windows"

    def get_app_data_dir(self, app_name: str = "WinHost") -> Path:
        app_data = os.getenv("APPDATA")
        base = Path(app_data) if app_data else (Path.home() / "AppData" / "Roaming")
        return base / app_name

    def open_folder(self, path: Path) -> bool:
        if not path.exists():
            path.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(path))
            return True
        except Exception:
            return False

    def encrypt_secret(self, plain_text: str) -> str:
        if not plain_text:
            return ""
        if sys.platform != "win32":
            return "B64:" + base64.b64encode(plain_text.encode("utf-8")).decode("ascii")

        try:
            data_bytes = plain_text.encode("utf-8")
            data_in = _DATA_BLOB()
            data_in.cbData = len(data_bytes)
            data_in.pbData = ctypes.cast(
                ctypes.create_string_buffer(data_bytes), ctypes.POINTER(ctypes.c_byte)
            )

            data_out = _DATA_BLOB()
            crypt32 = ctypes.windll.crypt32
            if crypt32.CryptProtectData(
                ctypes.byref(data_in),
                "WinHostRelayToken",
                None,
                None,
                None,
                0,
                ctypes.byref(data_out),
            ):
                encrypted_bytes = ctypes.string_at(data_out.pbData, data_out.cbData)
                kernel32 = ctypes.windll.kernel32
                kernel32.LocalFree(data_out.pbData)
                return "DPAPI:" + base64.b64encode(encrypted_bytes).decode("ascii")
        except Exception:
            pass

        return "B64:" + base64.b64encode(plain_text.encode("utf-8")).decode("ascii")

    def decrypt_secret(self, cipher_text: str) -> str:
        if not cipher_text:
            return ""

        if cipher_text.startswith("DPAPI:") and sys.platform == "win32":
            try:
                raw_b64 = cipher_text[6:]
                encrypted_bytes = base64.b64decode(raw_b64)
                data_in = _DATA_BLOB()
                data_in.cbData = len(encrypted_bytes)
                data_in.pbData = ctypes.cast(
                    ctypes.create_string_buffer(encrypted_bytes),
                    ctypes.POINTER(ctypes.c_byte),
                )

                data_out = _DATA_BLOB()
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
                    kernel32 = ctypes.windll.kernel32
                    kernel32.LocalFree(data_out.pbData)
                    return decrypted_bytes.decode("utf-8")
            except Exception:
                return ""

        if cipher_text.startswith("B64:"):
            try:
                return base64.b64decode(cipher_text[4:]).decode("utf-8")
            except Exception:
                return ""

        return cipher_text

    def claim_single_instance(self, lock_id: str = "WahidVPSWinHostInstance") -> Tuple[bool, Any]:
        if sys.platform != "win32":
            return True, None
        try:
            mutex_name = f"Local\\{lock_id}"
            mutex_handle = ctypes.windll.kernel32.CreateMutexW(None, False, mutex_name)
            last_error = ctypes.windll.kernel32.GetLastError()
            is_primary = last_error != 183  # 183 = ERROR_ALREADY_EXISTS
            return is_primary, mutex_handle
        except Exception:
            return True, None

    def release_single_instance(self, lock_handle: Any) -> None:
        if sys.platform == "win32" and lock_handle:
            try:
                ctypes.windll.kernel32.CloseHandle(lock_handle)
            except Exception:
                pass

    def activate_existing_window(self, target_titles: List[str]) -> bool:
        if sys.platform != "win32":
            return False

        user32 = ctypes.windll.user32
        hwnd = 0

        # Try exact title matching first
        for title in target_titles:
            hwnd = user32.FindWindowW(None, title)
            if hwnd:
                break

        # Fallback to EnumWindows substring matching
        if not hwnd:
            found = []

            def enum_proc(h, _):
                length = user32.GetWindowTextLengthW(h)
                if length > 0:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(h, buf, length + 1)
                    for t in target_titles:
                        if t in buf.value:
                            found.append(h)
                            return False
                return True

            WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
            try:
                user32.EnumWindows(WNDENUMPROC(enum_proc), 0)
            except Exception:
                pass
            if found:
                hwnd = found[0]

        if hwnd:
            SW_RESTORE = 9
            user32.ShowWindowAsync(hwnd, SW_RESTORE)
            user32.SetForegroundWindow(hwnd)
            return True

        return False

    def terminate_process_tree(self, pid: int) -> bool:
        if not pid or pid == os.getpid():
            return False
        try:
            res = subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                capture_output=True,
                creationflags=0x08000000,
            )
            return res.returncode == 0
        except Exception:
            return False

    def terminate_named_processes(self, proc_name: str) -> bool:
        if not proc_name:
            return False
        target = proc_name if proc_name.lower().endswith(".exe") else f"{proc_name}.exe"
        try:
            res = subprocess.run(
                ["taskkill", "/F", "/IM", target],
                capture_output=True,
                creationflags=0x08000000,
            )
            return res.returncode == 0
        except Exception:
            return False

    def add_firewall_rule(self, port: int, rule_name: Optional[str] = None) -> Tuple[bool, str]:
        name = rule_name or f"WinHost_Relay_{port}"
        cmd = [
            "netsh", "advfirewall", "firewall", "add", "rule",
            f"name={name}",
            "dir=in",
            "action=allow",
            "protocol=TCP",
            f"localport={port}",
            "profile=any",
        ]
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                creationflags=0x08000000,
            )
            if result.returncode == 0:
                return True, f"Firewall rule '{name}' added successfully."
            err = result.stderr.strip() or result.stdout.strip()
            return False, f"Firewall error: {err}"
        except Exception as e:
            return False, f"Failed to execute netsh: {e}"

    def remove_firewall_rule(self, port: int, rule_name: Optional[str] = None) -> Tuple[bool, str]:
        name = rule_name or f"WinHost_Relay_{port}"
        cmd = [
            "netsh", "advfirewall", "firewall", "delete", "rule",
            f"name={name}",
        ]
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                creationflags=0x08000000,
            )
            return True, f"Firewall rule '{name}' processed (status: {result.returncode})."
        except Exception as e:
            return False, f"Failed to remove rule: {e}"

    def get_cloudflared_info(self) -> Dict[str, Any]:
        return {
            "binary_name": "cloudflared.exe",
            "download_url": "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe",
            "is_archive": False,
            "archive_type": "none",
        }

    def get_default_fonts(self) -> Dict[str, str]:
        return {
            "ui": "Segoe UI",
            "code": "Consolas",
        }

    def get_subprocess_creation_flags(self) -> int:
        CREATE_NO_WINDOW = 0x08000000
        CREATE_NEW_PROCESS_GROUP = 0x00000200
        return CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP

    def enable_high_dpi_awareness(self) -> None:
        if sys.platform == "win32":
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except Exception:
                try:
                    ctypes.windll.user32.SetProcessDPIAware()
                except Exception:
                    pass
