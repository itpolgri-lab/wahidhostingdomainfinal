"""XDG paths and JSON-backed project configuration."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any


def data_dir() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "zafran-vps"


class Config:
    def __init__(self, directory: Path | None = None):
        self.directory = directory or data_dir()
        self.file = self.directory / "projects.json"
        self.settings_file = self.directory / "settings.json"
        self.projects: list[dict[str, Any]] = []
        self.settings = {
            "port": 8000, "lan_access": False, "auto_start": False, "domain": "", "theme": "dark",
            "cloudflare_account_id": "", "cloudflare_zone_id": "", "cloudflare_zone_name": "",
            "cloudflare_tunnel_id": "", "cloudflare_managed_routes": {},
        }
        self.load()

    def load(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        for path, attr in ((self.file, "projects"), (self.settings_file, "settings")):
            if not path.exists():
                continue
            try:
                value = json.loads(path.read_text(encoding="utf-8"))
                if attr == "projects" and isinstance(value, list):
                    self.projects = [p for p in value if isinstance(p, dict)]
                elif attr == "settings" and isinstance(value, dict):
                    self.settings.update(value)
            except (OSError, json.JSONDecodeError) as exc:
                backup = path.with_suffix(path.suffix + ".corrupt")
                try:
                    path.replace(backup)
                except OSError:
                    pass
                print(f"Konfigurasi {path} tidak terbaca ({exc}); salinan korup: {backup}")

    @staticmethod
    def _atomic_write(path: Path, data: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(data, stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp_name, path)
            path.chmod(0o600)
        finally:
            try:
                os.unlink(tmp_name)
            except FileNotFoundError:
                pass

    def save(self) -> None:
        self._atomic_write(self.file, self.projects)
        self._atomic_write(self.settings_file, self.settings)

