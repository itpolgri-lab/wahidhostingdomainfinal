import os
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional


class _StaticHandler(SimpleHTTPRequestHandler):
    def __init__(self, request, client_address, server):
        super().__init__(request, client_address, server, directory=server.root_path)

    def log_message(self, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store, must-revalidate")
        super().end_headers()

    def do_GET(self):
        if self.server.spa_fallback and not self._path_exists():
            self.path = "/index.html"
        super().do_GET()

    def do_HEAD(self):
        if self.server.spa_fallback and not self._path_exists():
            self.path = "/index.html"
        super().do_HEAD()

    def _path_exists(self) -> bool:
        try:
            return os.path.exists(self.translate_path(self.path))
        except Exception:
            return False


class StaticServer:
    """Server statis kecil agar situs HTML punya port internal sendiri untuk tunnel publik."""

    def __init__(self, root_path: str, spa_fallback: bool = False):
        self.root_path = str(Path(root_path).resolve())
        self.spa_fallback = bool(spa_fallback)
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self.port = 0

    def start(self) -> int:
        server = ThreadingHTTPServer(("127.0.0.1", 0), _StaticHandler)
        server.root_path = self.root_path
        server.spa_fallback = self.spa_fallback
        self._server = server
        self.port = server.server_address[1]
        self._thread = threading.Thread(target=server.serve_forever, daemon=True)
        self._thread.start()
        return self.port

    def stop(self):
        server = self._server
        self._server = None
        self.port = 0
        if server is not None:
            try:
                server.shutdown()
            except Exception:
                pass
            try:
                server.server_close()
            except Exception:
                pass
