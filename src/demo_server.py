import http.server
import socketserver
import threading
import socket
from typing import Optional

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="id">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Wahid VPS WinHost - Wahid Polgri</title>
    <style>
        :root {
            --primary: #3b82f6;
            --primary-glow: rgba(59, 130, 246, 0.4);
            --bg: #0f172a;
            --card-bg: #1e293b;
            --text-main: #f8fafc;
            --text-muted: #94a3b8;
            --success: #10b981;
            --accent: #6366f1;
        }
        * {
            margin: 0;
            padding: 0;
            box-sizing: border-box;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
        }
        body {
            background-color: var(--bg);
            color: var(--text-main);
            min-height: 100vh;
            display: flex;
            align-items: center;
            justify-content: center;
            padding: 20px;
        }
        .container {
            max-width: 650px;
            width: 100%;
            background: var(--card-bg);
            border: 1px solid rgba(255, 255, 255, 0.1);
            border-radius: 20px;
            padding: 40px 30px;
            box-shadow: 0 25px 50px -12px rgba(0, 0, 0, 0.5), 0 0 30px var(--primary-glow);
            text-align: center;
            animation: fadeIn 0.8s ease-out;
        }
        @keyframes fadeIn {
            from { opacity: 0; transform: translateY(20px); }
            to { opacity: 1; transform: translateY(0); }
        }
        .badge {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            background: rgba(16, 185, 129, 0.15);
            color: var(--success);
            padding: 6px 14px;
            border-radius: 9999px;
            font-size: 0.875rem;
            font-weight: 600;
            margin-bottom: 20px;
            border: 1px solid rgba(16, 185, 129, 0.3);
        }
        .badge-dot {
            width: 8px;
            height: 8px;
            background-color: var(--success);
            border-radius: 50%;
            box-shadow: 0 0 10px var(--success);
            animation: pulse 2s infinite;
        }
        @keyframes pulse {
            0%, 100% { opacity: 1; transform: scale(1); }
            50% { opacity: 0.5; transform: scale(1.2); }
        }
        h1 {
            font-size: 2rem;
            font-weight: 800;
            margin-bottom: 12px;
            background: linear-gradient(135deg, #60a5fa, #a855f7);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }
        p.subtitle {
            color: var(--text-muted);
            font-size: 1rem;
            margin-bottom: 30px;
            line-height: 1.5;
        }
        .info-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
            gap: 16px;
            margin-bottom: 30px;
            text-align: left;
        }
        .info-card {
            background: rgba(15, 23, 42, 0.6);
            border: 1px solid rgba(255, 255, 255, 0.05);
            padding: 16px;
            border-radius: 12px;
        }
        .info-card .title {
            font-size: 0.75rem;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            color: var(--text-muted);
            margin-bottom: 6px;
        }
        .info-card .value {
            font-size: 1rem;
            font-weight: 600;
            color: var(--text-main);
            word-break: break-all;
        }
        .features {
            text-align: left;
            background: rgba(255, 255, 255, 0.03);
            border-radius: 12px;
            padding: 20px;
            margin-bottom: 30px;
        }
        .features h3 {
            font-size: 0.95rem;
            margin-bottom: 12px;
            color: #93c5fd;
        }
        .features ul {
            list-style-type: none;
        }
        .features li {
            font-size: 0.875rem;
            color: var(--text-muted);
            margin-bottom: 8px;
            display: flex;
            align-items: center;
            gap: 8px;
        }
        .features li::before {
            content: "✓";
            color: var(--success);
            font-weight: bold;
        }
        footer {
            font-size: 0.8rem;
            color: var(--text-muted);
            border-top: 1px solid rgba(255, 255, 255, 0.08);
            padding-top: 20px;
        }
    </style>
</head>
<body>
    <div class="container">
        <div class="badge">
            <span class="badge-dot"></span>
            Wahid VPS WinHost Server Active
        </div>
        <h1>Web Server Siap Pakai</h1>
        <p class="subtitle">Aplikasi lokal berhasil di-hosting dan terhubung ke jaringan dual-network (LAN & Public Cloudflare Tunnel).</p>
        
        <div class="info-grid">
            <div class="info-card">
                <div class="title">Dual Routing Mode</div>
                <div class="value">Wi-Fi LAN + Public Edge</div>
            </div>
            <div class="info-card">
                <div class="title">Keamanan SSL/TLS</div>
                <div class="value">End-to-End Encrypted</div>
            </div>
        </div>

        <div class="features">
            <h3>Status Konektivitas:</h3>
            <ul>
                <li>Jaringan Wi-Fi/LAN: Akses langsung via QR Code & IP Lokal</li>
                <li>Jaringan Global: Outbound Cloudflare Named Tunnel</li>
                <li>Windows Defender Firewall: Otomatis diatur dan diproteksi</li>
            </ul>
        </div>

        <footer>
            Wahid VPS WinHost &bull; Multi Project Hosting
        </footer>
    </div>
</body>
</html>
"""

class CustomHTTPHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(HTML_TEMPLATE.encode('utf-8'))

    def log_message(self, format, *args):
        # Suppress default console spam
        pass

class ReusableTCPServer(socketserver.TCPServer):
    allow_reuse_address = True

class DemoServer:
    def __init__(self, port: int = 8000):
        self.port = port
        self.httpd: Optional[ReusableTCPServer] = None
        self.thread: Optional[threading.Thread] = None
        self.is_running = False

    def start(self) -> bool:
        if self.is_running:
            return True
        try:
            self.httpd = ReusableTCPServer(("", self.port), CustomHTTPHandler)
            self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
            self.thread.start()
            self.is_running = True
            return True
        except Exception as e:
            print(f"[DemoServer] Failed to start on port {self.port}: {e}")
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
