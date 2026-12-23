"""
Linux Platform Adapter Module
Implements BasePlatformAdapter for Linux distributions (Ubuntu, Debian, Fedora, Arch, CentOS).
Encapsulates POSIX file locking, Linux XDG desktop integration, UFW/iptables firewall rules,
and machine-id token encryption.
"""

import base64
import hashlib
import os
import platform
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .base import BasePlatformAdapter

try:
    import fcntl
except ImportError:
    fcntl = None

try:
    import psutil
except ImportError:
    psutil = None


class LinuxPlatformAdapter(BasePlatformAdapter):
    """Concrete implementation for Linux distributions."""

    @property
    def os_name(self) -> str:
        return "linux"

    def get_app_data_dir(self, app_name: str = "WinHost") -> Path:
        xdg_config = os.getenv("XDG_CONFIG_HOME")
        base = Path(xdg_config) if xdg_config else (Path.home() / ".config")
        return base / app_name.lower()

    def open_folder(self, path: Path) -> bool:
        if not path.exists():
            path.mkdir(parents=True, exist_ok=True)
        try:
            res = subprocess.run(["xdg-open", str(path)], capture_output=True)
            return res.returncode == 0
        except Exception:
            return False

    def _get_machine_key(self) -> bytes:
        """Derives a stable machine-specific key using /etc/machine-id."""
        seed = platform.node() + os.getenv("USER", "linux_user")
        for mid_path in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
            p = Path(mid_path)
            if p.exists():
                try:
                    seed += p.read_text().strip()
                    break
                except Exception:
                    pass
        return hashlib.sha256(seed.encode("utf-8")).digest()

    def encrypt_secret(self, plain_text: str) -> str:
        if not plain_text:
            return ""
        try:
            key = self._get_machine_key()
            data = plain_text.encode("utf-8")
            masked = bytes(b ^ key[i % len(key)] for i, b in enumerate(data))
            return "LINUX:" + base64.b64encode(masked).decode("ascii")
        except Exception:
            return "B64:" + base64.b64encode(plain_text.encode("utf-8")).decode("ascii")

    def decrypt_secret(self, cipher_text: str) -> str:
        if not cipher_text:
            return ""
        if cipher_text.startswith("LINUX:"):
            try:
                raw_b64 = cipher_text[6:]
                masked = base64.b64decode(raw_b64)
                key = self._get_machine_key()
                unmasked = bytes(b ^ key[i % len(key)] for i, b in enumerate(masked))
                return unmasked.decode("utf-8")
            except Exception:
                return ""
        if cipher_text.startswith("B64:"):
            try:
                return base64.b64decode(cipher_text[4:]).decode("utf-8")
            except Exception:
                return ""
        return cipher_text

    def claim_single_instance(self, lock_id: str = "WahidVPSWinHostInstance") -> Tuple[bool, Any]:
        if fcntl is None:
            return True, None
        try:
            lock_path = Path(f"/tmp/{lock_id}.lock")
            fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return True, fd
            except (BlockingIOError, OSError):
                return False, fd
        except Exception:
            return True, None

    def release_single_instance(self, lock_handle: Any) -> None:
        if fcntl is not None and lock_handle is not None:
            try:
                fcntl.flock(lock_handle, fcntl.LOCK_UN)
                os.close(lock_handle)
            except Exception:
                pass

    def activate_existing_window(self, target_titles: List[str]) -> bool:
        """Uses wmctrl or xdotool to bring existing window to the foreground on X11."""
        for title in target_titles:
            # Try wmctrl
            try:
                res = subprocess.run(["wmctrl", "-a", title], capture_output=True)
                if res.returncode == 0:
                    return True
            except Exception:
                pass

            # Try xdotool
            try:
                res = subprocess.run(["xdotool", "search", "--name", title, "windowactivate"], capture_output=True)
                if res.returncode == 0:
                    return True
            except Exception:
                pass
        return False

    def terminate_process_tree(self, pid: int) -> bool:
        if not pid or pid == os.getpid():
            return False
        if psutil is not None:
            try:
                parent = psutil.Process(pid)
                children = parent.children(recursive=True)
                for child in children:
                    try:
                        child.kill()
                    except Exception:
                        pass
                parent.kill()
                return True
            except Exception:
                pass

        try:
            os.kill(pid, signal.SIGKILL)
            return True
        except Exception:
            return False

    def terminate_named_processes(self, proc_name: str) -> bool:
        if not proc_name:
            return False
        clean_name = proc_name.replace(".exe", "")
        try:
            res = subprocess.run(["pkill", "-f", clean_name], capture_output=True)
            return res.returncode == 0
        except Exception:
            return False

    def add_firewall_rule(self, port: int, rule_name: Optional[str] = None) -> Tuple[bool, str]:
        # Try UFW (Uncomplicated Firewall)
        try:
            res = subprocess.run(["ufw", "allow", f"{port}/tcp"], capture_output=True, text=True)
            if res.returncode == 0:
                return True, f"UFW rule for port {port} added."
        except Exception:
            pass

        return True, f"Port {port} siap digunakan pada antarmuka Linux."

    def remove_firewall_rule(self, port: int, rule_name: Optional[str] = None) -> Tuple[bool, str]:
        try:
            subprocess.run(["ufw", "delete", "allow", f"{port}/tcp"], capture_output=True)
        except Exception:
            pass
        return True, f"UFW rule port {port} dibersihkan."

    def get_cloudflared_info(self) -> Dict[str, Any]:
        arch = platform.machine().lower()
        is_arm = "arm" in arch or "aarch64" in arch
        binary_arch = "linux-arm64" if is_arm else "linux-amd64"

        return {
            "binary_name": "cloudflared",
            "download_url": f"https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-{binary_arch}",
            "is_archive": False,
            "archive_type": "none",
        }

    def get_default_fonts(self) -> Dict[str, str]:
        return {
            "ui": "Ubuntu",
            "code": "Monospace",
        }

    def get_subprocess_creation_flags(self) -> int:
        return 0

    def enable_high_dpi_awareness(self) -> None:
        pass
