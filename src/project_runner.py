import os
import json
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

try:
    import psutil
except Exception:
    psutil = None

from .static_server import StaticServer

IS_WIN = sys.platform == "win32"
CREATE_NO_WINDOW = 0x08000000 if IS_WIN else 0
CREATE_NEW_PROCESS_GROUP = 0x00000200 if IS_WIN else 0

PORT_PLACEHOLDER = "{port}"


def port_listening(port: int, host: str = "127.0.0.1", timeout: float = 0.35) -> bool:
    if not port:
        return False
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            return s.connect_ex((host, port)) == 0
    except OSError:
        return False


def _port_owned_by_project(port: int, root: str) -> bool:
    """True bila proses yang mendengarkan port berjalan dari folder proyek ini."""
    if psutil is None or not root:
        return False
    try:
        root_norm = os.path.normcase(os.path.abspath(root))
        for conn in psutil.net_connections(kind="inet"):
            if conn.laddr.port != port or conn.status != psutil.CONN_LISTEN or not conn.pid:
                continue
            try:
                cwd = os.path.normcase(os.path.abspath(psutil.Process(conn.pid).cwd()))
            except Exception:
                return False
            return cwd == root_norm or cwd.startswith(root_norm + os.sep)
    except Exception:
        pass
    return False


port_owned_by_project = _port_owned_by_project


def _read_text(path: Path, limit: int = 40000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:limit]
    except Exception:
        return ""


GO_ENV_PORT_RE = re.compile(r'(?:Getenv|LookupEnv)\s*\(\s*["\']PORT["\']', re.IGNORECASE)
GO_HARDCODED_PORT_RE = re.compile(
    r'(?:ListenAndServe(?:TLS)?\s*\([^)]*?'
    r'|\.Run\s*\(\s*["\']?'
    r'|Addr\s*:\s*["\'][^"\']*?)'
    r':(\d{2,5})',
    re.IGNORECASE,
)


def _go_port_info(root: Path) -> Tuple[int, bool]:
    """Kembalikan (port, membaca_env_PORT) dari sumber proyek Go."""
    files = []
    for path in root.rglob("*.go"):
        if "vendor" in path.parts or "node_modules" in path.parts:
            continue
        files.append(path)
        if len(files) >= 80:
            break

    env_aware = False
    hardcoded = 0
    for path in files:
        text = _read_text(path, 20000)
        if GO_ENV_PORT_RE.search(text):
            env_aware = True
        for match in GO_HARDCODED_PORT_RE.finditer(text):
            try:
                port = int(match.group(1))
            except (TypeError, ValueError):
                continue
            if 1 <= port <= 65535:
                hardcoded = hardcoded or port
    if env_aware:
        return 0, True
    return (hardcoded or 8080), False


