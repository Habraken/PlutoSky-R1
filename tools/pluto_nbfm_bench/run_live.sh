#!/bin/sh
# RX only. Refuses an occupied device or a rate not matching the DSP contract.
set -eu
bench=${1:-/tmp/plutosky-nbfm-bench-20261229}
offset=${2:--50000}
samples=${3:-30000000}
phy= adc=
for d in /sys/bus/iio/devices/iio:device*; do
    case "$(cat "$d/name" 2>/dev/null)" in
        ad9361-phy) phy=$d ;;
        cf-ad9361-lpc) adc=$d ;;
    esac
done
[ -n "$phy" ] && [ -n "$adc" ] || { echo 'IIO devices missing' >&2; exit 1; }
[ "$(cat "$adc/buffer/enable")" = 0 ] || {
    echo 'Radio already streaming. Stop the other client first.' >&2; exit 1;
}
[ "$(cat "$phy/in_voltage_sampling_frequency")" = 1000000 ] &&
[ "$(cat "$adc/in_voltage_sampling_frequency")" = 1000000 ] || {
    echo 'Configure and verify 1 MS/s before running; no settings changed.' >&2; exit 1;
}
[ -x "$bench" ] || { echo 'Benchmark executable missing' >&2; exit 1; }
command -v iio_readdev >/dev/null
dir=$(mktemp -d /tmp/pluto-nbfm-live.XXXXXX)
producer=
cleanup() {
    if [ -n "$producer" ]; then
        kill "$producer" 2>/dev/null || true
        wait "$producer" 2>/dev/null || true
    fi
    rm -f "$dir/iq.fifo"
    # Keep metrics/logs for diagnosis; never delete capture evidence on failure.
    echo "Live evidence: $dir" >&2
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
mkfifo "$dir/iq.fifo"
iio_readdev -u local: -T 5000 -b 65536 -s "$samples" \
    cf-ad9361-lpc voltage0 voltage1 > "$dir/iq.fifo" 2> "$dir/acquisition.log" &
producer=$!
consumer_status=0
"$bench" --input "$dir/iq.fifo" --rate 1000000 --offset "$offset" \
    --output "$dir/audio.pcm" > "$dir/metrics.json" || consumer_status=$?
producer_status=0
if [ "$consumer_status" != 0 ]; then kill "$producer" 2>/dev/null || true; fi
wait "$producer" || producer_status=$?
producer=
cat "$dir/acquisition.log" >&2
cat "$dir/metrics.json"
echo "Acquisition exit: $producer_status; DSP exit: $consumer_status" >&2
[ "$producer_status" = 0 ] && [ "$consumer_status" = 0 ]
