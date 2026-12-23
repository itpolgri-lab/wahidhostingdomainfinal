"""Backup & restore otomatis untuk data dan konfigurasi WinHost.

Membuat arsip .zip berisi:
  - config.json        (konfigurasi aplikasi)
  - sites.json         (daftar proyek)
  - cloudflared/       (config.yml + credentials tunnel)
  - manifest.json      (metadata backup)

Opsional: file proyek (root_path tiap site) bila backup_include_projects aktif.
"""

import json
import shutil
import threading
import time
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional


class BackupManager:
    """Kelola backup/restore data WinHost."""

    def __init__(
        self,
        data_dir: Path,
        cloudflared_dir: Optional[Path] = None,
        log_callback: Optional[Callable[[str, str], None]] = None,
    ):
        self.data_dir = Path(data_dir)
        self.cloudflared_dir = Path(cloudflared_dir) if cloudflared_dir else (Path.home() / ".cloudflared")
        self._log = log_callback or (lambda msg, lvl="INFO": print(f"[{lvl}] {msg}"))
        self.backup_dir = self.data_dir / "backups"
        self._lock = threading.Lock()
        self.last_backup_at: Optional[float] = None
        self.last_backup_file: Optional[str] = None

    # ---------------------------------------------------------- util
    @property
    def config_file(self) -> Path:
        return self.data_dir / "config.json"

    @property
    def sites_file(self) -> Path:
        return self.data_dir / "sites.json"

    def ensure_dir(self) -> Path:
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        return self.backup_dir

    def _timestamp(self) -> str:
        return datetime.now().strftime("%Y%m%d-%H%M%S")

    # ---------------------------------------------------------- backup
    def create_backup(
        self,
        include_projects: bool = False,
        project_roots: Optional[List[str]] = None,
        note: str = "",
    ) -> Optional[Path]:
        """Buat backup zip. Return path file backup atau None bila gagal."""
        with self._lock:
            try:
                self.ensure_dir()
                ts = self._timestamp()
                safe_note = "".join(ch for ch in note if ch.isalnum() or ch in "-_ ").strip().replace(" ", "-")
                name = f"winhost-backup-{ts}" + (f"-{safe_note}" if safe_note else "")
                out_path = self.backup_dir / f"{name}.zip"

                manifest = {
                    "created_at": datetime.now().isoformat(timespec="seconds"),
                    "app": "Wahid VPS WinHost",
                    "version": 1,
                    "note": note,
                    "files": [],
                    "projects": [],
                }

                with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
                    # 1. config.json
                    if self.config_file.exists():
                        zf.write(self.config_file, "data/config.json")
                        manifest["files"].append("data/config.json")

                    # 2. sites.json
                    if self.sites_file.exists():
                        zf.write(self.sites_file, "data/sites.json")
                        manifest["files"].append("data/sites.json")

                    # 3. cloudflared config + credentials (cert.pem tidak perlu, regenerable)
                    if self.cloudflared_dir.is_dir():
                        for f in self.cloudflared_dir.iterdir():
                            if f.is_file() and f.suffix in (".yml", ".yaml", ".json") and f.name != "cert.pem":
                                zf.write(f, f"cloudflared/{f.name}")
                                manifest["files"].append(f"cloudflared/{f.name}")

                    # 4. Opsional: file proyek
                    if include_projects and project_roots:
                        for root in project_roots:
                            root_path = Path(root)
                            if not root_path.is_dir():
                                continue
                            arc_base = f"projects/{root_path.name}"
                            count = 0
                            for fp in root_path.rglob("*"):
                                if not fp.is_file():
                                    continue
                                # Lewati folder berat yang tidak perlu
                                parts_lower = {p.lower() for p in fp.relative_to(root_path).parts}
                                if any(p in ("node_modules", "vendor", ".git", "__pycache__", ".venv") for p in parts_lower):
                                    continue
                                try:
                                    if fp.stat().st_size > 50 * 1024 * 1024:  # skip > 50MB
                                        continue
                                    zf.write(fp, f"{arc_base}/{fp.relative_to(root_path).as_posix()}")
                                    count += 1
                                except OSError:
                                    continue
                            manifest["projects"].append({"path": str(root_path), "files": count})

                    # 5. manifest terakhir agar selalu ada
                    zf.writestr("manifest.json", json.dumps(manifest, indent=2))

                size = out_path.stat().st_size
                self.last_backup_at = time.time()
                self.last_backup_file = str(out_path)
                self._log(
                    f"Backup dibuat: {out_path.name} ({self._human_size(size)})",
                    "SUCCESS",
                )
                return out_path
            except Exception as ex:
                self._log(f"Backup gagal: {ex}", "ERROR")
                return None

    # ---------------------------------------------------------- retention
    def prune_backups(self, keep: int = 10) -> int:
        """Hapus backup lama, simpan `keep` terbaru. Return jumlah dihapus."""
        if keep < 1:
            keep = 1
        try:
            files = sorted(self.backup_dir.glob("winhost-backup-*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
            removed = 0
            for old in files[keep:]:
                try:
                    old.unlink()
                    removed += 1
                except OSError:
                    pass
            if removed:
                self._log(f"{removed} backup lama dihapus (retensi: {keep}).", "INFO")
            return removed
        except Exception as ex:
            self._log(f"Gagal membersihkan backup lama: {ex}", "WARN")
            return 0

    # ---------------------------------------------------------- list/restore
    def list_backups(self) -> List[Dict]:
        """Daftar backup terbaru (terbaru dulu)."""
        try:
            items = []
            for f in sorted(self.backup_dir.glob("winhost-backup-*.zip"), key=lambda p: p.stat().st_mtime, reverse=True):
                st = f.stat()
                manifest = self._read_manifest(f)
                items.append({
                    "path": str(f),
                    "name": f.name,
                    "size": st.st_size,
                    "mtime": st.st_mtime,
                    "created_at": (manifest or {}).get("created_at", ""),
                    "note": (manifest or {}).get("note", ""),
                })
            return items
        except Exception:
            return []

    @staticmethod
    def _read_manifest(zip_path: Path) -> Optional[Dict]:
        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                if "manifest.json" in zf.namelist():
                    return json.loads(zf.read("manifest.json").decode("utf-8"))
        except Exception:
            return None
        return None

    def restore_backup(self, zip_path: str, restore_projects: bool = False) -> bool:
        """Pulihkan backup: timpa config.json, sites.json, dan cloudflared."""
        src = Path(zip_path)
        if not src.exists():
            self._log(f"File backup tidak ditemukan: {zip_path}", "ERROR")
            return False
        try:
            with zipfile.ZipFile(src, "r") as zf:
                names = zf.namelist()

                # Simpan cadangan state saat ini sebelum menimpa
                self.create_backup(note="sebelum-restore")

                # 1. config.json
                if "data/config.json" in names:
                    self.data_dir.mkdir(parents=True, exist_ok=True)
                    with open(self.config_file, "wb") as f:
                        f.write(zf.read("data/config.json"))

                # 2. sites.json
                if "data/sites.json" in names:
                    with open(self.sites_file, "wb") as f:
                        f.write(zf.read("data/sites.json"))

                # 3. cloudflared
                if self.cloudflared_dir.is_dir():
                    for n in names:
                        if n.startswith("cloudflared/"):
                            fname = Path(n).name
                            if not fname:
                                continue
                            target = self.cloudflared_dir / fname
                            target.parent.mkdir(parents=True, exist_ok=True)
                            with open(target, "wb") as f:
                                f.write(zf.read(n))

                # 4. Opsional: proyek (dipulihkan ke %APPDATA%/WinHost/restored/)
                if restore_projects:
                    for n in names:
                        if n.startswith("projects/"):
                            rel = n[len("projects/"):]
                            if not rel or rel.endswith("/"):
                                continue
                            target = self.data_dir / "restored" / rel
                            target.parent.mkdir(parents=True, exist_ok=True)
                            with open(target, "wb") as f:
                                f.write(zf.read(n))

            self._log(f"Backup dipulihkan: {src.name}", "SUCCESS")
            return True
        except Exception as ex:
            self._log(f"Gagal memulihkan backup: {ex}", "ERROR")
            return False

    def delete_backup(self, zip_path: str) -> bool:
        try:
            p = Path(zip_path)
            if p.exists() and p.parent == self.backup_dir:
                p.unlink()
                self._log(f"Backup dihapus: {p.name}", "INFO")
                return True
        except Exception as ex:
            self._log(f"Gagal menghapus backup: {ex}", "WARN")
        return False

    # ---------------------------------------------------------- auto backup
    def maybe_auto_backup(
        self,
        enabled: bool,
        interval_hours: int,
        retention: int,
        include_projects: bool = False,
        project_roots: Optional[List[str]] = None,
        note: str = "auto",
    ) -> bool:
        """Backup otomatis bila sudah melewati interval. Return True bila backup dibuat."""
        if not enabled:
            return False
        if interval_hours < 1:
            interval_hours = 1
        now = time.time()
        if self.last_backup_at and (now - self.last_backup_at) < interval_hours * 3600:
            return False
        # Bila belum pernah backup, cek file backup terakhir agar tidak dobel tiap buka app
        if not self.last_backup_at:
            latest = sorted(self.backup_dir.glob("winhost-backup-*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
            if latest:
                self.last_backup_at = latest[0].stat().st_mtime
                if (now - self.last_backup_at) < interval_hours * 3600:
                    return False
        result = self.create_backup(
            include_projects=include_projects,
            project_roots=project_roots,
            note=note,
        )
        if result:
            self.prune_backups(keep=retention)
            return True
        return False

    # ---------------------------------------------------------- misc
    @staticmethod
    def _human_size(n: int) -> str:
        size = float(n)
        for unit in ("B", "KB", "MB", "GB"):
            if size < 1024 or unit == "GB":
                return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
            size /= 1024
        return f"{n} B"

    @staticmethod
    def folder_size(path: Path) -> int:
        total = 0
        try:
            for fp in path.rglob("*"):
                if fp.is_file():
                    total += fp.stat().st_size
        except OSError:
            pass
        return total
