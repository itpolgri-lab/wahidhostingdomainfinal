import sys
import os
import time
import ctypes
import traceback
from pathlib import Path

_INSTANCE_MUTEX = None


def _claim_single_instance() -> bool:
    """Cegah dua Wahid VPS WinHost berjalan bersamaan dan berebut port gateway."""
    global _INSTANCE_MUTEX
    if sys.platform != "win32":
        return True
    try:
        _INSTANCE_MUTEX = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\WahidVPSWinHostInstance")
        return ctypes.windll.kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS
    except Exception:
        return True


def _activate_existing_window() -> bool:
    """Mencoba memunculkan jendela Wahid VPS WinHost yang sedang berjalan ke layar depan."""
    if sys.platform != "win32":
        return False
    user32 = ctypes.windll.user32
    target_titles = [
        "Wahid VPS WinHost - Multi Project Hosting",
        "Wahid VPS WinHost",
    ]
    hwnd = 0
    for title in target_titles:
        hwnd = user32.FindWindowW(None, title)
        if hwnd:
            break

    if not hwnd:
        found_hwnds = []

        def enum_proc(h, _):
            length = user32.GetWindowTextLengthW(h)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(h, buf, length + 1)
                if "Wahid VPS WinHost" in buf.value:
                    found_hwnds.append(h)
            return True

        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        cb = WNDENUMPROC(enum_proc)
        try:
            user32.EnumWindows(cb, 0)
        except Exception:
            pass
        if found_hwnds:
            hwnd = found_hwnds[0]

    if hwnd:
        SW_RESTORE = 9
        user32.ShowWindowAsync(hwnd, SW_RESTORE)
        user32.SetForegroundWindow(hwnd)
        return True
    return False


def _terminate_other_winhost_instances():
    """Hentikan proses WinHost lama jika macet atau berjalan headless di latar belakang."""
    try:
        import psutil
        current_pid = os.getpid()
        for proc in psutil.process_iter(['pid', 'name', 'cmdline']):
            try:
                if proc.info['pid'] == current_pid:
                    continue
                name = (proc.info.get('name') or '').lower()
                cmd = " ".join(proc.info.get('cmdline') or []).lower()
                if "winhost.exe" in name or ("python" in name and "main.py" in cmd and "wahidhostingdomain" in cmd):
                    proc.kill()
            except Exception:
                pass
    except Exception:
        pass


def enable_high_dpi_awareness():
    """Enables crisp high-DPI font rendering on modern Windows 10/11 screens."""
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

    if not _claim_single_instance():
        activated = _activate_existing_window()
        try:
            from tkinter import messagebox
            import tkinter as tk
            root = tk.Tk()
            root.withdraw()

            status_text = "Jendela aplikasi telah dicoba dimunculkan ke depan layar.\n\n" if activated else ""
            msg = (
                "Wahid VPS WinHost sudah berjalan di sistem ini.\n\n"
                f"{status_text}"
                "Jika jendela aplikasi tidak terlihat atau proses lama macet di latar belakang:\n"
                "Apakah Anda ingin MENGHENTIKAN proses lama dan MEMBUKA ULANG aplikasi sekarang?"
            )
            should_restart = messagebox.askyesno(
                "Wahid VPS WinHost Sudah Berjalan",
                msg,
                parent=root,
            )
            root.destroy()

            if should_restart:
                _terminate_other_winhost_instances()
                time.sleep(0.8)
                if not _claim_single_instance():
                    time.sleep(0.5)
                    _claim_single_instance()
            else:
                return
        except Exception:
            return

    # Import GUI inside main after DPI awareness
    from src.gui import WinHostApp

    app = WinHostApp()
    app.mainloop()


def _log_crash():
    details = traceback.format_exc()
    log_path = None
    try:
        base = Path(os.getenv("APPDATA") or Path.home()) / "WinHost"
        base.mkdir(parents=True, exist_ok=True)
        log_path = base / "crash.log"
        log_path.write_text(details, encoding="utf-8")
    except Exception:
        pass
    try:
        from tkinter import messagebox
        messagebox.showerror(
            "Wahid VPS WinHost - Error",
            "Aplikasi berhenti karena error.\n\n"
            f"Detail disimpan di:\n{log_path or '%APPDATA%\\WinHost\\crash.log'}",
        )
    except Exception:
        pass


if __name__ == "__main__":
    try:
        main()
    except Exception:
        _log_crash()
        raise
