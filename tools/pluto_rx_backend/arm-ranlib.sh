#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
exec "$root/local/toolchains/zig-aarch64-macos-0.15.2/zig" ar s "$@"
