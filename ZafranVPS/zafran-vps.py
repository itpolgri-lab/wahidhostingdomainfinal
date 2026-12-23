#!/usr/bin/env python3
"""Direct Python launcher for Zafran VPS; dependencies must already be installed."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from zafran_vps.app import main  # noqa: E402


if __name__ == "__main__":
    main()
