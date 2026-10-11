#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
command -v appimage-builder >/dev/null || { echo 'Install appimage-builder 1.1.0 in an Ubuntu 22.04 build environment' >&2; exit 1; }
sh scripts/build-rdp.sh
python3 scripts/stage-rdp.py "${RDP_WORK:-/work/rdp}/stage" build/rdp/usr
# AppDir is generated; start clean so removed dependencies cannot survive a rebuild.
rm -rf -- AppDir
appimage-builder --recipe packaging/AppImageBuilder.yml --skip-test
mkdir -p dist
mv NordTerm-*.AppImage dist/
