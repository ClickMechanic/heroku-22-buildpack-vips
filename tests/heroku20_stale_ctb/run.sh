#!/usr/bin/env bash
# Decode a HEIC whose HEVC payload changes coding-tree block size without
# changing the coding-tree grid. The heroku-20 archive's libheif must do that
# without a heap write past the coding-tree metadata allocation.
#
# This is expected to fail until that archive ships a libde265 that rebuilds
# coding-tree metadata when the block size changes.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
ARCHIVE="$ROOT/build/heroku-20.tar.gz"
FIXTURE="$ROOT/tests/heroku20_stale_ctb/crafted.heic"
SRC="$ROOT/tests/heroku20_stale_ctb/decode_heic.c"
WORKDIR=$(mktemp -d)
trap 'rm -rf "$WORKDIR"' EXIT

if [[ ! -f "$ARCHIVE" ]]; then
  echo "missing $ARCHIVE" >&2
  exit 2
fi

tar -xzf "$ARCHIVE" -C "$WORKDIR" include/libde265 include/libheif lib
VERSION=$(sed -n 's/^#define LIBDE265_VERSION "\([^"]*\)".*/\1/p' "$WORKDIR/include/libde265/de265-version.h")
if [[ -z "$VERSION" ]]; then
  echo "could not read libde265 version from the heroku-20 archive" >&2
  exit 2
fi
echo "heroku-20 archive libde265 $VERSION"

# No vendored decoder means this archive cannot take the reported path.
if ! compgen -G "$WORKDIR/lib/libde265.so*" >/dev/null; then
  echo "heroku-20 archive does not ship libde265"
  exit 0
fi

SRC_TGZ="$WORKDIR/libde265-$VERSION.tar.gz"
curl -fsSL -o "$SRC_TGZ" \
  "https://github.com/strukturag/libde265/releases/download/v${VERSION}/libde265-${VERSION}.tar.gz"
tar -xzf "$SRC_TGZ" -C "$WORKDIR"
SRC_DIR="$WORKDIR/libde265-$VERSION"

# Asserts in 1.0.12 abort before the store. Build without them so the test
# observes the out-of-bounds write itself. AddressSanitizer is the oracle.
export CC=gcc
export CXX=g++
SAN_FLAGS="-fsanitize=address -fno-omit-frame-pointer -g -O1 -DNDEBUG"
if [[ -x "$SRC_DIR/configure" ]]; then
  (cd "$SRC_DIR" && ./configure --disable-sherlock265 >/dev/null)
  make -C "$SRC_DIR" -j"$(nproc)" \
    CFLAGS="$SAN_FLAGS" CXXFLAGS="$SAN_FLAGS" LDFLAGS="-fsanitize=address" >/dev/null
  DE265_LIB=$(find "$SRC_DIR/libde265/.libs" -name 'libde265.so' -o -name 'libde265.so.*' | head -n 1)
  DE265_DIR=$(dirname "$DE265_LIB")
else
  cmake -S "$SRC_DIR" -B "$SRC_DIR/build" \
    -DCMAKE_BUILD_TYPE=RelWithDebInfo \
    -DCMAKE_C_FLAGS="$SAN_FLAGS" \
    -DCMAKE_CXX_FLAGS="$SAN_FLAGS" \
    -DCMAKE_EXE_LINKER_FLAGS="-fsanitize=address" \
    -DCMAKE_SHARED_LINKER_FLAGS="-fsanitize=address" >/dev/null
  cmake --build "$SRC_DIR/build" -j"$(nproc)" >/dev/null
  DE265_DIR=$(find "$SRC_DIR/build" -name 'libde265.so' -printf '%h\n' | head -n 1)
fi

# Keep the archive's libde265 off the link path so the instrumented build is used.
mkdir -p "$WORKDIR/heif"
cp -a "$WORKDIR"/lib/libheif.so* "$WORKDIR/heif/"

g++ -O1 $SAN_FLAGS -I"$WORKDIR/include" "$SRC" -o "$WORKDIR/decode_heic" \
  -L"$WORKDIR/heif" -lheif -L"$DE265_DIR" -lde265 -lpthread -lm \
  -Wl,-rpath,"$WORKDIR/heif" -Wl,-rpath,"$DE265_DIR"

set +e
ASAN_OPTIONS=detect_leaks=0:halt_on_error=1:abort_on_error=1 \
  "$WORKDIR/decode_heic" "$FIXTURE" >"$WORKDIR/out" 2>&1
status=$?
set -e
cat "$WORKDIR/out"

if grep -E -q 'heap-buffer-overflow|AddressSanitizer' "$WORKDIR/out"; then
  echo "FAIL: decoding the crafted HEIC wrote past a heap allocation" >&2
  exit 1
fi
if [[ $status -ge 128 || $status -eq 0 ]]; then
  if [[ $status -ge 128 ]]; then
    echo "FAIL: decoder aborted (exit $status)" >&2
    exit 1
  fi
  echo "PASS: crafted HEIC decoded without a heap out-of-bounds write"
  exit 0
fi
echo "FAIL: decoder exited $status" >&2
exit "$status"
