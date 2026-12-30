# Persistent Pluto RX backend — first milestone

This process replaces the benchmark's external `iio_readdev`/FIFO arrangement
with an in-process local-IIO source, an acquisition thread, a bounded I/Q queue,
and the unchanged CaribouLite NBFM DSP. It remains alive while RX is stopped,
accepting local `start`, `stop`, `status`, and `quit` commands. It is an initial
backend implementation, not full CaribouLite feature parity.

The default profile remains **RX1, 1 MS/s, 430.150 MHz LO, 430.100 MHz
NBFM signal, 48 kHz mono S16 audio**. The `configure` command adds tunable
NBFM and mono WBFM reception. There is no transmitter code, local playback,
TCP listener or automatic boot service.
The subsequent [portable controller](../pluto_controller/README.md) adds SSH-framed
control/audio through optional `--stdio` mode, with playback on the desktop.

## Architecture and contracts

```text
Local IIO (65,536 pairs/refill) or paced IQ16 file
                  |
       acquisition / 10,000-pair framing
                  |
       bounded queue (32 blocks / 320 ms capacity)
                  |
    stateful +50 kHz translator -> CaribouLite NBFM DSP
                  |
       100 ms settling mute -> optional raw PCM file

Local controller -- Unix socket --> lifecycle owner and JSON status
```

The source boundary in `source.h` is intentionally narrow. The file adapter
exercises the same threads, queue, DSP, and control path without hardware.
It is a starting point for the shared device interface, not an already completed
CaribouLite device adapter.

### Queue and continuity

The capture thread never waits for space in a full application queue: it rejects
the newest block and increments both block and sample discard counters. Its
sample indices describe pairs **delivered to the application**, not hardware
timestamps. The consumer detects index gaps, resets DSP and oscillator state,
and mutes another 100 ms of output. This avoids silently joining noncontiguous
blocks. The queue drains on normal end-of-input; explicit stop cancels pending
work and reports cancelled queued blocks separately.

`hardware_lost_pairs` is explicitly **null**. No exact hardware lost-sample
counter is supplied by this adapter. Zero queue drops or observed application
gaps must not be presented as proof of hardware continuity under every load.

Read errors stop acquisition and are reported as faults. The application does
not conceal them by reusing old samples. Partial final frames are processed
using their actual counts. IIO descriptors determine storage interpretation;
the common sign-extended little-endian 16-bit layout uses a checked fast path,
and other 16-bit formats use libiio conversion. Builds currently target
little-endian Mac ARM64 and Linux ARMv7.

### Ownership and cleanup

At start, the IIO source refuses an already-enabled kernel buffer before any
configuration writes. Keep unrelated IIO clients stopped throughout the session;
the idle check is not a shared ownership protocol with SDR++ or other programs.

It saves RX sample rate, LO, RF bandwidth, gain mode, gain, RF port, kernel scan
mask, buffer length, and available watermark. It configures and verifies the
fixed RX profile, then creates the local buffer. Stop cancels a blocked refill,
joins both threads, releases the buffer, and restores saved settings. Manual
gain is restored when the original gain mode was manual; AGC gain is naturally
variable. Attribute restoration errors are reported. Abrupt power loss or
SIGKILL cannot run cleanup; the normal and SIGTERM paths are tested.

The socket must be in a directory owned by the backend user with mode `0700`.
Its mode is `0600`; peer UID checks are applied on Linux and macOS. Existing
socket paths are refused, not unlinked. Shutdown removes only the socket inode
created by this process. No network exposure or new authentication mechanism
is introduced in this milestone.

### Control protocol, version 1

Send one newline-terminated command per Unix stream connection. The server
returns a JSON line and closes the connection. Requests are bounded to 127
bytes with a one-second receive deadline. The executable itself can be used
as a client; client mode does not initialize IIO or touch the radio.

| Command | Behavior |
| --- | --- |
| `start` | Configure RX and start threads, or return the existing running status |
| `stop` | Cancel RX, join workers and restore settings; safe to repeat |
| `status` | Snapshot counters and lifecycle state |
| `quit` | Stop RX, clean up the socket, and exit |
| `configure HZ nbfm\|wbfm` | Validate a station; stop/configure/restart if already running |

