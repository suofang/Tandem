#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python_bin="${PYTHON:-python3}"
"$python_bin" -m PyInstaller --noconfirm --clean --onefile --name tdm \
  --distpath build/engine --workpath build/pyinstaller --collect-all textual packaging/entrypoint.py
build/engine/tdm --version
build/engine/tdm --help >/dev/null
