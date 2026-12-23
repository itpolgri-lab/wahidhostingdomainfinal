import json
import os
import socket
import sys
import tempfile
import threading
import time
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="winhost_test_")
os.environ["APPDATA"] = TMP
sys.path.insert(0, str(Path(__file__).resolve().parent))

from src.config_manager import ConfigManager
from src.sites_manager import SitesManager
from src.project_runner import ProjectDetector, build_command, port_listening, _clear_stale_vite_hot
from src.static_server import StaticServer
from src.gateway_server import GatewayServer


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class EchoBackend(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    requests = []

    def log_message(self, *args):
        pass

    def _send(self, status=200, payload=b"{}", headers=None):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        EchoBackend.requests.append(("GET", self.path, "", self.headers.get("Host", "")))
        if self.path.startswith("/redirect"):
            self.send_response(302)
            self.send_header("Location", "/dashboard")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self._send(payload=json.dumps({"method": "GET", "path": self.path}).encode())

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode("utf-8")
        EchoBackend.requests.append(("POST", self.path, body, self.headers.get("Host", "")))
        self._send(payload=json.dumps({"method": "POST", "path": self.path, "body": body}).encode())


def test_config():
    cfg = ConfigManager()
    cfg.token = "token_rahasia_123"
    cfg.save()
    assert cfg.token == "token_rahasia_123"
    print("[OK] Config + DPAPI token roundtrip")


def test_detector():
    root = Path(TMP) / "proj"
    root.mkdir(parents=True, exist_ok=True)

    (root / "index.php").write_text("<?php echo 'hi';", encoding="utf-8")
    info = ProjectDetector.detect(str(root))
    assert info["kind"] == "php", info
    print(f"[OK] Detector PHP: {info['command']}")

    (root / "composer.json").write_text("{}", encoding="utf-8")
    (root / "artisan").write_text("", encoding="utf-8")
    info = ProjectDetector.detect(str(root))
    assert info["kind"] == "laravel", info
    print(f"[OK] Detector Laravel: {info['command']}")

    (root / "artisan").unlink()
    (root / "index.php").unlink()
    (root / "composer.json").unlink()
    (root / "package.json").write_text(json.dumps({
        "scripts": {"dev": "vite"},
        "devDependencies": {"vite": "^5"},
    }), encoding="utf-8")
    info = ProjectDetector.detect(str(root))
    assert info["kind"] == "node" and "{port}" in info["command"], info
    print(f"[OK] Detector Node/Vite: {info['command']}")

    (root / "package.json").unlink()
    (root / "go.mod").write_text("module demo\n", encoding="utf-8")
    info = ProjectDetector.detect(str(root))
    assert info["kind"] == "go", info
    print(f"[OK] Detector Go: {info['command']}")


def test_gateway():
    sites = SitesManager()
    static_root = Path(TMP) / "static_site"
    static_root.mkdir(parents=True, exist_ok=True)
    (static_root / "index.html").write_text("<h1>static ok</h1>", encoding="utf-8")
    (Path(TMP) / "secret.txt").write_text("jangan terbaca", encoding="utf-8")

    backend_port = free_port()
    backend = ThreadingHTTPServer(("127.0.0.1", backend_port), EchoBackend)
    threading.Thread(target=backend.serve_forever, daemon=True).start()

    sites.add_site("Aplikasi Dinamis", "", "app", "proxy", str(static_root), internal_port=backend_port)
    sites.add_site("Website Statis", "", "web", "static", str(static_root), is_default=True)

    gateway_port = free_port()
    gw = GatewayServer(port=gateway_port, sites_mgr=sites)
    assert gw.start(), "gateway gagal start"
    time.sleep(0.3)

    def request(method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", gateway_port, timeout=5)
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        data = resp.read()
        result = (resp.status, dict(resp.getheaders()), data)
        conn.close()
        return result

    status, headers, data = request("GET", "/app/hello?x=1")
    assert status == 200, status
    payload = json.loads(data)
    assert payload["path"] == "/hello?x=1", payload
    assert EchoBackend.requests[-1][3] == f"127.0.0.1:{gateway_port}", EchoBackend.requests[-1]
    print(f"[OK] Proxy GET: path prefix dibuang -> {payload['path']}")

    status, _, data = request("POST", "/app/echo", body="halo=1", headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert status == 200, status
    payload = json.loads(data)
    assert payload["method"] == "POST" and payload["body"] == "halo=1", payload
    print("[OK] Proxy POST: body diteruskan")

    status, headers, _ = request("GET", "/app/redirect")
    assert status == 302, status
    assert headers.get("Location") in ("/app/dashboard", f"http://127.0.0.1:{gateway_port}/app/dashboard"), headers
    print(f"[OK] Redirect ditulis ulang: {headers.get('Location')}")

    status, _, data = request("GET", "/_next/chunk.js", headers={"Referer": f"http://127.0.0.1:{gateway_port}/app/page"})
    payload = json.loads(data)
    assert status == 200 and payload["path"] == "/_next/chunk.js", (status, payload)
    print("[OK] Aset absolut lewat Referer tetap ke proyek alias")

    status, headers, _ = request("GET", "/redirect", headers={"Referer": f"http://127.0.0.1:{gateway_port}/app/page"})
    assert status == 302 and headers.get("Location") in ("/app/dashboard", f"http://127.0.0.1:{gateway_port}/app/dashboard"), (status, headers)
    print(f"[OK] Redirect dari aset Referer diberi prefix alias: {headers.get('Location')}")

    status, _, data = request("GET", "/web/")
    assert status == 200 and b"static ok" in data, (status, data)
    print("[OK] Static site via alias")

    status, _, _ = request("GET", "/web/%2e%2e/secret.txt")
    assert status == 403, status
    print("[OK] Directory traversal ditolak (403)")

    status, _, data = request("GET", "/")
    assert status == 200 and b"static ok" in data, (status, data)
    print("[OK] Root dilayani default site")

    # Multi-domain & custom domain routing test
    sites.add_site("Multi Domain Site", "https://app1.custom.com, app2.other.org", "multi", "proxy", str(static_root), internal_port=backend_port)
    status, _, data = request("GET", "/domain-test-1", headers={"Host": "app1.custom.com"})
    assert status == 200 and json.loads(data)["path"] == "/domain-test-1", (status, data)
    print("[OK] Multi-domain routing: domain 1 (app1.custom.com)")

    status, _, data = request("GET", "/domain-test-2", headers={"Host": "app2.other.org"})
    assert status == 200 and json.loads(data)["path"] == "/domain-test-2", (status, data)
    print("[OK] Multi-domain routing: domain 2 (app2.other.org)")

    status, _, data = request("GET", "/domain-test-3", headers={"Host": "www.app1.custom.com"})
    assert status == 200 and json.loads(data)["path"] == "/domain-test-3", (status, data)
    print("[OK] Multi-domain routing: www prefix (www.app1.custom.com)")

    gw.stop()
    backend.shutdown()
    backend.server_close()


def test_legacy_command():
    root = Path(TMP) / "legacy_php"
    root.mkdir(parents=True, exist_ok=True)
    (root / "index.php").write_text("<?php echo 'ok';", encoding="utf-8")
    site = {"kind": "php", "root_path": str(root), "internal_port": 8123, "command": ""}
    command = build_command(site)
    assert command == "php -S 127.0.0.1:8123 -t .", command
    print(f"[OK] Proyek lama tanpa command: {command}")


def test_node_express():
    root = Path(TMP) / "express_app"
    root.mkdir(parents=True, exist_ok=True)
    (root / "package.json").write_text(json.dumps({
        "main": "server.js",
        "scripts": {"start": "node server.js", "dev": "node --watch server.js"},
        "dependencies": {"express": "^5"},
    }), encoding="utf-8")
    info = ProjectDetector.detect(str(root))
    assert info["kind"] == "node" and info["command"] == "npm run start", info
    print(f"[OK] Detector Node/Express: {info['command']}")


def test_static_server():
    root = Path(TMP) / "static_origin"
    root.mkdir(parents=True, exist_ok=True)
    (root / "index.html").write_text("<h1>origin ok</h1>", encoding="utf-8")
    (root / "app.js").write_text("console.log(1);", encoding="utf-8")

    server = StaticServer(str(root), spa_fallback=True)
    port = server.start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/")
        resp = conn.getresponse()
        assert resp.status == 200 and b"origin ok" in resp.read(), resp.status
        conn.close()

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/rute/spa")
        resp = conn.getresponse()
        assert resp.status == 200 and b"origin ok" in resp.read(), resp.status
        assert "no-store" in (resp.getheader("Cache-Control") or ""), resp.getheaders()
        conn.close()

        assert port_listening(port)
    finally:
        server.stop()
    time.sleep(0.2)
    assert not port_listening(port), port
    print(f"[OK] Static origin server port {port} (+SPA fallback, no-store)")


def test_go_and_laravel_detection():
    go_root = Path(TMP) / "go_env"
    go_root.mkdir(parents=True, exist_ok=True)
    (go_root / "go.mod").write_text("module demo\n\ngo 1.22\n", encoding="utf-8")
    (go_root / "main.go").write_text(
        'package main\nimport ("net/http"; "os")\nfunc main(){ http.ListenAndServe(":"+os.Getenv("PORT"), nil) }\n',
        encoding="utf-8",
    )
    info = ProjectDetector.detect(str(go_root))
    assert info["kind"] == "go" and info["port"] == 0, info
    assert "PORT" in info["note"], info
    assert build_command({"kind": "go", "root_path": str(go_root), "internal_port": 8123, "command": ""}) == "go run ."
    print("[OK] Detector Go memakai env PORT")

    hard_root = Path(TMP) / "go_hard"
    hard_root.mkdir(parents=True, exist_ok=True)
    (hard_root / "go.mod").write_text("module demo\n", encoding="utf-8")
    (hard_root / "main.go").write_text(
        'package main\nimport "net/http"\nfunc main(){ http.ListenAndServe(":8080", nil) }\n',
        encoding="utf-8",
    )
    info = ProjectDetector.detect(str(hard_root))
    assert info["kind"] == "go" and info["port"] == 8080, info
    print(f"[OK] Detector Go port hardcoded: {info['port']}")

    gin_root = Path(TMP) / "go_gin"
    gin_root.mkdir(parents=True, exist_ok=True)
    (gin_root / "go.mod").write_text("module demo\n", encoding="utf-8")
    (gin_root / "main.go").write_text(
        'package main\nfunc main(){ r := gin.Default(); r.Run(":9091") }\n',
        encoding="utf-8",
    )
    info = ProjectDetector.detect(str(gin_root))
    assert info["port"] == 9091, info
    print(f"[OK] Detector Go (gin) port: {info['port']}")

    laravel = Path(TMP) / "laravel_app"
    laravel.mkdir(parents=True, exist_ok=True)
    (laravel / "artisan").write_text("", encoding="utf-8")
    (laravel / "composer.json").write_text("{}", encoding="utf-8")
    info = ProjectDetector.detect(str(laravel))
    assert info["kind"] == "laravel" and "vendor" in info["note"], info
    command = build_command({"kind": "laravel", "root_path": str(laravel), "internal_port": 8124, "command": ""})
    assert command == "php artisan serve --host=127.0.0.1 --port 8124", command
    print(f"[OK] Detector Laravel: {command}")

    (laravel / "vendor").mkdir(exist_ok=True)
    (laravel / "vendor" / "autoload.php").write_text("<?php", encoding="utf-8")
    info = ProjectDetector.detect(str(laravel))
    assert "belum ada" not in info["note"], info
    print("[OK] Detector Laravel mengenali vendor siap")

    hot = laravel / "public" / "hot"
    hot.parent.mkdir(parents=True, exist_ok=True)
    hot.write_text(f"http://127.0.0.1:{free_port()}", encoding="utf-8")
    assert _clear_stale_vite_hot(laravel) and not hot.exists()
    print("[OK] public/hot basi dihapus saat Vite dev mati")

    live_port = free_port()
    live = ThreadingHTTPServer(("127.0.0.1", live_port), EchoBackend)
    threading.Thread(target=live.serve_forever, daemon=True).start()
    time.sleep(0.2)
    hot.write_text(f"http://127.0.0.1:{live_port}", encoding="utf-8")
    assert not _clear_stale_vite_hot(laravel) and hot.exists()
    live.shutdown()
    live.server_close()
    print("[OK] public/hot dipertahankan saat Vite dev hidup")


def test_ports():
    port = free_port()
    assert not port_listening(port), port
    server = ThreadingHTTPServer(("127.0.0.1", port), EchoBackend)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    time.sleep(0.2)
    assert port_listening(port), port
    server.shutdown()
    server.server_close()
    print("[OK] Deteksi port listening")


if __name__ == "__main__":
    test_config()
    test_detector()
    test_gateway()
    test_legacy_command()
    test_node_express()
    test_static_server()
    test_go_and_laravel_detection()
    test_ports()
    print("\nSEMUA SMOKE TEST LULUS")
