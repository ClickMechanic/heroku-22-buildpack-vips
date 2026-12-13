#!/usr/bin/env bash
# Decode cyclic HEIF derived images with the libheif shipped in the
# heroku-20 archive. Each case must return to the caller. A signal or a
# timeout means the decoder recursed without a cycle check.
set -u

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
ARCHIVE="$ROOT/build/heroku-20.tar.gz"
WORK=$(mktemp -d)
cleanup() { rm -rf "$WORK"; }
trap cleanup EXIT

if [[ ! -f "$ARCHIVE" ]]; then
  echo "missing $ARCHIVE" >&2
  exit 2
fi

mkdir -p "$WORK/prefix"
tar -xzf "$ARCHIVE" -C "$WORK/prefix"

gcc -o "$WORK/decode_heif" "$ROOT/tests/cyclic_heif/decode_heif.c" \
  -I"$WORK/prefix/include" \
  -L"$WORK/prefix/lib" \
  -Wl,-rpath,"$WORK/prefix/lib" \
  -lheif -lde265 -lpthread -lstdc++ -lm

python3 "$ROOT/tests/cyclic_heif/build_heif.py" broken-primary "$WORK/broken-primary.heif"
python3 "$ROOT/tests/cyclic_heif/build_heif.py" iden-cycle "$WORK/iden-cycle.heif"
python3 "$ROOT/tests/cyclic_heif/build_heif.py" iden-self "$WORK/iden-self.heif"
python3 "$ROOT/tests/cyclic_heif/build_heif.py" iovl-cycle "$WORK/iovl-cycle.heif"
python3 "$ROOT/tests/cyclic_heif/build_heif.py" grid-self "$WORK/grid-self.heif"

fail=0

# Cap address space so a grid cycle that allocates without bound dies in
# this process instead of exhausting the machine. A decoder that refuses
# the cycle returns well under this cap.
expect_returns() {
  local name="$1"
  shift
  echo "== $name =="
  local status=0
  (
    ulimit -v 1048576
    timeout -k 1 2 "$@"
  ) || status=$?
  if [[ $status -ne 0 ]]; then
    echo "FAIL $name status=$status"
    fail=1
  else
    echo "PASS $name"
  fi
}

expect_returns broken-primary "$WORK/decode_heif" "$WORK/broken-primary.heif"
expect_returns iden-cycle-header-and-decode "$WORK/decode_heif" "$WORK/iden-cycle.heif"
expect_returns iden-cycle-decode "$WORK/decode_heif" "$WORK/iden-cycle.heif" --skip-luma
expect_returns iden-self-decode "$WORK/decode_heif" "$WORK/iden-self.heif" --skip-luma
expect_returns iovl-cycle-header-and-decode "$WORK/decode_heif" "$WORK/iovl-cycle.heif"
expect_returns iovl-cycle-decode "$WORK/decode_heif" "$WORK/iovl-cycle.heif" --skip-luma
expect_returns grid-self-header-and-decode "$WORK/decode_heif" "$WORK/grid-self.heif"
expect_returns grid-self-decode "$WORK/decode_heif" "$WORK/grid-self.heif" --skip-luma

if [[ $fail -ne 0 ]]; then
  echo "cyclic derived-image decode did not return"
  exit 1
fi
echo "cyclic derived-image decode returned for every case"
exit 0
