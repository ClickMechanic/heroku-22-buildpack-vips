#!/usr/bin/env bash
# Decode HEIC files with the libheif and libde265 that bin/compile installs
# from build/heroku-20.tar.gz.
#
# A case passes when decoding does not touch memory outside the plane buffer
# the decoder requested. A clean error is a pass. A crash or an access outside
# that buffer is a failure.
#
# While the vendored libde265 computes pixel offsets and plane sizes in a
# signed 32-bit integer, the wide-16bit case fails this check.

set -u

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
HERE=$(cd "$(dirname "$0")" && pwd)
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

tar -xzf "$ROOT/build/heroku-20.tar.gz" -C "$WORK" \
  include/libheif include/libde265 \
  lib/libheif.so lib/libheif.so.1 lib/libheif.so.1.10.0 \
  lib/libde265.so lib/libde265.so.0 lib/libde265.so.0.1.5

cc -shared -fPIC -o "$WORK/guard_alloc.so" "$HERE/guard_alloc.c" -ldl -pthread
cc -O2 -o "$WORK/decode_heif" "$HERE/decode_heif.c" \
  -I"$WORK/include" -L"$WORK/lib" -lheif -lde265 \
  -Wl,-rpath,"$WORK/lib"

python3 "$HERE/craft.py" "$HERE/fixtures/tiny-64x64.hevc" safe "$WORK/safe.heic"
python3 "$HERE/craft.py" "$HERE/fixtures/tiny-64x64.hevc" oversize-ispe "$WORK/oversize-ispe.heic"
python3 "$HERE/craft.py" "$HERE/fixtures/tiny-64x64.hevc" wide-8bit "$WORK/wide-8bit.heic"
python3 "$HERE/craft.py" "$HERE/fixtures/tiny-64x64.hevc" wide-16bit "$WORK/wide-16bit.heic"

decode() {
  LD_LIBRARY_PATH="$WORK/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
    LD_PRELOAD="$WORK/guard_alloc.so" \
    "$WORK/decode_heif" "$1"
}

fail=0

echo "=== safe 64x64 ==="
decode "$WORK/safe.heic"
code=$?
echo "exit $code"
if [ "$code" -ne 0 ]; then
  echo "FAIL: a normal 64x64 HEIC did not decode"
  fail=1
fi

echo "=== ispe above the container cap ==="
decode "$WORK/oversize-ispe.heic"
code=$?
echo "exit $code"
if [ "$code" -eq 0 ] || [ "$code" -eq 42 ]; then
  echo "FAIL: container size above the cap was not rejected, or it wrote out of bounds"
  fail=1
fi

echo "=== 8-bit sequence header above the signed offset threshold ==="
decode "$WORK/wide-8bit.heic"
code=$?
echo "exit $code"
if [ "$code" -eq 42 ]; then
  echo "FAIL: 8-bit frame wrote outside its plane buffer"
  fail=1
fi

echo "=== 16-bit sequence header above the signed offset threshold ==="
decode "$WORK/wide-16bit.heic"
code=$?
echo "exit $code"
if [ "$code" -eq 42 ]; then
  echo "FAIL: 16-bit frame wrote outside its plane buffer"
  fail=1
fi

if [ "$fail" -ne 0 ]; then
  echo "signed pixel-offset checks failed"
  exit 1
fi
echo "signed pixel-offset checks passed"
exit 0
