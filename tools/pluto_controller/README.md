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
audio adapter and command-line UI are separate components. A graphical UI and
standalone installers can be added around these interfaces later; they are not
provided in this milestone.

## Architecture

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
- The desktop buffer targets 150 ms, bounded to 500 ms by default. It re-primes
  after starvation, overflow, stream-epoch changes or detected sequence gaps.
- A continuous fractional resampler adjusts consumption within +/-1000 ppm
  using smoothed occupancy. It accommodates small independent radio/playback
  clock differences without periodic whole-frame drops in normal operation.
- The device callback performs no network or file I/O and does not wait on a
  busy buffer lock; it emits silence and counts a lock miss instead. This Python
  prototype is not a hard real-time callback implementation.
- Counters distinguish startup/re-prime silence, buffer resets, wire gaps,
  jitter underruns/overflows, discarded samples, and PortAudio device underruns.
  A reset for the first stream epoch is normal and is not reported as a wire gap.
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
[the backend notes](../pluto_rx_backend/README.md). Default remote executable:
`/tmp/plutosky-rx-backend-20261229`; override with `--backend POSIX_PATH`.
The controller's remote executable/file paths are POSIX paths even when the
desktop is Windows. No changes to the Pluto's startup configuration are made.
Other IIO clients must remain stopped.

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
