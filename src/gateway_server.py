import base64
import hashlib
import hmac
import html as html_lib
import http.client
import http.server
import json
import mimetypes
import os
import secrets
import shutil
import socket
import socketserver
import sys
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

from .sites_manager import SitesManager
from .theme_patterns import get_gateway_css_patterns, DAFTAR_CORAK, CORAK_BY_ID
from .config_manager import ConfigManager

_ADMIN_SESSION_SECRET = secrets.token_hex(32)
_MAIN_GATE_SESSION_SECRET = secrets.token_hex(32)
_GATE_LOGIN_FAILURES: dict[str, tuple[int, float]] = {}
_GATE_LOGIN_FAILURES_LOCK = threading.Lock()

HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
}


def _get_hub_logo_src(cfg: ConfigManager) -> str:
    cfg_logo = getattr(cfg, "hub_logo_url", "") or ""
    cfg_dir = Path(os.getenv("APPDATA") or Path.home()) / "WinHost"

    candidate_path = None
    if cfg_logo:
        p = Path(cfg_logo)
        if p.is_file():
            candidate_path = p

    if not candidate_path:
        for ext in (".png", ".jpg", ".jpeg", ".svg", ".webp"):
            p = cfg_dir / f"hub-logo{ext}"
            if p.is_file():
                candidate_path = p
                break

    if candidate_path and candidate_path.is_file():
        try:
            mime_type = mimetypes.guess_type(str(candidate_path))[0] or "image/png"
            raw_bytes = candidate_path.read_bytes()
            b64_img = base64.b64encode(raw_bytes).decode("ascii")
            return f"data:{mime_type};base64,{b64_img}"
        except Exception:
            return "/hub-logo"

    if cfg_logo:
        if cfg_logo.startswith("http://") or cfg_logo.startswith("https://") or cfg_logo.startswith("data:"):
            return cfg_logo
        elif cfg_logo.startswith("/"):
            return cfg_logo

    return ""


def _get_hub_favicon_src(cfg: ConfigManager) -> str:
    raw = getattr(cfg, "hub_favicon", "") or ""
    if not raw:
        return ""
    if raw.startswith(("https://", "http://", "data:image/")):
        return raw
    path = Path(raw).expanduser()
    if not path.is_file():
        return ""
    try:
        if path.stat().st_size > 1024 * 1024:
            return ""
        mime = mimetypes.guess_type(str(path))[0] or "image/x-icon"
        if not mime.startswith("image/"):
            return ""
        return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"
    except OSError:
        return ""


class MasterGatewayHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    sites_mgr: Optional[SitesManager] = None
    log_callback: Optional[Callable[[str, str], None]] = None
    traffic_callback: Optional[Callable[[dict], None]] = None
    gateway_port: int = 8000

    def log_message(self, format, *args):
        pass

    # ---------------- entry points ----------------
    def do_GET(self):
        self._handle_request()

    def do_HEAD(self):
        self._handle_request()

    def do_POST(self):
        self._handle_request()

    def do_PUT(self):
        self._handle_request()

    def do_PATCH(self):
        self._handle_request()

    def do_DELETE(self):
        self._handle_request()

    def do_OPTIONS(self):
        self._handle_request()

    def _handle_request(self):
        start_time = time.time()
        client_ip = self.client_address[0]
        if client_ip.startswith("::ffff:"):
            client_ip = client_ip[7:]
        elif client_ip == "::1":
            client_ip = "127.0.0.1"

        host_header = self.headers.get("Host", "")
        host = host_header.split(":")[0].strip().lower()
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path or "/"

        clean_path = path.lower().rstrip("/")
        if clean_path in ("/api/gate/login", "/api/gate/logout"):
            if clean_path.endswith("/login") and self.command == "POST":
                self._handle_main_gate_login(client_ip)
            elif clean_path.endswith("/logout") and self.command == "POST":
                self._handle_main_gate_logout()
            else:
                self.send_error(405)
            return

        if clean_path in ("/gate/login", "/main-login"):
            if self._is_main_gate_authenticated():
                self._redirect("/")
            else:
                self._serve_main_gate_login(path)
            return

        if clean_path in ("/favicon.ico", "/hub-favicon"):
            self._serve_hub_favicon()
            return

        # Admin remains reachable so the owner can update the gate settings.
        gate_asset_paths = ("/hub-logo", "/hub-logo.png", "/hub-logo.jpg", "/hub-logo.jpeg", "/hub-logo.webp")
        cfg = ConfigManager()
        if (cfg.hub_gate_enabled and self._is_main_hub_host(host, cfg.domain)
                and clean_path not in gate_asset_paths
                and clean_path not in ("/favicon.ico", "/hub-favicon")
                and not self._is_main_gate_authenticated()):
            next_path = path + (("?" + parsed.query) if parsed.query else "")
            self._serve_main_gate_login(next_path)
            return

        if clean_path in ("/hub-admin", "/admin-panel", "/vps-admin"):
            self._serve_vps_admin(client_ip, host, path)
            return

        if clean_path == "/api/admin/login":
            self._handle_admin_login()
            return

        if clean_path == "/api/admin/logout":
            self._handle_admin_logout()
            return

        if clean_path == "/api/admin/save":
            self._handle_admin_save()
            return

        if clean_path in gate_asset_paths:
            self._serve_hub_logo()
            return

        site, relative_path, route_mode = self._resolve_site(host, path, cfg.base_domain)

        if not site:
            # Shortcut jika pengguna mengakses /player langsung di root VPS port 8000
            if clean_path == "/player":
                target = "/wahid-display-web/player/"
                if parsed.query:
                    target += "?" + parsed.query
                self.send_response(302)
                self.send_header("Location", target)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

            # Jika akses /admin pada root dan tidak ada site admin khusus, arahkan ke hub admin
            if clean_path == "/admin":
                has_display = any(s.get("path_alias") == "wahid-display-web" for s in (self.sites_mgr.get_all_sites() if self.sites_mgr else []))
                if has_display:
                    target = "/wahid-display-web/admin/"
                    if parsed.query:
                        target += "?" + parsed.query
                    self.send_response(302)
                    self.send_header("Location", target)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                else:
                    self._serve_vps_admin(client_ip, host, path)
                    return

            self._serve_vps_hub(client_ip, host, path)
            return

        # Pastikan path alias selalu diakhiri slash (mis. /sistem-absen -> /sistem-absen/)
        # agar aset relatif seperti css/style.css dan js/app.js dimuat secara benar oleh browser.
        if route_mode == "alias":
            alias = (site.get("path_alias") or "").strip("/").lower()
            if alias and path.rstrip("/").lower() == f"/{alias}" and not path.endswith("/"):
                target = f"/{alias}/"
                if parsed.query:
                    target += "?" + parsed.query
                self.send_response(301)
                self.send_header("Location", target)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

        is_upgrade = "websocket" in (self.headers.get("Upgrade", "") or "").lower()

        if is_upgrade and site.get("kind", "static") != "static":
            self._proxy_websocket(site, relative_path, parsed)
            self._report_traffic(client_ip, path, site, start_time, "WS")
            return

        if site.get("kind", "static") == "static":
            self._serve_static(site, relative_path)
        else:
            self._proxy_http(site, relative_path, parsed, route_mode)

        self._report_traffic(client_ip, path, site, start_time, "")

    @staticmethod
    def _is_main_hub_host(host: str, configured_domain: str) -> bool:
        for raw in str(configured_domain or "").replace(";", ",").split(","):
            raw = raw.strip()
            if not raw:
                continue
            parsed = urllib.parse.urlsplit(raw if "://" in raw else "//" + raw)
            domain = (parsed.hostname or "").lower().rstrip(".")
            if domain and host.lower().rstrip(".") in (domain, f"www.{domain}"):
                return True
        return False

    def _main_gate_cookie_value(self, expires: int) -> str:
        cfg = ConfigManager()
        payload = f"{expires}:{cfg.config.get('hub_gate_password_hash', '')}"
        signature = hmac.new(_MAIN_GATE_SESSION_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
        return f"{expires}.{signature}"

    def _is_main_gate_authenticated(self) -> bool:
        cfg = ConfigManager()
        if not cfg.hub_gate_enabled or not cfg.has_hub_gate_password:
            return False
        for part in (self.headers.get("Cookie", "") or "").split(";"):
            key, sep, value = part.strip().partition("=")
            if key != "winhost_main_gate" or not sep:
                continue
            expires_raw, dot, signature = value.partition(".")
            try:
                expires = int(expires_raw)
            except ValueError:
                return False
            if not dot or expires < int(time.time()) or expires > int(time.time()) + 12 * 60 * 60:
                return False
            expected = self._main_gate_cookie_value(expires).split(".", 1)[1]
            return hmac.compare_digest(signature, expected)
        return False

    def _serve_main_gate_login(self, next_path: str = "/"):
        cfg = ConfigManager()
        favicon_src = _get_hub_favicon_src(cfg)
        favicon_html = (f'<link rel="icon" href="{html_lib.escape(favicon_src, quote=True)}">'
                        if favicon_src else "")
        safe_next = next_path if next_path.startswith("/") and not next_path.startswith("//") and "\\" not in next_path and not any(ord(ch) < 32 or ord(ch) == 127 for ch in next_path) else "/"
        escaped_next = html_lib.escape(safe_next, quote=True)
        html = f"""<!doctype html><html lang="id"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">{favicon_html}
<title>Akses Website</title><style>
*{{box-sizing:border-box}}body{{margin:0;min-height:100vh;display:grid;place-items:center;padding:20px;background:#0b1220;color:#e8eef9;font:16px system-ui,sans-serif}}
.box{{width:min(420px,100%);padding:32px;background:#131e33;border:1px solid #283954;border-radius:20px;box-shadow:0 24px 70px #0008}}
h1{{margin:8px 0}}p{{color:#9fb0c9;line-height:1.5}}input{{width:100%;padding:13px 14px;margin:14px 0;background:#0b1220;color:#fff;border:1px solid #385071;border-radius:10px;font-size:1rem}}
button{{width:100%;padding:13px;border:0;border-radius:10px;background:#2878ef;color:white;font-weight:700;font-size:1rem;cursor:pointer}}
.error{{color:#fca5a5;min-height:1.2em;font-size:.9rem}}small{{color:#77aaff;font-weight:700;letter-spacing:.08em}}
</style></head><body><main class="box"><small>WEBSITE TERLINDUNGI</small><h1>Masukkan kata sandi</h1>
<p>Website utama ini dibatasi. Masukkan kata sandi yang diberikan pemilik website.</p>
<form method="post" action="/api/gate/login"><input type="hidden" name="next" value="{escaped_next}">
<input type="password" name="password" autocomplete="current-password" required autofocus aria-label="Kata sandi">
<button type="submit">Masuk ke Website</button><p class="error" id="gate-error"></p></form>
<script>if(new URLSearchParams(location.search).has('error'))document.getElementById('gate-error').textContent='Kata sandi salah atau percobaan terlalu banyak. Coba lagi nanti.';</script>
</main></body></html>"""
        self._send_html(200, html)

    def _handle_main_gate_login(self, client_ip: str):
        now = time.time()
        cf_ip = self.headers.get("CF-Connecting-IP", "").strip() if self.headers.get("CF-Ray") else ""
        key = cf_ip or client_ip
        with _GATE_LOGIN_FAILURES_LOCK:
            attempts, until = _GATE_LOGIN_FAILURES.get(key, (0, 0.0))
            if until <= now:
                attempts, until = 0, 0.0
            if attempts >= 8 and until > now:
                self.send_response(303)
                self.send_header("Retry-After", str(max(1, int(until - now))))
                self.send_header("Location", "/gate/login?error=1")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
            if not 0 < length <= 4096:
                raise ValueError
            form = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8", "replace"), max_num_fields=8)
            password = form.get("password", [""])[0]
            next_path = form.get("next", ["/"])[0]
        except (ValueError, UnicodeError):
            password, next_path = "", "/"
        cfg = ConfigManager()
        if cfg.hub_gate_enabled and cfg.verify_hub_gate_password(password):
            with _GATE_LOGIN_FAILURES_LOCK:
                _GATE_LOGIN_FAILURES.pop(key, None)
            expires = int(now) + 12 * 60 * 60
            cookie = f"winhost_main_gate={self._main_gate_cookie_value(expires)}; HttpOnly; SameSite=Lax; Path=/; Max-Age=43200"
            if self._request_is_https():
                cookie += "; Secure"
            safe_next = next_path if next_path.startswith("/") and not next_path.startswith("//") and "\\" not in next_path and not any(ord(ch) < 32 or ord(ch) == 127 for ch in next_path) else "/"
            self.send_response(303)
            self.send_header("Location", safe_next)
            self.send_header("Set-Cookie", cookie)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        with _GATE_LOGIN_FAILURES_LOCK:
            attempts, until = _GATE_LOGIN_FAILURES.get(key, (0, 0.0))
            attempts = attempts + 1 if until > now else 1
            _GATE_LOGIN_FAILURES[key] = (attempts, now + 300)
        self.send_response(303)
        self.send_header("Location", "/gate/login?error=1")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _handle_main_gate_logout(self):
        self.send_response(303)
        self.send_header("Location", "/gate/login")
        cookie = "winhost_main_gate=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0"
        if self._request_is_https(): cookie += "; Secure"
        self.send_header("Set-Cookie", cookie)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _request_is_https(self) -> bool:
        if self.headers.get("X-Forwarded-Proto", "").lower() == "https":
            return True
        try:
            return json.loads(self.headers.get("CF-Visitor", "{}")).get("scheme") == "https"
        except (json.JSONDecodeError, AttributeError):
            return False

    def _redirect(self, location: str):
        self.send_response(303)
        self.send_header("Location", location)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _report_traffic(self, client_ip: str, path: str, site: dict, start_time: float, tag: str):
        if not self.traffic_callback:
            return
        latency = round((time.time() - start_time) * 1000, 1)
        method = self.command if not tag else f"{self.command} ({tag})"
        self.traffic_callback({
            "time": time.strftime("%H:%M:%S"),
            "method": method,
            "path": path,
            "client": client_ip,
            "site": site.get("name", "Unknown"),
            "latency": f"{latency}ms",
        })

    # ---------------- routing ----------------
    def _resolve_site(self, host: str, path: str, base_domain: str = "") -> Tuple[Optional[dict], str, str]:
        if not self.sites_mgr:
            return None, path, "none"

        sites = [s for s in self.sites_mgr.get_all_sites() if s.get("enabled", True)]

        # 1. Domain / Host
        for site in sites:
            raw_domain = (site.get("domain") or "").lower()
            if raw_domain:
                domains = [d.strip() for d in raw_domain.replace(";", ",").split(",") if d.strip()]
                for d in domains:
                    if d == host or host == f"www.{d}":
                        return site, path, "domain"

        # 1b. Wildcard subdomain routing: subdomain.base_domain -> site
        # Mis. hris.polgri.my.id -> site dengan subdomain "hris"
        if base_domain:
            base = base_domain.strip().lower()
            if host.endswith(f".{base}"):
                sub = host[: -(len(base) + 1)]  # potong ".{base}"
                if sub and "." not in sub:  # hanya subdomain level pertama
                    for site in sites:
                        site_sub = (site.get("subdomain") or "").strip().lower()
                        if site_sub and site_sub == sub:
                            return site, path, "subdomain"

        # 2. Path alias (LAN): /toko/... -> /...
        segments = [seg for seg in path.strip("/").split("/") if seg]
        if segments:
            first = segments[0].lower()
            for site in sites:
                alias = (site.get("path_alias") or "").lower()
                if alias and alias == first:
                    rest = "/" + "/".join(segments[1:])
                    return site, rest, "alias"

        # 2b. Aset/link absolut dari halaman alias, mis. /_next/... (Next.js)
        # atau /storage/... (Laravel). Browsers mengirim Referer halaman asal,
        # jadi permintaan tanpa prefix alias tetap dikembalikan ke proyek itu.
        referer = urllib.parse.urlparse(self.headers.get("Referer", "") or "")
        request_host = (self.headers.get("Host", "") or "").split(":")[0].strip().lower()
        referer_host = (referer.hostname or "").strip().lower()
        ref_first = next((seg for seg in referer.path.strip("/").split("/") if seg), "").lower()
        if ref_first and (not referer_host or not request_host or referer_host == request_host):
            for site in sites:
                alias = (site.get("path_alias") or "").strip("/").lower()
                if alias and alias == ref_first:
                    return site, path, "referer"

        # 3. Default site
        for site in sites:
            if site.get("is_default", False):
                return site, path, "default"

        return None, path, "none"

    # ---------------- static files ----------------
    def _serve_static(self, site: dict, rel_path: str):
        root = Path(site.get("root_path", "") or "")
        if not root.is_dir():
            self._send_plain(500, "Folder website tidak ditemukan", f"Folder {root} tidak ada.")
            return

        clean_rel = urllib.parse.unquote(rel_path).lstrip("/\\")
        target = (root / clean_rel).resolve()
        root_resolved = root.resolve()

        try:
            inside = os.path.commonpath([os.path.normcase(str(target)), os.path.normcase(str(root_resolved))]) == os.path.normcase(str(root_resolved))
        except ValueError:
            inside = False

        if not inside:
            self._send_plain(403, "Akses Ditolak", "Path di luar folder website.")
            return

        if target.is_dir():
            target = target / "index.html"

        if not target.is_file() and site.get("spa_fallback"):
            target = root_resolved / "index.html"

        if not target.is_file():
            self._send_custom_404(site, rel_path)
            return

        mime_type, _ = mimetypes.guess_type(str(target))
        mime_type = mime_type or "application/octet-stream"

        try:
            file_size = target.stat().st_size
            self.send_response(200)
            self.send_header("Content-Type", mime_type)
            self.send_header("Content-Length", str(file_size))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            if self.command != "HEAD":
                with open(target, "rb") as f:
                    while chunk := f.read(64 * 1024):
                        self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            try:
                self._send_plain(500, "Gagal membaca file", str(e))
            except Exception:
                pass

    # ---------------- HTTP proxy ----------------
    def _target_port(self, site: dict) -> int:
        try:
            return int(site.get("internal_port") or 0)
        except (TypeError, ValueError):
            return 0

    def _proxy_http(self, site: dict, rel_path: str, parsed: urllib.parse.ParseResult, route_mode: str):
        port = self._target_port(site)
        if not port:
            self._send_502(site, 0, "Port internal proyek belum diatur.")
            return

        body = self._read_client_body()
        target_path = rel_path or "/"
        if parsed.query:
            target_path += "?" + parsed.query

        headers: Dict[str, str] = {}
        for key, value in self.headers.items():
            if key.lower() in HOP_BY_HOP or key.lower() == "content-length":
                continue
            headers[key] = value

        client_ip = self.client_address[0]
        original_host = self.headers.get("Host", f"localhost:{self.gateway_port}")
        # Pada dev server Node (seperti Vite 6), dev server memeriksa Host
        # header dan memblokir request jika bukan 127.0.0.1/localhost (403 Forbidden).
        # Teruskan Host lokal ke backend upstream sambil tetap menyertakan X-Forwarded-Host asli.
        if site.get("kind") in ("node", "static"):
            headers["Host"] = f"127.0.0.1:{port}"
        else:
            headers["Host"] = original_host
        headers["X-Forwarded-For"] = client_ip
        headers["X-Forwarded-Host"] = original_host
        headers.setdefault("X-Forwarded-Proto", "http")
        headers["X-Forwarded-Port"] = str(self.gateway_port)
        alias = (site.get("path_alias") or "").strip("/")
        if route_mode == "alias" and alias:
            headers["X-Forwarded-Prefix"] = f"/{alias}"

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
        try:
            conn.request(self.command, target_path, body=body, headers=headers)
            response = conn.getresponse()

            self.send_response(response.status, response.reason)

            alias = (site.get("path_alias") or "").strip("/")
            response_headers = response.getheaders()
            has_length = False

            for key, value in response_headers:
                lower = key.lower()
                if lower in HOP_BY_HOP:
                    continue
                if lower == "content-length":
                    has_length = True
                if lower == "location":
                    value = self._rewrite_location(value, site, port, route_mode, alias)
                self.send_header(key, value)

            if response.status in (204, 304) or self.command == "HEAD":
                if not has_length and response.status not in (204, 304):
                    pass
                self.end_headers()
                return

            if has_length:
                self.end_headers()
                try:
                    while chunk := response.read(64 * 1024):
                        self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    pass
                return

            # Backend tidak mengirim Content-Length (mis. chunked/stream)
            payload = response.read()
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(payload)

        except (ConnectionRefusedError, ConnectionResetError, socket.timeout, OSError) as e:
            self._send_502(site, port, str(e))
        except Exception as e:
            try:
                self._send_502(site, port, str(e))
            except Exception:
                pass
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def _rewrite_location(self, location: str, site: dict, port: int, route_mode: str, alias: str) -> str:
        if not location:
            return location

        scheme = self.headers.get("X-Forwarded-Proto", "http")
        host = self.headers.get("Host", f"localhost:{self.gateway_port}")

        for local_prefix in (
            f"http://127.0.0.1:{port}",
            f"http://localhost:{port}",
            f"{scheme}://{host}",
            f"http://{host}",
            f"https://{host}",
            "http://127.0.0.1",
            "http://localhost",
        ):
            if location.startswith(local_prefix):
                location = location[len(local_prefix):]
                break

        if route_mode in ("alias", "referer") and alias:
            if not location.startswith("/"):
                location = "/" + location
            if not (location == f"/{alias}" or location.startswith(f"/{alias}/")):
                location = f"/{alias}{location}"

        if not location.startswith("http://") and not location.startswith("https://"):
            location = f"{scheme}://{host}" + (location if location.startswith("/") else f"/{location}")

        return location

    def _read_client_body(self) -> Optional[bytes]:
        transfer_encoding = (self.headers.get("Transfer-Encoding", "") or "").lower()
        if "chunked" in transfer_encoding:
            chunks = []
            while True:
                line = self.rfile.readline(65536).strip()
                if not line:
                    break
                try:
                    size = int(line.split(b";")[0], 16)
                except ValueError:
                    break
                if size == 0:
                    self.rfile.readline(65536)
                    break
                chunks.append(self.rfile.read(size))
                self.rfile.read(2)
            return b"".join(chunks) or None

        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return None
        return self.rfile.read(length)

    # ---------------- WebSocket proxy ----------------
    def _proxy_websocket(self, site: dict, rel_path: str, parsed: urllib.parse.ParseResult):
        port = self._target_port(site)
        if not port:
            self._send_502(site, 0, "Port internal proyek belum diatur.")
            return

        target_path = rel_path or "/"
        if parsed.query:
            target_path += "?" + parsed.query

        try:
            backend = socket.create_connection(("127.0.0.1", port), timeout=10)
        except OSError as e:
            self._send_502(site, port, str(e))
            return

        ws_headers = dict(self.headers)
        if site.get("kind") in ("node", "static"):
            ws_headers["Host"] = f"127.0.0.1:{port}"
        header_lines = "".join(f"{key}: {value}\r\n" for key, value in ws_headers.items())
        request_line = f"{self.command} {target_path} HTTP/1.1\r\n"
        try:
            backend.sendall((request_line + header_lines + "\r\n").encode("latin-1", errors="replace"))
        except OSError:
            backend.close()
            self._send_502(site, port, "Gagal mengirim handshake WebSocket.")
            return

        self.close_connection = True

        def relay(src, dst):
            try:
                while True:
                    data = src.recv(65536)
                    if not data:
                        break
                    dst.sendall(data)
            except OSError:
                pass
            finally:
                try:
                    dst.shutdown(socket.SHUT_WR)
                except OSError:
                    pass

        t1 = threading.Thread(target=relay, args=(self.connection, backend), daemon=True)
        t2 = threading.Thread(target=relay, args=(backend, self.connection), daemon=True)
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        try:
            backend.close()
        except OSError:
            pass
        try:
            self.connection.close()
        except OSError:
            pass

    # ---------------- helpers ----------------
    def _send_502(self, site: dict, port: int, detail: str):
        name = site.get("name", "Aplikasi")
        html = f"""<!DOCTYPE html>
<html lang="id"><head><meta charset="utf-8"><title>502 - Aplikasi Belum Berjalan</title>
<style>
body{{background:#0b1220;color:#e8eef9;font-family:Segoe UI,system-ui,sans-serif;display:flex;min-height:100vh;align-items:center;justify-content:center;margin:0;padding:24px}}
.box{{background:#131e33;border:1px solid #1e2c45;border-radius:20px;max-width:620px;padding:40px}}
h1{{color:#f59e0b;margin:0 0 12px;font-size:1.7rem}}
p{{color:#9fb0c9;line-height:1.7}}
code{{background:#0b1220;color:#93c5fd;padding:3px 8px;border-radius:6px}}
.hint{{background:rgba(59,130,246,.08);border-left:3px solid #3b82f6;padding:14px 18px;border-radius:8px;margin-top:20px;color:#c7d5ea}}
</style></head><body><div class="box">
<h1>Aplikasi belum berjalan</h1>
<p>Gateway tidak menemukan aplikasi <b>{name}</b> di port <code>{port or '-'}</code>.</p>
<div class="hint">
Buka tab <b>Proyek</b> lalu klik <b>Start</b> pada proyek ini, atau periksa log aplikasi di tab <b>Aktivitas</b>.
Pastikan port internal proyek sama dengan port yang dipakai aplikasinya.
</div>
<p style="margin-top:20px;font-size:.85rem;color:#64748b">Detail: {detail}</p>
</div></body></html>"""
        self._send_html(502, html)

    def _send_plain(self, code: int, title: str, detail: str):
        html = f"""<!DOCTYPE html><html lang="id"><head><meta charset="utf-8"><title>{code} - {title}</title>
<style>body{{background:#0b1220;color:#e8eef9;font-family:Segoe UI,sans-serif;text-align:center;padding:80px 24px}}
h1{{color:#ef4444}}p{{color:#9fb0c9}}</style></head>
<body><h1>{code} {title}</h1><p>{detail}</p></body></html>"""
        self._send_html(code, html)

    def _send_html(self, code: int, html: str):
        content = html.encode("utf-8")
        try:
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(content)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _send_custom_404(self, site: dict, path: str):
        html = f"""<!DOCTYPE html><html lang="id"><head><meta charset="utf-8"><title>404 - Halaman Tidak Ditemukan</title>
<style>body{{background:#0b1220;color:#e8eef9;font-family:Segoe UI,sans-serif;text-align:center;padding:80px 24px}}
.box{{background:#131e33;border:1px solid #1e2c45;padding:36px;border-radius:16px;max-width:560px;margin:0 auto}}
h1{{color:#ef4444}}p{{color:#9fb0c9}}a{{color:#60a5fa}}</style></head>
<body><div class="box"><h1>404 Not Found</h1>
<p>File atau rute <code>{path}</code> tidak ditemukan pada website <b>{site.get('name')}</b>.</p>
<p><a href="/">Kembali ke beranda</a></p></div></body></html>"""
        self._send_html(404, html)

    # ---------------- VPS hub & Admin Panel ----------------
    def _serve_vps_hub(self, client_ip: str, host: str, path: str):
        sites = self.sites_mgr.get_all_sites() if self.sites_mgr else []
        cfg = ConfigManager()

        cards = ""
        for site in sites:
            if not site.get("enabled", True):
                continue
            # Filter proyek: hanya tampilkan jika show_in_hub aktif (default: True)
            if not site.get("show_in_hub", True):
                continue

            name = site.get("name", "Site")
            domain = site.get("domain", "")
            alias = site.get("path_alias", "")
            kind = (site.get("kind") or "static").upper()
            is_locked = bool(site.get("is_locked", False))
            site_pin = site.get("hub_pin", "") or cfg.hub_admin_pin

            lock_tag = '<span class="tag lock" style="background:rgba(239,68,68,0.18);color:#fca5a5;border:1px solid rgba(239,68,68,0.3)">🔒 TERKUNCI</span>' if is_locked else ""

            if domain:
                dom_list = [d.strip() for d in domain.replace(";", ",").split(",") if d.strip()]
                if is_locked:
                    public_link = " ".join([f'<button class="btn ghost" onclick="openLockedSite(\'{name}\', \'https://{d}\', \'{site_pin}\')">🔒 https://{d}</button>' for d in dom_list])
                else:
                    public_link = " ".join([f'<a class="btn ghost" href="https://{d}" target="_blank">https://{d}</a>' for d in dom_list])
            else:
                public_link = '<span class="btn ghost disabled">Domain belum diatur</span>'

            if is_locked:
                lan_btn = f'<button class="btn btn-locked" style="background:#dc2626;cursor:pointer" onclick="openLockedSite(\'{name}\', \'/{alias}/\', \'{site_pin}\')">🔒 Buka Akses (PIN)</button>'
            else:
                lan_btn = f'<a class="btn" href="/{alias}/">Buka lewat LAN (/{alias}/)</a>'

            cards += f"""
            <div class="card {'card-locked' if is_locked else ''}">
                <div class="card-top">
                    <div style="display:flex;align-items:center;gap:6px">
                        <span class="tag">{kind}</span>
                        {lock_tag}
                    </div>
                    <span class="dot"></span>
                </div>
                <h3>{name}</h3>
                <div class="links">
                    {lan_btn}
                    {public_link}
                </div>
            </div>"""

        corak = getattr(cfg, "corak", "batik") or "batik"
        corak_meta = CORAK_BY_ID.get(corak, DAFTAR_CORAK[0])
        css_patterns = get_gateway_css_patterns()

        eyebrow = cfg.hub_eyebrow or "WAHID VPS WINHOST"
        title = cfg.hub_title or "Pusat Website"
        subtitle = cfg.hub_subtitle or "Semua proyek yang aktif di PC ini. Gunakan tautan LAN untuk perangkat di Wi-Fi yang sama."

        logo_html = ""
        logo_src = _get_hub_logo_src(cfg)
        if logo_src:
            logo_html = f'<div style="margin-bottom:14px"><img src="{logo_src}" alt="Logo" class="hub-logo" style="max-height:72px;max-width:280px;object-fit:contain;border-radius:10px"></div>'
        favicon_src = _get_hub_favicon_src(cfg)
        favicon_html = f'<link rel="icon" href="{html_lib.escape(favicon_src, quote=True)}">' if favicon_src else ""
        gate_logout_html = (
            '<form method="post" action="/api/gate/logout"><button class="btn-admin" type="submit">Keluar dari Website</button></form>'
            if cfg.hub_gate_enabled and self._is_main_gate_authenticated() else ""
        )

        grid_cols = getattr(cfg, "grid_columns", 3) or 3
        if grid_cols == 1:
            grid_cols_css = "grid-template-columns:1fr"
        elif grid_cols == 2:
            grid_cols_css = "grid-template-columns:repeat(auto-fit,minmax(420px,1fr))"
        else:
            grid_cols_css = "grid-template-columns:repeat(auto-fill,minmax(300px,1fr))"

        html = f"""<!DOCTYPE html>
<html lang="id"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">{favicon_html}
<title>{title} - Wahid VPS WinHost</title>
<style>
:root{{--bg:#0b1220;--card:#131e33;--line:#1e2c45;--text:#e8eef9;--muted:#8fa1bc;--accent:#3b82f6}}
*{{box-sizing:border-box}}
body{{background:var(--bg);color:var(--text);font-family:-apple-system,Segoe UI,Roboto,sans-serif;margin:0;padding:48px 24px}}
.container{{max-width:1160px;margin:0 auto}}
.eyebrow{{color:var(--accent);font-weight:700;letter-spacing:.08em;text-transform:uppercase;font-size:.75rem}}
h1{{font-size:2.1rem;margin:8px 0}}
.sub{{color:var(--muted);margin:0 0 32px}}
.grid{{display:grid;{grid_cols_css};gap:18px}}
@media(max-width:640px){{.grid{{grid-template-columns:1fr !important}}}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:24px;position:relative;z-index:1;transition:transform .2s,border-color .2s}}
.card:hover{{transform:translateY(-2px);border-color:rgba(59,130,246,.4)}}
.card.card-locked{{border-color:rgba(239,68,68,.3)}}
.card-top{{display:flex;justify-content:space-between;align-items:center;margin-bottom:14px}}
.tag{{background:rgba(59,130,246,.12);color:#93c5fd;padding:4px 10px;border-radius:6px;font-size:.72rem;font-weight:700}}
.dot{{width:9px;height:9px;border-radius:50%;background:#10b981;box-shadow:0 0 10px #10b981}}
.card h3{{margin:0 0 16px;font-size:1.15rem}}
.links{{display:flex;flex-direction:column;gap:8px}}
.btn{{display:block;text-align:center;background:var(--accent);color:#fff;padding:10px 12px;border-radius:10px;text-decoration:none;font-size:.88rem;font-weight:600;border:none;width:100%}}
.btn.ghost{{background:transparent;border:1px solid var(--line);color:var(--muted);cursor:pointer}}
.btn.disabled{{opacity:.5;cursor:default}}
.corak-badge{{background:rgba(59,130,246,.15);border:1px solid rgba(59,130,246,.3);padding:6px 14px;border-radius:999px;font-size:.8rem;color:#93c5fd;display:inline-flex;align-items:center;gap:6px}}
.btn-admin{{background:rgba(255,255,255,.06);border:1px solid var(--line);padding:6px 14px;border-radius:999px;font-size:.8rem;color:var(--text);text-decoration:none;display:inline-flex;align-items:center;gap:6px;transition:background .2s}}
.btn-admin:hover{{background:rgba(255,255,255,.14)}}

/* Modal PIN */
.modal-overlay{{position:fixed;inset:0;background:rgba(3,7,18,.8);backdrop-filter:blur(6px);display:flex;align-items:center;justify-content:center;z-index:999;padding:16px}}
.modal-box{{background:#121d33;border:1px solid #1e2c45;border-radius:20px;padding:28px;max-width:400px;width:100%;box-shadow:0 25px 50px -12px rgba(0,0,0,.6)}}
.modal-box h3{{margin:0 0 8px;font-size:1.3rem}}
.pin-input{{width:100%;padding:12px;font-size:1.1rem;background:#0b1220;border:1px solid #1e2c45;border-radius:10px;color:#fff;margin:16px 0 8px;letter-spacing:3px;text-align:center}}
.pin-error{{color:#ef4444;font-size:.84rem;margin-bottom:12px}}
.modal-actions{{display:flex;gap:10px;margin-top:16px}}
{css_patterns}
</style></head>
<body data-corak="{corak}"><div class="container">
<div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:12px">
  <div>
    {logo_html}
    <div class="eyebrow">{eyebrow}</div>
    <h1>{title}</h1>
  </div>
  <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
    <div class="corak-badge">
      <span>🎨 {corak_meta['icon']} {corak_meta['nama']}</span>
    </div>
    {gate_logout_html}<a href="/hub-admin" class="btn-admin">⚙️ Kelola Hub</a>
  </div>
</div>
<p class="sub">{subtitle}</p>
<div class="grid">{cards or '<p class="sub" style="grid-column:1/-1;text-align:center;padding:48px 0">Belum ada website aktif yang ditampilkan di beranda.</p>'}</div>
</div>

<!-- Modal Dialog PIN -->
<div id="pinModal" class="modal-overlay" style="display:none">
  <div class="modal-box">
    <h3 id="pinModalTitle">🔒 Proyek Terkunci</h3>
    <p id="pinModalDesc" class="sub" style="margin-bottom:0">Masukkan PIN keamanan untuk membuka akses proyek ini.</p>
    <input type="password" id="pinInput" class="pin-input" placeholder="••••" autofocus onkeydown="if(event.key==='Enter')verifyPin()">
    <div id="pinError" class="pin-error" style="display:none">PIN salah, silakan coba lagi!</div>
    <div class="modal-actions">
      <button class="btn ghost" onclick="closePinModal()" style="width:50%">Batal</button>
      <button class="btn" onclick="verifyPin()" style="width:50%">Buka</button>
    </div>
  </div>
</div>

<script>
let currentTargetUrl = '';
let currentTargetPin = '';

function openLockedSite(name, url, pin) {{
  currentTargetUrl = url;
  currentTargetPin = pin || '';
  document.getElementById('pinModalTitle').innerText = '🔒 Buka ' + name;
  document.getElementById('pinInput').value = '';
  document.getElementById('pinError').style.display = 'none';
  document.getElementById('pinModal').style.display = 'flex';
  setTimeout(() => document.getElementById('pinInput').focus(), 100);
}}

function closePinModal() {{
  document.getElementById('pinModal').style.display = 'none';
}}

function verifyPin() {{
  const val = document.getElementById('pinInput').value.trim();
  if (currentTargetPin === '' || val === currentTargetPin) {{
    window.location.href = currentTargetUrl;
  }} else {{
    document.getElementById('pinError').style.display = 'block';
  }}
}}
</script>
</body></html>"""
        self._send_html(200, html)

    # ---------------- VPS Web Admin Panel ----------------
    def _serve_vps_admin(self, client_ip: str, host: str, path: str):
        # PIN Gatekeeper
        if not self._is_admin_authenticated():
            self._serve_vps_admin_login()
            return

        sites = self.sites_mgr.get_all_sites() if self.sites_mgr else []
        cfg = ConfigManager()
        corak = getattr(cfg, "corak", "batik") or "batik"
        css_patterns = get_gateway_css_patterns()

        rows = ""
        for s in sites:
            sid = s.get("id")
            name = s.get("name", "Site")
            kind = (s.get("kind") or "static").upper()
            alias = s.get("path_alias", "")
            port = s.get("internal_port", 0)
            show_checked = "checked" if s.get("show_in_hub", True) else ""
            lock_checked = "checked" if s.get("is_locked", False) else ""
            hub_pin = s.get("hub_pin", "")

            rows += f"""
            <tr data-id="{sid}">
                <td style="font-weight:600">{name} <span class="tag" style="margin-left:6px">{kind}</span></td>
                <td style="color:#8fa1bc;font-family:Consolas,monospace;font-size:0.85rem">/{alias}/ {f'• :{port}' if port else ''}</td>
                <td style="text-align:center">
                    <input type="checkbox" class="show-chk" data-id="{sid}" {show_checked} style="width:18px;height:18px;cursor:pointer">
                </td>
                <td style="text-align:center">
                    <input type="checkbox" class="lock-chk" data-id="{sid}" {lock_checked} style="width:18px;height:18px;cursor:pointer">
                </td>
                <td>
                    <input type="text" class="pin-txt" data-id="{sid}" value="{hub_pin}" placeholder="PIN khusus (opsional)" style="padding:4px 8px;background:#0b1220;border:1px solid #1e2c45;border-radius:6px;color:#fff;font-size:0.85rem;width:140px">
                </td>
            </tr>"""

        grid_cols = getattr(cfg, "grid_columns", 3) or 3
        grid_col_options = "".join(
            f'<option value="{n}" {"selected" if n == grid_cols else ""}>{n} Kolom</option>'
            for n in (1, 2, 3)
        )

        corak_options = ""
        for c in DAFTAR_CORAK:
            sel = "selected" if c["id"] == corak else ""
            corak_options += f'<option value="{c["id"]}" {sel}>{c["icon"]} {c["nama"]}</option>'

        html = f"""<!DOCTYPE html>
<html lang="id"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Admin Panel - Kelola Halaman Utama Wahid VPS</title>
<style>
:root{{--bg:#0b1220;--card:#131e33;--line:#1e2c45;--text:#e8eef9;--muted:#8fa1bc;--accent:#3b82f6}}
*{{box-sizing:border-box}}
body{{background:var(--bg);color:var(--text);font-family:-apple-system,Segoe UI,Roboto,sans-serif;margin:0;padding:36px 20px 80px}}
.container{{max-width:1040px;margin:0 auto}}
.eyebrow{{color:var(--accent);font-weight:700;letter-spacing:.08em;text-transform:uppercase;font-size:.75rem}}
h1{{font-size:1.8rem;margin:6px 0 18px}}
.sub{{color:var(--muted);margin:0 0 24px}}
.card-box{{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:24px;margin-bottom:24px}}
.card-title{{font-size:1.2rem;font-weight:700;margin:0 0 16px;display:flex;align-items:center;gap:8px}}
.form-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:16px}}
.field-group{{display:flex;flex-direction:column;gap:6px}}
.field-group label{{font-size:.85rem;font-weight:600;color:var(--muted)}}
.input-text{{padding:10px 12px;background:#0b1220;border:1px solid var(--line);border-radius:8px;color:#fff;font-size:.9rem}}
.input-text:focus{{outline:none;border-color:var(--accent)}}
table{{width:100%;border-collapse:collapse;margin-top:12px}}
th,td{{padding:12px;text-align:left;border-bottom:1px solid var(--line)}}
th{{color:var(--muted);font-size:.82rem;text-transform:uppercase;letter-spacing:.05em}}
.tag{{background:rgba(59,130,246,.12);color:#93c5fd;padding:2px 8px;border-radius:4px;font-size:.7rem;font-weight:700}}
.btn{{display:inline-block;background:var(--accent);color:#fff;padding:10px 18px;border-radius:10px;text-decoration:none;font-size:.88rem;font-weight:600;border:none;cursor:pointer}}
.btn.ghost{{background:transparent;border:1px solid var(--line);color:var(--muted)}}
.btn.ghost:hover{{background:rgba(255,255,255,.05);color:#fff}}
.btn-sm{{padding:6px 12px;font-size:.8rem;border-radius:6px}}
.toolbar-table{{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:12px}}
.bottom-bar{{position:fixed;bottom:0;left:0;right:0;background:#0d1527;border-top:1px solid var(--line);padding:14px 24px;display:flex;justify-content:space-between;align-items:center;z-index:90}}
.toast{{position:fixed;top:20px;right:20px;background:#10b981;color:#fff;padding:12px 20px;border-radius:10px;font-weight:600;display:none;z-index:1000;box-shadow:0 10px 25px rgba(0,0,0,.5)}}
{css_patterns}
</style></head>
<body data-corak="{corak}"><div class="container">
<div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:12px;margin-bottom:20px">
  <div>
    <div class="eyebrow">Wahid VPS WinHost</div>
    <h1>⚙️ Pengaturan & Kunci Halaman Utama</h1>
    <p class="sub">Atur tampilan web portal Pusat Website (port 8000), logo, judul, serta kelola proyek yang tampil atau dikunci.</p>
  </div>
  <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
    <a href="/" class="btn ghost">👁 Lihat Halaman Utama</a>
    <button class="btn ghost" onclick="doLogout()" style="border-color:#ef4444;color:#fca5a5;cursor:pointer">🔒 Kunci / Keluar</button>
  </div>
</div>

<!-- Section 1: Branding & Tampilan -->
<div class="card-box">
  <div class="card-title">🎨 Tampilan & Branding Halaman Utama</div>
  <div class="form-grid">
    <div class="field-group">
      <label>Judul Utama (H1)</label>
      <input type="text" id="hub_title" class="input-text" value="{cfg.hub_title}">
    </div>
    <div class="field-group">
      <label>Label Atas (Eyebrow)</label>
      <input type="text" id="hub_eyebrow" class="input-text" value="{cfg.hub_eyebrow}">
    </div>
    <div class="field-group" style="grid-column:1/-1">
      <label>Sub-Judul / Keterangan</label>
      <input type="text" id="hub_subtitle" class="input-text" value="{cfg.hub_subtitle}">
    </div>
    <div class="field-group">
      <label>URL Logo / Banner Gambar</label>
      <input type="text" id="hub_logo_url" class="input-text" value="{cfg.hub_logo_url}" placeholder="Contoh: https://... atau /hub-logo.png">
    </div>
    <div class="field-group">
      <label>Corak Motif Latar Belakang</label>
      <select id="corak" class="input-text" style="cursor:pointer">{corak_options}</select>
    </div>
    <div class="field-group">
      <label>Tata Letak Kolom Proyek</label>
      <select id="grid_columns" class="input-text" style="cursor:pointer">{grid_col_options}</select>
    </div>
    <div class="field-group">
      <label>PIN Admin Hub (Default: 1234)</label>
      <input type="password" id="hub_admin_pin" class="input-text" value="{html_lib.escape(cfg.hub_admin_pin or '1234', quote=True)}" placeholder="Default: 1234">
    </div>
  </div>
</div>

<!-- Section 2: Kelola Proyek -->
<div class="card-box">
  <div class="card-title">📦 Kelola Proyek di Halaman Utama (Tampilkan & Kunci)</div>
  <div class="toolbar-table">
    <input type="text" id="searchTable" class="input-text" placeholder="🔍 Cari proyek..." style="width:240px" onkeyup="filterProjects()">
    <div style="display:flex;gap:6px">
      <button class="btn ghost btn-sm" onclick="setAllVisibility(true)">Tampilkan Semua</button>
      <button class="btn ghost btn-sm" onclick="setAllVisibility(false)">Sembunyikan Semua</button>
      <button class="btn ghost btn-sm" onclick="setAllLock(true)">🔒 Kunci Semua</button>
      <button class="btn ghost btn-sm" onclick="setAllLock(false)">🔓 Buka Semua</button>
    </div>
  </div>
  <div style="overflow-x:auto">
    <table id="projTable">
      <thead>
        <tr>
          <th>Nama Proyek</th>
          <th>Akses LAN / Port</th>
          <th style="text-align:center">Tampil di Hub</th>
          <th style="text-align:center">Kunci Akses</th>
          <th>PIN Khusus</th>
        </tr>
      </thead>
      <tbody>{rows}</tbody>
    </table>
  </div>
</div>

<div class="bottom-bar">
  <button class="btn ghost" onclick="doLogout()" style="border-color:#ef4444;color:#fca5a5">🔒 Kunci / Keluar</button>
  <span style="color:var(--muted);font-size:0.85rem">Perubahan langsung diterapkan ke Pusat Website port 8000.</span>
  <button class="btn" onclick="saveAdminSettings()" style="padding:10px 24px;font-size:1rem">💾 Simpan Semua Pengaturan</button>
</div>

<div id="toast" class="toast">✅ Pengaturan berhasil disimpan!</div>

<script>
function filterProjects() {{
  const q = document.getElementById('searchTable').value.toLowerCase();
  const rows = document.querySelectorAll('#projTable tbody tr');
  rows.forEach(r => {{
    const text = r.innerText.toLowerCase();
    r.style.display = text.includes(q) ? '' : 'none';
  }});
}}

function setAllVisibility(val) {{
  document.querySelectorAll('.show-chk').forEach(c => c.checked = val);
}}

function setAllLock(val) {{
  document.querySelectorAll('.lock-chk').forEach(c => c.checked = val);
}}

function doLogout() {{
  if (!confirm('Keluar dari Admin Panel dan kunci akses?')) return;
  fetch('/api/admin/logout', {{method:'POST'}})
    .then(() => window.location.href = '/')
    .catch(() => window.location.href = '/');
}}

function saveAdminSettings() {{
  const payload = {{
    hub_title: document.getElementById('hub_title').value.trim(),
    hub_eyebrow: document.getElementById('hub_eyebrow').value.trim(),
    hub_subtitle: document.getElementById('hub_subtitle').value.trim(),
    hub_logo_url: document.getElementById('hub_logo_url').value.trim(),
    corak: document.getElementById('corak').value,
    grid_columns: parseInt(document.getElementById('grid_columns').value, 10) || 3,
    new_admin_pin: document.getElementById('hub_admin_pin').value.trim(),
    projects: {{}}
  }};

  document.querySelectorAll('#projTable tbody tr').forEach(r => {{
    const sid = r.getAttribute('data-id');
    const show = r.querySelector('.show-chk').checked;
    const lock = r.querySelector('.lock-chk').checked;
    const pin = r.querySelector('.pin-txt').value.trim();
    payload.projects[sid] = {{
      show_in_hub: show,
      is_locked: lock,
      hub_pin: pin
    }};
  }});

  fetch('/api/admin/save', {{
    method: 'POST',
    headers: {{ 'Content-Type': 'application/json' }},
    body: JSON.stringify(payload)
  }})
  .then(res => res.json())
  .then(data => {{
    if (data.success) {{
      const t = document.getElementById('toast');
      t.innerText = '✅ ' + (data.message || 'Pengaturan berhasil disimpan!');
      t.style.display = 'block';
      setTimeout(() => t.style.display = 'none', 3000);
    }} else {{
      alert('Gagal menyimpan: ' + (data.error || 'Terjadi kesalahan'));
    }}
  }})
  .catch(err => {{
    alert('Koneksi gagal: ' + err);
  }});
}}
</script>
</body></html>"""
        self._send_html(200, html)

    # ---------------- API Admin Save ----------------
    def _handle_admin_save(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
        except Exception:
            body = "{}"

        if not self._is_admin_authenticated():
            self._send_json(401, {"success": False, "ok": False, "error": "Unauthorized. Silakan login PIN terlebih dahulu."})
            return

        try:
            data = json.loads(body)
            cfg = ConfigManager()

            if "hub_title" in data:
                cfg.hub_title = data["hub_title"]
            if "hub_subtitle" in data:
                cfg.hub_subtitle = data["hub_subtitle"]
            if "hub_eyebrow" in data:
                cfg.hub_eyebrow = data["hub_eyebrow"]
            if "hub_logo_url" in data:
                cfg.hub_logo_url = data["hub_logo_url"]
            if "corak" in data:
                cfg.corak = data["corak"]
            if "new_admin_pin" in data:
                cfg.hub_admin_pin = str(data["new_admin_pin"] or "").strip() or "1234"
            elif "hub_admin_pin" in data:
                cfg.hub_admin_pin = str(data["hub_admin_pin"] or "").strip() or "1234"
            if "grid_columns" in data:
                cfg.grid_columns = int(data["grid_columns"])
            cfg.save()

            if self.sites_mgr:
                proj_data = data.get("projects") or data.get("sites") or {}
                if isinstance(proj_data, dict):
                    for sid, pinfo in proj_data.items():
                        self.sites_mgr.update_site(
                            sid,
                            show_in_hub=bool(pinfo.get("show_in_hub", True)),
                            is_locked=bool(pinfo.get("is_locked", False)),
                            hub_pin=str(pinfo.get("hub_pin", "")).strip(),
                        )
                elif isinstance(proj_data, list):
                    for pinfo in proj_data:
                        sid = pinfo.get("id")
                        if sid:
                            self.sites_mgr.update_site(
                                sid,
                                show_in_hub=bool(pinfo.get("show_in_hub", True)),
                                is_locked=bool(pinfo.get("is_locked", False)),
                                hub_pin=str(pinfo.get("hub_pin", "")).strip(),
                            )

            expected = self._get_admin_expected_pin()
            new_token = self._compute_admin_session_token(expected)
            payload = json.dumps({"success": True, "ok": True, "message": "Pengaturan Halaman Utama dan Proyek berhasil disimpan!"}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Set-Cookie", f"{self._ADMIN_SESSION_COOKIE}={new_token}; HttpOnly; Path=/; SameSite=Lax")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(payload)
        except Exception as e:
            self._send_json(500, {"success": False, "ok": False, "error": str(e)})

    # ---------------- Admin Auth Helpers ----------------
    _ADMIN_SESSION_COOKIE = "winhost_admin_auth"

    def _get_admin_expected_pin(self) -> str:
        try:
            cfg = ConfigManager()
            pin = str(getattr(cfg, "hub_admin_pin", "") or "").strip()
            return pin or "1234"
        except Exception:
            return "1234"

    def _compute_admin_session_token(self, expected_pin: str) -> str:
        raw = f"{_ADMIN_SESSION_SECRET}:{expected_pin}".encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    def _is_admin_authenticated(self) -> bool:
        expected_pin = self._get_admin_expected_pin()
        expected_token = self._compute_admin_session_token(expected_pin)
        cookie_header = self.headers.get("Cookie", "") or ""
        for part in cookie_header.split(";"):
            part = part.strip()
            if "=" in part:
                k, v = part.split("=", 1)
                if k.strip() == self._ADMIN_SESSION_COOKIE and hmac.compare_digest(v.strip(), expected_token):
                    return True
        return False

    def _serve_vps_admin_login(self):
        css_patterns = get_gateway_css_patterns()
        cfg = ConfigManager()
        corak = getattr(cfg, "corak", "batik") or "batik"
        logo_src = _get_hub_logo_src(cfg)
        logo_html = f'<img src="{logo_src}" alt="Logo" style="max-height:52px;max-width:180px;object-fit:contain;margin-bottom:16px">' if logo_src else ""
        html = f"""<!DOCTYPE html>
<html lang="id"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Login Admin - Wahid VPS WinHost</title>
<style>
*{{box-sizing:border-box}}
body{{background:#0b1220;color:#e8eef9;font-family:-apple-system,Segoe UI,Roboto,sans-serif;margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:16px}}
.login-box{{background:#131e33;border:1px solid #1e2c45;border-radius:24px;padding:40px 36px;max-width:400px;width:100%;box-shadow:0 32px 64px rgba(0,0,0,.7);text-align:center}}
.eyebrow{{color:#3b82f6;font-weight:700;letter-spacing:.08em;text-transform:uppercase;font-size:.72rem;margin-bottom:6px}}
h1{{font-size:1.6rem;margin:0 0 6px}}
.sub{{color:#8fa1bc;font-size:.88rem;margin:0 0 28px}}
.lock-icon{{font-size:3rem;margin-bottom:12px;display:block}}
.pin-input{{width:100%;padding:14px;font-size:1.3rem;background:#0b1220;border:1px solid #1e2c45;border-radius:12px;color:#fff;letter-spacing:6px;text-align:center;outline:none;transition:border-color .2s}}
.pin-input:focus{{border-color:#3b82f6}}
.btn{{display:block;width:100%;background:#3b82f6;color:#fff;padding:12px;border-radius:12px;font-size:1rem;font-weight:600;border:none;cursor:pointer;margin-top:14px;transition:background .2s}}
.btn:hover{{background:#2563eb}}
.error{{color:#ef4444;font-size:.84rem;margin-top:10px;min-height:20px}}
.hint{{color:#8fa1bc;font-size:.78rem;margin-top:18px}}
{css_patterns}
</style></head>
<body data-corak="{corak}"><div class="login-box">
{logo_html}
<span class="lock-icon">🔐</span>
<div class="eyebrow">Wahid VPS WinHost</div>
<h1>Admin Panel</h1>
<p class="sub">Masukkan PIN untuk mengakses pengaturan halaman utama</p>
<input type="password" id="pin" class="pin-input" placeholder="••••••" autofocus maxlength="20"
  onkeydown="if(event.key==='Enter')doLogin()">
<div id="err" class="error"></div>
<button class="btn" onclick="doLogin()">🔓 Masuk ke Admin Panel</button>
<p class="hint">Lupa PIN? Ubah nilai <code>hub_admin_pin</code> di file config WinHost.</p>
</div>
<script>
function doLogin() {{
  const pin = document.getElementById('pin').value.trim();
  document.getElementById('err').innerText = '';
  fetch('/api/admin/login', {{
    method: 'POST',
    headers: {{'Content-Type': 'application/json'}},
    body: JSON.stringify({{pin}})
  }}).then(r => r.json()).then(d => {{
    if (d.ok) {{ window.location.reload(); }}
    else {{ document.getElementById('err').innerText = d.error || 'PIN salah, coba lagi!'; }}
  }}).catch(() => {{ document.getElementById('err').innerText = 'Koneksi gagal.'; }});
}}
</script>
</body></html>"""
        self._send_html(200, html)

    def _handle_admin_login(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length).decode("utf-8")
            data = json.loads(body)
            pin_input = str(data.get("pin", "")).strip()
            expected = self._get_admin_expected_pin()
            if hmac.compare_digest(pin_input, expected):
                token = self._compute_admin_session_token(expected)
                payload = json.dumps({"ok": True}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                cookie = f"{self._ADMIN_SESSION_COOKIE}={token}; HttpOnly; Path=/; SameSite=Lax"
                self.send_header("Set-Cookie", cookie)
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                self.wfile.write(payload)
            else:
                self._send_json(401, {"ok": False, "error": "PIN salah, silakan coba lagi!"})
        except Exception as e:
            self._send_json(400, {"ok": False, "error": str(e)})

    def _handle_admin_logout(self):
        payload = json.dumps({"ok": True}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        # Clear cookie by setting max-age=0
        cookie = f"{self._ADMIN_SESSION_COOKIE}=; HttpOnly; Path=/; SameSite=Lax; Max-Age=0"
        self.send_header("Set-Cookie", cookie)
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(payload)

    def _send_json(self, status: int, data: dict):
        payload = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(payload)

    def _serve_hub_logo(self):
        cfg = ConfigManager()
        cfg_logo = getattr(cfg, "hub_logo_url", "") or ""
        if cfg_logo:
            p = Path(cfg_logo)
            if p.is_file():
                mime, _ = mimetypes.guess_type(str(p))
                try:
                    data = p.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", mime or "image/png")
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    self.wfile.write(data)
                    return
                except Exception:
                    pass

        cfg_dir = Path(os.getenv("APPDATA") or Path.home()) / "WinHost"
        for ext in (".png", ".jpg", ".jpeg", ".svg", ".webp"):
            logo_path = cfg_dir / f"hub-logo{ext}"
            if logo_path.exists():
                mime, _ = mimetypes.guess_type(str(logo_path))
                try:
                    data = logo_path.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", mime or "image/png")
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    self.wfile.write(data)
                    return
                except Exception:
                    pass
        self.send_response(404)
        self.end_headers()

    def _serve_hub_favicon(self):
        cfg = ConfigManager()
        raw = str(getattr(cfg, "hub_favicon", "") or "").strip()
        if raw.startswith(("https://", "http://")):
            self.send_response(302)
            self.send_header("Location", raw)
            self.send_header("Cache-Control", "public, max-age=300")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        path = Path(raw).expanduser()
        if not path.is_file():
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        try:
            if path.stat().st_size > 1024 * 1024:
                raise OSError("favicon exceeds size limit")
            content = path.read_bytes()
            mime = mimetypes.guess_type(str(path))[0] or "image/x-icon"
            if not mime.startswith("image/"):
                raise OSError("unsupported favicon format")
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "public, max-age=300")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD": self.wfile.write(content)
        except OSError:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()



class _QuietErrorHandlerMixin:
    """Senyapkan traceback dari koneksi yang diputus client.

    Browser menutup tab / membatalkan request akan memicu ConnectionResetError,
    BrokenPipeError, atau timeout — itu normal dan tidak perlu dicetak ke console.
    Error lain tetap ditampilkan seperti biasa.
    """

    _QUIET_ERRORS = (
        ConnectionResetError,
        BrokenPipeError,
        TimeoutError,
        ConnectionAbortedError,
    )

    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1]
        if isinstance(exc, self._QUIET_ERRORS):
            return  # client memutus koneksi — bukan error server
        super().handle_error(request, client_address)


class ThreadedTCPServer(_QuietErrorHandlerMixin, socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


class DualStackTCPServer(_QuietErrorHandlerMixin, socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True
    address_family = socket.AF_INET6

    def server_bind(self):
        try:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        except (AttributeError, OSError):
            pass
        super().server_bind()


class GatewayServer:
    def __init__(self, port: int = 8000, sites_mgr: Optional[SitesManager] = None,
                 log_callback: Optional[Callable[[str, str], None]] = None,
                 traffic_callback: Optional[Callable[[dict], None]] = None):
        self.port = port
        self.sites_mgr = sites_mgr
        self.log_callback = log_callback
        self.traffic_callback = traffic_callback
        self.httpd: Optional[socketserver.TCPServer] = None
        self.server_thread: Optional[threading.Thread] = None
        self.is_running = False
        self.total_requests = 0

    def _traffic_wrapper(self, data: dict):
        self.total_requests += 1
        if self.traffic_callback:
            self.traffic_callback(data)

    def start(self) -> bool:
        if self.is_running:
            return True

        MasterGatewayHandler.sites_mgr = self.sites_mgr
        MasterGatewayHandler.log_callback = self.log_callback
        MasterGatewayHandler.traffic_callback = self._traffic_wrapper
        MasterGatewayHandler.gateway_port = self.port

        try:
            try:
                # Coba Dual-Stack IPv6 + IPv4 (mengamankan ::1 dan 127.0.0.1 sekaligus dari pembajakan)
                self.httpd = DualStackTCPServer(("::", self.port), MasterGatewayHandler)
            except Exception:
                # Fallback ke IPv4 murni jika OS/lingkungan tidak mengizinkan dual-stack
                self.httpd = ThreadedTCPServer(("", self.port), MasterGatewayHandler)

            self.server_thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
            self.server_thread.start()
            self.is_running = True
            if self.log_callback:
                self.log_callback(f"Gateway aktif di port {self.port} (Dual-Stack IPv4/IPv6 terproteksi).", "SUCCESS")
            return True
        except OSError as e:
            if self.log_callback:
                self.log_callback(f"Gagal memakai port {self.port}: {e}. Ubah port gateway di Pengaturan.", "ERROR")
            self.is_running = False
            return False
        except Exception as e:
            if self.log_callback:
                self.log_callback(f"Gagal menyalakan gateway: {e}", "ERROR")
            self.is_running = False
            return False

    def stop(self):
        if self.httpd:
            try:
                self.httpd.shutdown()
                self.httpd.server_close()
            except Exception:
                pass
        self.is_running = False
        self.httpd = None
        if self.log_callback:
            self.log_callback("Gateway dihentikan.", "INFO")
