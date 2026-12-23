"""Advisory single-instance lock for desktop and headless runs."""
from __future__ import annotations

import fcntl
import os
from .config import data_dir


def claim_instance():
    directory = data_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "zafran-vps.lock"
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None
    return fd
