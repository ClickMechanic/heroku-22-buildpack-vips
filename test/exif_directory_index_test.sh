#!/usr/bin/env bash
# Saving JPEG, WebP, PNG, TIFF, or HEIF must not kill the process when image
# metadata names an EXIF directory outside the range libexif allocates.
# This fails while the libvips archives this buildpack vendors still pass
# that index through. It does not pass --strip: metadata is kept, which is
# the saver default.

set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
WORK=$(mktemp -d)
failures=0
trap 'rm -rf "$WORK"' EXIT

log() { printf '%s\n' "$*" >&2; }

version_of() {
  awk '/^libvips / { print $2; exit }' "$1"
}

feature_enabled() {
  local file=$1
  local label=$2
  grep -q "^${label}: true" "$file"
}

expect_no_signal() {
  local logf=$WORK/saver.log
  set +e
  "$@" >"$logf" 2>&1
  local ec=$?
  set -e
  if [[ $ec -gt 128 ]]; then
    log "FAIL: $* killed by signal $((ec - 128))"
    cat "$logf" || true
    failures=$((failures + 1))
  else
    log "ok (exit ${ec}): $*"
  fi
}

expect_success() {
  local out=$1
  shift
  local logf=$WORK/saver.log
  set +e
  "$@" >"$logf" 2>&1
  local ec=$?
  set -e
  local size=0
  if [[ -f $out ]]; then
    size=$(wc -c <"$out")
  fi
  if [[ $ec -ne 0 || $size -eq 0 ]]; then
    log "FAIL: $* exit ${ec}, output bytes ${size}"
    cat "$logf" || true
    failures=$((failures + 1))
  else
    log "ok: $*"
  fi
}

pick_compiler() {
  local probe=$WORK/probe.c
  printf 'int main(void){return 0;}\n' >"$probe"
  if cc -x c "$probe" -o "$WORK/probe-c" 2>/dev/null \
    && c++ -x c++ "$probe" -o "$WORK/probe-cpp" 2>/dev/null; then
    return 0
  fi
  if command -v gcc >/dev/null && command -v g++ >/dev/null \
    && gcc -x c "$probe" -o "$WORK/probe-c" \
    && g++ -x c++ "$probe" -o "$WORK/probe-cpp"; then
    export CC=gcc CXX=g++
    return 0
  fi
  log "FAIL: need a C and C++ compiler that can link"
  exit 1
}

build_vips() {
  local ver=$1
  local exif_opt=$2
  local png_opt=$3
  local spng_opt=$4
  local prefix=$WORK/vips-$ver
  local src=$WORK/src-$ver
  local bld=$WORK/bld-$ver
  local tarball=$WORK/vips-$ver.tar.gz
  local url="https://github.com/libvips/libvips/archive/refs/tags/v${ver}.tar.gz"

  log "building libvips ${ver} (exif=${exif_opt}, png=${png_opt}, spng=${spng_opt})"
  curl -fsSL -o "$tarball" "$url"
  mkdir -p "$src"
  tar -xzf "$tarball" -C "$src" --strip-components=1
  meson setup "$bld" "$src" \
    --prefix="$prefix" \
    --buildtype=release \
    --libdir=lib \
    -Dintrospection=false \
    -Dexamples=false \
    -Dcplusplus=false \
    -Dvapi=false \
    -Dexif="$exif_opt" \
    -Djpeg=enabled \
    -Dwebp=enabled \
    -Dtiff=enabled \
    -Dpng="$png_opt" \
    -Dspng="$spng_opt" \
    -Dheif=auto >&2
  ninja -C "$bld" >&2
  meson install -C "$bld" >&2
  printf '%s\n' "$prefix"
}

inject_field() {
  local src=$1
  local dst=$2
  local name=$3
  python3 - "$src" "$dst" "$name" <<'PY'
import pathlib, sys
src, dst, name = sys.argv[1:]
data = pathlib.Path(src).read_bytes()
marker = b"<meta>\n"
idx = data.find(marker)
if idx < 0:
    raise SystemExit("native vips image has no metadata block")
field = (
    f'    <field type="VipsRefString" name="{name}">Canon</field>\n'
).encode()
pathlib.Path(dst).write_bytes(data[: idx + len(marker)] + field + data[idx + len(marker) :])
PY
}

