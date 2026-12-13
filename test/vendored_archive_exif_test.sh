#!/usr/bin/env bash
# Saving an image with metadata kept must not crash the libvips in the
# vendored archives when a metadata field names an EXIF directory outside the
# range libexif allocates (exif-ifdN-*). Each archive is unpacked into its
# Heroku stack image, as bin/compile does on a dyno.
#
# Needs docker and network access to pull heroku/heroku:<stack>.

set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
DOCKER=${DOCKER:-docker}
STACKS=(${STACKS:-20 22})

read -r -d '' INNER <<'SH' || true
set -u
mkdir -p /app/vendor/vips
tar -xzf "/build/heroku-$STACK.tar.gz" -C /app/vendor/vips
export LD_LIBRARY_PATH=/app/vendor/vips/lib PATH=/app/vendor/vips/bin:$PATH
cd "$(mktemp -d)"
echo "heroku-$STACK: $(vips --vips-version)"

inject() {
  python3 - "$1" "$2" "$3" <<'PY'
import sys
src, dst, name = sys.argv[1:]
data = open(src, "rb").read()
marker = b"<meta>\n"
i = data.find(marker)
if i < 0:
    raise SystemExit("native vips image has no metadata block")
field = f'    <field type="VipsRefString" name="{name}">Canon</field>\n'.encode()
open(dst, "wb").write(data[: i + len(marker)] + field + data[i + len(marker):])
PY
}

failures=0
vips black base.v 8 8
inject base.v good.v exif-ifd0-Make
for saver in jpegsave:jpg webpsave:webp pngsave:png tiffsave:tif; do
  out=good.${saver#*:}
  if ! vips "${saver%%:*}" good.v "$out" >log 2>&1 || [ ! -s "$out" ]; then
    echo "FAIL: in-range ${saver%%:*}"; cat log; failures=$((failures + 1))
  fi
done
vips copy good.jpg round.v

tried=0
for idx in 5 6 7 9 10 15 31 255 65535 2147483647 4294967301 99999999999 -1 -2147483648 007 +9; do
  for src in base.v round.v; do
    inject "$src" bad.v "exif-ifd${idx}-Make"
    for saver in jpegsave:jpg webpsave:webp pngsave:png tiffsave:tif heifsave:avif; do
      vips "${saver%%:*}" bad.v "out.${saver#*:}" >log 2>&1
      ec=$?
      tried=$((tried + 1))
      if [ "$ec" -gt 128 ]; then
        echo "FAIL: ${saver%%:*} exif-ifd${idx}-Make from $src killed by signal $((ec - 128))"
        failures=$((failures + 1))
      fi
    done
  done
done
echo "heroku-$STACK: $tried out-of-range saves, $failures failure(s)"
[ "$failures" -eq 0 ]
SH

status=0
for stack in "${STACKS[@]}"; do
  if ! "$DOCKER" run --rm -e STACK="$stack" -v "$ROOT/build:/build:ro" \
    "heroku/heroku:$stack" bash -c "$INNER"; then
    status=1
  fi
done

if [[ $status -ne 0 ]]; then
  echo "FAIL" >&2
  exit 1
fi
echo "all checks passed"
