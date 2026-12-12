#!/usr/bin/env bash
# Fails while the heroku-20 libde265 plane allocator wraps a signed 32-bit
# height * bytes-per-line product. Passes once decoding the crafted HEIC no
# longer writes past the buffer that allocator created.
#
# Usage, from the repository root:
#   tests/heroku20_hevc_plane_overflow/run_test.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"

version_of() {
  local header="$1" macro="$2"
  tar -xOf build/heroku-20.tar.gz "$header" | sed -n "s/.*${macro} \"\\([^\"]*\\)\".*/\\1/p"
}

DE265_VERSION="$(version_of include/libde265/de265-version.h LIBDE265_VERSION)"
HEIF_VERSION="$(version_of include/libheif/heif_version.h LIBHEIF_VERSION)"
if [[ -z "$DE265_VERSION" || -z "$HEIF_VERSION" ]]; then
  echo "could not read libde265/libheif versions from build/heroku-20.tar.gz" >&2
  exit 1
fi

DE265_URL="$(sed -n 's/^ARG DE265_URL=//p' container/Dockerfile.heroku-20)"
HEIF_URL="$(sed -n 's/^ARG HEIF_URL=//p' container/Dockerfile.heroku-20)"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
PREFIX="$WORK/prefix"
mkdir -p "$PREFIX"

fetch() {
  local url="$1" dest="$2"
  wget -q -O "$dest" "$url"
  tar -xzf "$dest" -C "$WORK"
}

echo "building libde265 ${DE265_VERSION} and libheif ${HEIF_VERSION}"
fetch "${DE265_URL}/v${DE265_VERSION}/libde265-${DE265_VERSION}.tar.gz" "$WORK/libde265.tar.gz"
fetch "${HEIF_URL}/v${HEIF_VERSION}/libheif-${HEIF_VERSION}.tar.gz" "$WORK/libheif.tar.gz"

(
  cd "$WORK/libde265-${DE265_VERSION}"
  # The image build runs ./configure && make. Example programs are not shipped.
  ./configure --prefix="$PREFIX" --disable-sherlock265 --disable-dec265 >/dev/null 2>&1
  make -j"$(nproc)" >/dev/null 2>&1
  make install >/dev/null 2>&1
)

(
  cd "$WORK/libheif-${HEIF_VERSION}"
  PKG_CONFIG_PATH="$PREFIX/lib/pkgconfig" \
    ./configure --prefix="$PREFIX" --disable-examples --disable-go --disable-gdk-pixbuf >/dev/null 2>&1
  # heroku-20's compiler does not promote this warning to an error. Drop -Werror
  # so the same sources build here; the decoder objects are unchanged.
  find . -name Makefile -print0 | xargs -0 sed -i 's/-Werror//g'
  PKG_CONFIG_PATH="$PREFIX/lib/pkgconfig" make -j"$(nproc)" >/dev/null 2>&1
  make install >/dev/null 2>&1
)

gcc -O2 -g -shared -fPIC -o "$WORK/guard.so" \
  "$ROOT/tests/heroku20_hevc_plane_overflow/guard.c" -ldl
gcc -O2 -g -o "$WORK/decode_heif" \
  "$ROOT/tests/heroku20_hevc_plane_overflow/decode_heif.c" \
  -I"$PREFIX/include" -L"$PREFIX/lib" -Wl,-rpath,"$PREFIX/lib" \
  -lheif -lde265 -lstdc++ -lpthread

python3 "$ROOT/tests/heroku20_hevc_plane_overflow/craft.py" "$WORK"

run_decode() {
  local input="$1" log="$2"
  set +e
  LD_PRELOAD="$WORK/guard.so" "$WORK/decode_heif" "$input" >"$log" 2>&1
  local status=$?
  set -e
  echo "$status"
}

echo "benign 64x64 HEIC"
benign_status="$(run_decode "$WORK/benign.heic" "$WORK/benign.log")"
cat "$WORK/benign.log"
if [[ "$benign_status" -ne 0 ]] || ! grep -q "image=yes" "$WORK/benign.log"; then
  echo "benign HEIC did not decode (status ${benign_status})" >&2
  exit 1
fi

echo "crafted HEIC (container 64x64, 10-bit sequence larger than 2^31 bytes)"
crafted_status="$(run_decode "$WORK/crafted.heic" "$WORK/crafted.log")"
cat "$WORK/crafted.log" || true
if [[ "$crafted_status" -ne 0 ]]; then
  echo "crafted HEIC faulted the decoder (status ${crafted_status})" >&2
  exit 1
fi
if grep -q "image=yes" "$WORK/crafted.log" && grep -E "plane-alloc size=([0-9]{1,6})$" "$WORK/crafted.log" >/dev/null; then
  echo "decoder returned an image from a plane allocation smaller than the frame" >&2
  exit 1
fi

echo "crafted HEIC did not write past its plane buffer"
