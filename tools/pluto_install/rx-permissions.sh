#!/bin/sh
# Grant only RX settings/buffer access; no root shell, sudo or TX device access.
set -eu
test "$(id -u)" = 0
phy= adc=
for dev in /sys/bus/iio/devices/iio:device*; do
    case "$(cat "$dev/name" 2>/dev/null)" in
        ad9361-phy) phy=$dev ;;
        cf-ad9361-lpc) adc=$dev ;;
    esac
done
test -n "$phy" && test -n "$adc"
grant() {
    test -e "$1"
    chgrp plutorx "$1"
    chmod g+rw "$1"
}
for attr in in_voltage_sampling_frequency in_voltage_rf_bandwidth \
    in_voltage0_gain_control_mode in_voltage0_hardwaregain \
    in_voltage0_rf_port_select out_altvoltage0_RX_LO_frequency; do
    grant "$phy/$attr"
done
grant "$adc/in_voltage_sampling_frequency"
grant "$adc/buffer/enable"
grant "$adc/buffer/length"
for attr in "$adc"/scan_elements/*_en; do grant "$attr"; done
chown root:plutorx "/dev/$(basename "$adc")"
chmod 660 "/dev/$(basename "$adc")"

