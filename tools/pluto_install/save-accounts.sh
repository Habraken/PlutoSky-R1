#!/bin/sh
# Run as root after password changes. Hashes stay on the board, never stdout.
set -eu
test "$(id -u)" = 0
umask 077
root=/mnt/jffs2/plutosky
store=$root/accounts
mkdir -p "$store" /mnt/jffs2/etc
chmod 700 "$store"
case "$(readlink "$store/current" 2>/dev/null || true)" in
    slot-a) slot=slot-b ;;
    *) slot=slot-a ;;
esac
mkdir -p "$store/$slot"
chmod 700 "$store/$slot"
for name in passwd shadow group; do cp "/etc/$name" "$store/$slot/$name"; done
chmod 644 "$store/$slot/passwd" "$store/$slot/group"
chmod 600 "$store/$slot/shadow"
(cd "$store/$slot" && md5sum passwd shadow group > password.md5)
sync
# One atomic pointer selects a coherent account-file generation at boot.
ln -snf "$slot" "$store/current.new"
mv -Tf "$store/current.new" "$store/current"
for name in passwd shadow group password.md5; do
    target="../plutosky/accounts/current/$name"
    if test -e "/mnt/jffs2/etc/$name" && test ! -L "/mnt/jffs2/etc/$name"; then
        cp -p "/mnt/jffs2/etc/$name" "$root/$name.pre-install"
    fi
    ln -snf "$target" "/mnt/jffs2/etc/$name.new"
    mv -f "/mnt/jffs2/etc/$name.new" "/mnt/jffs2/etc/$name"
done
sync
echo 'Accounts saved to persistent flash; no password data displayed.'

