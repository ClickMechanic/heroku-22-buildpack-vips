#!/usr/bin/env bash
# JPEG2000 chroma subsampling must not read past the image buffer.
#
# The heroku-22 archive vendors libvips. Its JPEG2000 saver, with
# subsample-mode "on" or "auto" at quality under 90, averages a two-row
# window for every chroma output row and rounds the output height up. For an
# odd-height image the last window starts on the final row and reads the next
# row, which is past the heap buffer that holds the image.
#
# These checks run the vips binary inside build/heroku-22.tar.gz, the archive
# bin/compile vendors onto the dyno. They fail while that over-read is present
# and pass once a save no longer reads outside the image buffer.
#
# TIFF JPEG2000 compression is not exercised. In this libvips release
# vips2tiff calls the shared tile compressor with subsampling forced off.
#
# Run from the repository root:
#   test/jp2k_subsample_bounds.sh

set -u

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
ARCHIVE="$ROOT/build/heroku-22.tar.gz"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

fail=0

note() { printf '%s\n' "$*"; }

if [[ ! -f "$ARCHIVE" ]]; then
  note "missing $ARCHIVE"
  exit 1
fi

if ! command -v valgrind >/dev/null 2>&1; then
  note "valgrind is required"
  exit 1
fi

if ! command -v gcc >/dev/null 2>&1; then
  note "gcc is required to satisfy loader dependencies the archive does not vendor"
  exit 1
fi

mkdir -p "$WORK/root" "$WORK/stub" "$WORK/img" "$WORK/out" "$WORK/log"
tar -xzf "$ARCHIVE" -C "$WORK/root"
VIPS="$WORK/root/bin/vips"
if [[ ! -x "$VIPS" ]]; then
  note "archive has no bin/vips"
  exit 1
fi

# The archive vendors libvips and libspng only. JPEG2000 save does not call
# libtiff or OpenEXR, but the dynamic loader still requires their SONAMEs.
# Provide empty stand-ins when the host has no matching library.
cat >"$WORK/stub/empty.c" <<'EOF'
void jp2k_bounds_unused(void) {}
EOF
while read -r soname; do
  [[ -n "$soname" ]] || continue
  if LD_LIBRARY_PATH="$WORK/root/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
      ldd "$VIPS" 2>/dev/null | grep -F "$soname => not found" >/dev/null; then
    gcc -shared -fPIC -Wl,-soname,"$soname" \
      -o "$WORK/stub/$soname" "$WORK/stub/empty.c"
  fi
done <<'EOF'
libtiff.so.5
libIlmImf-2_5.so.25
EOF

export LD_LIBRARY_PATH="$WORK/root/lib:$WORK/stub${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export VIPS_CONCURRENCY=1
export VIPS_WARNING=0

if ! "$VIPS" --vips-version >/dev/null 2>&1; then
  note "vendored vips failed to start"
  exit 1
fi

make_rgb() {
  local width=$1 height=$2 dest=$3
  local band="$WORK/img/band-${width}x${height}.v"
  "$VIPS" black "$band" "$width" "$height" >/dev/null 2>&1
  "$VIPS" bandjoin "$band $band $band" "$WORK/img/joined-${width}x${height}.v" >/dev/null 2>&1
  "$VIPS" copy "$WORK/img/joined-${width}x${height}.v" "$dest" \
    --interpretation srgb >/dev/null 2>&1
}

# expect_clean=1: save must succeed and must not read past the buffer.
# expect_clean=0: save must not read past the buffer. A deliberate error
# return is acceptable; an invalid read or a signal is not.
run_case() {
  local name=$1 expect_clean=$2 image=$3
  shift 3
  local log="$WORK/log/${name}.log"
  local out="$WORK/out/${name}.jp2"
  local status
  set +e
  valgrind \
    --error-exitcode=99 \
    --leak-check=no \
    --undef-value-errors=no \
    --log-file="$log" \
    "$VIPS" jp2ksave "$image" "$out" "$@" \
    >/dev/null 2>&1
  status=$?
  set -e
  local invalid=0
  if grep -q "Invalid read" "$log"; then
    invalid=1
  fi
  local killed=0
  if [[ $status -gt 128 ]]; then
    killed=1
  fi
  if [[ $invalid -eq 1 || $killed -eq 1 ]]; then
    note "FAIL $name: read past the image buffer (valgrind status $status)"
    grep -E "Invalid read|Process terminating|SIGSEGV|SIGBUS" "$log" | head -n 8 | sed 's/^/  /'
    fail=1
    return
  fi
  if [[ $expect_clean -eq 1 && $status -ne 0 ]]; then
    note "FAIL $name: save failed with status $status"
    fail=1
    return
  fi
  note "PASS $name"
}

make_rgb 8 3 "$WORK/img/odd3.v"
make_rgb 8 1 "$WORK/img/odd1.v"
make_rgb 8 4 "$WORK/img/even.v"
"$VIPS" cast "$WORK/img/odd3.v" "$WORK/img/odd3-ushort.v" ushort >/dev/null 2>&1

note "controls (in bounds even before a fix)"
run_case subsample-off-odd 1 "$WORK/img/odd3.v" --subsample-mode off --Q 40
run_case subsample-auto-q90 1 "$WORK/img/odd3.v" --subsample-mode auto --Q 90
run_case subsample-on-even 1 "$WORK/img/even.v" --subsample-mode on --Q 40
run_case subsample-default-odd 1 "$WORK/img/odd3.v" --Q 40

note "odd-height chroma subsample must stay inside the image buffer"
run_case subsample-on-height3 0 "$WORK/img/odd3.v" --subsample-mode on --Q 40
run_case subsample-on-height1 0 "$WORK/img/odd1.v" --subsample-mode on --Q 40
run_case subsample-auto-q40 0 "$WORK/img/odd3.v" --subsample-mode auto --Q 40
run_case subsample-auto-default-q 0 "$WORK/img/odd3.v" --subsample-mode auto
run_case subsample-on-ushort 0 "$WORK/img/odd3-ushort.v" --subsample-mode on --Q 40

if [[ $fail -ne 0 ]]; then
  note "JPEG2000 subsample read past the image buffer"
  exit 1
fi

note "no JPEG2000 subsample over-read"
exit 0