`configure` accepts integer station frequencies from 70,000,000 to
5,999,750,000 Hz. Invalid commands do not change a running receiver. Successful
retuning joins the old workers and restores the original RX settings before
starting again; no source or DSP configuration changes while workers run.
Restoration or initialization failures leave a fault, not a running indicator.
Reconnect after a fault. Each start increments the framed audio epoch.

Both modes deliver 1 MS/s using a 4 MS/s PHY, FPGA decimation bypassed and
a software /4 decimator in the acquisition thread, with 1 MHz RF bandwidth
and fast-attack AGC. The 64-tap Q15 Blackman-windowed sinc in `decimator.h`
filters before downsampling (500 kHz cutoff; relative response approximately
-0.02 dB at 350 kHz and -53 dB at 650 kHz). Its int32 accumulator bound covers
any signed-16 input. DSP remains on its separate worker thread.

The PHY's cold-boot minimum with its FIR bypassed exceeds 1 MS/s. The board's
advertised FPGA /8 path reported 1 MS/s from an 8 MS/s PHY, but refill timing
delivered about 4 MS/s, overflowing the queue and repeatedly muting output.
Readback alone was insufficient validation. The final adapter measures the
post-decimation rate and faults if it exceeds 1 MS/s by over 15% after two
seconds. It saves/restores both PHY and FPGA sample rates and does not load
or enable RX/TX FIR filters. NBFM uses
the original +50 kHz translation, while WBFM uses +250 kHz and 50 µs
de-emphasis. The same CaribouLite DSP provides mono WBFM; stereo/RDS are not
implemented. The IIO adapter verifies the applied LO, PHY/ADC sample rate,
bandwidth, gain mode and RX port before starting capture.

LO verification allows at most **±2 Hz** of integer PLL/clock rounding;
92,850,000 Hz, for example, reads back as 92,849,998 Hz on the tested board.
Sample-rate and RF-bandwidth checks still require exact agreement. Numeric
readback errors name the setting and show requested and returned values.
Hardware status exposes `lo_readback_hz` and `lo_error_hz` while active
(null for idle/file replay); `lo_hz` remains the requested profile value.
The same bounded LO tolerance applies when verifying restoration.

To validate radio settings without starting capture or producing audio:

```sh
/tmp/plutosky-rx-backend-ui --check-config 92600000 wbfm
```

The probe requires an idle receiver, applies and verifies the configuration,
then restores saved settings without creating an IIO buffer. Its JSON result
includes requested/readback LO values, the error in Hz and restoration status.

