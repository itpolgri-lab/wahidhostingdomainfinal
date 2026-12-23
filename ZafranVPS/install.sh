#!/usr/bin/env bash
# One-command Ubuntu setup and launch. Run with: bash install.sh [--headless]
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$APP_DIR"
GUI_MODE=1
for arg in "$@"; do
  if [[ "$arg" == "--headless" ]]; then GUI_MODE=0; fi
done

if ! command -v apt-get >/dev/null 2>&1; then
  echo "Installer ini memerlukan Ubuntu/Debian dengan apt-get." >&2
  exit 1
fi

NEED_PYTHON=0
if ! command -v python3 >/dev/null 2>&1 || ! python3 -c 'import venv' >/dev/null 2>&1; then NEED_PYTHON=1; fi
NEED_TK=0
if [[ "$GUI_MODE" == "1" ]] && ! python3 -c 'import tkinter' >/dev/null 2>&1; then NEED_TK=1; fi
if [[ "$NEED_PYTHON" == "1" || "$NEED_TK" == "1" ]]; then
  echo "Memasang dependensi sistem Zafran VPS..."
  sudo apt-get update
  PACKAGES=(python3 python3-venv python3-pip)
  if [[ "$GUI_MODE" == "1" ]]; then PACKAGES+=(python3-tk); fi
  sudo apt-get install -y "${PACKAGES[@]}"
fi

if [[ ! -x .venv/bin/python ]]; then
  python3 -m venv .venv
fi

echo "Memasang dependensi Zafran VPS..."
.venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt

echo "Menjalankan Zafran VPS..."
exec .venv/bin/python -m zafran_vps "$@"
