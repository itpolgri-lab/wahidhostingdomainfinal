"""
Platform Adapter Factory & Unified Interface
Wahid VPS WinHost / Multi-Host Platform Abstraction Layer
Detects the host operating system dynamically and provides a seamless, unified API.
"""

import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .base import BasePlatformAdapter
from .windows import WindowsPlatformAdapter
from .darwin import DarwinPlatformAdapter
from .linux import LinuxPlatformAdapter

_CURRENT_ADAPTER: Optional[BasePlatformAdapter] = None


def get_platform_adapter() -> BasePlatformAdapter:
    """
    Returns the appropriate PlatformAdapter singleton instance for the current OS.
    - Windows (win32) -> WindowsPlatformAdapter
    - macOS (darwin)  -> DarwinPlatformAdapter
    - Linux           -> LinuxPlatformAdapter
    """
    global _CURRENT_ADAPTER
    if _CURRENT_ADAPTER is not None:
        return _CURRENT_ADAPTER

    plat = sys.platform.lower()
    if plat == "win32":
        _CURRENT_ADAPTER = WindowsPlatformAdapter()
    elif plat == "darwin":
        _CURRENT_ADAPTER = DarwinPlatformAdapter()
    else:
        _CURRENT_ADAPTER = LinuxPlatformAdapter()

    return _CURRENT_ADAPTER


# Convenience top-level functions delegating to current platform adapter:

def open_folder(path: Path) -> bool:
    return get_platform_adapter().open_folder(path)


def encrypt_secret(plain_text: str) -> str:
    return get_platform_adapter().encrypt_secret(plain_text)


def decrypt_secret(cipher_text: str) -> str:
    return get_platform_adapter().decrypt_secret(cipher_text)


def claim_single_instance(lock_id: str = "WahidVPSWinHostInstance") -> Tuple[bool, Any]:
    return get_platform_adapter().claim_single_instance(lock_id)


def release_single_instance(lock_handle: Any) -> None:
    get_platform_adapter().release_single_instance(lock_handle)


def activate_existing_window(target_titles: List[str]) -> bool:
    return get_platform_adapter().activate_existing_window(target_titles)


def terminate_process_tree(pid: int) -> bool:
    return get_platform_adapter().terminate_process_tree(pid)


def terminate_named_processes(proc_name: str) -> bool:
    return get_platform_adapter().terminate_named_processes(proc_name)


def add_firewall_rule(port: int, rule_name: Optional[str] = None) -> Tuple[bool, str]:
    return get_platform_adapter().add_firewall_rule(port, rule_name)


def remove_firewall_rule(port: int, rule_name: Optional[str] = None) -> Tuple[bool, str]:
    return get_platform_adapter().remove_firewall_rule(port, rule_name)


def get_cloudflared_info() -> Dict[str, Any]:
    return get_platform_adapter().get_cloudflared_info()


def get_default_fonts() -> Dict[str, str]:
    return get_platform_adapter().get_default_fonts()


def get_app_data_dir(app_name: str = "WinHost") -> Path:
    return get_platform_adapter().get_app_data_dir(app_name)


def get_subprocess_creation_flags() -> int:
    return get_platform_adapter().get_subprocess_creation_flags()


def enable_high_dpi_awareness() -> None:
    get_platform_adapter().enable_high_dpi_awareness()
