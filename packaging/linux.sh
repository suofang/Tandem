#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python_bin="${PYTHON:-python3}"
version="$("$python_bin" -c 'from tandem import __version__; print(__version__)')"
arch="$(dpkg --print-architecture)"
glibc="$(getconf GNU_LIBC_VERSION | cut -d ' ' -f 2)"
python_lib="$("$python_bin" -c 'import sys; print(sys.base_prefix + "/lib")')"
export LD_LIBRARY_PATH="$python_lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
pkg="build/deb"
"$python_bin" -m PyInstaller --noconfirm --clean --onefile --name tdm packaging/entrypoint.py
env -u LD_LIBRARY_PATH dist/tdm --version
env -u LD_LIBRARY_PATH dist/tdm --help >/dev/null

install -Dm755 dist/tdm "$pkg/usr/bin/tdm"
install -Dm644 packaging/tandem.desktop "$pkg/usr/share/applications/tandem.desktop"
install -Dm644 packaging/tandem.png "$pkg/usr/share/icons/hicolor/256x256/apps/tandem.png"
install -d -m755 "$pkg/DEBIAN"
chmod -R a+rX "$pkg"
chmod 755 "$pkg" "$pkg/DEBIAN"
cat > "$pkg/DEBIAN/control" <<CONTROL
Package: tandem-download
Version: $version
Architecture: $arch
Maintainer: Tandem contributors
Depends: libc6 (>= $glibc), libx11-6, libxft2, libfontconfig1, libxext6
Recommends: fonts-noto-cjk | fonts-wqy-zenhei
Section: net
Priority: optional
Description: Tandem model and dataset download manager
 Search model and dataset catalogs and manage background downloads
 from the Tandem desktop interface or the tdm command.
CONTROL
dpkg-deb --root-owner-group --build "$pkg" "dist/Tandem-${version}-linux-${arch}.deb"
cp dist/tdm "dist/tdm-${version}-linux-${arch}"
