import tempfile
import unittest
import http.client
import urllib.error
import urllib.request
import threading
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from zafran_vps.config import Config
from zafran_vps.cloudflare import CloudflareClient, CloudflareError
from zafran_vps.detector import detect
from zafran_vps.gateway import Gateway
from zafran_vps.runner import port_open, Runner


class CoreTests(unittest.TestCase):
    def test_runner_port_allocator_skips_reserved_and_busy_ports(self):
        blocker = socket.socket(); blocker.bind(("127.0.0.1", 0)); blocker.listen(1)
        busy = blocker.getsockname()[1]
        try:
            port = Runner._find_free_port(busy, (busy + 1,))
            self.assertNotIn(port, (busy, busy + 1))
            self.assertGreater(port, 0)
        finally:
            blocker.close()

    def test_cloudflare_publishes_dns_and_preserves_unmanaged_ingress(self):
        class FakeCloudflare(CloudflareClient):
            def __init__(self):
                self.calls = []
                self.config = {"warp-routing": {"enabled": False}, "ingress": [
                    {"hostname": "manual.example.com", "service": "http://127.0.0.1:9000"},
                    {"service": "http_status:404"},
                ]}
            def _request(self, method, path, body=None):
                self.calls.append((method, path, body))
                if method == "GET" and "/dns_records?" in path:
                    return {"result": []}
                if method == "POST":
                    return {"result": {"id": "record-1"}}
                if method == "GET" and "/configurations" in path:
                    return {"result": {"config": self.config}}
                if method == "PUT" and "/configurations" in path:
                    self.config = body["config"]
                    return {"result": {}}
                raise AssertionError((method, path))
        client = FakeCloudflare()
        published = client.publish_projects(
            account_id="a" * 32, zone_id="b" * 32, zone_name="example.com",
            tunnel_id="12345678-1234-1234-1234-123456789abc",
            projects=[{"id": "p1", "name": "My App", "kind": "node"}],
            origins={"p1": 5173},
        )
        self.assertEqual(published["p1"]["hostname"], "my-app.example.com")
        routes = client.config["ingress"]
        self.assertEqual(routes[0]["hostname"], "manual.example.com")
        self.assertEqual(routes[1]["service"], "http://127.0.0.1:5173")
        self.assertEqual(routes[-1]["service"], "http_status:404")
        self.assertTrue(any(call[0] == "POST" and "/dns_records" in call[1] for call in client.calls))

    def test_cloudflare_refuses_invalid_tunnel_uuid_before_api_calls(self):
        client = CloudflareClient("test")
        client._request = lambda *args, **kwargs: self.fail("API should not be called")
        with self.assertRaises(CloudflareError):
            client.publish_projects(
                account_id="a" * 32, zone_id="b" * 32, zone_name="example.com",
                tunnel_id="------------------------------------", projects=[], origins={},
            )

    def test_config_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(Path(tmp))
            cfg.projects = [{"id": "x", "name": "Demo"}]
            cfg.settings["port"] = 8123
            cfg.save()
            loaded = Config(Path(tmp))
            self.assertEqual(loaded.projects[0]["id"], "x")
            self.assertEqual(loaded.settings["port"], 8123)

    def test_static_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "index.html").write_text("ok")
            self.assertEqual(detect(tmp)["kind"], "static")

    def test_gateway_bind_and_stop(self):
        gw = Gateway(lambda: [], 0, False)
        ok, _ = gw.start()
        self.assertTrue(ok)
        self.assertTrue(port_open(gw.port))
        gw.stop()
        self.assertFalse(port_open(gw.port))

    def test_gateway_moves_when_requested_port_is_busy(self):
        blocker = socket.socket(); blocker.bind(("127.0.0.1", 0)); blocker.listen(1)
        busy_port = blocker.getsockname()[1]
        gw = Gateway(lambda: [], busy_port, False)
        try:
            ok, message = gw.start()
            self.assertTrue(ok, message)
            self.assertNotEqual(gw.port, busy_port)
        finally:
            gw.stop(); blocker.close()

    def test_gateway_serves_static_alias_and_rejects_parent_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp, "site")
            root.mkdir()
            (root / "index.html").write_text("zafran test")
            projects = [{"id": "1", "name": "Demo", "kind": "static", "root": str(root), "alias": "demo", "enabled": True, "default": False}]
            gw = Gateway(lambda: projects, 0, False)
            ok, message = gw.start()
            self.assertTrue(ok, message)
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{gw.port}/demo/") as response:
                    self.assertEqual(response.read(), b"zafran test")
                req = urllib.request.Request(f"http://127.0.0.1:{gw.port}/demo/%2e%2e/%2e%2e/etc/passwd")
                with self.assertRaises(urllib.error.HTTPError) as error:
                    urllib.request.urlopen(req)
                self.assertEqual(error.exception.code, 403)
            finally:
                gw.stop()

    def test_gateway_hub_escapes_project_name(self):
        projects = [{"id": "1", "name": '<script>alert("x")</script>', "kind": "static", "root": ".", "alias": "demo", "enabled": True}]
        gw = Gateway(lambda: projects, 0, False)
        ok, message = gw.start()
        self.assertTrue(ok, message)
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{gw.port}/") as response:
                body = response.read().decode()
                self.assertNotIn("<script>", body)
                self.assertIn("&lt;script&gt;", body)
                self.assertEqual(response.headers.get("Content-Security-Policy"), "default-src 'none'; style-src 'unsafe-inline';")
        finally:
            gw.stop()

    def test_headless_status_api_reports_only_enabled_projects(self):
        projects = [
            {"id": "1", "name": "Static", "kind": "static", "root": ".", "enabled": True, "port": 0},
            {"id": "2", "name": "Disabled", "kind": "node", "enabled": False, "port": 4000},
        ]
        gw = Gateway(lambda: projects, 0, False)
        ok, message = gw.start(); self.assertTrue(ok, message)
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{gw.port}/__zafran/api/status") as response:
                import json
                payload = json.loads(response.read())
                self.assertEqual(payload["gateway"], "running")
                self.assertEqual([item["name"] for item in payload["projects"]], ["Static"])
                self.assertEqual(payload["projects"][0]["status"], "running")
                self.assertEqual(response.headers.get("Cache-Control"), "no-store")
        finally:
            gw.stop()

    def test_gateway_proxies_get_and_post(self):
        class Echo(BaseHTTPRequestHandler):
            def do_GET(self):
                body = self.path.encode()
                self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
            def log_message(self, *_): pass
        upstream = ThreadingHTTPServer(("127.0.0.1", 0), Echo)
        thread = threading.Thread(target=upstream.serve_forever, daemon=True); thread.start()
        projects = [{"id": "p", "name": "Proxy", "kind": "proxy", "port": upstream.server_address[1], "alias": "api", "enabled": True}]
        gw = Gateway(lambda: projects, 0, False)
        ok, message = gw.start(); self.assertTrue(ok, message)
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{gw.port}/api/hello?x=1") as response:
                self.assertEqual(response.read(), b"/hello?x=1")
            req = urllib.request.Request(f"http://127.0.0.1:{gw.port}/api/echo", data=b"payload", method="POST")
            with urllib.request.urlopen(req) as response:
                self.assertEqual(response.read(), b"payload")
        finally:
            gw.stop(); upstream.shutdown(); upstream.server_close()

    def test_alias_redirect_location_is_rewritten(self):
        class Redirector(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", f"http://localhost:{self.server.server_address[1]}/login")
                self.send_header("Content-Length", "0"); self.end_headers()
            def log_message(self, *_): pass
        upstream = ThreadingHTTPServer(("127.0.0.1", 0), Redirector)
        threading.Thread(target=upstream.serve_forever, daemon=True).start()
        projects = [{"id": "a", "name": "App", "kind": "node", "port": upstream.server_address[1], "alias": "app", "enabled": True}]
        gw = Gateway(lambda: projects, 0, False); ok, message = gw.start(); self.assertTrue(ok, message)
        try:
            conn = http.client.HTTPConnection("127.0.0.1", gw.port)
            conn.request("GET", "/app/go")
            response = conn.getresponse()
            self.assertEqual(response.status, 302)
            self.assertEqual(response.getheader("Location"), f"http://127.0.0.1:{gw.port}/app/login")
            conn.close()
        finally:
            gw.stop(); upstream.shutdown(); upstream.server_close()

    def test_static_origin_blocks_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp, "public"); root.mkdir(); (root / "index.html").write_text("private site")
            runner = Runner()
            ok, port, message = runner.start_static_origin({"id": "s", "root": str(root), "spa": False})
            self.assertTrue(ok, message)
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/") as response:
                    self.assertEqual(response.read(), b"private site")
                with self.assertRaises(urllib.error.HTTPError) as error:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}/%2e%2e/outside")
                self.assertEqual(error.exception.code, 403)
            finally:
                runner.stop("s")

    def test_gateway_websocket_upgrade_and_relay(self):
        upstream = socket.socket()
        upstream.bind(("127.0.0.1", 0)); upstream.listen(1)
        upstream_port = upstream.getsockname()[1]
        def echo_ws():
            conn, _ = upstream.accept()
            data = b""
            while b"\r\n\r\n" not in data: data += conn.recv(4096)
            conn.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n")
            try:
                while True:
                    chunk = conn.recv(4096)
                    if not chunk: break
                    conn.sendall(chunk)
            except OSError: pass
            conn.close()
        threading.Thread(target=echo_ws, daemon=True).start()
        projects = [{"id": "ws", "name": "WS", "kind": "node", "port": upstream_port, "alias": "socket", "enabled": True}]
        gw = Gateway(lambda: projects, 0, False)
        ok, message = gw.start(); self.assertTrue(ok, message)
        client = socket.create_connection(("127.0.0.1", gw.port), timeout=4)
        try:
            client.sendall((f"GET /socket/ws HTTP/1.1\r\nHost: localhost:{gw.port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n").encode())
            handshake = b""
            while b"\r\n\r\n" not in handshake: handshake += client.recv(4096)
            self.assertIn(b"101 Switching Protocols", handshake)
            client.sendall(b"test-ws-frame")
            self.assertEqual(client.recv(64), b"test-ws-frame")
        finally:
            client.close(); gw.stop(); upstream.close()


if __name__ == "__main__":
    unittest.main()
