import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_dir() -> Path:
    """Folder tempat WinHost.exe berada (atau root proyek saat dijalankan dari Python)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def bundle_dir() -> Path:
    """Folder sumber daya bawaan PyInstaller (sys._MEIPASS) atau root proyek."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", app_dir()))
    return app_dir()


def resource_path(*parts: str) -> Path:
    for base in (bundle_dir(), app_dir()):
        candidate = base.joinpath(*parts)
        if candidate.exists():
            return candidate
    return bundle_dir().joinpath(*parts)
