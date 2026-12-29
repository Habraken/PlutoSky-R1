#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
export ZIG_GLOBAL_CACHE_DIR=${ZIG_GLOBAL_CACHE_DIR:-/private/tmp/plutosky-zig-cache}
export ZIG_LOCAL_CACHE_DIR=${ZIG_LOCAL_CACHE_DIR:-/private/tmp/plutosky-zig-local}
exec "$root/local/toolchains/zig-aarch64-macos-0.15.2/zig" cc \
  -target arm-linux-musleabihf -mcpu=cortex_a9 "$@"