Status adds `receiver_control_version: 1`, `mode`, `deemphasis_us`,
`phy_rate_hz`, `hardware_decimation`, `software_decimation` and
`settings_applied`. Frequency fields describe the selected profile;
`settings_applied` is true only while a hardware source is active, after
successful IIO readback. It is false for idle/file replay, where no live radio
readback is claimed. The [minimal desktop UI](../pluto_controller/README.md#minimal-receiver-ui)
requires this capability and refuses older fixed-profile binaries.

File replay defaults to 1 MS/s. `--input-rate 4000000` exercises the same
software decimator on generated 4 MS/s IQ, then paces its 1 MS/s output. The
native receiver integration check covers both input rates in both modes.

States are `idle`, `running`, `completed` (finite input drained), and `fault`.
After completion/fault the process remains available for status or a new start.
A new start resets session counters and truncates the explicitly selected PCM
output. Output must be a regular non-symlink file and must not alias IQ input.

Status includes queue current/maximum depth, received/processed pairs, PCM
samples, application drops, observed gaps/resets, muted samples, errors, cancelled
blocks, read duration, processing wall time and maximum, budget misses, reader
and DSP thread CPU times, and elapsed time. The selected frequency/rate fields
describe the RX/DSP profile; while idle, saved hardware settings have been restored
and may differ. The client prints JSON even on a reported backend fault, so
automation must inspect `state` and `error`, not just the client exit code.

Thread CPU times include work charged to those threads, not all system interrupt
processing or future audio/network work. Processing-budget counters cover
translation, DSP and startup muting; output-file I/O and an optional diagnostic
delay are outside that measured section. Queue counters reveal backpressure
caused by those excluded stages.

## Building

The sibling CaribouLite source checkout remains an explicit dependency; its
public DSP sources are compiled unchanged and not vendored here. Use
`--cariboulite PATH` to select it. Build manifests preserve compiler command,
source/header hashes, CaribouLite commit, linked archive hash and executable hash.

Native file-adapter build and real lifecycle/queue tests:

```sh
python3 tools/pluto_rx_backend/build.py --output local/pluto-rx-backend/backend-macos
python3 tools/pluto_rx_backend/check.py local/pluto-rx-backend/backend-macos \
  --report local/pluto-rx-backend/offline-checks.json
```

Tests require NumPy. They cover normal tone reception, startup silence, bounded
queue behavior under intentional overload, exact application discard accounting,
gap/reset reporting, repeated start/stop, signal shutdown, occupied socket refusal,
malformed input and input/output alias protection. The native build has no IIO
support and cannot open the radio.

The ARM build needs the official Zig 0.15.2 compiler and Analog Devices libiio
v0.26 sources under `local/toolchains/`, as recorded by their download manifests:

```sh
python3 tools/pluto_rx_backend/build.py --arm --output local/pluto-rx-backend/backend-armv7
```

It cross-compiles libiio as a private static **local-only** library with the
Analog Devices high-speed mmap/DMA API enabled. Unsupported drivers can fall
back through libiio; inspect the server log for `High-speed mode not enabled`.
The build never replaces the board's system libiio. Cross archiver wrappers and
an explicit target-aware repack avoid Apple's host ar/ranlib treating ELF objects
as Mach-O objects. No firmware, FPGA image, kernel or global libraries are changed.

## Running on Pluto

Copy the ARM binary into `/tmp` using the current board address. Example:

```sh
mkdir -m 700 /tmp/plutosky-rx-session
/tmp/plutosky-rx-backend-20261229 \
  --socket /tmp/plutosky-rx-session/control.sock \
  --pcm /tmp/plutosky-rx-session/audio.pcm
```

In a second console, use the same binary as controller:

```sh
/tmp/plutosky-rx-backend-20261229 --socket /tmp/plutosky-rx-session/control.sock --command start
/tmp/plutosky-rx-backend-20261229 --socket /tmp/plutosky-rx-session/control.sock --command status
/tmp/plutosky-rx-backend-20261229 --socket /tmp/plutosky-rx-session/control.sock --command stop
/tmp/plutosky-rx-backend-20261229 --socket /tmp/plutosky-rx-session/control.sock --command quit
```

Omit `--pcm` to discard audio while measuring processing. `--seconds N` limits
each start; omitted/zero means keep receiving until stopped. `--queue-blocks N`
selects 1–256 queue entries. `--diagnostic-delay-ms N` intentionally delays the
consumer to test overload and is not an ordinary operating setting.

`validate_live.sh`, run on the tested board, performs a finite live reception,
restart/stop and SIGTERM shutdown, comparing RX and buffer snapshots after each.
It preserves PCM, status timelines and logs in a private temporary directory.
Its sysfs snapshot paths correspond to this unit's current IIO numbering;
the backend itself discovers device identities by name.

## Validation evidence

Compact reports and build manifests are stored in `local/pluto-rx-backend/`;
executables, archives and raw audio remain ignored. See the project context for
the measured live results and remaining work. This version does not yet include
TX, the complete original command set, or mode/rate parity. The subsequent
portable-controller layer supplies SSH transport, desktop playback and audio
clock adaptation without changing the radio DSP.

### Measured results, 2026-12-29

- Native lifecycle, queue overload, input/output alias and malformed-input tests
  passed. In the forced-overload test all discarded pairs are accounted for;
  observed gaps cause resets and settling mute. Exact discard counts vary with
  scheduling and are not fixed test expectations.
- The final ARM executable replayed the known-good Pluto capture through the
  same queue and DSP path. It recovered a 600 Hz tone in every checked 100 ms
  window after settling, minimum tone-band fraction 99.45%, with zero clipped
  PCM samples and the first 100 ms silent.
- A first live build disabled the ADI high-speed API and logged `High-speed mode
  not enabled`. It used 62.26 capture-thread CPU seconds for 60 million delivered
  pairs and reached queue depth 25/32. The version did not record total elapsed
  time, so that value is not a literal elapsed CPU percentage. This build is
  superseded; its evidence remains archived.
- Enabling libiio's existing mmap/DMA path reduced capture-thread demand to
  approximately **5.1% of one core** at 1 MS/s. An intermediate run flagged
  cleanup because it attempted to write an unchanged buffer attribute; all
  observed values already matched. Cleanup now reads before writing and verifies
  the saved value, so unchanged non-writable attributes do not cause false faults.
- The corrected 60-second run delivered and processed 60 million pairs across
  6,000 blocks, queue maximum **7/32**, **zero application queue drops, gaps or
  read errors**, and elapsed **60.134 s**. DSP thread CPU was **25.633 s** and
  capture thread CPU **3.074 s**. One block exceeded its 10 ms processing budget
  (maximum **13.660 ms**); the queue absorbed the scheduling delay. This is not
  a hard real-time deadline guarantee.
- Repeated start/stop, SIGTERM shutdown, socket removal and byte-for-byte RX/
  buffer-settings restoration checks passed on the actual board. It was left
  stopped with its original settings, not installed as a boot service.
- The initial live recordings contained noise rather than a clear 600 Hz tone;
  they established lifecycle/queue behavior, not signal acceptance. After Jan
  confirmed the transmitter was enabled, **live signal acceptance passed** in
  a separate 30-second run with the same backend executable. Results follow.

### Confirmed-transmitter acceptance

The run in `plutosky-rx-validation.h9CK8K` received and processed **30 million
I/Q pairs** at 1 MS/s and produced **1,439,999 PCM samples**. Both the main run
and subsequent restart/stop/SIGTERM checks completed successfully. All saved RX,
scan-mask and buffer-setting snapshots matched after cleanup.

| Check | Result |
| --- | --- |
| Queue maximum | 7 of 32 blocks |
| Application drops / observed gaps / errors | 0 / 0 / 0 |
| Processing budget misses | 0 of 3,000 blocks |
| Maximum processing wall time | 5.289 ms per 10 ms block |
| DSP / acquisition thread CPU | 12.752 / 1.546 seconds |
| Elapsed time | 30.062 seconds |
| Tone after startup | 600 Hz in all 298 evaluated 100 ms windows |
| Minimum tone-band spectral fraction | 99.31% |
| PCM clipping | 0 samples |
| First 100 ms | Silent, as specified by startup mute |

Combined measured thread CPU is approximately 47.7% of one core per signal
second; this is not all-system CPU utilization. Exact hardware sample losses
remain unknown. The radio was left idle with its original settings. No changes
to the executable were needed between the noise and confirmed-tone runs.

Evidence directories:

- `plutosky-rx-validation.vYDg9R`: initial generic-read capture.
- `plutosky-rx-validation.vxJubq`: DMA capture with the cleanup false fault.
- `plutosky-rx-validation.b8VH4i`: corrected DMA lifecycle/restoration run.
- `plutosky-rx-validation.h9CK8K`: confirmed-transmitter live tone acceptance.
- `arm-replay.json`, `arm-replay-audio.json`: final ARM recorded-tone checks.

Use `analyze_audio.py INPUT.pcm --report REPORT.json` for the conducted 600 Hz
acceptance check. It requires the startup mute, no full-scale PCM samples, a
600 Hz peak and over 98% of the 100–5000 Hz power in the 590–610 Hz band in
every evaluated 100 ms window. This checks audio quality, not hardware timestamps.
