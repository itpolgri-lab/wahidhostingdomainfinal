"""
Platform Adapters Package
Wahid VPS Multi-Host (Windows, macOS Monterey, and Linux)
"""

from .base import BasePlatformAdapter
from .windows import WindowsPlatformAdapter
from .darwin import DarwinPlatformAdapter
from .linux import LinuxPlatformAdapter
from .adapter import (
    get_platform_adapter,
    open_folder,
    encrypt_secret,
    decrypt_secret,
    claim_single_instance,
    release_single_instance,
    activate_existing_window,
    terminate_process_tree,
    terminate_named_processes,
    add_firewall_rule,
    remove_firewall_rule,
    get_cloudflared_info,
    get_default_fonts,
    get_app_data_dir,
    get_subprocess_creation_flags,
    enable_high_dpi_awareness,
)

__all__ = [
    "BasePlatformAdapter",
    "WindowsPlatformAdapter",
    "DarwinPlatformAdapter",
    "LinuxPlatformAdapter",
    "get_platform_adapter",
    "open_folder",
    "encrypt_secret",
    "decrypt_secret",
    "claim_single_instance",
    "release_single_instance",
    "activate_existing_window",
    "terminate_process_tree",
    "terminate_named_processes",
    "add_firewall_rule",
    "remove_firewall_rule",
    "get_cloudflared_info",
    "get_default_fonts",
    "get_app_data_dir",
    "get_subprocess_creation_flags",
    "enable_high_dpi_awareness",
]
