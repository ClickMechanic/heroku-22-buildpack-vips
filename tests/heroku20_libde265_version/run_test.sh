#!/usr/bin/env bash
# Fails if build/heroku-20.tar.gz ships a libde265 older than 1.1.0. Earlier
# releases size image planes with a signed 32-bit multiply, so a crafted HEIC
# whose frame is larger than 2 GiB gets a tiny buffer that the decoder overruns.
#
# Usage, from the repository root:
#   tests/heroku20_libde265_version/run_test.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"

ARCHIVE=build/heroku-20.tar.gz
MIN_VERSION=1.1.0

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
tar -xzf "$ARCHIVE" -C "$WORK" include/libde265 lib

shipped="$(sed -n 's/.*LIBDE265_VERSION "\([^"]*\)".*/\1/p' "$WORK/include/libde265/de265-version.h")"
pinned="$(sed -n 's/^ARG DE265_VERSION=//p' container/Dockerfile.heroku-20)"
echo "archive libde265 ${shipped:-missing}, Dockerfile pins ${pinned:-missing}"

if [[ -z "$shipped" ]]; then
  echo "could not read the libde265 version from $ARCHIVE" >&2
  exit 1
fi
if [[ "$shipped" != "$pinned" ]]; then
  echo "$ARCHIVE was not rebuilt from container/Dockerfile.heroku-20" >&2
  exit 1
fi
if [[ "$(printf '%s\n%s\n' "$MIN_VERSION" "$shipped" | sort -V | head -n1)" != "$MIN_VERSION" ]]; then
  echo "libde265 $shipped is older than $MIN_VERSION" >&2
  exit 1
fi

# de265_get_security_limits first appears in the release that widened the
# plane-size arithmetic; check the shared object, not just the header.
lib="$(find "$WORK/lib" -name 'libde265.so.*' -type f | head -n1)"
symbols="$([[ -n "$lib" ]] && nm -D --defined-only "$lib" || true)"
if ! grep -qw de265_get_security_limits <<<"$symbols"; then
  echo "shipped libde265 shared object is missing de265_get_security_limits" >&2
  exit 1
fi

echo "heroku-20 archive ships libde265 $shipped"
