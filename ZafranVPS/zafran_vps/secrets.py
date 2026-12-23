"""Secret Service integration. Secrets are never saved to the JSON config."""
from __future__ import annotations

import shutil
import subprocess


class SecretStore:
    SERVICE = "zafran-vps"

    @staticmethod
    def available() -> bool:
        return shutil.which("secret-tool") is not None

    @classmethod
    def get(cls, key: str) -> str | None:
        binary = shutil.which("secret-tool")
        if not binary: return None
        try:
            result = subprocess.run([binary, "lookup", "app", cls.SERVICE, "key", key],
                                    capture_output=True, text=True, timeout=10, check=False)
            return result.stdout.strip() if result.returncode == 0 and result.stdout.strip() else None
        except (OSError, subprocess.TimeoutExpired):
            return None

    @classmethod
    def set(cls, key: str, value: str, label: str) -> tuple[bool, str]:
        binary = shutil.which("secret-tool")
        if not binary:
            return False, "secret-tool tidak tersedia; rahasia tidak disimpan. Instal paket libsecret-tools pada Ubuntu Desktop."
        try:
            result = subprocess.run([binary, "store", f"--label={label}", "app", cls.SERVICE, "key", key],
                                    input=value, capture_output=True, text=True, timeout=30, check=False)
            if result.returncode:
                return False, "Secret Service menolak penyimpanan; rahasia tidak disimpan."
            return True, "Rahasia disimpan pada Secret Service pengguna."
        except (OSError, subprocess.TimeoutExpired):
            return False, "Secret Service tidak dapat dihubungi; rahasia tidak disimpan."
