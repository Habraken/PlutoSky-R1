#!/bin/sh
# Final step only: first confirm both new passwords and non-root RX work.
set -eu
test "$(id -u)" = 0
root=/mnt/jffs2/plutosky
test -f "$root/nonroot-rx-verified"
for user in root radio; do
    awk -F: -v user="$user" '$1==user && $2 ~ /^\$6\$/ {ok=1} END {exit !ok}' /etc/shadow || {
        echo "Set and verify a SHA-512 password for $user first." >&2; exit 1;
    }
done
key=$(awk 'NR==1 {print $2}' "$root/controller-key.pub")
test -n "$key"
for folder in /root/.ssh /mnt/jffs2/root/.ssh; do
    file=$folder/authorized_keys
    test -f "$file" || continue
    awk -v key="$key" '{skip=0; for(i=1;i<=NF;i++)if($i==key)skip=1; if(!skip)print}' "$file" > "$file.new"
    chmod 600 "$file.new"
    mv -f "$file.new" "$file"
    if test "$folder" = /mnt/jffs2/root/.ssh; then
        (cd "$folder" && md5sum authorized_keys > keys.md5)
    fi
done
"$root/save-accounts.sh"
touch "$root/hardening-complete"
chmod 600 "$root/hardening-complete"
sync
echo 'Controller root key retired; non-root receiver key retained.'

