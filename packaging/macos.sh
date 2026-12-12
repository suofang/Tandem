#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python_bin="${PYTHON:-python3}"
version="$("$python_bin" -c 'from tandem import __version__; print(__version__)')"
arch="$(uname -m)"
"$python_bin" -m PyInstaller --noconfirm --onedir --windowed --name Tandem \
  --osx-bundle-identifier io.tandem.downloads --icon packaging/tandem.png packaging/entrypoint.py
dist/Tandem.app/Contents/MacOS/Tandem --version
root="build/macos-root"
mkdir -p "$root/Applications" "$root/usr/local/bin"
ditto dist/Tandem.app "$root/Applications/Tandem.app"
tdm="$root/usr/local/bin/tdm"
cat > "$tdm" <<'SH'
#!/bin/sh
[ "$#" -gt 0 ] || set -- --help
exec /Applications/Tandem.app/Contents/MacOS/Tandem "$@"
SH
chmod 755 "$tdm"
pkgbuild --root "$root" --install-location / --identifier io.tandem.downloads \
  --version "$version" --ownership recommended --component-plist packaging/macos-components.plist \
  "dist/Tandem-${version}-macos-${arch}.pkg"
