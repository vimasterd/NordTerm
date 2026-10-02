#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
command -v appimage-builder >/dev/null || { echo 'Install appimage-builder 1.1.0 in an Ubuntu 22.04 build environment' >&2; exit 1; }
appimage-builder --recipe packaging/AppImageBuilder.yml --skip-test
mkdir -p dist
mv NordTerm-*.AppImage dist/
