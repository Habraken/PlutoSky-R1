#!/bin/sh
# Boot-only network identity. Running it over SSH changes the connection.
set -eu
test "$(id -u)" = 0
root=/mnt/jffs2/plutosky
test ! -e /run/plutosky/network-configured || exit 0
. "$root/network.conf"
case "$PLUTO_HOSTNAME" in ''|*[!a-zA-Z0-9-]*) echo 'Invalid hostname' >&2; exit 1 ;; esac
test "${#PLUTO_MAC}" = 17
printf '%s\n' "$PLUTO_MAC" | grep -Eq '^([0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}$'
first_octet=${PLUTO_MAC%%:*}
test "$((0x$first_octet & 1))" = 0
hostname "$PLUTO_HOSTNAME"
printf '%s\n' "$PLUTO_HOSTNAME" > /etc/hostname
printf '127.0.0.1\tlocalhost\n127.0.1.1\t%s\n' "$PLUTO_HOSTNAME" > /etc/hosts
# S40network may have started DHCP with a random kernel MAC. Restart eth0
# once, under a fixed locally administered identity, with retries enabled.
ifdown eth0 2>/dev/null || true
ifconfig eth0 down
ifconfig eth0 hw ether "$PLUTO_MAC"
ifconfig eth0 up
udhcpc -b -i eth0 -p /run/plutosky-udhcpc.pid -x "hostname:$PLUTO_HOSTNAME" -t 5 -T 3 -A 20
/etc/init.d/S50avahi-daemon stop || true
attempt=0
while /usr/sbin/avahi-daemon -c; do
    attempt=$((attempt+1))
    test "$attempt" -lt 30 || { echo 'Avahi did not stop' >&2; exit 1; }
    sleep .1
done
/etc/init.d/S50avahi-daemon start
touch /run/plutosky/network-configured

