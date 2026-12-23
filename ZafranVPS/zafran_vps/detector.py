"""Conservative project detector. Detected commands are suggestions for review."""
from __future__ import annotations

import json
from pathlib import Path


def detect(folder: str | Path) -> dict:
    root = Path(folder).expanduser()
    if not root.is_dir():
        return {"kind": "static", "command": "", "port": 0, "note": "Folder tidak ditemukan"}
    if (root / "artisan").exists():
        return {"kind": "laravel", "command": "php artisan serve --host 127.0.0.1 --port {port}", "port": 8000, "note": "Laravel; pastikan composer install sudah dijalankan."}
    if (root / "manage.py").exists():
        return {"kind": "python", "command": "python3 manage.py runserver 127.0.0.1:{port}", "port": 8000, "note": "Django"}
    package = root / "package.json"
    if package.exists():
        try:
            info = json.loads(package.read_text(encoding="utf-8"))
            scripts = info.get("scripts", {})
            deps = {**info.get("dependencies", {}), **info.get("devDependencies", {})}
            if "vite" in deps:
                return {"kind": "node", "command": "npm run dev -- --host 127.0.0.1 --port {port}", "port": 5173, "note": "Vite; periksa script dev dan allowedHosts."}
            if "next" in deps:
                return {"kind": "node", "command": "npm run dev -- --hostname 127.0.0.1 --port {port}", "port": 3000, "note": "Next.js"}
            script = "start" if "start" in scripts else "dev" if "dev" in scripts else None
            if script:
                return {"kind": "node", "command": f"npm run {script}", "port": 3000, "note": "Periksa apakah aplikasi membaca PORT dari environment."}
        except (OSError, json.JSONDecodeError):
            return {"kind": "node", "command": "", "port": 3000, "note": "package.json tidak valid."}
    if (root / "go.mod").exists():
        return {"kind": "go", "command": "go run .", "port": 8080, "note": "Periksa port yang digunakan aplikasi Go."}
    if (root / "index.php").exists():
        return {"kind": "php", "command": "php -S 127.0.0.1:{port} -t .", "port": 8080, "note": "PHP built-in server."}
    for entry in ("app.py", "main.py"):
        if (root / entry).exists():
            return {"kind": "python", "command": f"python3 {entry}", "port": 8000, "note": "Pastikan aplikasi bind ke port yang dipilih."}
    return {"kind": "static", "command": "", "port": 0, "note": "Static HTML jika folder berisi index.html."}
