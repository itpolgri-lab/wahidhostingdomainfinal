import re
import subprocess
import sys
import threading
import time
from typing import Callable, Dict, Optional

QUICK_URL_RE = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")
CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
START_TIMEOUT = 45
MAX_RESTARTS = 3


class _Tunnel:
    def __init__(self, key: str, name: str, port: int):
        self.key = key
        self.name = name
        self.port = port
        self.process: Optional[subprocess.Popen] = None
        self.url: Optional[str] = None
        self.stopped = False
        self.started_at = time.time()
        self.last_error = ""
        self.restarts = 0


class PublicTunnelManager:
    """Satu Quick Tunnel terpisah untuk setiap proyek."""

    def __init__(
        self,
        cloudflared_resolver: Callable[[], Optional[str]],
        log_callback: Callable[[str, str, str], None],
        status_callback: Callable[[str, str, str, Optional[str]], None],
    ):
        self._resolve_cloudflared = cloudflared_resolver
        self._log = log_callback
        self._status = status_callback
        self._tunnels: Dict[str, _Tunnel] = {}
        self._lock = threading.Lock()

    def url_for(self, key: str) -> Optional[str]:
        tunnel = self._tunnels.get(key)
        return tunnel.url if tunnel else None

    def count_online(self) -> int:
        return sum(1 for t in list(self._tunnels.values()) if t.url)

    def start(self, key: str, name: str, port: int, mode: str = "quick") -> bool:
        if mode != "quick":
            return False
        self.stop(key, quiet=True)
        if not port:
            self._log(name, "Port internal belum siap, tunnel publik dilewati.", "WARN")
            return False

        exe = self._resolve_cloudflared()
        if not exe:
            self._log(name, "cloudflared tidak tersedia, tunnel publik gagal.", "ERROR")
            return False

        cmd = [
            str(exe),
            "tunnel",
            "--url", f"http://127.0.0.1:{port}",
            "--no-autoupdate",
        ]

        tunnel = _Tunnel(key, name, port)
        self._tunnels[key] = tunnel
        self._status(key, name, "connecting", None)
        self._log(name, "Menyambungkan URL publik (Quick Tunnel)...", "INFO")

        try:
            tunnel.process = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                encoding="utf-8",
                errors="replace",
                creationflags=CREATE_NO_WINDOW,
            )
        except Exception as e:
            self._log(name, f"Gagal memulai tunnel publik: {e}", "ERROR")
            self._status(key, name, "error", None)
            with self._lock:
                self._tunnels.pop(key, None)
            return False

        threading.Thread(target=self._read_stream, args=(tunnel,), daemon=True).start()
        threading.Thread(target=self._watchdog, args=(tunnel,), daemon=True).start()
        return True

    def _read_stream(self, tunnel: _Tunnel):
        proc = tunnel.process
        try:
            for line in iter(proc.stdout.readline, ""):
                if not line:
                    break
                clean = line.strip()
                if not clean:
                    continue
                match = QUICK_URL_RE.search(clean)
                if match and not tunnel.url:
                    tunnel.url = match.group(0)
                    elapsed = time.time() - tunnel.started_at
                    self._log(tunnel.name, f"URL publik aktif: {tunnel.url}  ({elapsed:.0f} dtk)", "SUCCESS")
                    self._status(tunnel.key, tunnel.name, "online", tunnel.url)
                    continue

                lowered = clean.lower()
                if any(word in lowered for word in ("failed", "error", "too many", "rate limit", "429")):
                    tunnel.last_error = clean[:200]
                    self._log(tunnel.name, clean, "ERROR")
                    if "too many" in lowered or "rate limit" in lowered or "429" in lowered:
                        self._log(
                            tunnel.name,
                            "TryCloudflare membatasi tunnel bersamaan. Kurangi proyek yang menyala "
                            "atau gunakan Custom Token (satu URL dengan /alias).",
                            "WARN",
                        )
                elif "warn" in lowered:
                    self._log(tunnel.name, clean, "WARN")
        except Exception:
            pass
        finally:
            try:
                proc.stdout.close()
            except Exception:
                pass
            try:
                if proc.poll() is None:
                    if sys.platform == "win32":
                        subprocess.run(
                            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                            capture_output=True,
                            creationflags=CREATE_NO_WINDOW,
                        )
                    else:
                        proc.kill()
            except Exception:
                pass
            if tunnel.stopped:
                return
            if tunnel.url:
                tunnel.url = None
                self._status(tunnel.key, tunnel.name, "offline", None)
                self._restart(tunnel)
            else:
                reason = f": {tunnel.last_error}" if tunnel.last_error else "."
                self._log(tunnel.name, f"Tunnel publik gagal tersambung{reason}", "ERROR")
                self._status(tunnel.key, tunnel.name, "error", None)
                with self._lock:
                    if self._tunnels.get(tunnel.key) is tunnel:
                        self._tunnels.pop(tunnel.key, None)

    def _restart(self, old: _Tunnel):
        if old.restarts >= MAX_RESTARTS:
            self._log(
                old.name,
                f"Tunnel publik berhenti dan sudah dicoba ulang {MAX_RESTARTS} kali. "
                "Periksa koneksi internet lalu Start Hosting ulang.",
                "ERROR",
            )
            self._status(old.key, old.name, "error", None)
            with self._lock:
                if self._tunnels.get(old.key) is old:
                    self._tunnels.pop(old.key, None)
            return
        restarts = old.restarts + 1
        self._log(old.name, f"Tunnel publik terputus, menyambung ulang ({restarts}/{MAX_RESTARTS})...", "WARN")
        time.sleep(2)
        with self._lock:
            if old.stopped or old.key not in self._tunnels:
                return
        if self.start(old.key, old.name, old.port, "quick"):
            current = self._tunnels.get(old.key)
            if current is not None:
                current.restarts = restarts

    def _watchdog(self, tunnel: _Tunnel):
        while time.time() - tunnel.started_at < START_TIMEOUT:
            time.sleep(1)
            if tunnel.url or tunnel.stopped:
                return
            if tunnel.process and tunnel.process.poll() is not None:
                return
        if tunnel.url or tunnel.stopped:
            return
        self._log(
            tunnel.name,
            f"Tidak mendapat URL publik dalam {START_TIMEOUT} detik. "
            "Periksa koneksi internet atau kurangi jumlah proyek yang menyala.",
            "ERROR",
        )
        self.stop(tunnel.key, quiet=True)
        self._status(tunnel.key, tunnel.name, "error", None)

    def stop(self, key: str, quiet: bool = False):
        with self._lock:
            tunnel = self._tunnels.pop(key, None)
        if tunnel is None:
            return
        tunnel.stopped = True
        proc = tunnel.process
        if proc is None:
            return
        try:
            if proc.poll() is None:
                if sys.platform == "win32":
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                        capture_output=True,
                        creationflags=CREATE_NO_WINDOW,
                    )
                else:
                    proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
        except Exception:
            pass
        if not quiet:
            self._log(tunnel.name, "Tunnel publik diputus.", "INFO")
        self._status(key, tunnel.name, "offline", None)

    def stop_all(self):
        for key in list(self._tunnels.keys()):
            self.stop(key, quiet=True)
