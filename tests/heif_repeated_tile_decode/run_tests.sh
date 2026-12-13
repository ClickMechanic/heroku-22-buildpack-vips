#!/usr/bin/env bash
# Security tests for repeated HEIF tile decoding in the heroku-20 archive.
#
# They fail while one coded image listed many times still causes one full HEVC
# decode per reference. A fix that reuses a decoded item, or that stops once
# repeated decodes of a large item exceed a small budget, makes them pass.
# Refusing the file before that work also passes. Decoding the image once, a
# one-tile grid, and a two-image overlay must still succeed.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
ARCHIVE="$ROOT/build/heroku-20.tar.gz"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

if [[ ! -f "$ARCHIVE" ]]; then
  echo "missing heroku-20 archive: $ARCHIVE" >&2
  exit 2
fi

tar -xzf "$ARCHIVE" -C "$WORK"
gcc -shared -fPIC -o "$WORK/count_de265.so" \
  "$ROOT/tests/heif_repeated_tile_decode/count_de265.c" -ldl
gcc -o "$WORK/decode_heif" \
  "$ROOT/tests/heif_repeated_tile_decode/decode_heif.c" \
  -I"$WORK/include" -L"$WORK/lib" -lheif -lde265 -lpthread -lstdc++

# One moderately large coded image. The grids and overlays below reference it
# instead of embedding another copy.
ffmpeg -y -loglevel error \
  -f lavfi -i "color=c=0x335577:s=1024x1024,noise=alls=40:allf=t" \
  -frames:v 1 -c:v libx265 -preset ultrafast \
  -x265-params "log-level=error:keyint=1:bframes=0:no-open-gop=1" \
  -tag:v hvc1 -pix_fmt yuv420p "$WORK/tile.mp4"

build() {
  python3 "$ROOT/tests/heif_repeated_tile_decode/build_heif.py" \
    "$WORK/tile.mp4" "$@"
}

build single 1 1 1024 1024 "$WORK/single.heic"
build grid 1 1 1024 1024 "$WORK/grid1.heic"
build grid 8 8 1024 1024 "$WORK/grid64.heic"
build iovl 1 2 1024 1024 "$WORK/iovl2.heic"
build iovl 1 32 1024 1024 "$WORK/iovl32.heic"

# The repeated-tile files must stay the size of one coded image.
single_bytes=$(wc -c < "$WORK/single.heic")
grid_bytes=$(wc -c < "$WORK/grid64.heic")
if (( grid_bytes > single_bytes * 2 )); then
  echo "grid fixture embedded extra coded images ($grid_bytes vs $single_bytes)" >&2
  exit 2
fi

decode() {
  local name=$1
  local count="$WORK/$name.count"
  local out="$WORK/$name.out"
  DE265_COUNT_FILE="$count" \
    LD_LIBRARY_PATH="$WORK/lib" \
    LD_PRELOAD="$WORK/count_de265.so" \
    "$WORK/decode_heif" "$WORK/$name.heic" > "$out"
  echo "$name $(cat "$out") pictures=$(cat "$count")"
}

decode single
decode grid1
decode grid64
decode iovl2
decode iovl32

pictures() {
  cat "$WORK/$1.count"
}

status_line() {
  cat "$WORK/$1.out"
}

fail=0
note() {
  echo "FAIL: $*" >&2
  fail=1
}

single_n=$(pictures single)
grid1_n=$(pictures grid1)
grid64_n=$(pictures grid64)
iovl2_n=$(pictures iovl2)
iovl32_n=$(pictures iovl32)

if [[ $(status_line single) != decode_ok* ]] || (( single_n < 1 )); then
  note "single HEVC image did not decode (status=$(status_line single) pictures=$single_n)"
fi
if [[ $(status_line grid1) != decode_ok* ]]; then
  note "one-tile grid did not decode (status=$(status_line grid1))"
fi
if (( grid1_n > single_n * 2 )); then
  note "one-tile grid decoded the image $grid1_n times"
fi
if [[ $(status_line iovl2) != decode_ok* ]]; then
  note "two-image overlay did not decode (status=$(status_line iovl2))"
fi
if (( iovl2_n > single_n * 4 )); then
  note "two-image overlay decoded $iovl2_n pictures"
fi

# 64 references to one large item, and 32 overlay references to that same item,
# must not each run a full HEVC decode. A handful of decodes (a reuse cache, or
# a pixel budget on the order of the item itself) stays under this. One decode
# per reference does not. The bound is relative to the single-image decode so
# it does not depend on how many libde265 calls one picture takes.
if (( grid64_n > single_n * 16 )); then
  note "8x8 grid of one image produced $grid64_n HEVC pictures (single image produced $single_n)"
fi
if (( iovl32_n > single_n * 16 )); then
  note "overlay of 32 copies of one image produced $iovl32_n HEVC pictures (single image produced $single_n)"
fi

if (( fail != 0 )); then
  exit 1
fi

echo "repeated-tile HEIF decode stayed within a small multiple of one image decode"