class ProjectDetector:
    """Mendeteksi jenis proyek dan menyusun perintah untuk menjalankannya."""

    @staticmethod
    def detect(folder: str) -> Dict:
        root = Path(folder or "")
        result = {"kind": "static", "command": "", "port": 0, "note": ""}
        if not folder or not root.is_dir():
            result["note"] = "Folder proyek tidak ditemukan."
            return result

        # Laravel (wajib dicek sebelum Node karena punya package.json untuk asset)
        if (root / "artisan").exists() and (root / "composer.json").exists():
            vendor_ready = (root / "vendor" / "autoload.php").exists()
            note = "Laravel terdeteksi. Aplikasi dijalankan dengan php artisan serve."
            if not vendor_ready:
                note = "Laravel terdeteksi, tetapi folder vendor/ belum ada. Jalankan 'composer install' sekali."
            return {
                "kind": "laravel",
                "command": f"php artisan serve --host=127.0.0.1 --port {PORT_PLACEHOLDER}",
                "port": 8081,
                "note": note,
            }

        # PHP native / framework dengan public/index.php
        if (root / "index.php").exists():
            return {
                "kind": "php",
                "command": f"php -S 127.0.0.1:{PORT_PLACEHOLDER} -t .",
                "port": 8082,
                "note": "PHP native terdeteksi (document root = folder proyek).",
            }
        if (root / "public" / "index.php").exists():
            return {
                "kind": "php",
                "command": f"php -S 127.0.0.1:{PORT_PLACEHOLDER} -t public",
                "port": 8083,
                "note": "PHP framework terdeteksi (document root = public/).",
            }

        # Go
        if (root / "go.mod").exists():
            port, env_aware = _go_port_info(root)
            if env_aware:
                note = "Go terdeteksi. Aplikasi membaca env PORT, port internal dialokasikan otomatis."
            else:
                note = f"Go terdeteksi. Port {port} dibaca dari kode (http.ListenAndServe / Addr)."
            return {
                "kind": "go",
                "command": "go run .",
                "port": port,
                "note": note,
            }

        # Python - Django
        if (root / "manage.py").exists():
            return {
                "kind": "python",
                "command": f"python manage.py runserver 127.0.0.1:{PORT_PLACEHOLDER} --noreload",
                "port": 8000,
                "note": "Django terdeteksi (manage.py).",
            }

        # Python - entry file
        for entry in ("app.py", "main.py", "run.py", "wsgi.py", "server.py"):
            entry_path = root / entry
            if not entry_path.exists():
                continue
            text = _read_text(entry_path)
            module = entry[:-3]
            if "FastAPI(" in text:
                return {
                    "kind": "python",
                    "command": f"python -m uvicorn {module}:app --host 127.0.0.1 --port {PORT_PLACEHOLDER}",
                    "port": 8000,
                    "note": "FastAPI terdeteksi, dijalankan dengan uvicorn.",
                }
            if "Flask(" in text:
                return {
                    "kind": "python",
                    "command": f"python {entry}",
                    "port": 5000,
                    "note": "Flask terdeteksi. Pastikan app.run() memakai port 5000 atau sesuaikan port di samping.",
                }
            if "Django" in text or "django" in text:
                return {
                    "kind": "python",
                    "command": f"python {entry}",
                    "port": 8000,
                    "note": "Proyek Python terdeteksi.",
                }
            return {
                "kind": "python",
                "command": f"python {entry}",
                "port": 8000,
                "note": f"Entry point {entry} terdeteksi. Atur port aplikasi agar sama dengan port internal.",
            }

        # Node.js
        package_json = root / "package.json"
        if package_json.exists():
            note = ""
            data: Dict = {}
            scripts: Dict[str, str] = {}
            deps: Dict[str, str] = {}
            try:
                data = json.loads(package_json.read_text(encoding="utf-8", errors="replace"))
                scripts = data.get("scripts", {}) or {}
                deps = {**(data.get("dependencies") or {}), **(data.get("devDependencies") or {})}
            except Exception:
                note = "package.json tidak bisa dibaca."

            if (root / "node_modules").exists() is False:
                note = (note + " node_modules belum ada, jalankan npm install sekali di folder proyek.").strip()

            def pick(*names):
                for n in names:
                    if n in scripts:
                        return n
                return None

            if "vite" in deps or (root / "vite.config.js").exists() or (root / "vite.config.ts").exists():
                script = pick("dev", "start")
                if script is None:
                    return {"kind": "node", "command": "", "port": 5173, "note": (note + " Tidak ada script dev/start.").strip()}
                return {
                    "kind": "node",
                    "command": f"npm run {script} -- --host 127.0.0.1 --port {PORT_PLACEHOLDER}",
                    "port": 5173,
                    "note": (note + " Vite terdeteksi.").strip(),
                }
            if "next" in deps:
                script = pick("dev", "start")
                if script is None:
                    return {"kind": "node", "command": "", "port": 3000, "note": (note + " Tidak ada script dev/start.").strip()}
                return {
                    "kind": "node",
                    "command": f"npm run {script} -- -p {PORT_PLACEHOLDER}",
                    "port": 3000,
                    "note": (note + " Next.js terdeteksi.").strip(),
                }

            script = pick("start", "dev")
            if script is None:
                main = data.get("main") if isinstance(data, dict) else None
                if main:
                    return {
                        "kind": "node",
                        "command": f"node {main}",
                        "port": 3000,
                        "note": (note + " Menjalankan file main dari package.json. Port internal harus sama dengan PORT aplikasi.").strip(),
                    }
                return {"kind": "node", "command": "", "port": 3000, "note": (note + " Tidak ada script start/dev di package.json.").strip()}
            return {
                "kind": "node",
                "command": f"npm run {script}",
                "port": 3000,
                "note": (note + " Port internal harus sama dengan port yang dipakai aplikasi (env PORT diteruskan).").strip(),
            }

        if (root / "requirements.txt").exists() or (root / "pyproject.toml").exists():
            return {
                "kind": "python",
                "command": "",
                "port": 8000,
                "note": "Proyek Python terdeteksi, tetapi entry point belum jelas. Isi perintah start secara manual.",
            }

        # Static
        has_html = (root / "index.html").exists() or (root / "index.htm").exists()
        if has_html or any(root.glob("*.html")):
            return {
                "kind": "static",
                "command": "",
                "port": 0,
                "note": "Website statis terdeteksi, tidak perlu proses tambahan.",
            }

        return {
            "kind": "static",
            "command": "",
            "port": 0,
            "note": "Jenis proyek tidak dikenali. Pilih tipe dan perintah start secara manual.",
        }


