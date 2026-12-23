"""Linux subprocess lifecycle manager. Only terminates process groups it created."""
from __future__ import annotations

import os
import shlex
import signal
import socket
import subprocess
import threading
import time
import mimetypes
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable


def port_open(port: int, host: str = "127.0.0.1") -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=0.25):
            return True
    except (OSError, ValueError, TypeError):
        return False


class StaticOrigin:
    """Private, bounded-root origin server for a static project's public tunnel."""
    def __init__(self, root: Path):
        self.root = root.expanduser().resolve()
        self.server = None
        self.thread = None
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args): pass
            def do_GET(self): self.serve()
            def do_HEAD(self): self.serve()
            def do_POST(self): self.send_error(405)
            def do_PUT(self): self.send_error(405)
            def do_DELETE(self): self.send_error(405)
            def serve(self):
                raw = urllib.parse.urlsplit(self.path).path
                target = (outer.root / urllib.parse.unquote(raw).lstrip("/")).resolve()
                try:
                    if os.path.commonpath((str(outer.root), str(target))) != str(outer.root):
                        self.send_error(403); return
                except ValueError:
                    self.send_error(403); return
                if target.is_dir(): target = target / "index.html"
                if not target.is_file():
                    if self.server.spa_fallback: target = outer.root / "index.html"
                if not target.is_file(): self.send_error(404); return
                try:
                    length = target.stat().st_size
                    self.send_response(200)
                    self.send_header("Content-Type", mimetypes.guess_type(target.name)[0] or "application/octet-stream")
                    self.send_header("Content-Length", str(length))
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    if self.command == "GET":
                        with target.open("rb") as stream:
                            while chunk := stream.read(65536): self.wfile.write(chunk)
                except (OSError, BrokenPipeError):
                    pass

        class Server(ThreadingHTTPServer):
            daemon_threads = True
            allow_reuse_address = True

        self._server_type = Server
        self._handler_type = Handler

    def start(self, spa_fallback: bool = False) -> int:
        if self.server: return int(self.server.server_address[1])
        self.server = self._server_type(("127.0.0.1", 0), self._handler_type)
        self.server.spa_fallback = bool(spa_fallback)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True, name="zafran-static-origin")
        self.thread.start()
        return int(self.server.server_address[1])

    def stop(self):
        server, self.server = self.server, None
        if server:
            server.shutdown(); server.server_close()


class Runner:
    def __init__(self, log: Callable[[str, str], None] | None = None,
                 port_update: Callable[[str, int], None] | None = None):
        self.log = log or (lambda _name, _line: None)
        self.port_update = port_update
        self.processes: dict[str, subprocess.Popen] = {}
        self.static_origins: dict[str, StaticOrigin] = {}
        self._lock = threading.RLock()

    def running(self, project_id: str) -> bool:
        with self._lock:
            proc = self.processes.get(project_id)
            return proc is not None and proc.poll() is None

    def start(self, project: dict, timeout: float = 30, reserved_ports: tuple[int, ...] = ()) -> tuple[bool, str]:
        pid = str(project["id"])
        if self.running(pid):
            return True, "Proyek sudah berjalan."
        command_template = str(project.get("command", "")).strip()
        root = Path(project.get("root", "")).expanduser()
        if not root.is_dir():
            return False, f"Folder proyek tidak ditemukan: {root}"
        if project.get("kind") == "static":
            return True, "Proyek static dilayani oleh gateway."
        if project.get("kind") == "proxy":
            return (True, "Service eksternal aktif.") if port_open(project.get("port")) else (False, "Tidak ada service pada port proxy.")
        # Clean up an exited session leader's process group before restarting it.
        self.stop(pid)
        if not command_template:
            return False, "Perintah start belum diisi."
        port = int(project.get("port") or 0)
        if port and port_open(port):
            old_port = port
            port = self._find_free_port(port, reserved_ports)
            if not port:
                return False, f"Port {old_port} dipakai dan port alternatif tidak tersedia."
            project["port"] = port
            if self.port_update:
                self.port_update(pid, port)
            self.log(project.get("name", pid), f"Port {old_port} bentrok; dialihkan ke {port}. Aplikasi perlu memakai placeholder {{port}} atau environment PORT.")
        command = command_template.replace("{port}", str(port)).strip()
        try:
            args = shlex.split(command)
            if not args:
                return False, "Perintah start kosong."
            env = os.environ.copy()
            env.update({"PORT": str(project.get("port", "")), "HOST": "127.0.0.1", "PYTHONUNBUFFERED": "1"})
            proc = subprocess.Popen(args, cwd=root, env=env, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, errors="replace", start_new_session=True,
                                    bufsize=1)
        except (OSError, ValueError) as exc:
            return False, f"Tidak dapat menjalankan command: {exc}"
        with self._lock:
            self.processes[pid] = proc
        threading.Thread(target=self._read_output, args=(pid, project.get("name", pid), proc), daemon=True).start()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                return False, f"Proses berhenti dengan kode {proc.returncode}; periksa log."
            if port and port_open(port):
                return True, f"Berjalan pada port {port}."
            time.sleep(0.2)
        self.stop(pid)
        return False, f"Tidak ada listener pada port {port} setelah {timeout:g} detik."

    @staticmethod
    def _find_free_port(preferred: int, reserved: tuple[int, ...] = ()) -> int:
        excluded = {int(p) for p in reserved if p}
        candidates = list(range(max(1024, preferred + 1), min(preferred + 101, 65536)))
        candidates.extend(range(8101, 9000))
        seen = set()
        for candidate in candidates:
            if candidate in seen or candidate in excluded: continue
            seen.add(candidate)
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                    sock.bind(("127.0.0.1", candidate))
                return candidate
            except OSError:
                continue
        for _ in range(20):
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                    sock.bind(("127.0.0.1", 0))
                    candidate = int(sock.getsockname()[1])
                if candidate not in excluded:
                    return candidate
            except OSError:
                break
        return 0

    def start_static_origin(self, project: dict) -> tuple[bool, int | None, str]:
        pid = str(project["id"])
        root = Path(project.get("root", "")).expanduser()
        if not root.is_dir(): return False, None, f"Folder static tidak ditemukan: {root}"
        try:
            with self._lock:
                origin = self.static_origins.get(pid)
                if origin is None:
                    origin = StaticOrigin(root)
                    self.static_origins[pid] = origin
            return True, origin.start(bool(project.get("spa"))), "Origin static siap untuk tunnel."
        except OSError as exc:
            return False, None, f"Static origin gagal dijalankan: {exc}"

    def static_port(self, project_id: str) -> int | None:
        with self._lock:
            origin = self.static_origins.get(str(project_id))
            return int(origin.server.server_address[1]) if origin and origin.server else None

    def _read_output(self, pid: str, name: str, proc: subprocess.Popen) -> None:
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                self.log(name, line.rstrip()[:2000])
        except (OSError, UnicodeError):
            pass

    def stop(self, project_id: str) -> bool:
        with self._lock:
            proc = self.processes.pop(str(project_id), None)
            origin = self.static_origins.pop(str(project_id), None)
        if origin:
            origin.stop()
        if proc is None:
            return origin is not None
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            return True
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                os.killpg(proc.pid, 0)
                time.sleep(0.1)
            except ProcessLookupError:
                break
        else:
            try: os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError: pass
        try: proc.wait(timeout=1)
        except (subprocess.TimeoutExpired, OSError): pass
        return True

    def stop_all(self) -> None:
        with self._lock:
            ids = list(set(self.processes) | set(self.static_origins))
        for pid in ids:
            self.stop(pid)
