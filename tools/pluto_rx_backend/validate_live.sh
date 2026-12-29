#!/bin/sh
# Conducted RX acceptance. Leave all other IIO clients stopped throughout.
set -eu
bin=${1:-/tmp/plutosky-rx-backend-20261229}
dir=$(mktemp -d /tmp/plutosky-rx-validation.XXXXXX)
seconds=${2:-60}
sock=$dir/control.sock
pid=
snapshot() {
    for f in /sys/bus/iio/devices/iio:device0/in_voltage_sampling_frequency \
        /sys/bus/iio/devices/iio:device0/out_altvoltage0_RX_LO_frequency \
        /sys/bus/iio/devices/iio:device0/in_voltage_rf_bandwidth \
        /sys/bus/iio/devices/iio:device0/in_voltage0_gain_control_mode \
        /sys/bus/iio/devices/iio:device0/in_voltage0_rf_port_select \
        /sys/bus/iio/devices/iio:device3/buffer/enable \
        /sys/bus/iio/devices/iio:device3/buffer/length \
        /sys/bus/iio/devices/iio:device3/buffer/watermark \
        /sys/bus/iio/devices/iio:device3/scan_elements/*_en; do
        printf '%s=' "$f";cat "$f"
    done
}
cleanup() {
    status=$?
    trap - EXIT INT TERM HUP
    if [ -n "$pid" ]; then
        "$bin" --socket "$sock" --command quit >/dev/null 2>&1 || kill "$pid" 2>/dev/null || true
        wait "$pid" 2>/dev/null || true
    fi
    echo "RX validation evidence: $dir" >&2
    exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP
snapshot > "$dir/before.txt"
[ "$(cat /sys/bus/iio/devices/iio:device3/buffer/enable)" = 0 ] || {
    echo 'Radio already streaming; validation refused.' >&2;exit 1;
}
"$bin" --socket "$sock" --pcm "$dir/audio.pcm" --seconds "$seconds" > "$dir/server.log" 2>&1 &
pid=$!
attempt=0
while [ ! -S "$sock" ]; do
    kill -0 "$pid"
    attempt=$((attempt+1));[ "$attempt" -lt 50 ]
    sleep .1
done
"$bin" --socket "$sock" --command status > "$dir/idle.json"
"$bin" --socket "$sock" --command start > "$dir/start.json"
cat "$dir/start.json"
grep -q '"state":"running"' "$dir/start.json"
attempt=0
while :; do
    sleep 1
    "$bin" --socket "$sock" --command status > "$dir/latest.json"
    cat "$dir/latest.json" >> "$dir/timeline.jsonl"
    attempt=$((attempt+1));[ "$attempt" -lt "$((seconds+20))" ]
    if ! grep -q '"state":"running"' "$dir/latest.json"; then break;fi
done
cp "$dir/latest.json" "$dir/completed.json"
cat "$dir/completed.json"
grep -q '"state":"completed"' "$dir/completed.json"
grep -q '"errors":0' "$dir/completed.json"
snapshot > "$dir/after-completed.txt"
cmp "$dir/before.txt" "$dir/after-completed.txt"
# Keep the full-run audio before a restart opens the configured output again.
mv "$dir/audio.pcm" "$dir/full-run.pcm"
"$bin" --socket "$sock" --command start > "$dir/restart.json"
grep -q '"state":"running"' "$dir/restart.json"
sleep 1
"$bin" --socket "$sock" --command stop > "$dir/stopped.json"
grep -q '"state":"idle"' "$dir/stopped.json"
snapshot > "$dir/after-stop.txt"
cmp "$dir/before.txt" "$dir/after-stop.txt"
"$bin" --socket "$sock" --command start > "$dir/signal-start.json"
grep -q '"state":"running"' "$dir/signal-start.json"
sleep 1
kill -TERM "$pid"
wait "$pid"
pid=
[ ! -e "$sock" ]
snapshot > "$dir/after-signal.txt"
cmp "$dir/before.txt" "$dir/after-signal.txt"
echo 'Completed live RX, restart, stop, signal shutdown and restoration checks.'
