#!/bin/sh
# Run on PlutoSky as root from the uploaded installation directory.
set -eu
test "$(id -u)" = 0
umask 077
source_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
root=/mnt/jffs2/plutosky
test -f "$source_dir/backend.gz"
test -f "$source_dir/controller-key.pub"
test "$(awk '$2=="/mnt/jffs2" {print $3}' /proc/mounts)" = jffs2
available=$(df -k /mnt/jffs2 | awk 'END {print $4}')
test "$available" -ge 256 || { echo 'Insufficient persistent flash space' >&2; exit 1; }
test ! -e "$root/install-complete" || { echo 'Already installed; inspect before upgrading' >&2; exit 1; }
test ! -e /mnt/jffs2/autorun.sh || { echo 'Existing autorun.sh must be reviewed before installing' >&2; exit 1; }
mkdir -p "$root" "$root/home" /mnt/jffs2/etc/dropbear
chmod 755 "$root" "$root/home"
mkdir -p "$root/pre-install"
chmod 700 "$root/pre-install"
for name in passwd shadow group; do cp -p "/etc/$name" "$root/pre-install/$name"; done
chmod 600 "$root/pre-install/"*
for name in boot rx-permissions network save-accounts retire-root-key; do
    install -m 700 "$source_dir/$name.sh" "$root/$name.sh"
done
install -m 644 "$source_dir/backend.gz" "$root/backend.gz"
install -m 600 "$source_dir/controller-key.pub" "$root/controller-key.pub"
(cd "$root" && sha256sum backend.gz > backend.gz.sha256)
if ! grep -q '^plutorx:' /etc/group; then addgroup -g 1000 plutorx; fi
if ! id radio >/dev/null 2>&1; then
    adduser -D -H -u 1000 -G plutorx -h "$root/home/radio" -s /bin/sh radio
fi
test "$(id -u radio)" = 1000
mkdir -p "$root/home/radio/.ssh"
install -m 600 "$source_dir/controller-key.pub" "$root/home/radio/.ssh/authorized_keys"
chown -R radio:plutorx "$root/home/radio"
chmod 700 "$root/home/radio" "$root/home/radio/.ssh"
# Persist existing host identities without exporting private keys or saving
# the temporary controller root authorization.
for key in /etc/dropbear/dropbear_*_host_key; do
    test -f "$key" || continue
    install -m 600 "$key" "/mnt/jffs2/etc/dropbear/$(basename "$key")"
done
(cd /mnt/jffs2/etc/dropbear && md5sum dropbear_*_host_key > keys.md5)
mac=$(cat /sys/class/net/eth0/address)
printf 'PLUTO_HOSTNAME=plutosky\nPLUTO_MAC=%s\n' "$mac" > "$root/network.conf"
chmod 600 "$root/network.conf"
"$root/save-accounts.sh"
cat > /mnt/jffs2/autorun.sh <<'EOF'
#!/bin/sh
/mnt/jffs2/plutosky/boot.sh --network >> /run/plutosky-boot.log 2>&1
EOF
chmod 700 /mnt/jffs2/autorun.sh
# Prepare executable/permissions now, but defer the network change to reboot.
"$root/boot.sh"
touch "$root/install-complete"
sync
echo 'Installed radio account, persistent backend and boot hook. Network is unchanged until reboot.'
echo 'Next: enter new root/radio passwords with passwd -a sha512, then run save-accounts.sh.'
