#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python_bin="${PYTHON:-python3}"
version="$("$python_bin" -c 'from tandem import __version__; print(__version__)')"
arch="$(dpkg --print-architecture)"
glibc="$(getconf GNU_LIBC_VERSION | cut -d ' ' -f 2)"
case "$arch" in amd64) electron_arch=x64 ;; arm64) electron_arch=arm64 ;; *) echo "Unsupported architecture: $arch" >&2; exit 1 ;; esac

"$python_bin" packaging/build_engine.py
npm --prefix desktop run styles
(cd desktop && npx --no-install electron-builder --linux --dir "--$electron_arch")
unpacked="build/electron/linux-unpacked"
if [[ "$arch" == "arm64" ]]; then unpacked="build/electron/linux-arm64-unpacked"; fi
pkg="$(mktemp -d build/deb.XXXXXX)"
package="dist/Tandem-${version}-linux-${arch}.deb"
trap 'rm -rf "$pkg"; rm -f "$package.partial"' EXIT
install -d -m755 "$pkg/opt/Tandem" "$pkg/usr/bin" "$pkg/DEBIAN"
cp -a "$unpacked/." "$pkg/opt/Tandem/"
ln -s /opt/Tandem/tandem "$pkg/usr/bin/tandem"
ln -s /opt/Tandem/resources/tdm "$pkg/usr/bin/tdm"
install -Dm644 packaging/tandem.desktop "$pkg/usr/share/applications/tandem.desktop"
install -Dm644 desktop/assets/icon.png "$pkg/usr/share/icons/hicolor/512x512/apps/tandem.png"
chmod -R a+rX "$pkg"
chmod 755 "$pkg"
# The Chromium setuid sandbox is needed on systems without unprivileged user namespaces.
chmod 4755 "$pkg/opt/Tandem/chrome-sandbox"
cat > "$pkg/DEBIAN/control" <<CONTROL
Package: tandem-download
Version: $version
Architecture: $arch
Maintainer: Tandem contributors
Depends: libc6 (>= $glibc), libgtk-3-0t64 | libgtk-3-0, libnss3, libasound2t64 | libasound2, libgbm1, libxss1, libxtst6, libnotify4, xdg-utils
Recommends: fonts-noto-cjk | fonts-wqy-zenhei, gnome-keyring
Section: net
Priority: optional
Description: Tandem model and dataset download manager
 Download models and datasets from the Tandem graphical application
 or the tdm command and interactive terminal interface.
CONTROL
mkdir -p dist
DPKG_DEB_THREADS_MAX=2 dpkg-deb -Zzstd -z9 --root-owner-group --build "$pkg" "$package.partial"
mv "$package.partial" "$package"
cp build/engine/tdm "dist/tdm-${version}-linux-${arch}"
