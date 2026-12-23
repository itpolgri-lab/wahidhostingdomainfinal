# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all
from pathlib import Path
import sys

datas = [
    ("assets/app.ico", "assets"),
    ("assets/app.png", "assets"),
    # TclTkInfo gagal mendeteksi Tcl di instalasi Python build mesin ini.
    # Sertakan runtime Tcl/Tk dan pustaka standar Tkinter secara eksplisit.
    (str(Path(sys.prefix) / "tcl" / "tcl8.6"), "_tcl_data"),
    (str(Path(sys.prefix) / "tcl" / "tk8.6"), "_tk_data"),
]
tk_dlls = Path(sys.prefix) / "DLLs"
binaries = [
    (str(tk_dlls / "tcl86t.dll"), "."),
    (str(tk_dlls / "tk86t.dll"), "."),
    (str(tk_dlls / "_tkinter.pyd"), "."),
]
hiddenimports = [
    "PIL._tkinter_finder",
    "tkinter",
    "tkinter.ttk",
    "tkinter.font",
    "tkinter.filedialog",
    "tkinter.constants",
    "tkinter.messagebox",
    "tkinter.colorchooser",
    "tkinter.commondialog",
    "tkinter.simpledialog",
]

for package in ("customtkinter",):
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(package)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=["packaging/hooks"],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["test_cf_manager", "unittest", "pydoc_data"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="CFDomainManager",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon="assets/app.ico",
    version="packaging/version_info.txt",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="CFDomainManager",
)
