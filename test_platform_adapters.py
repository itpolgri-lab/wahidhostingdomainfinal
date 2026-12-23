"""
Unit Tests for Platform Adapters
Wahid VPS Multi-Host Architecture (Windows, macOS Monterey, and Linux)
"""

import os
import sys
from pathlib import Path

# Ensure project root is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from src.platform_adapters import (
    BasePlatformAdapter,
    WindowsPlatformAdapter,
    DarwinPlatformAdapter,
    LinuxPlatformAdapter,
    get_platform_adapter,
    encrypt_secret,
    decrypt_secret,
    get_cloudflared_info,
    get_default_fonts,
    get_app_data_dir,
    get_subprocess_creation_flags,
)


def test_windows_adapter():
    print("--- Testing WindowsPlatformAdapter ---")
    win = WindowsPlatformAdapter()
    assert win.os_name == "windows"
    print("[OK] os_name is windows")

    app_dir = win.get_app_data_dir("WinHost")
    assert "WinHost" in str(app_dir)
    print(f"[OK] App data dir: {app_dir}")

    # Test DPAPI / B64 token encryption roundtrip
    secret = "cloudflare_token_super_secret_12345"
    cipher = win.encrypt_secret(secret)
    assert cipher.startswith("DPAPI:") or cipher.startswith("B64:")
    decrypted = win.decrypt_secret(cipher)
    assert decrypted == secret, f"Decryption failed: expected {secret}, got {decrypted}"
    print(f"[OK] Token encryption roundtrip successful: {cipher[:15]}...")

    # Test cloudflared metadata
    cf_info = win.get_cloudflared_info()
    assert cf_info["binary_name"] == "cloudflared.exe"
    assert "windows-amd64" in cf_info["download_url"]
    assert cf_info["is_archive"] is False
    print(f"[OK] Cloudflared info: {cf_info['binary_name']} -> {cf_info['download_url']}")

    # Test fonts
    fonts = win.get_default_fonts()
    assert fonts["ui"] == "Segoe UI"
    assert fonts["code"] == "Consolas"
    print(f"[OK] Default fonts: UI={fonts['ui']}, Code={fonts['code']}")

    # Test creation flags
    flags = win.get_subprocess_creation_flags()
    assert flags != 0
    print(f"[OK] Subprocess flags: {hex(flags)}")


def test_darwin_adapter():
    print("\n--- Testing DarwinPlatformAdapter (macOS Monterey) ---")
    mac = DarwinPlatformAdapter()
    assert mac.os_name == "darwin"
    print("[OK] os_name is darwin")

    app_dir = mac.get_app_data_dir("WinHost")
    assert "Library/Application Support/WinHost" in str(app_dir).replace("\\", "/")
    print(f"[OK] macOS App data dir: {app_dir}")

    # Test token encryption roundtrip on macOS logic
    secret = "cloudflare_mac_token_xyz_987"
    cipher = mac.encrypt_secret(secret)
    assert cipher.startswith("DARWIN:") or cipher.startswith("B64:")
    decrypted = mac.decrypt_secret(cipher)
    assert decrypted == secret, f"Darwin decryption failed: expected {secret}, got {decrypted}"
    print(f"[OK] Darwin token encryption roundtrip: {cipher[:15]}... -> {decrypted}")

    # Test cloudflared metadata (Apple Silicon vs Intel)
    cf_info = mac.get_cloudflared_info()
    assert cf_info["binary_name"] == "cloudflared"
    assert "darwin" in cf_info["download_url"]
    assert cf_info["is_archive"] is True
    assert cf_info["archive_type"] == "tgz"
    print(f"[OK] macOS Cloudflared info: {cf_info['binary_name']} -> {cf_info['download_url']}")

    # Test fonts
    fonts = mac.get_default_fonts()
    assert fonts["ui"] == "SF Pro Display"
    assert fonts["code"] == "Menlo"
    print(f"[OK] macOS Default fonts: UI={fonts['ui']}, Code={fonts['code']}")

    # Test flags
    flags = mac.get_subprocess_creation_flags()
    assert flags == 0
    print(f"[OK] macOS Subprocess flags: {flags} (standard POSIX)")


def test_linux_adapter():
    print("\n--- Testing LinuxPlatformAdapter (Ubuntu/Debian) ---")
    linux = LinuxPlatformAdapter()
    assert linux.os_name == "linux"
    print("[OK] os_name is linux")

    app_dir = linux.get_app_data_dir("WinHost")
    assert ".config/winhost" in str(app_dir).replace("\\", "/")
    print(f"[OK] Linux App data dir: {app_dir}")

    # Test token encryption roundtrip on Linux logic
    secret = "cloudflare_linux_token_abc_555"
    cipher = linux.encrypt_secret(secret)
    assert cipher.startswith("LINUX:") or cipher.startswith("B64:")
    decrypted = linux.decrypt_secret(cipher)
    assert decrypted == secret, f"Linux decryption failed: expected {secret}, got {decrypted}"
    print(f"[OK] Linux token encryption roundtrip: {cipher[:15]}... -> {decrypted}")

    # Test cloudflared metadata
    cf_info = linux.get_cloudflared_info()
    assert cf_info["binary_name"] == "cloudflared"
    assert "linux" in cf_info["download_url"]
    assert cf_info["is_archive"] is False
    print(f"[OK] Linux Cloudflared info: {cf_info['binary_name']} -> {cf_info['download_url']}")

    # Test fonts
    fonts = linux.get_default_fonts()
    assert fonts["ui"] == "Ubuntu"
    assert fonts["code"] == "Monospace"
    print(f"[OK] Linux Default fonts: UI={fonts['ui']}, Code={fonts['code']}")

    # Test flags
    flags = linux.get_subprocess_creation_flags()
    assert flags == 0
    print(f"[OK] Linux Subprocess flags: {flags} (standard POSIX)")


def test_unified_adapter():
    print("\n--- Testing Unified Adapter Factory & Top-level API ---")
    current = get_platform_adapter()
    assert isinstance(current, BasePlatformAdapter)
    print(f"[OK] Current detected platform: {current.os_name}")

    # Top-level functions delegate properly
    sec = "test_unified_token_123"
    enc = encrypt_secret(sec)
    dec = decrypt_secret(enc)
    assert dec == sec
    print(f"[OK] Unified encrypt/decrypt delegation verified: {dec}")

    cf = get_cloudflared_info()
    assert "cloudflared" in cf["binary_name"]
    print(f"[OK] Unified cloudflared info: {cf['binary_name']}")

    fonts = get_default_fonts()
    assert "ui" in fonts and "code" in fonts
    print(f"[OK] Unified default fonts: {fonts}")

    data_dir = get_app_data_dir("WinHost")
    assert "WinHost" in str(data_dir)
    print(f"[OK] Unified app data dir: {data_dir}")

    print("\n=== SEMUA TEST PLATFORM ADAPTER LULUS 100% ===")


if __name__ == "__main__":
    test_windows_adapter()
    test_darwin_adapter()
    test_linux_adapter()
    test_unified_adapter()
