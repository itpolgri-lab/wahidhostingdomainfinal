import os
import sys
import re
import time
import shutil
import requests
import subprocess
import threading
from pathlib import Path
from typing import Optional, Callable

from .paths import app_dir, bundle_dir

class TunnelManager:
    DOWNLOAD_URL = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"

    def __init__(self, log_callback: Optional[Callable[[str, str], None]] = None, status_callback: Optional[Callable[[str, Optional[str]], None]] = None):
        self.log_callback = log_callback
        self.status_callback = status_callback
        self.process: Optional[subprocess.Popen] = None
        self._is_running = False
        self._reader_thread: Optional[threading.Thread] = None
        self.public_url: Optional[str] = None
        self.mode: str = "quick" # "quick", "named", "local"

        app_data = os.getenv("APPDATA")
        self.bin_dir = Path(app_data) / "WinHost" / "bin" if app_data else Path.home() / ".winhost" / "bin"
        self.exe_path = self.find_cloudflared()

    def log(self, message: str, level: str = "INFO"):
        if self.log_callback:
            self.log_callback(message, level)
        else:
            print(f"[{level}] {message}")

    def update_status(self, status: str, url: Optional[str] = None):
        if url:
            self.public_url = url
        if self.status_callback:
            self.status_callback(status, self.public_url)

    def find_cloudflared(self) -> Optional[Path]:
        for base in (app_dir(), bundle_dir()):
            local_bin = base / "bin" / "cloudflared.exe"
            if local_bin.exists():
                return local_bin

        appdata_bin = self.bin_dir / "cloudflared.exe"
        if appdata_bin.exists():
            return appdata_bin

        path_binary = shutil.which("cloudflared")
        if path_binary:
            return Path(path_binary)

        return None

    def ensure_cloudflared(self) -> Path:
        found = self.find_cloudflared()
        if found and found.exists():
            self.exe_path = found
            return found

        self.bin_dir.mkdir(parents=True, exist_ok=True)
        target = self.bin_dir / "cloudflared.exe"

        self.log("Mengunduh biner cloudflared resmi untuk Windows...", "INFO")
        self.update_status("Downloading...")

        response = requests.get(self.DOWNLOAD_URL, stream=True, timeout=30)
        response.raise_for_status()

        temp_target = self.bin_dir / "cloudflared.exe.tmp"
        with open(temp_target, "wb") as f:
            for chunk in response.iter_content(chunk_size=64 * 1024):
                if chunk:
                    f.write(chunk)

        if temp_target.exists():
            if target.exists():
                target.unlink()
            temp_target.rename(target)

        self.exe_path = target
        self.log(f"Biner cloudflared siap di {target}", "SUCCESS")
        return target

    def is_running(self) -> bool:
        return self._is_running and self.process is not None and self.process.poll() is None

    def start_quick_tunnel(self, port: int) -> bool:
        """
        100% FREE Quick Tunnel (TryCloudflare)
        No login, No token, No credit card needed!
        """
        self.mode = "quick"
        exe = self.find_cloudflared() or self.ensure_cloudflared()

        self.log("Memulai 100% Free Quick Tunnel (TryCloudflare - Tanpa Token/Akun)...", "INFO")
        self.update_status("Connecting...")

        creation_flags = 0x08000000 if sys.platform == "win32" else 0
        cmd = [
            str(exe),
            "tunnel",
            "--url", f"http://127.0.0.1:{port}",
            "--no-autoupdate",
        ]

        try:
            self.process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                encoding="utf-8",
                errors="replace",
                creationflags=creation_flags
            )
            self._is_running = True
            self._reader_thread = threading.Thread(target=self._stream_reader_quick, daemon=True)
            self._reader_thread.start()
            return True
        except Exception as e:
            self.log(f"Gagal memulai Quick Tunnel: {e}", "ERROR")
            self.update_status("Error")
            return False

    def start_named_tunnel(self, token: str) -> bool:
        """Custom Token Named Tunnel (Cloudflare Zero Trust)"""
        self.mode = "named"
        if not token or not token.strip():
            self.log("Error: Token Cloudflare tidak boleh kosong untuk Named Tunnel.", "ERROR")
            return False

        exe = self.find_cloudflared() or self.ensure_cloudflared()
        self.log("Memulai Cloudflare Named Tunnel dengan Token Kustom...", "INFO")
        self.update_status("Connecting...")

        creation_flags = 0x08000000 if sys.platform == "win32" else 0
        cmd = [str(exe), "tunnel", "run", "--token", token.strip()]

        try:
            self.process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                encoding="utf-8",
                errors="replace",
                creationflags=creation_flags
            )
            self._is_running = True
            self._reader_thread = threading.Thread(target=self._stream_reader_named, daemon=True)
            self._reader_thread.start()
            return True
        except Exception as e:
            self.log(f"Gagal memulai Named Tunnel: {e}", "ERROR")
            self.update_status("Error")
            return False

    def _stream_reader_quick(self):
        url_found = False
        try:
            for line in iter(self.process.stdout.readline, ''):
                if not line:
                    break
                clean = line.strip()
                if not clean:
                    continue

                # Search for https://*.trycloudflare.com
                match = re.search(r'https://[a-zA-Z0-9-]+\.trycloudflare\.com', clean)
                if match and not url_found:
                    found_url = match.group(0)
                    url_found = True
                    self.public_url = found_url
                    self.log(f"🎉 URL PUBLIK GRATIS AKTIF: {found_url}", "SUCCESS")
                    self.update_status("Online", found_url)

                level = "INFO"
                if "429" in clean or "Too Many Requests" in clean or "rate limit" in clean.lower():
                    level = "WARN"
                    self.log("Cloudflare membatasi permintaan tunnel cepat (Rate Limit 429). Mohon tunggu sejenak atau gunakan token Cloudflare.", "WARN")
                elif "err" in clean.lower():
                    level = "ERROR"
                elif "warn" in clean.lower():
                    level = "WARN"

                self.log(clean, level)
        except Exception as e:
            self.log(f"Stream error: {e}", "DEBUG")
        finally:
            self._is_running = False
            if not url_found:
                self.update_status("Error")
            else:
                self.update_status("Offline")

    def _stream_reader_named(self):
        try:
            for line in iter(self.process.stdout.readline, ''):
                if not line:
                    break
                clean = line.strip()
                if not clean:
                    continue

                level = "INFO"
                if "err" in clean.lower():
                    level = "ERROR"
                elif "warn" in clean.lower():
                    level = "WARN"
                elif "registered tunnel connection" in clean.lower() or "connindex" in clean.lower():
                    level = "SUCCESS"
                    self.update_status("Online")

                self.log(clean, level)
        except Exception:
            pass
        finally:
            self._is_running = False
            self.update_status("Offline")

    def stop_tunnel(self):
        if not self.process:
            self._is_running = False
            self.update_status("Offline")
            return

        self.log("Memutuskan sambungan tunnel publik...", "INFO")
        try:
            if sys.platform == "win32":
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(self.process.pid)],
                    capture_output=True,
                    creationflags=0x08000000,
                )
            else:
                self.process.terminate()
                try:
                    self.process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.process.kill()
        except Exception:
            pass
        finally:
            self.process = None
            self._is_running = False
            self.public_url = None
            self.update_status("Offline")
