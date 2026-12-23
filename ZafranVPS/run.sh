#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ -x .venv/bin/python ]]; then
  exec .venv/bin/python -m zafran_vps "$@"
fi
exec python3 -m zafran_vps "$@"
