"""Entrypoint Wahid Cloudflare Domain Manager."""

import ctypes
import sys
import traceback
from pathlib import Path


def enable_high_dpi_awareness():
    """Aktifkan rendering font yang tajam di layar Windows 10/11 ber-DPI tinggi."""
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def main():
    enable_high_dpi_awareness()

    from src.gui import CFDomainManagerApp

    app = CFDomainManagerApp()
    app.mainloop()


def _log_crash():
    details = traceback.format_exc()
    log_path = None
    try:
        base = Path(__import__("os").getenv("APPDATA") or Path.home()) / "CFDomainManager"
        base.mkdir(parents=True, exist_ok=True)
        log_path = base / "crash.log"
        log_path.write_text(details, encoding="utf-8")
    except Exception:
        pass
    try:
        from tkinter import messagebox
        import tkinter as tk

        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(
            "Wahid Cloudflare Domain Manager - Error",
            "Aplikasi berhenti karena error.\n\n"
            f"Detail disimpan di:\n{log_path or '%APPDATA%\\CFDomainManager\\crash.log'}",
        )
        root.destroy()
    except Exception:
        pass


if __name__ == "__main__":
    try:
        main()
    except Exception:
        _log_crash()
        raise
