#!/bin/sh
set -eu
test "$(id -u)" = 0
root=/mnt/jffs2/plutosky
# This firmware creates /dev/null as root:root 0660. Ordinary receiver shell
# redirection needs the standard character-device permissions after each boot.
test -c /dev/null
chmod 666 /dev/null
accounts_ok=true
test "$(id -u radio 2>/dev/null || true)" = 1000 || accounts_ok=false
if test -f "$root/hardening-complete"; then
    for user in root radio; do
        awk -F: -v user="$user" '$1==user && $2 ~ /^\$6\$/ {ok=1} END {exit !ok}' /etc/shadow || accounts_ok=false
    done
fi
if test "$accounts_ok" != true; then
    echo 'Persistent accounts were not restored; SSH stopped. Recover through serial console.' >&2
    /etc/init.d/S50dropbear stop || true
    exit 1
fi
mkdir -p /run/plutosky
chmod 755 /run/plutosky
(cd "$root" && sha256sum -c backend.gz.sha256)
gunzip -c "$root/backend.gz" > /run/plutosky/backend.new
chmod 755 /run/plutosky/backend.new
chown root:root /run/plutosky/backend.new
mv -f /run/plutosky/backend.new /run/plutosky/backend
"$root/rx-permissions.sh"
echo 'PlutoSky non-root RX permissions and persistent backend ready.'
if test "${1:-}" = --network; then "$root/network.sh"; fi

