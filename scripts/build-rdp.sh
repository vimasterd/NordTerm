#!/bin/sh
# Build the pinned, bundled FreeRDP client; run in the Ubuntu packaging container.
set -eu
RDP_VERSION=3.32.1
RDP_SHA256=3021cf8848efbd0064664e187cb61e6101e4e74a4d8ffb495d9f7715e22d67de
RDP_WORK=${RDP_WORK:-/work/rdp}
RDP_PREFIX=${RDP_PREFIX:-/usr}
mkdir -p "$RDP_WORK"
cd "$RDP_WORK"
if [ ! -f source.tar.gz ]; then
 curl -fL "https://github.com/FreeRDP/FreeRDP/releases/download/$RDP_VERSION/freerdp-$RDP_VERSION.tar.gz" -o source.tar.gz
fi
printf '%s  source.tar.gz\n' "$RDP_SHA256" | sha256sum -c -
[ -d "freerdp-$RDP_VERSION" ] || tar -xf source.tar.gz
cmake -S "freerdp-$RDP_VERSION" -B build -G Ninja \
 -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$RDP_PREFIX" \
 -DCMAKE_INSTALL_LIBDIR=lib -DWITH_X11=ON -DWITH_CLIENT_SDL=OFF \
 -DWITH_CLIENT_SDL2=OFF -DWITH_CLIENT_SDL3=OFF -DWITH_SERVER=OFF \
 -DWITH_SHADOW=OFF -DWITH_MANPAGES=OFF -DWITH_SAMPLE=OFF \
 -DWITH_FFMPEG=OFF -DWITH_OPENH264=OFF -DWITH_ALSA=OFF -DWITH_PULSE=OFF \
 -DWITH_CAIRO=ON -DWITH_CUPS=ON -DWITH_FUSE=OFF -DWITH_PCSC=OFF -DWITH_SMARTCARD_EMULATE=OFF \
 -DWITH_KRB5=ON -DWITH_AAD=OFF -DWITH_SWSCALE=OFF -DWITH_OPUS=OFF \
 -DWITH_JSON_DISABLED=ON -DWITH_WEBVIEW=OFF -DWITH_URBDRC=OFF -DWITH_DEBUG_ALL=OFF \
 -DWITH_ABSOLUTE_PLUGIN_LOAD_PATHS=OFF -DBUILD_TESTING=OFF
cmake --build build --parallel 2
DESTDIR="$RDP_WORK/stage" cmake --install build
