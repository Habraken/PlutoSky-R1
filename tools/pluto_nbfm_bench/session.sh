#!/bin/sh
# Temporary, RX-only conducted-test configuration, restored on normal/error exit.
set -eu
phy= adc=
for d in /sys/bus/iio/devices/iio:device*; do
    case "$(cat "$d/name" 2>/dev/null)" in
        ad9361-phy) phy=$d ;;
        cf-ad9361-lpc) adc=$d ;;
    esac
done
[ -n "$phy" ] && [ -n "$adc" ] || exit 1
[ "$(cat "$adc/buffer/enable")" = 0 ] || {
    echo 'Receiver occupied; no settings changed.' >&2; exit 1;
}
rate=$phy/in_voltage_sampling_frequency
lo=$phy/out_altvoltage0_RX_LO_frequency
bw=$phy/in_voltage_rf_bandwidth
gain_mode=$phy/in_voltage0_gain_control_mode
old_rate=$(cat "$rate")
old_lo=$(cat "$lo")
old_bw=$(cat "$bw")
old_gain_mode=$(cat "$gain_mode")
dir=$(mktemp -d /tmp/pluto-nbfm-session.XXXXXX)
printf 'rate=%s\nlo=%s\nbandwidth=%s\ngain_mode=%s\n' \
    "$old_rate" "$old_lo" "$old_bw" "$old_gain_mode" > "$dir/before.txt"
restore() {
    status=$?
    trap - EXIT HUP INT TERM
    # Called after the live runner has waited for its acquisition process.
    failed=0
    printf '%s\n' "$old_rate" > "$rate" || failed=1
    printf '%s\n' "$old_lo" > "$lo" || failed=1
    printf '%s\n' "$old_bw" > "$bw" || failed=1
    printf '%s\n' "$old_gain_mode" > "$gain_mode" || failed=1
    printf 'rate=%s\nlo=%s\nbandwidth=%s\ngain_mode=%s\nbuffer=%s\n' \
        "$(cat "$rate")" "$(cat "$lo")" "$(cat "$bw")" \
        "$(cat "$gain_mode")" "$(cat "$adc/buffer/enable")" > "$dir/after.txt"
    cat "$dir/after.txt"
    echo "Session evidence: $dir" >&2
    [ "$failed" = 0 ] || exit 1
    exit "$status"
}
trap restore EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP
printf '1000000\n' > "$rate"
printf '430150000\n' > "$lo"
printf '1000000\n' > "$bw"
printf 'fast_attack\n' > "$gain_mode"
[ "$(cat "$rate")" = 1000000 ] &&
[ "$(cat "$adc/in_voltage_sampling_frequency")" = 1000000 ] &&
[ "$(cat "$lo")" = 430150000 ] || {
    echo 'RX configuration readback mismatch' >&2; exit 1;
}
sh /tmp/plutosky-run-live-20261229.sh /tmp/plutosky-nbfm-bench-20261229 -50000 30000000
