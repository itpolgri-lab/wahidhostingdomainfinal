"""
Base Platform Adapter Module
Wahid VPS Multi-Host / WinHost Architecture
Provides the abstract base class and common contracts for platform-specific implementations
(Windows 10/11, macOS Monterey / Darwin, and Linux distributions).
"""

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


class BasePlatformAdapter(ABC):
    """
    Abstract interface for platform-specific capabilities.
    Any OS supported by Wahid VPS must implement this contract.
    """

    @property
    @abstractmethod
    def os_name(self) -> str:
        """Returns normalized platform identifier: 'windows', 'darwin', or 'linux'."""
        pass

    @abstractmethod
    def get_app_data_dir(self, app_name: str = "WinHost") -> Path:
        """Returns the platform-specific data/configuration directory."""
        pass

    @abstractmethod
    def open_folder(self, path: Path) -> bool:
        """Opens a directory in the native desktop file manager (Explorer, Finder, xdg-open)."""
        pass

    @abstractmethod
    def encrypt_secret(self, plain_text: str) -> str:
        """Encrypts a secret string (e.g. Cloudflare tunnel token) using OS secure storage."""
        pass

    @abstractmethod
    def decrypt_secret(self, cipher_text: str) -> str:
        """Decrypts a secret string previously encrypted on this platform."""
        pass

    @abstractmethod
    def claim_single_instance(self, lock_id: str = "WahidVPSWinHostInstance") -> Tuple[bool, Any]:
        """
        Guarantees only one instance of the application runs simultaneously.
        Returns:
            Tuple[bool, Any]: (is_primary_instance, lock_handle_or_descriptor)
        """
        pass

    @abstractmethod
    def release_single_instance(self, lock_handle: Any) -> None:
        """Releases the lock handle when application closes."""
        pass

    @abstractmethod
    def activate_existing_window(self, target_titles: List[str]) -> bool:
        """Brings an already running application window to the foreground."""
        pass

    @abstractmethod
    def terminate_process_tree(self, pid: int) -> bool:
        """Forcefully terminates a process and all its descendants."""
        pass

    @abstractmethod
    def terminate_named_processes(self, proc_name: str) -> bool:
        """Terminates all running processes matching the given executable name."""
        pass

    @abstractmethod
    def add_firewall_rule(self, port: int, rule_name: Optional[str] = None) -> Tuple[bool, str]:
        """Configures firewall to permit inbound TCP traffic on specified port."""
        pass

    @abstractmethod
    def remove_firewall_rule(self, port: int, rule_name: Optional[str] = None) -> Tuple[bool, str]:
        """Removes firewall rule for the specified port."""
        pass

    @abstractmethod
    def get_cloudflared_info(self) -> Dict[str, Any]:
        """
        Returns binary metadata for Cloudflare Tunnel on this platform:
        {
            "binary_name": str,
            "download_url": str,
            "is_archive": bool,
            "archive_type": str ("none", "tgz", "zip")
        }
        """
        pass

    @abstractmethod
    def get_default_fonts(self) -> Dict[str, str]:
        """
        Returns recommended UI and code fonts native to this OS:
        {"ui": str, "code": str}
        """
        pass

    @abstractmethod
    def get_subprocess_creation_flags(self) -> int:
        """Returns subprocess creation flags for background daemon execution."""
        pass

    @abstractmethod
    def enable_high_dpi_awareness(self) -> None:
        """Enables high-DPI scaling and font crispness on supported displays."""
        pass
