"""Optional Quick Tunnel integration; owns and stops only its own child process."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import tempfile
import time
from pathlib import Path
from collections.abc import Callable

URL_RE = re.compile(r"https://[a-zA-Z0-9.-]+\.trycloudflare\.com")


class QuickTunnel:
    def __init__(self, callback: Callable[[str], None] | None = None):
        self.callback = callback or (lambda _line: None)
        self.process: subprocess.Popen | None = None
        self.url: str | None = None
        self._token_file: str | None = None
        self.mode: str | None = None

    def start(self, port: int, mode: str = "quick", token: str = "") -> tuple[bool, str]:
        if self.process and self.process.poll() is None:
            if self.mode != mode:
                return False, "Tunnel dengan mode lain sedang berjalan. Hentikan tunnel sebelum mengganti mode."
            return True, self.url or "Tunnel sedang menghubungkan."
        binary = shutil.which("cloudflared")
        if not binary:
            return False, "cloudflared tidak ditemukan di PATH. Pasang dari sumber resmi Cloudflare."
        token_file = None
        if mode == "named":
            if not token.strip():
                return False, "Token tunnel bernama harus diisi."
            fd, token_file = tempfile.mkstemp(prefix="zafran-tunnel-token-")
            try:
                os.fchmod(fd, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as stream:
                    stream.write(token.strip())
                    stream.flush()
                    os.fsync(stream.fileno())
            except Exception:
                try: os.close(fd)
                except OSError: pass
                Path(token_file).unlink(missing_ok=True)
                raise
            command = [binary, "tunnel", "run", "--token-file", token_file, "--no-autoupdate"]
        elif mode == "quick":
            command = [binary, "tunnel", "--url", f"http://127.0.0.1:{port}", "--no-autoupdate"]
        else:
            return False, f"Mode tunnel tidak dikenal: {mode}"
        try:
            proc = subprocess.Popen(command,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                    start_new_session=True, env={**os.environ, "NO_COLOR": "1"})
            self.process = proc
            self.mode = mode
            self._token_file = token_file
            threading.Thread(target=self._read, args=(proc, token_file), daemon=True).start()
            threading.Thread(target=self._watchdog, args=(proc,), daemon=True).start()
            return True, "Tunnel sedang menghubungkan."
        except OSError as exc:
            if token_file:
                Path(token_file).unlink(missing_ok=True)
            return False, str(exc)

    def _read(self, proc, token_file):
        if proc.stdout is None:
            return
        try:
            for line in proc.stdout:
                match = URL_RE.search(line)
                if match:
                    self.url = match.group(0)
                self.callback(line.rstrip())
        finally:
            if token_file:
                Path(token_file).unlink(missing_ok=True)
                if self._token_file == token_file:
                    self._token_file = None
            if proc.poll() is not None:
                self.url = None
                self.callback("Proses tunnel berhenti.")

    def _watchdog(self, proc):
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            if self.process is not proc or proc.poll() is not None or self.url:
                return
            time.sleep(1)
        if self.process is proc and not self.url and proc.poll() is None:
            self.callback("Tunnel belum mendapat URL setelah 45 detik; proses dihentikan.")
            self.stop()

    def stop(self):
        proc, self.process = self.process, None
        self.url = None
        self.mode = None
        if not proc or proc.poll() is not None:
            return
        try:
            os.killpg(proc.pid, 15)
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, 9)
            except ProcessLookupError:
                pass
        except ProcessLookupError:
            pass
        finally:
            if self._token_file:
                Path(self._token_file).unlink(missing_ok=True)
                self._token_file = None
