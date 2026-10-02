#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
mkdir -p dist
flatpak-builder --force-clean --repo=build/repo build/flatpak packaging/io.github.vimasterd.NordTerm.json
flatpak build-bundle build/repo dist/NordTerm.flatpak io.github.vimasterd.NordTerm
