"""Small threaded HTTP gateway for local static sites and HTTP projects."""
from __future__ import annotations

import http.client
import html
import json
import mimetypes
import os
import re
import select
import socket
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 64

    def __init__(self, *args, **kwargs):
        self._slots = threading.BoundedSemaphore(64)
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            try:
                request.sendall(b"HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


class Gateway:
    def __init__(self, projects: Callable[[], list[dict]], port: int = 8000, lan: bool = False, log=None, reserved_ports=()):
        self.projects = projects
        self.port = int(port)
        self.host = "0.0.0.0" if lan else "127.0.0.1"
        self.log = log or (lambda _msg: None)
        self.reserved_ports = {int(p) for p in reserved_ports if p}
        self.server = None
        self.thread = None

    @property
    def running(self) -> bool:
        return self.server is not None

    def start(self) -> tuple[bool, str]:
        if self.running:
            return True, "Gateway sudah berjalan."
        owner = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt, *args):
                owner.log(fmt % args)

            def do_GET(self): self.dispatch()
            def do_HEAD(self): self.dispatch()
            def do_POST(self): self.dispatch()
            def do_PUT(self): self.dispatch()
            def do_PATCH(self): self.dispatch()
            def do_DELETE(self): self.dispatch()
            def do_OPTIONS(self): self.dispatch()

            def dispatch(self):
                parsed = urllib.parse.urlsplit(self.path)
                path = urllib.parse.unquote(parsed.path)
                if path == "/__zafran/api/status":
                    self.status_api()
                    return
                host = (self.headers.get("Host", "").split(":", 1)[0]).lower()
                projects = [p for p in owner.projects() if p.get("enabled", True)]
                project, upstream_path = None, path
                route_mode = "none"
                for item in projects:
                    hosts = [h.strip().lower() for h in str(item.get("domain", "")).replace(";", ",").split(",") if h.strip()]
                    if host and any(host == configured or host == f"www.{configured}" for configured in hosts):
                        project, route_mode = item, "domain"
                        break
                if project is None:
                    alias_candidates = sorted((p for p in projects if p.get("alias")), key=lambda p: len(p["alias"]), reverse=True)
                    for item in alias_candidates:
                        alias = "/" + str(item["alias"]).strip("/")
                        if path == alias or path.startswith(alias + "/"):
                            project, route_mode = item, "alias"
                            upstream_path = path[len(alias):] or "/"
                            break
                if project is None:
                    referer = urllib.parse.urlsplit(self.headers.get("Referer", ""))
                    referer_host = (referer.hostname or "").lower()
                    first = next((part for part in referer.path.strip("/").split("/") if part), "").lower()
                    if not referer_host or referer_host == host:
                        for item in projects:
                            if first and first == str(item.get("alias", "")).strip("/").lower():
                                project, route_mode = item, "referer"
                                break
                if project is None:
                    project = next((p for p in projects if p.get("default")), None)
                    if project: route_mode = "default"
                if project is None:
                    if path == "/":
                        self.hub(projects)
                        return
                    self.reply(404, b"Tidak ada proyek yang cocok.\n", "text/plain; charset=utf-8")
                    return
                if project.get("kind") == "static":
                    self.static(project, upstream_path)
                elif "websocket" in (self.headers.get("Upgrade", "") or "").lower():
                    self.websocket(project, upstream_path, parsed.query)
                else:
                    self.proxy(project, upstream_path, parsed.query, route_mode)

            def reply(self, status, body, content_type="text/plain; charset=utf-8", extra=()):
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("X-Content-Type-Options", "nosniff")
                for key, value in extra:
                    self.send_header(key, value)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def status_api(self):
                projects = [p for p in owner.projects() if p.get("enabled", True)]
                items = []
                for item in projects:
                    kind = str(item.get("kind", "unknown"))
                    try:
                        port = int(item.get("port") or 0)
                        if kind == "static":
                            active = True
                        elif 1 <= port <= 65535:
                            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                                active = True
                        else:
                            active = False
                    except (OSError, ValueError, TypeError):
                        try: port = int(item.get("port") or 0)
                        except (ValueError, TypeError): port = 0
                        active = False
                    items.append({"name": str(item.get("name", "Proyek")), "kind": kind,
                                  "status": "running" if active else "stopped"})
                body = json.dumps({"gateway": "running", "projects": items}, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                if self.command != "HEAD": self.wfile.write(body)

            def static(self, project, path):
                if self.command not in ("GET", "HEAD"):
                    self.reply(405, b"Method Not Allowed", extra=(("Allow", "GET, HEAD"),))
                    return
                root = Path(project.get("root", "")).expanduser().resolve()
                target = (root / path.lstrip("/")).resolve()
                try:
                    if os.path.commonpath((str(root), str(target))) != str(root):
                        self.reply(403, b"Forbidden")
                        return
                except ValueError:
                    self.reply(403, b"Forbidden")
                    return
                if target.is_dir():
                    target = target / "index.html"
                if not target.is_file() and project.get("spa"):
                    target = root / "index.html"
                if not target.is_file():
                    self.reply(404, b"Not Found")
                    return
                try:
                    size = target.stat().st_size
                    self.send_response(200)
                    self.send_header("Content-Type", mimetypes.guess_type(target.name)[0] or "application/octet-stream")
                    self.send_header("Content-Length", str(size))
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    if self.command != "HEAD":
                        with target.open("rb") as src:
                            while chunk := src.read(65536):
                                self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass

            def proxy(self, project, path, query, route_mode="none"):
                try:
                    port = int(project.get("port", 0))
                    if not 1 <= port <= 65535:
                        raise ValueError("Port tidak valid")
                    if self.headers.get("Transfer-Encoding"):
                        self.close_connection = True
                        self.reply(501, b"Transfer-Encoding chunked belum didukung oleh gateway.")
                        return
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
                    length = int(self.headers.get("Content-Length", "0") or 0)
                    if length > 16 * 1024 * 1024:
                        self.reply(413, b"Request terlalu besar")
                        return
                    body = self.rfile.read(length) if length else None
                    connection_tokens = {token.strip().lower() for token in self.headers.get("Connection", "").split(",") if token.strip()}
                    hop_headers = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers", "transfer-encoding", "upgrade"} | connection_tokens
                    headers = {k: v for k, v in self.headers.items() if k.lower() not in hop_headers | {"host"}}
                    headers["Host"] = f"127.0.0.1:{port}"
                    headers["X-Forwarded-Host"] = self.headers.get("Host", "")[:255]
                    headers["X-Forwarded-For"] = self.client_address[0]
                    if route_mode == "alias" and project.get("alias"):
                        headers["X-Forwarded-Prefix"] = "/" + str(project["alias"]).strip("/")
                    conn.request(self.command, path + (("?" + query) if query else ""), body=body, headers=headers)
                    response = conn.getresponse()
                    self.send_response(response.status, response.reason)
                    for key, value in response.getheaders():
                        if key.lower() not in ("connection", "transfer-encoding", "server", "date"):
                            if key.lower() == "location":
                                value = self.rewrite_location(value, project, port, route_mode)
                            elif key.lower() == "set-cookie" and route_mode == "alias":
                                alias = str(project.get("alias", "")).strip("/")
                                if alias:
                                    value = re.sub(r"(?i)(;\s*path=)/(?=;|$)", rf"\1/{alias}/", value)
                            self.send_header(key, value)
                    if not response.getheader("Content-Length"):
                        self.send_header("Connection", "close")
                        self.close_connection = True
                    self.end_headers()
                    if self.command != "HEAD":
                        while chunk := response.read(65536):
                            self.wfile.write(chunk)
                    conn.close()
                except (OSError, ValueError, http.client.HTTPException) as exc:
                    payload = f"Upstream tidak tersedia: {exc}".encode()
                    try:
                        self.reply(502, payload)
                    except OSError:
                        pass

            def websocket(self, project, path, query):
                backend = None
                try:
                    port = int(project.get("port", 0))
                    backend = socket.create_connection(("127.0.0.1", port), timeout=10)
                    backend.settimeout(None)
                    target = path + (("?" + query) if query else "")
                    headers = {k: v for k, v in self.headers.items() if k.lower() != "host"}
                    headers["Host"] = f"127.0.0.1:{port}"
                    headers["X-Forwarded-For"] = self.client_address[0]
                    request = f"{self.command} {target} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers.items()) + "\r\n"
                    backend.sendall(request.encode("latin-1", errors="replace"))
                    self.connection.settimeout(None)
                    first = backend.recv(65536)
                    if not first:
                        backend.close(); return
                    self.connection.sendall(first)
                    if not first.startswith(b"HTTP/1.1 101") and not first.startswith(b"HTTP/1.0 101"):
                        self.close_connection = True
                        backend.close(); return
                    self.close_connection = True
                    sockets = (self.connection, backend)
                    while True:
                        readable, _, _ = select.select(sockets, [], [], 300)
                        if not readable: break
                        for source in readable:
                            data = source.recv(65536)
                            if not data: return
                            target_socket = backend if source is self.connection else self.connection
                            target_socket.sendall(data)
                except (OSError, ValueError, http.client.HTTPException):
                    pass
                finally:
                    if backend is not None:
                        try: backend.close()
                        except OSError: pass

            def rewrite_location(self, location, project, port, route_mode):
                if not location: return location
                requested_host = self.headers.get("Host", "localhost")
                scheme = "https" if self.headers.get("X-Forwarded-Proto", "").lower() == "https" else "http"
                for prefix in (f"http://127.0.0.1:{port}", f"http://localhost:{port}", "http://127.0.0.1", "http://localhost"):
                    if location.startswith(prefix):
                        location = location[len(prefix):]
                        break
                if route_mode in ("alias", "referer"):
                    alias = str(project.get("alias", "")).strip("/")
                    if alias and location.startswith("/") and location != f"/{alias}" and not location.startswith(f"/{alias}/"):
                        location = f"/{alias}" + location
                if location.startswith("/"):
                    location = f"{scheme}://{requested_host}{location}"
                return location

            def hub(self, projects):
                cards = []
                for item in projects:
                    name = html.escape(str(item.get("name", "Proyek")))
                    alias = str(item.get("alias", "")).strip("/")
                    if alias:
                        href = "/" + urllib.parse.quote(alias) + "/"
                    elif item.get("domain"):
                        domain = str(item["domain"]).split(",", 1)[0].strip()
                        href = "https://" + urllib.parse.quote(domain, safe=".-")
                    else:
                        href = "#"
                    cards.append(f'<li><a href="{html.escape(href, quote=True)}">{name}</a></li>')
                listing = "".join(cards) or "<li>Belum ada proyek aktif.</li>"
                page = ("<!doctype html><html lang=\"id\"><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width\">"
                        "<title>Zafran VPS</title><style>body{font:16px Ubuntu,system-ui;background:#0b1220;color:#e8eef9;max-width:760px;margin:8vh auto;padding:24px}"
                        "main{background:#131e33;border:1px solid #283954;border-radius:18px;padding:28px}a{color:#7db4ff}li{margin:14px 0}</style>"
                        "<main><small>ZAFRAN VPS</small><h1>Proyek yang tersedia</h1><ul>" + listing + "</ul></main></html>")
                body = page.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline';")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                if self.command != "HEAD": self.wfile.write(body)

        requested_port = self.port
        candidates = [requested_port] + [p for p in range(requested_port + 1, min(requested_port + 31, 65536))]
        candidates.extend(p for p in (8000, 8080, 8001, 8888, 8088, 8090) if p not in candidates)
        server = None
        last_error = None
        for candidate in candidates:
            if candidate in self.reserved_ports:
                last_error = OSError(f"Port {candidate} dialokasikan untuk proyek")
                continue
            try:
                server = _Server((self.host, candidate), Handler)
                self.port = int(server.server_address[1])
                break
            except OSError as exc:
                last_error = exc
        try:
            if server is None:
                raise last_error or OSError("Tidak ada port gateway yang tersedia")
            self.server = server
            self.thread = threading.Thread(target=server.serve_forever, name="zafran-gateway", daemon=True)
            self.thread.start()
            if self.port != requested_port:
                self.log(f"Port gateway {requested_port} dipakai; pindah otomatis ke port {self.port}.")
            self.log(f"Gateway aktif di {self.host}:{self.port}")
            return True, f"Gateway aktif di port {self.port}."
        except OSError as exc:
            self.server = None
            return False, f"Gateway gagal bind {self.host}:{self.port}: {exc}"

    def stop(self) -> None:
        server, self.server = self.server, None
        if server:
            server.shutdown()
            server.server_close()