exercise() {
  local config=$1
  local prefix=$2
  local vips=$prefix/bin/vips
  export LD_LIBRARY_PATH=$prefix/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}
  local reported
  reported=$("$vips" --vips-version | awk '{print $2}')
  local expected
  expected=$(version_of "$config")
  if [[ $reported != "$expected" ]]; then
    log "FAIL: built libvips ${reported}, config records ${expected}"
    failures=$((failures + 1))
    return
  fi
  if feature_enabled "$config" "EXIF metadata support with libexif"; then
    if ! "$vips" --vips-config | grep -q "^EXIF metadata support with libexif: true$"; then
      log "FAIL: ${config} ships EXIF support but the test build does not"
      failures=$((failures + 1))
      return
    fi
  fi

  local img=$WORK/images
  mkdir -p "$img"
  "$vips" black "$img/base.v" 8 8
  inject_field "$img/base.v" "$img/good.v" "exif-ifd0-Make"
  expect_success "$img/good.jpg" "$vips" jpegsave "$img/good.v" "$img/good.jpg"
  expect_success "$img/good.webp" "$vips" webpsave "$img/good.v" "$img/good.webp"
  expect_success "$img/good.tif" "$vips" tiffsave "$img/good.v" "$img/good.tif"
  expect_success "$img/good.png" "$vips" pngsave "$img/good.v" "$img/good.png"
  expect_no_signal "$vips" heifsave "$img/good.v" "$img/good.heic"

  "$vips" copy "$img/good.jpg" "$img/round.v"

  local index name
  for index in 7 9 10 15; do
    name="exif-ifd${index}-Make"
    inject_field "$img/base.v" "$img/bad-${index}.v" "$name"
    inject_field "$img/round.v" "$img/bad-blob-${index}.v" "$name"
    for saver in jpegsave webpsave tiffsave pngsave heifsave; do
      local ext=img
      case $saver in
        jpegsave) ext=jpg ;;
        webpsave) ext=webp ;;
        tiffsave) ext=tif ;;
        pngsave) ext=png ;;
        heifsave) ext=heic ;;
      esac
      expect_no_signal "$vips" "$saver" "$img/bad-${index}.v" "$img/out-${saver}-${index}.${ext}"
      expect_no_signal "$vips" "$saver" "$img/bad-blob-${index}.v" "$img/out-blob-${saver}-${index}.${ext}"
    done
  done
}

main() {
  local configs=(
    "$ROOT/build/configurations/heroku-22.config.log"
    "$ROOT/build/configurations/heroku-20.config.log"
  )
  local config
  for config in "${configs[@]}"; do
    if [[ ! -f $config ]]; then
      log "FAIL: missing $config"
      failures=$((failures + 1))
    fi
  done
  if [[ $failures -ne 0 ]]; then
    exit 1
  fi

  pick_compiler
  declare -A built=()
  for config in "${configs[@]}"; do
    local ver exif_opt png_opt spng_opt prefix
    ver=$(version_of "$config")
    if [[ -z $ver ]]; then
      log "FAIL: no libvips version in $config"
      failures=$((failures + 1))
      continue
    fi
    if feature_enabled "$config" "EXIF metadata support with libexif"; then
      exif_opt=enabled
    else
      exif_opt=disabled
    fi
    if feature_enabled "$config" "PNG load/save with libspng"; then
      spng_opt=enabled
      png_opt=disabled
    elif feature_enabled "$config" "PNG load/save with libpng"; then
      spng_opt=disabled
      png_opt=enabled
    else
      spng_opt=disabled
      png_opt=disabled
    fi
    local key="${ver}:${exif_opt}:${png_opt}:${spng_opt}"
    if [[ -z ${built[$key]:-} ]]; then
      prefix=$(build_vips "$ver" "$exif_opt" "$png_opt" "$spng_opt")
      built[$key]=$prefix
    else
      prefix=${built[$key]}
    fi
    log "exercising $(basename "$config") libvips ${ver}"
    exercise "$config" "$prefix"
  done

  if [[ $failures -ne 0 ]]; then
    log "${failures} check(s) failed"
    exit 1
  fi
  log "all checks passed"
}

main "$@"