def default_command(kind: str, root_path: str) -> str:
    """Perintah cadangan untuk proyek lama yang belum menyimpan command."""
    root = Path(root_path or "")
    if kind == "php":
        if (root / "public" / "index.php").exists():
            return f"php -S 127.0.0.1:{PORT_PLACEHOLDER} -t public"
        return f"php -S 127.0.0.1:{PORT_PLACEHOLDER} -t ."
    if kind == "laravel":
        return f"php artisan serve --host=127.0.0.1 --port {PORT_PLACEHOLDER}"
    if kind == "go":
        return "go run ."
    if kind in ("node", "python"):
        detected = ProjectDetector.detect(str(root))
        if detected.get("kind") == kind and detected.get("command"):
            return detected["command"]
    return ""


def build_command(site: Dict) -> Optional[str]:
    command = (site.get("command") or "").strip()
    if not command:
        command = default_command(site.get("kind", ""), site.get("root_path", ""))
    if not command:
        return None
    port = str(site.get("internal_port") or "")
    command = command.replace(PORT_PLACEHOLDER, port)
    if not getattr(sys, "frozen", False) and command.lower().startswith("python "):
        command = f'"{sys.executable}" ' + command[7:]
    return command


# Lokasi umum executable runtime (di luar PATH)
_COMMON_RUNTIME_PATHS = {
    "php": [
        r"C:\php\php.exe",
        r"C:\PHP\php.exe",
        r"C:\xampp\php\php.exe",
        r"C:\laragon\bin\php\php.exe",
        r"C:\php83\php.exe",
        r"C:\php82\php.exe",
        r"C:\php81\php.exe",
    ],
    "node": [
        r"C:\Program Files\nodejs\node.exe",
        r"C:\Program Files (x86)\nodejs\node.exe",
    ],
    "python": [
        r"C:\Python315\python.exe",
        r"C:\Python314\python.exe",
        r"C:\Python313\python.exe",
        r"C:\Python312\python.exe",
    ],
    "go": [
        r"C:\Program Files\Go\bin\go.exe",
        r"C:\Go\bin\go.exe",
    ],
}


def _find_executable(name: str) -> Optional[str]:
    """Cari executable: cek PATH dulu, lalu lokasi umum."""
    resolved = shutil.which(name)
    if resolved:
        return resolved
    for p in _COMMON_RUNTIME_PATHS.get(name.lower(), []):
        if Path(p).exists():
            return p
    # Cari di WinGet Packages
    winget_base = Path.home() / "AppData/Local/Microsoft/WinGet/Packages"
    if winget_base.exists():
        for pkg_dir in winget_base.glob(f"*{name}*"):
            exe = pkg_dir / f"{name}.exe"
            if exe.exists():
                return str(exe)
            # Cari recursive (kadang ada subfolder)
            for found in pkg_dir.rglob(f"{name}.exe"):
                return str(found)
    return None


def _executable_available(command: str) -> Tuple[bool, str]:
    first = command.strip().split()[0].strip('"')
    if Path(first).exists():
        return True, first
    resolved = _find_executable(first)
    return (resolved is not None), first


def _clear_stale_vite_hot(root: Path, log=None, name: str = "Proyek") -> bool:
    """Hapus public/hot yang menunjuk Vite dev mati agar Laravel memakai aset build."""
    hot = root / "public" / "hot"
    if not hot.exists():
        return False
    try:
        url = hot.read_text(encoding="utf-8", errors="replace").strip()
        parsed = urllib.parse.urlparse(url)
        dev_port = parsed.port or (443 if parsed.scheme == "https" else 5173)
    except Exception:
        url, dev_port = "", 5173
    if port_listening(dev_port):
        return False
    try:
        hot.unlink()
    except Exception:
        return False
    if log:
        log(name, f"Vite dev ({url or 'public/hot'}) tidak aktif. Penanda dihapus, memakai aset build.", "WARN")
    return True


