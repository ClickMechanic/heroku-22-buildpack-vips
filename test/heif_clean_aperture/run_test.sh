#!/usr/bin/env bash
# Open crafted HEIF files with the libheif shipped in build/heroku-20.tar.gz.
# The process must return from read and decode. A floating-point exception
# fails the run. A normal clean-aperture image must still decode.
set -eu

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
ARCHIVE="$ROOT/build/heroku-20.tar.gz"
WORKDIR="$(mktemp -d)"
trap 'rm -rf "$WORKDIR"' EXIT

tar -xzf "$ARCHIVE" -C "$WORKDIR"
cc -O2 -I"$WORKDIR/include" -o "$WORKDIR/heif_open" \
  "$ROOT/test/heif_clean_aperture/heif_open.c" \
  -L"$WORKDIR/lib" -lheif -Wl,-rpath,"$WORKDIR/lib"
python3 "$ROOT/test/heif_clean_aperture/build_cases.py" "$WORKDIR/cases"

export LD_LIBRARY_PATH="$WORKDIR/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"

fail=0
run() {
  local name="$1"
  local mode="$2"
  echo "== $name =="
  set +e
  "$WORKDIR/heif_open" "$WORKDIR/cases/$name.heic" $mode
  local status=$?
  set -e
  if [ "$status" -ne 0 ]; then
    echo "FAIL $name (exit $status)"
    fail=1
  else
    echo "ok $name"
  fi
}

run benign require-decode
run width-fraction ""
run height-fraction ""
run horizontal-offset ""
run vertical-offset ""

if [ "$fail" -ne 0 ]; then
  echo "clean-aperture tests failed"
  exit 1
fi
echo "clean-aperture tests passed"
