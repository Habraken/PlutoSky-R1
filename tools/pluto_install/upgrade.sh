#!/bin/sh
# Root-only update of the existing persistent receiver; no network/account changes.
# Copy this script to root-owned storage and verify its trusted checksum first.
# Usage: upgrade.sh BUNDLE_DIR EXPECTED_GZIP_SHA256 EXPECTED_BOOT_SHA256
set -eu
test "$(id -u)" = 0
test "$#" = 3
bundle=$1
archive_hash=$2
boot_hash=$3
for hash in "$archive_hash" "$boot_hash"; do
    test "${#hash}" = 64
    case "$hash" in *[!0-9a-f]*) exit 1 ;; esac
done
root=/mnt/jffs2/plutosky
test -f "$root/install-complete"
test "$(awk '$2=="/mnt/jffs2" {print $3}' /proc/mounts)" = jffs2
if pidof backend >/dev/null; then
    echo 'Stop reception and close receiver connections before updating.' >&2
    exit 1
fi
# BEGIN bounded flash-space check
# JFFS2 can report reclaimed blocks asynchronously after a verified old release
# is removed. Keep the minimum-space guard, but allow a brief GC delay.
space_attempt=0
while :; do
    available=$(df -k /mnt/jffs2 | awk 'END {print $4}')
    test "$available" -ge 256 && break
    space_attempt=$((space_attempt + 1))
    test "$space_attempt" -lt 10 || { echo 'Insufficient flash space for update and rollback' >&2; exit 1; }
    sync
    sleep 1
done
# END bounded flash-space check
umask 077
stage=$(mktemp -d /tmp/plutosky-upgrade.XXXXXX)
trap 'rm -rf "$stage"' EXIT
cp "$bundle/backend.gz" "$stage/backend.gz"
cp "$bundle/boot.sh" "$stage/boot.sh"
printf '%s  backend.gz\n%s  boot.sh\n' "$archive_hash" "$boot_hash" > "$stage/SHA256SUMS"
(cd "$stage" && sha256sum -c SHA256SUMS)
sh -n "$stage/boot.sh"
# Check gzip integrity before touching persistent pointers or the runtime binary.
gunzip -c "$stage/backend.gz" > "$stage/backend"
mkdir -p "$root/releases"
if test ! -L "$root/releases/current"; then
    test ! -e "$root/releases/current"
    mkdir -p "$root/releases/pre-controller-profiles"
    cp -p "$root/backend.gz" "$root/releases/pre-controller-profiles/backend.gz"
    cp -p "$root/backend.gz.sha256" "$root/releases/pre-controller-profiles/backend.gz.sha256"
    (cd "$root/releases/pre-controller-profiles" && sha256sum -c backend.gz.sha256)
    ln -s pre-controller-profiles "$root/releases/current"
fi
previous=$(readlink "$root/releases/current")
release=receiver-$(printf '%s' "$archive_hash" | cut -c 1-16)
mkdir -p "$root/releases/$release"
cp "$stage/backend.gz" "$root/releases/$release/backend.gz"
chmod 644 "$root/releases/$release/backend.gz"
printf '%s  backend.gz\n' "$archive_hash" > "$root/releases/$release/backend.gz.sha256"
(cd "$root/releases/$release" && sha256sum -c backend.gz.sha256)
cp -p "$root/boot.sh" "$stage/boot.old"
cp "$stage/boot.sh" "$root/boot.sh.new"
chmod 700 "$root/boot.sh.new"
# First point both legacy names at the OLD coherent generation, then atomically
# select the new archive/manifest together. mv -T avoids following directory links.
for name in backend.gz backend.gz.sha256; do
    ln -snf "releases/current/$name" "$root/$name.next"
    mv -f "$root/$name.next" "$root/$name"
done
sync
ln -snf "$release" "$root/releases/current.next"
mv -Tf "$root/releases/current.next" "$root/releases/current"
mv -f "$root/boot.sh.new" "$root/boot.sh"
if ! "$root/boot.sh"; then
    echo 'Update startup failed; restoring previous receiver.' >&2
    ln -snf "$previous" "$root/releases/current.next"
    mv -Tf "$root/releases/current.next" "$root/releases/current"
    cp -p "$stage/boot.old" "$root/boot.sh"
    "$root/boot.sh" || true
    sync
    exit 1
fi
sync
echo 'Persistent receiver updated; reception remains stopped. No reboot required.'
