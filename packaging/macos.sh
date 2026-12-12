#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python_bin="${PYTHON:-python3}"
version="$("$python_bin" -c 'from tandem import __version__; print(__version__)')"
arch="$(uname -m)"
case "$arch" in x86_64) electron_arch=x64 ;; arm64) electron_arch=arm64 ;; *) exit 1 ;; esac

"$python_bin" packaging/build_engine.py
npm --prefix desktop run styles
(cd desktop && CSC_IDENTITY_AUTO_DISCOVERY=false npx --no-install electron-builder --mac --dir "--$electron_arch")
root="$(mktemp -d build/macos-root.XXXXXX)"
trap 'rm -rf "$root"' EXIT
mkdir -p "$root/Applications" "$root/usr/local/bin" dist
unpacked="build/electron/mac"
if [[ "$arch" == "arm64" ]]; then unpacked="build/electron/mac-arm64"; fi
ditto "$unpacked/Tandem.app" "$root/Applications/Tandem.app"
cat > "$root/usr/local/bin/tdm" <<'SH'
#!/bin/sh
exec /Applications/Tandem.app/Contents/Resources/tdm "$@"
SH
chmod 755 "$root/usr/local/bin/tdm"
pkgbuild --root "$root" --install-location / --identifier io.tandem.downloads \
  --version "$version" --ownership recommended --component-plist packaging/macos-components.plist \
  "dist/Tandem-${version}-macos-${arch}.pkg"