class ProjectRunner:
    """Menjalankan dan menghentikan proses aplikasi per proyek."""

    def __init__(self, log_callback: Callable[[str, str, str], None], port_update_callback: Optional[Callable[[str, int], None]] = None):
        self.log = log_callback
        self.port_update_callback = port_update_callback
        self._procs: Dict[str, subprocess.Popen] = {}
        self._meta: Dict[str, Dict] = {}
        self._static_servers: Dict[str, StaticServer] = {}
        self._lock = threading.Lock()

    def _find_available_port(self, preferred: int = 8101, avoid=()) -> int:
        avoid_set = set(avoid or ())
        if preferred and (1024 <= preferred <= 65535):
            for candidate in range(preferred + 1, min(preferred + 100, 65535)):
                if candidate not in avoid_set and not port_listening(candidate):
                    return candidate
        for candidate in range(8101, 8999):
            if candidate not in avoid_set and not port_listening(candidate):
                return candidate
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(("127.0.0.1", 0))
                return s.getsockname()[1]
        except Exception:
            return 8199

    def is_running(self, site_id: str) -> bool:
        proc = self._procs.get(site_id)
        return proc is not None and proc.poll() is None

    def running_site_ids(self):
        return [sid for sid, proc in list(self._procs.items()) if proc.poll() is None]

    def start_static(self, site: Dict) -> Tuple[bool, int, str]:
        site_id = site.get("id")
        root = site.get("root_path") or ""
        if not Path(root).is_dir():
            return False, 0, f"Folder proyek tidak ditemukan: {root}"
        with self._lock:
            server = self._static_servers.get(site_id)
        if server is not None:
            return True, server.port, f"Server statis sudah berjalan di port {server.port}."
        server = StaticServer(root, bool(site.get("spa_fallback")))
        try:
            port = server.start()
        except Exception as e:
            return False, 0, f"Gagal menyalakan server statis: {e}"
        with self._lock:
            self._static_servers[site_id] = server
        self.log(site.get("name", "Proyek"), f"Server statis aktif di port {port}.", "SUCCESS")
        return True, port, f"Server statis aktif di port {port}."

    def static_port(self, site_id: str) -> int:
        server = self._static_servers.get(site_id)
        return server.port if server else 0

    def start(self, site: Dict, timeout: int = 45, reserved_ports=()) -> Tuple[bool, str]:
        site_id = site.get("id")
        kind = site.get("kind", "static")
        name = site.get("name", "Proyek")

        if kind == "static":
            return True, "Website statis dilayani langsung oleh gateway."
        if self.is_running(site_id):
            return True, "Proyek sudah berjalan."

        port = int(site.get("internal_port") or 0)
        root = site.get("root_path") or ""

        # Resolusi otomatis jika port bentrok dengan gateway atau port belum diset
        if kind not in ("static", "proxy"):
            conflict = False
            reason = ""
            if port in reserved_ports:
                conflict = True
                reason = f"bentrok dengan port gateway ({port})"
            elif not port:
                conflict = True
                reason = "belum diatur"
            elif port_listening(port) and not _port_owned_by_project(port, root):
                conflict = True
                reason = f"port {port} sedang dipakai aplikasi lain"

            if conflict:
                old_port = port
                port = self._find_available_port(preferred=old_port or 8101, avoid=reserved_ports)
                site["internal_port"] = port
                if self.port_update_callback:
                    try:
                        self.port_update_callback(site_id, port)
                    except Exception:
                        pass
                self.log(name, f"Port {old_port or 'internal'} {reason}. Otomatis beralih ke port {port}.", "WARN")

        if kind == "proxy":
            if port_listening(port):
                return True, f"Aplikasi eksternal terdeteksi di port {port}."
            return False, (
                f"Tidak ada aplikasi di port {port}. Nyalakan aplikasi Anda dulu "
                f"(atau ubah tipe proyek agar aplikasi dijalankan otomatis)."
            )

        root = site.get("root_path") or ""
        if not Path(root).is_dir():
            return False, f"Folder proyek tidak ditemukan: {root}"

        if kind == "laravel" and not (Path(root) / "vendor" / "autoload.php").exists():
            return False, (
                "Folder vendor/ Laravel belum ada. Jalankan 'composer install' sekali "
                "di folder proyek, lalu Start lagi."
            )

        if kind == "laravel":
            _clear_stale_vite_hot(Path(root), self.log, name)

        command = build_command(site)
        if not command:
            return False, "Perintah start tidak dikenali. Buka Edit lalu isi perintah start."

        available, executable = _executable_available(command)
        if not available:
            return False, f"'{executable}' tidak ditemukan di PATH. Instal runtime tersebut atau perbaiki perintah."

        # Ganti executable dengan path lengkap jika ditemukan di luar PATH
        resolved = _find_executable(executable)
        if resolved and resolved != executable:
            parts = command.split(None, 1)
            parts[0] = f'"{resolved}"'
            command = " ".join(parts)
            self.log(name, f"Runtime ditemukan: {resolved}", "DEBUG")

        if port_listening(port):
            if _port_owned_by_project(port, root):
                return True, f"Port {port} sudah aktif (aplikasi proyek ini)."
            old_port = port
            port = self._find_available_port(preferred=old_port + 1, avoid=reserved_ports)
            site["internal_port"] = port
            if self.port_update_callback:
                try:
                    self.port_update_callback(site_id, port)
                except Exception:
                    pass
            command = build_command(site)
            self.log(name, f"Port {old_port} bentrok dengan aplikasi lain. Otomatis dialihkan ke port {port}.", "WARN")

        env = os.environ.copy()
        env["PORT"] = str(port)
        env["HOST"] = "127.0.0.1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        env["BROWSER"] = "none"

        self.log(name, f"Menjalankan: {command}", "INFO")
        try:
            proc = subprocess.Popen(
                command,
                cwd=root,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=env,
                shell=True,
                creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
            )
        except Exception as e:
            return False, f"Gagal menjalankan proses: {e}"

        with self._lock:
            self._procs[site_id] = proc
            self._meta[site_id] = {"port": port, "root": os.path.normcase(os.path.abspath(root))}

        threading.Thread(
            target=self._stream_output,
            args=(site_id, name, proc),
            daemon=True,
        ).start()

        deadline = time.time() + timeout
        while time.time() < deadline:
            if proc.poll() is not None:
                with self._lock:
                    if self._procs.get(site_id) is proc:
                        self._procs.pop(site_id, None)
                        self._meta.pop(site_id, None)
                return False, "Proses berhenti saat start. Periksa log aplikasi di tab Aktivitas."
            if port_listening(port):
                return True, f"Berjalan di port {port}."
            time.sleep(0.5)

        self.stop(site_id)
        return False, (
            f"Aplikasi tidak membuka port {port} dalam {timeout} detik. "
            f"Pastikan port di aplikasi sama dengan port internal proyek."
        )

    def _stream_output(self, site_id: str, name: str, proc: subprocess.Popen):
        try:
            for line in iter(proc.stdout.readline, ""):
                if not line:
                    break
                clean = line.rstrip()
                if clean:
                    self.log(name, clean, "APP")
        except Exception:
            pass
        finally:
            try:
                proc.stdout.close()
            except Exception:
                pass

    def stop(self, site_id: str) -> bool:
        with self._lock:
            proc = self._procs.pop(site_id, None)
            meta = self._meta.pop(site_id, {}) or {}
            static_server = self._static_servers.pop(site_id, None)
        if static_server is not None:
            static_server.stop()
        if proc is None:
            return static_server is not None
        descendants = []
        if psutil is not None and proc.poll() is None:
            try:
                descendants = psutil.Process(proc.pid).children(recursive=True)
            except Exception:
                descendants = []
        try:
            if proc.poll() is None:
                if IS_WIN:
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                        capture_output=True,
                        creationflags=CREATE_NO_WINDOW,
                    )
                else:
                    proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            for child in descendants:
                try:
                    if child.is_running():
                        child.kill()
                except Exception:
                    pass
        except Exception:
            pass
        self._kill_port_owner(meta.get("port"), meta.get("root"))
        return True

    @staticmethod
    def _kill_port_owner(port, root):
        """Bersihkan sisa proses anak (mis. node hasil npm) yang masih memegang port proyek."""
        if not port or psutil is None:
            return
        try:
            connections = psutil.net_connections(kind="tcp")
        except Exception:
            return
        for conn in connections:
            if not conn.laddr or conn.laddr.port != port or conn.status != psutil.CONN_LISTEN or not conn.pid:
                continue
            try:
                owner = psutil.Process(conn.pid)
                if root and os.path.normcase(os.path.abspath(owner.cwd())) != root:
                    continue
                children = owner.children(recursive=True)
            except Exception:
                continue
            if IS_WIN:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(conn.pid)],
                    capture_output=True,
                    creationflags=CREATE_NO_WINDOW,
                )
            else:
                try:
                    owner.kill()
                except Exception:
                    pass
            for child in children:
                try:
                    if child.is_running():
                        child.kill()
                except Exception:
                    pass

    def stop_all(self):
        for site_id in list(self._procs.keys()) + list(self._static_servers.keys()):
            self.stop(site_id)
