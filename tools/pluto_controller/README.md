# Portable remote controller and playback

**Requirement:** the controller must be deployable on **macOS, Windows and
Linux**. The radio backend remains hardware-specific Linux software. Do not
make the controller depend on local IIO, ALSA, Unix sockets, or a particular
desktop's device names.

**Apple hardware requirement:** macOS deployment must support both Intel
(x86_64) and Apple Silicon (arm64) Macs. Controller code, dependencies and any
future installers must support both architectures. Do not depend on an
Apple-Silicon-only feature or require Rosetta to run on Apple Silicon.

This first CLI implementation uses Python 3, NumPy, OpenSSH and the
[`sounddevice`/PortAudio audio adapter](https://python-sounddevice.readthedocs.io/en/latest/).
Sounddevice supports all three platforms. The transport/framing, jitter buffer,
audio adapter and user interfaces are separate components. The minimal local
browser UI adds station tuning and NBFM/WBFM selection. Standalone installers
remain future work.

## Architecture

The browser UI supports PlutoSky and the
[CaribouLite HiF receiver adapter](../cariboulite_rx_backend/README.md).
Select a saved connection while stopped to switch its radio family, SSH
destination and backend path together. Add/edit IP-based targets with New/Save
connection. Check connection identifies the currently attached board without
starting reception. Profiles do not bind CaribouLite boards to particular Pis.
See the [shared contract and inventory](../../docs/shared-controller-contract.md).
`--radio cariboulite`
prefills the CaribouLite backend path; `--backend` overrides either default.
Use `--ssh-config PATH` for per-host SSH keys and pinned identities when switching
between radios. CaribouLite TX and full feature parity are not implemented here.

After Check connection (or Start), compatible backends expose **NBFM noise
squelch**. Select On/Off and Apply squelch while receiving; updates do not retune
or restart the stream. Advanced opening/closing RMS thresholds use 0.001 steps;
lower values require quieter signals, and open must remain below close. Applied
gate status and noise measurements come from the backend. WBFM bypasses this
feature, and older backends without its capability keep working with the control
hidden. Squelch defaults off; it is not stored in connection profiles.

```text
Pluto: local IIO -> bounded IQ queue -> CaribouLite NBFM DSP
                                      |
                          bounded framed-output queue
                                      |
                     SSH stdin/stdout: commands + status + S16 audio
                                      |
Desktop: framing receiver -> bounded adaptive jitter buffer -> PortAudio
```

The SSH client launches the backend with `--stdio`, without a pseudo-terminal.
It uses normal SSH host verification and authentication and stores no password.
There is no new TCP listener, unauthenticated control service, or new encryption
implementation. SSH is the first transport adapter, not a requirement that every
future UI use a terminal. The native backend's existing Unix-socket interface
continues to work for local use.

The controller starts RX, prints status about every two seconds, plays received
audio and stops RX when its duration expires or Ctrl-C is pressed. A source fault
or unexpected disconnect ends the session. A finite recorded input also ends
playback on the backend's completion notification. Completion/stop discards
remaining queued playback audio rather than playing a stale tail after exit.

### Buffering and clocks

- Wire audio is 48 kHz mono signed16 little endian: 768 kbit/s before framing
  and SSH overhead. Raw RF I/Q is not transmitted.
- The desktop buffer starts with a 150 ms target and a 500 ms capacity. After
  an underrun it raises the target by 50 ms, up to 300 ms for the default
  configuration. This learned cushion lasts for the session, trading some
  additional latency for tolerance of later delivery/scheduling stalls.
- An underrun plays the usable portion of the callback instead of discarding
  it, fades to silence and re-primes without throwing away the remaining
  interpolation sample. Playback fades in over 5 ms after priming. This cannot
  eliminate pauses when audio is unavailable. Overflow, stream-epoch changes
  and sequence gaps still clear stale/noncontiguous audio.
- A continuous fractional resampler adjusts consumption within +/-1000 ppm
  using smoothed occupancy. It accommodates small independent radio/playback
  clock differences without periodic whole-frame drops in normal operation.
- The device callback performs no network or file I/O and does not wait on a
  busy buffer lock; it emits silence and counts a lock miss instead. This Python
  prototype is not a hard real-time callback implementation.
- Counters distinguish startup/re-prime silence, buffer resets, wire gaps,
  jitter underruns/overflows, discarded samples, and PortAudio device underruns.
  A reset for the first stream epoch is normal and is not reported as a wire gap.
- The UI displays the current buffer target. Diagnostics include the last
  underrun's packet age, callback interval, missing/available audio duration,
  and target before recovery, plus maximum packet/callback intervals. These
  are scheduling observations, not proof of which subsystem caused a stall.
- `buffered_ms` is current audio occupancy, **not measured end-to-end latency**.
  PortAudio's reported device latency is separate. There is no synchronized
  hardware timestamp measurement of capture-to-speaker latency yet.

The backend's framed writer has its own bounded queue. It rejects new audio
messages when its audio allowance fills, reserves slots for control messages,
and reports `audio_transport_drops`. Audio sequence indices expose those gaps
to the receiver. An output write that cannot progress within two seconds ends
the connection. EOF, SIGHUP, SIGTERM and detected output failure stop RX and
restore saved configuration. Normal shutdown sends `stop` and `quit` first.

## Install and run

Prerequisites on each desktop: Python (tested locally with 3.14; CI targets
3.12), an OpenSSH client available as `ssh`, and an audio output supporting
48 kHz mono through PortAudio. Device availability and names vary by system.

macOS / Linux, from the repository root:

```sh
python3 -m venv local/pluto-controller/venv
local/pluto-controller/venv/bin/python -m pip install -r tools/pluto_controller/requirements.txt
local/pluto-controller/venv/bin/python tools/pluto_controller/controller.py --list-devices
local/pluto-controller/venv/bin/python tools/pluto_controller/controller.py \
  --host root@PLUTO_IP --seconds 60
```

Windows PowerShell, from the repository root:

```powershell
py -3 -m venv local/pluto-controller/venv
local/pluto-controller/venv/Scripts/python.exe -m pip install -r tools/pluto_controller/requirements.txt
local/pluto-controller/venv/Scripts/python.exe tools/pluto_controller/controller.py --list-devices
local/pluto-controller/venv/Scripts/python.exe tools/pluto_controller/controller.py --host root@PLUTO_IP --seconds 60
```

The sounddevice pip package supplies PortAudio on macOS and Windows. Linux
normally needs the distribution's PortAudio runtime package, for example
`libportaudio2` on Debian/Ubuntu. See the
[upstream installation instructions](https://python-sounddevice.readthedocs.io/en/latest/installation.html).
Windows needs its OpenSSH Client feature if `ssh` is not already available.

Build and copy the matching backend to the Pluto as described in
[the backend notes](../pluto_rx_backend/README.md). The default remote executable
is `/run/plutosky/backend`, restored at boot by the
[persistent non-root deployment](../pluto_install/README.md). Connect as the
`radio` account, normally at `radio@plutosky.local`. For temporary development
copies, override the executable with `--backend POSIX_PATH`.
The controller's remote executable/file paths are POSIX paths even when the
desktop is Windows. The controller itself makes no changes to Pluto startup;
the separate persistent installer provides the boot hook.
Other IIO clients must remain stopped.

## Minimal receiver UI

Run the controller on the computer whose speakers you want to use. The browser
is the control panel; audio plays through the Python/PortAudio process on that
same computer. No Tk, browser audio permission or additional UI package is
required. The local web server binds only to `127.0.0.1`, on a randomly selected
port, and uses a private per-launch access link. Do not expose it on the LAN.

For everyday use, follow the [persistent installation](../pluto_install/README.md)
and launch with `--host radio@plutosky.local`. The receiver does not start on
boot; it remains idle until commanded. For a temporary development copy,
build the updated Pluto binary on the development Mac and copy it to a new
path alongside the installed backend:

```sh
python3 tools/pluto_rx_backend/build.py --arm --output local/pluto-rx-backend/backend-ui-arm
scp -O local/pluto-rx-backend/backend-ui-arm root@PLUTO_IP:/tmp/plutosky-rx-backend-ui
ssh root@PLUTO_IP chmod 755 /tmp/plutosky-rx-backend-ui
```

The build requires the existing local CaribouLite checkout and verified ARM
toolchain; see the backend notes. `/tmp` deployment is temporary and is lost on
Pluto reboot. Establish and accept the SSH host key in your terminal first;
the UI uses `BatchMode=yes`, so SSH key authentication must already work.
When using the temporary copy above, pass `--backend /tmp/plutosky-rx-backend-ui`;
the default points to the persistent installation's runtime executable.

Launch on macOS/Linux using the environment installed above:

```sh
local/pluto-controller/venv/bin/python tools/pluto_controller/ui.py --host root@PLUTO_IP
```

On Windows PowerShell:

```powershell
local/pluto-controller/venv/Scripts/python.exe tools/pluto_controller/ui.py --host root@PLUTO_IP
```

The command opens your browser and also prints the private URL. Use that link
if the browser does not open; `--no-browser` suppresses automatic opening.
The destination and backend path can be edited before starting reception.
For a stereo output that opens successfully but does not play mono reliably,
or a VM struggling with low device latency, test `--audio-profile buffered-stereo`.
This explicitly opens two channels, duplicates the mono receiver audio into
both, and requests high device latency with host-selected callback sizes.
It does not decode stereo broadcasts. The default `auto` negotiation remains
unchanged. Compare Device underruns and Buffer overflows as well as Playback
underruns; a populated application buffer does not exclude device starvation.
For a dedicated key or a separately verified host-key file, repeat
`--ssh-option`, for example `--ssh-option IdentityFile=PATH` and
`--ssh-option UserKnownHostsFile=PATH`. These settings are passed as separate
OpenSSH arguments and are not shell commands.

1. Select the local audio output, click the frequency field and type a value
   in MHz (for example `145.500000`), then choose NBFM or
   WBFM mono. Frequencies from 70 to 5999.75 MHz are accepted by the controller;
   the radio must also accept the requested frequency.
2. Click **Start reception**. The station readout shows the active settings
   only after radio configuration/readback and DSP startup succeed.
3. Edit the frequency or mode and click **Apply station** (or press Enter in
   the frequency field). Retuning briefly stops reception, restores the previous
   hardware baseline, configures the new station and restarts with a new audio
   epoch. Playback discards buffered audio from the old epoch.
4. Volume and mute change desktop playback without retuning. Output device
   selection is available while stopped.
5. Click **Stop** before closing the page. Closing a tab leaves reception
   running; Ctrl+C in the controller terminal exits and attempts RX restoration.
   The UI reports an error if graceful cleanup cannot be confirmed.

WBFM is **mono with 50 µs de-emphasis**; stereo, RDS, squelch, station scanning,
presets and manual RF gain controls are not included. RX delivers 1 MS/s to
the DSP using a 4 MS/s PHY, FPGA decimation bypassed and a software /4
anti-alias filter in the acquisition thread, with 1 MHz analog bandwidth and
fast-attack AGC. The board's advertised FPGA /8 readback did not match observed
stream timing, so it is not used. Neither AD9361 FIR bank is loaded or enabled
by this path. The LO is 50 kHz above the requested
NBFM station or 250 kHz above the requested WBFM station; the DSP translates the
station to baseband before demodulation. No transmit controls are provided.

The radio's LO readback may round by up to 2 Hz; that small bounded difference
is accepted and visible as `lo_error_hz` in Diagnostics. Larger LO discrepancies
and any sample-rate/bandwidth mismatch still fail configuration.

Health indicators show audio buffer occupancy, I/Q queue drops, audio transport drops and
playback underruns. Diagnostics include the underlying receiver counters;
buffer occupancy is not an end-to-end latency measurement. Generated test
signals validate both decoders and the UI controls, not reception of real
stations, RF selectivity or live WBFM performance on Pluto. Those acceptance
checks remain separate, as do Intel Mac and other desktop audio-device checks.

`--device NAME_OR_INDEX` and `--volume 0.14` set initial UI audio choices.
Names are useful for a local launcher because numeric device indices can
change when outputs such as AirPlay/Apple TV appear or disappear.
`--frequency-mhz 92.6 --mode wbfm` pre-fills station controls without starting RX.

The UI opens the selected desktop audio output before starting RX. If
PortAudio rejects the normal mono/480-frame output stream, it makes bounded
retries with a host-selected block size and higher requested latency, then
two output channels when supported. Two-channel output duplicates mono audio
in both channels; it does not add stereo FM decoding. Failed streams are
closed before retrying. Diagnostics show the selected format, output latency
and previous opening errors. This follows the library's support for
[host-selected callback sizes](https://python-sounddevice.readthedocs.io/en/latest/api/streams.html).

If a Bluetooth output was connected/reconnected after the controller launched,
restart the stopped controller to refresh its PortAudio device snapshot if
retrying still fails. A successful silent output-opening check establishes
format negotiation only, not audible reception through the headphones.

For development without RF/audio hardware:

```sh
python3 tools/pluto_controller/check_receiver.py local/pluto-rx-backend/backend-ui-macos
```

Build the native file-input backend first using `build.py --output` without
`--arm`. This integration check generates NBFM and WBFM test tones, exercises
the actual backend and local HTTP API, and uses a discard sink.

Useful options:

| Option | Meaning |
| --- | --- |
| `--device NAME_OR_INDEX` | Select a device from this desktop's enumeration |
| `--volume 0.4` | Linear playback volume, range 0–1, default 0.4 |
| `--target-ms 150` | Initial target buffering; must be below the 500 ms bound |
| `--report FILE.json` | Save backend and playback counters |
| `--record FILE.pcm` | Save received S16LE audio before playback resampling |
| `--discard` | Use a paced sink instead of a device; this does not validate sound output |
| `--remote-input POSIX_PATH` | Replay a regular I/Q file on the SSH host, without radio access |
| `--local-backend PATH --input FILE` | Native backend/file integration test |
| `--ssh PATH` / `--ssh-option SETTING` | Select the SSH client or pass explicit SSH settings |

No device index is universal. The initial Mac test selected the enumerated
MacBook Pro Speakers, not a fixed device choice for other platforms. Temporary
SSH connection multiplexing was used during local validation; it is optional
and not assumed available on Windows.

## Protocol, PSR1

Commands are bounded newline-terminated `start`, `stop`, `status`, `quit` on
SSH stdin. Stdout contains binary frames; logs use stderr exclusively. Do not
allocate a pseudo-terminal or mix text/log output into stdout.

Every frame has a 24-byte header in network byte order (`!4sBBHIQI`):

| Field | Bytes | Meaning |
| --- | --- | --- |
| Magic | 4 | ASCII `PSR1` |
| Type | 1 | 1=audio, 2=JSON status |
| Flags | 1 | Bit 0 marks a DSP discontinuity; other bits rejected |
| Reserved | 2 | Must be zero |
| Payload length | 4 | At most 4096 bytes; audio at most 1024 and even |
| Sequence | 8 | Audio sample index or monotonically increasing control reply index |
| Epoch | 4 | Increments on each successful RX start |

Audio payload is S16LE mono at 48 kHz. Status is a UTF-8 JSON object. Status
sequence zero is an asynchronous completion/fault notification, not a command
reply. Audio sample indices advance even when output messages are discarded.
The protocol is independent of host C struct layout and handles fragmented
reads. It carries no exact hardware timestamps or hardware loss counters.

## Tests and validation boundaries

```sh
python3 -m unittest discover -s tools/pluto_controller -p 'test_*.py'
python3 tools/pluto_controller/check_stdio.py local/pluto-rx-backend/backend-macos \
  --report local/pluto-controller/stdio-checks.json
```

The shared squelch contract also has a generated-signal test, with no speakers
or live RF:

```sh
python3 tools/pluto_rx_backend/build.py --output local/pluto-rx-backend/backend-squelch-native
python3 tools/pluto_controller/check_squelch.py local/pluto-rx-backend/backend-squelch-native
```

It verifies noisy/quiet gating and bypass PCM, applied settings, rejected malformed
requests, continuous framing, unchanged stream epoch and WBFM rejection. The
HTTP suite in `check_receiver.py` also exercises live squelch actions when
the tested backend advertises the feature.

Portable-core tests need NumPy only. They exercise fragmented/bounded framing,
buffer limits, starvation, bursts, and simulated +/-300 ppm clock differences.
The GitHub workflow `controller-portability.yml` runs them on Intel macOS
(`macos-15-intel`), Apple Silicon macOS (`macos-15`), Windows and Linux.
Both Mac checks must pass to establish portable-core coverage across Apple
hardware. A hosted job that never receives a runner leaves that architecture
unverified; it is not a test pass. A CI pass is **not** audio-device or
SSH-deployment validation. End-to-end playback acceptance must also be
recorded separately for Intel and Apple Silicon Macs.

The backend integration test needs a native Mac/Linux backend. It verifies
stream start/stop/restart, stdin disconnect and bounded blocked-output shutdown.
It is separate from the desktop-portability tests.

Measured locally on 2026-12-29:

- A 60-second live Pluto-to-Mac SSH/PortAudio run played through MacBook Pro
  Speakers with zero wire gaps, transport drops, jitter underruns/overflows,
  buffer lock misses or PortAudio underruns. Graceful RX stop succeeded.
- That live RF input was not a steady tone throughout. Its saved PCM fails the
  600 Hz RF acceptance check; this is retained separately from the successful
  transport/playback counters. Do not claim a new clean live RF-tone acceptance
  from this run.
- Replaying the verified Pluto I/Q capture remotely through the same SSH and
  Mac playback path passed: 600 Hz, minimum tone-band power fraction 99.45%,
  no PCM clipping, no wire gaps or playback underruns.
- Abruptly terminating the SSH controller restored the live RX baseline in
  the disconnect test; matching settings were observed after about 0.56 s.
- The pre-existing Unix-socket backend regression suite and new stdio tests
  passed. The blocked-output test shut down in about 2.74 s, including time to
  fill the pipe and trigger the write deadline.
- User acceptance subsequently confirmed Windows and Ubuntu VM audio playback,
  as recorded below. Native packaging remains future work.

Reports are under `local/pluto-controller/`. Binaries, virtual environments,
raw audio and recordings remain local and ignored.

Subsequent user acceptance on 2026-12-29 confirmed successful live CaribouLite
test-tone reception and demodulation with the controller running on the MacBook.
This establishes macOS end-to-end live-tone acceptance. The user report is
recorded in `local/pluto-controller/user-acceptance.json`; it supplies no new
instrumented performance counters and is separate from the earlier runs above.

The user subsequently confirmed successful live NBFM reception and playback of
the CaribouLite 600 Hz tone in a Windows VM on the MacBook (2026-12-29). This
establishes Windows VM end-to-end acceptance, without additional measured
performance counters or a physical Windows PC test. The result is recorded in
the same user-acceptance report.

Ubuntu UTM VM reception and playback was also confirmed by the user on
2026-12-29, using ALSA default output (device 8) after raising muted speaker
volume. This completes user-verified live-tone reception on macOS, Windows VM
and Ubuntu VM. No new performance counters or physical Windows/Linux PC tests
were supplied. During Ubuntu setup, a temporary `enp0s1` MTU of 1400 resolved
PyPI HTTPS stalls; persistence was not configured.

RX hardware gain is available when the backend advertises the versioned gain
capability. Start reception in Automatic mode, then choose Manual, enter a value
within the displayed range/step, and Apply gain. The UI shows verified readback;
editing a value does not apply it. New sessions start automatic. A manual setting
is retained on a live retune and revalidated for that station; if it is unsupported,
restart reception to return to automatic. Bandwidth selection is deferred.

Receiver frontend profiles coordinate acquisition rate and filtering. Check the
connection to reveal supported profiles, select one under Receiver frontend, and
use Start reception or Apply station. Wide baseline is the existing 1-MS/s DSP
configuration; NBFM narrow frontend uses 500 kS/s and 200-kHz analog bandwidth;
WBFM frontend uses 1 MS/s and 800-kHz analog bandwidth. Options depend on mode.
Changing a profile restarts capture and resets counters. The UI displays hardware
I/Q rate, DSP rate, full analog bandwidth and one-sided nominal digital cutoff.
These are frontend settings; the demodulator's channel filter is unchanged.
Pluto keeps its 4-MS/s hardware setting and decimates in software. Profile IDs
are not saved in connection profiles. Actual RF selectivity comparison remains
future measurement work.

Additional frontend checks:
```sh
python -m unittest discover -s tools/pluto_controller -p 'test_*.py'
python tools/pluto_controller/check_frontend.py /path/to/native-backend
node tools/pluto_controller/check_ui.mjs
```
The JavaScript check uses a DOM model, not a rendered browser. The C
`tools/pluto_rx_backend/check_frontend_filter.c` check needs both the backend and
CaribouLite SDK source include paths and `-lm`.

Advanced frontend expands the presets into sample-rate, analog-bandwidth and
nominal digital-cutoff selectors. Editing a selector chooses Custom. Choices
update with receive mode and sample rate; only backend-advertised combinations
can be applied. Use **Apply station & frontend** (or Start when stopped) to apply
the entire selection. The verified line continues to show the running settings
while edits are pending. Presets remain available, and older preset-only backends
continue working without the Advanced section.

At present NBFM supports 500 kS/s or 1 MS/s, with finer analog/digital options specific
to the radio family. WBFM retains 1 MS/s and wider filtering. Pluto's 4 MS/s hardware
rate stays managed by the backend. Neither arbitrary clock rates nor narrower
WBFM settings are exposed. These frontend settings leave the FM demodulator and
audio processing unchanged. The slight Pi4f distortion investigation is parked;
this feature is not presented as a remedy for it.

`check_advanced_frontend.py NATIVE_BACKEND` exercises every Pluto digital-cutoff
choice using generated 1-kHz FM input at 4 MS/s and checks malformed combinations.

RSSI appears under Receiver health when the backend advertises the measurement.
Pluto shows the driver's relative dB word; CaribouLite shows nominal modem-input
dBm. Both are explicitly uncalibrated. Values are read during active reception;
missing, stale, idle or disconnected readings clear to a dash. File replay and
legacy backends hide the field. This adds a numeric readout only and changes no
radio or squelch settings. Backend reply age is not an internal hardware RSSI
measurement timestamp.

`check_rssi.py NATIVE_BACKEND` verifies file replay never invents an RSSI value.

Pluto now offers validated 3 MS/s and 4 MS/s Hardware I/Q output rates under Advanced
frontend. Presets retain 4 MS/s. DSP input remains 500 kS/s or 1 MS/s as allowed by mode;
selecting a hardware rate does not change it. Apply station & frontend verifies
and restarts the complete configuration. 3 MS/s reduces internal I/Q traffic 25%;
short hardware benchmarks showed about 11% less acquisition-thread CPU, with
similar demodulation load. This is not a promise of 25% lower total CPU use.

Clock & filter chain details show driver-reported RX/TX stages, FIR bypass state,
acquisition rate and software decimation. CaribouLite shows documented fixed ADC/
first-stage rates and SDK-verified I/Q output. Its hardware sample rate still
follows the DSP-rate selector. The new milestone leaves the programmable AD9361
FIR disabled; native 1 MS/s hardware output remains future work.
