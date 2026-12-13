#!/usr/bin/env bash
# Decode a HEIF overlay through the libheif that build/heroku-20.tar.gz ships.
# The color child is 10-bit and the alpha auxiliary image is 8-bit with the
# same pixel size. The decode must not read past the alpha allocation, and
# must not blend those bytes into the output.
#
# Fails while that archive still contains the vulnerable compositor. Passes
# once the archive's libheif composites with the alpha plane's own stride, or
# refuses the file before any out-of-bounds read.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
ARCHIVE="$ROOT/build/heroku-20.tar.gz"
DOCKERFILE="$ROOT/container/Dockerfile.heroku-20"
WORK="${TMPDIR:-/tmp}/overlay-alpha-stride-test"
PREFIX="$WORK/prefix"
SRC="$WORK/src"
OUT="$WORK/overlay.heif"
LOG="$WORK/decode.log"

mkdir -p "$SRC"

HEIF_VERSION="$(tar -xOf "$ARCHIVE" include/libheif/heif_version.h | sed -n 's/^#define LIBHEIF_VERSION "\(.*\)"/\1/p')"
DE265_VERSION="$(sed -n 's/^ARG DE265_VERSION=\(.*\)/\1/p' "$DOCKERFILE")"
if [[ -z "$HEIF_VERSION" || -z "$DE265_VERSION" ]]; then
  echo "could not read the libheif version from the heroku-20 archive or libde265 from the Dockerfile" >&2
  exit 1
fi
echo "heroku-20 archive libheif ${HEIF_VERSION}, Dockerfile libde265 ${DE265_VERSION}"

tar -tzf "$ARCHIVE" > "$WORK/archive-list.txt"
if ! grep -qx "lib/libheif.so.${HEIF_VERSION}" "$WORK/archive-list.txt"; then
  echo "heroku-20 archive does not contain lib/libheif.so.${HEIF_VERSION}" >&2
  exit 1
fi

export PKG_CONFIG_PATH="$PREFIX/lib/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}"
SANITIZE="-fsanitize=address -fno-omit-frame-pointer -g -O1"

if [[ ! -x "$PREFIX/lib/libde265.so" && ! -f "$PREFIX/lib/libde265.a" ]]; then
  if [[ ! -d "$SRC/libde265-${DE265_VERSION}" ]]; then
    wget -q -O "$SRC/libde265.tar.gz" \
      "https://github.com/strukturag/libde265/releases/download/v${DE265_VERSION}/libde265-${DE265_VERSION}.tar.gz"
    tar -xzf "$SRC/libde265.tar.gz" -C "$SRC"
  fi
  (
    cd "$SRC/libde265-${DE265_VERSION}"
    if [[ ! -f Makefile ]]; then
      ./configure --prefix="$PREFIX" --disable-dec265 --disable-sherlock265
    fi
    make -j"$(nproc)" V=0
    make install
  )
fi

if [[ ! -e "$PREFIX/lib/libheif.so" ]]; then
  if [[ ! -d "$SRC/libheif-${HEIF_VERSION}" ]]; then
    wget -q -O "$SRC/libheif.tar.gz" \
      "https://github.com/strukturag/libheif/releases/download/v${HEIF_VERSION}/libheif-${HEIF_VERSION}.tar.gz"
    tar -xzf "$SRC/libheif.tar.gz" -C "$SRC"
  fi
  (
    cd "$SRC/libheif-${HEIF_VERSION}"
    if [[ -f configure ]]; then
      export CFLAGS="$SANITIZE"
      export CXXFLAGS="$SANITIZE"
      export LDFLAGS="-fsanitize=address"
      ./configure --prefix="$PREFIX" --disable-examples --disable-go --disable-gdk-pixbuf
      make -j"$(nproc)" V=0
      make install
    else
      cmake -S . -B build \
        -DCMAKE_BUILD_TYPE=Debug \
        -DCMAKE_INSTALL_PREFIX="$PREFIX" \
        -DCMAKE_PREFIX_PATH="$PREFIX" \
        -DWITH_LIBDE265=ON \
        -DWITH_X265=OFF \
        -DWITH_X264=OFF \
        -DWITH_AOM_DECODER=OFF \
        -DWITH_AOM_ENCODER=OFF \
        -DWITH_EXAMPLES=OFF \
        -DWITH_GDK_PIXBUF=OFF \
        -DBUILD_TESTING=OFF \
        -DBUILD_DOCUMENTATION=OFF \
        -DENABLE_PLUGIN_LOADING=OFF \
        -DCMAKE_C_FLAGS="$SANITIZE" \
        -DCMAKE_CXX_FLAGS="$SANITIZE" \
        -DCMAKE_SHARED_LINKER_FLAGS="-fsanitize=address" \
        -DCMAKE_EXE_LINKER_FLAGS="-fsanitize=address"
      cmake --build build -j"$(nproc)"
      cmake --install build
    fi
  )
fi

python3 "$ROOT/tests/overlay_alpha_stride/make_overlay.py" \
  "$ROOT/tests/overlay_alpha_stride/fixtures" "$OUT"

g++ $SANITIZE \
  -I"$PREFIX/include" -L"$PREFIX/lib" \
  "$ROOT/tests/overlay_alpha_stride/decode.c" \
  -o "$WORK/decode" -lheif -lde265 -lpthread

set +e
LD_LIBRARY_PATH="$PREFIX/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
  ASAN_OPTIONS=halt_on_error=1:abort_on_error=1:detect_leaks=0 \
  "$WORK/decode" "$OUT" >"$LOG" 2>&1
status=$?
set -e
cat "$LOG"

if grep -q "AddressSanitizer" "$LOG"; then
  echo "FAIL: decode read past the alpha allocation" >&2
  exit 1
fi
if [[ "$status" -eq 0 ]]; then
  echo "PASS: overlay composite stayed inside the alpha plane"
  exit 0
fi
if [[ "$status" -eq 4 ]]; then
  echo "PASS: decoder refused the mismatched overlay before reading past alpha"
  exit 0
fi
echo "FAIL: decoder exited ${status}" >&2
exit 1
