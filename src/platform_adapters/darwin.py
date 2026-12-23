"""
macOS (Darwin) Platform Adapter Module
Implements BasePlatformAdapter for macOS Monterey (macOS 12) and newer (Intel x86_64 & Apple Silicon ARM64).
Encapsulates POSIX file locking, macOS AppleScript activation, macOS open CLI,
and architecture-aware cloudflared resolver.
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


class DarwinPlatformAdapter(BasePlatformAdapter):
    """Concrete implementation for macOS Monterey (Darwin)."""

    @property
    def os_name(self) -> str:
        return "darwin"

    def get_app_data_dir(self, app_name: str = "WinHost") -> Path:
        base = Path.home() / "Library" / "Application Support" / app_name
        return base

    def open_folder(self, path: Path) -> bool:
        if not path.exists():
            path.mkdir(parents=True, exist_ok=True)
        try:
            res = subprocess.run(["open", str(path)], capture_output=True)
            return res.returncode == 0
        except Exception:
            return False

    def _get_machine_key(self) -> bytes:
        """Derives a stable machine-specific key for local credential obfuscation."""
        seed = platform.node() + os.getenv("USER", "darwin_user")
        try:
            out = subprocess.check_output(["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"], text=True)
            for line in out.splitlines():
                if "IOPlatformUUID" in line:
                    seed += line.split("=")[-1].strip().strip('"')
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
            # Obfuscation with machine key
            masked = bytes(b ^ key[i % len(key)] for i, b in enumerate(data))
            return "DARWIN:" + base64.b64encode(masked).decode("ascii")
        except Exception:
            return "B64:" + base64.b64encode(plain_text.encode("utf-8")).decode("ascii")

    def decrypt_secret(self, cipher_text: str) -> str:
        if not cipher_text:
            return ""
        if cipher_text.startswith("DARWIN:"):
            try:
                raw_b64 = cipher_text[7:]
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
        """Uses AppleScript to bring application window to front on macOS Monterey."""
        for title in target_titles:
            script = f'tell application "System Events" to set frontmost of (first process whose name contains "{title}") to true'
            try:
                res = subprocess.run(["osascript", "-e", script], capture_output=True, timeout=1.5)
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
        # macOS Monterey unblocks non-privileged ports (>1024) by default for listening sockets.
        return True, f"macOS Monterey mengizinkan koneksi port {port} secara otomatis di jaringan Wi-Fi lokal."

    def remove_firewall_rule(self, port: int, rule_name: Optional[str] = None) -> Tuple[bool, str]:
        return True, f"Firewall rule port {port} tidak diperlukan di macOS."

    def get_cloudflared_info(self) -> Dict[str, Any]:
        arch = platform.machine().lower()
        is_arm = "arm" in arch or "aarch64" in arch
        binary_arch = "darwin-arm64" if is_arm else "darwin-amd64"

        return {
            "binary_name": "cloudflared",
            "download_url": f"https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-{binary_arch}.tgz",
            "is_archive": True,
            "archive_type": "tgz",
        }

    def get_default_fonts(self) -> Dict[str, str]:
        return {
            "ui": "SF Pro Display",
            "code": "Menlo",
        }

    def get_subprocess_creation_flags(self) -> int:
        return 0

    def enable_high_dpi_awareness(self) -> None:
        # macOS Quartz / AppKit automatically handles Retina High-DPI scaling.
        pass
