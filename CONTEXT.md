# PlutoSky-R1 project context

Updated: 2026-12-29

This file records project-specific findings and working guidance. Read it when
resuming work on this board. Observations apply to the tested unit and firmware;
they are not guarantees for every PlutoSky revision.

## Repository workflow

GitHub is the source of truth for this project's versioned source, documentation
and compact evidence: <https://github.com/Habraken/PlutoSky-R1> (public fork).
The local `origin` remote points there; `upstream` points to
<https://github.com/OpenSourceSDRLab/PlutoSky-R1>. The default push remote is
`origin`, and local `main` should track `origin/main`. Preserve vendor provenance
and integrate upstream changes deliberately; do not force-push to replace history.

Keep code changes and project context committed and synchronized with the fork
when authorized. Large captures, card backups, binaries and downloaded toolchains
remain local under the ignore rules; GitHub does not back up those files. Vendor
release downloads stay explicitly linked to upstream because forking the Git
repository does not copy its release assets.

## Application objective

**Controller portability is a requirement:** Jan explicitly requires deployment
on macOS, Windows and Linux. Keep hardware/Linux dependencies in the backend,
and separate the controller's transport, buffering, audio adapter and UI. Do not
describe macOS-only hardware tests as validation on all three platforms.

Jan clarified on 2026-12-29 that SDR++ is not the ultimate application. The goal
is to reuse the existing CaribouLite project's functionality on PlutoSky, with
the possibility of separating components over Ethernet. Prioritize shared DSP,
control/lifecycle behavior, and hardware/transport interfaces over further
SDR++-specific optimization. The initial source assessment and staged proposal
are in [the CaribouLite reuse plan](docs/cariboulite-reuse-plan.md).

Subsequent preference: Jan favors the Controller ↔ Backend split, keeping DSP
near the radio and carrying control/status/audio over Ethernet. Whether the
complete backend fits on Pluto's own CPU remains to be measured; the initial
local NBFM path passed the benchmark below. The prior CaribouLite
baseline used a Pi Zero **2 W** (four Cortex-A53 cores at 1 GHz), whereas the
Zynq-7020 has two 32-bit Cortex-A9 cores. Its actual running CPU clock has not
yet been read back. `armv7l` denotes an architecture, not an
ARM7 processor. Do not equate the Pi result with proof of Pluto CPU headroom.

CPU readback on 2026-12-29 confirmed online CPUs `0-1`, CPU implementer `0x41`,
part `0xc09` (Cortex-A9), and `neon`, `vfpv3`, `vfpd32` features on both cores.
Each reports BogoMIPS 333.33; this is not a CPU clock or application benchmark.
`/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_cur_freq` is absent, so that
interface cannot establish the running frequency. NEON availability permits
targeted optimization but does not prove that the reused DSP currently uses it.

## First CaribouLite DSP benchmark on Pluto (2026-12-29)

Implemented [the receive-only benchmark](tools/pluto_nbfm_bench/README.md) using
unchanged DSP sources from the sibling CaribouLite checkout via its public API.
The harness adds an independent stateful frequency translator, raw IQ16 file or
stdin input, optional 48 kHz mono S16 output, and JSON processing-time metrics.
It does not link CaribouLite hardware code or reconfigure the radio.

Mac acceptance checks passed: synthetic FM, verified Pluto capture, byte-identical
PCM with 10,000- versus 997-pair chunks, and invalid input/rate rejection.
A static ARMv7 Cortex-A9 executable was built with checksum-verified Zig 0.15.2
and successfully deployed to `/tmp/plutosky-nbfm-bench-20261229` on the board at
the then-current address `169.254.8.25`. No firmware or system libraries changed.

Actual Pluto replay of 30 seconds represented by the one-second capture repeated
30 times used 42.449% of one core for translation plus NBFM DSP. Across 3,000
10 ms blocks: mean 4.239 ms, p99 4.355 ms, max 4.548 ms; zero budget misses.
Mixer and DSP each accounted for about half the processing wall time.
A separate short run measured 48.284% of one core and max 5.832 ms. ARM-produced
PCM recovered 600.014 Hz with approximately 99.48% of 100–5000 Hz spectral power
within 590–610 Hz after settling. These are replay CPU measurements, not live
whole-system performance or endurance claims.

Jan subsequently confirmed SDR++ was stopped and enabled a CaribouLite NBFM
tone at 430.100 MHz, -12 dBm through a nominal 70 dB link. A 30-second local
live run then passed: 30 million IQ pairs, acquisition/DSP exit statuses both
0, 42.303% of one core for translation plus DSP, p99 4.382 ms and max 5.172 ms
per 10 ms block, zero processing-budget misses. All 298 checked 100 ms audio
windows after settling contained a 600 Hz tone, with minimum tone-band power
fraction 99.31%. There was a brief startup transient: 18 clipped PCM samples
within the first millisecond, no clipping after 100 ms. Future playback must
define startup mute/settling behavior. These metrics exclude the separate
acquisition process and kernel CPU; they are not whole-system CPU usage or an
exact hardware continuity guarantee.

`run_live.sh` and `session.sh` were deployed temporarily to /tmp. They use local
iio_readdev through a private FIFO, verify idle/rate, preserve PCM/metrics/logs,
and check both statuses. Saved RX settings were restored and read back:
1.5 MS/s, 430.150 MHz LO, 1.5 MHz bandwidth, fast_attack AGC, buffer disabled.
No raw IQ crossed Ethernet during acquisition. Queue occupancy, exact hardware
sample loss, long live endurance and remote audio remain unimplemented/unvalidated.
Build manifests and results are in `local/pluto-nbfm-bench/`.

## Persistent receive backend (2026-12-29)

The next milestone is implemented in [tools/pluto_rx_backend](tools/pluto_rx_backend/README.md):
one persistent process with direct local libiio capture, separate acquisition
and DSP threads, a bounded 32-block queue, unchanged CaribouLite NBFM DSP,
100 ms settling mute, and `start`/`stop`/`status`/`quit` over a private Unix socket.
It is RX-only and currently fixed to 1 MS/s, 430.150 MHz LO and a 430.100 MHz
NBFM signal. There is no local playback, TX, full mode/rate parity or automatic
boot installation. The subsequent portable controller below supplies SSH
control/audio and desktop playback.

The ARM build statically links a private local-only libiio v0.26 with the ADI
high-speed mmap/DMA API enabled. Disabling that API in the first test made
capture expensive; enabling it reduced capture CPU to roughly 5.1% of one core.
No installed libraries, firmware or FPGA image were replaced.

Offline lifecycle/overload/malformed-input tests passed. The final ARM queue/DSP
path recovered the 600 Hz tone from the verified recorded capture, with startup
silence and no clipping. The corrected DMA live run processed 60 million pairs
in 60.134 s, with queue max 7/32 and no application drops, observed gaps or read
errors. Capture/DSP thread CPU times were 3.074 / 25.633 s. One of 6,000 blocks
exceeded its 10 ms processing budget (max 13.660 ms), absorbed by the queue.
Restart, stop, SIGTERM cleanup, socket removal, and saved RX/scan-mask/buffer-
attribute restoration comparisons passed; the device was left stopped.

**Live tone acceptance subsequently passed.** Jan confirmed that the CaribouLite
was transmitting, then the unchanged backend completed a 30-second live run:
30 million received/processed pairs, zero application drops, observed gaps,
read errors or processing-budget misses. Queue max was 7/32 and maximum
processing time 5.289 ms per 10 ms block. Capture/DSP thread CPU times were
1.546 / 12.752 s (about 47.7% of one core combined per signal second).
All 298 evaluated 100 ms windows after startup showed a 600 Hz tone; minimum
tone-band power fraction was 99.31%, startup mute was silent and no clipping
was found. Completion, restart/stop and SIGTERM restoration snapshots all
matched the baseline; the radio was left stopped. Evidence is under
`local/pluto-rx-backend/plutosky-rx-validation.h9CK8K/`. Earlier noise recordings
are retained as historical evidence, not an outstanding tone failure.

Queue indices count application-delivered pairs. They detect application queue
discards, not exact hardware losses; `hardware_lost_pairs` is null. A full queue
rejects the newest frame and counts discarded pairs; the DSP resets and mutes
after a detected gap. Stop cancellation is counted separately. Thread CPU
figures do not include every interrupt or future audio/network work.

Runtime builds, reports and raw PCM are under `local/pluto-rx-backend/`; compact
JSON/snapshot/log evidence is versioned, binaries and audio remain local. The
temporary device binary is `/tmp/plutosky-rx-backend-20261229`. Intermediate
performance/cleanup failures are retained and labeled in the backend README.

## Portable remote control/audio milestone (2026-12-29)

[tools/pluto_controller](tools/pluto_controller/README.md) implements a portable
Python CLI with NumPy buffering and sounddevice/PortAudio playback. It launches
the Linux backend's new `--stdio` mode over standard OpenSSH without a PTY.
Commands, JSON status and bounded PSR1-framed S16LE audio share stdin/stdout;
logs remain on stderr. No new TCP listener or authentication scheme was added.
The local Unix-socket interface still works, but the desktop never needs it.

The controller targets 150 ms of audio in a bounded 500 ms buffer, applies
continuous +/-1000 ppm fractional clock adaptation, and counts network sequence
gaps, buffer underruns/overflows, resets and device underruns. Reported occupancy
and device latency are not synchronized end-to-end latency measurements.

MacBook Pro Speakers playback over the real SSH path ran for 60 seconds with
no transport drops, wire gaps, jitter underruns/overflows, buffer lock misses or
PortAudio underruns. The live RF input was not a steady tone; do not claim new
live RF tone acceptance from that run. Replaying the verified capture remotely
through the same Mac playback path passed the 600 Hz check (minimum tone-band
fraction 99.45%, no clipping). Abrupt SSH termination restored RX settings in
the tested disconnect path, with matching readback observed after about 0.56 s.
Backend handles SIGHUP as well as stdin EOF, SIGTERM and blocked-output failure.

Subsequent user acceptance on 2026-12-29 confirmed that the controller running
on the MacBook received and demodulated the live CaribouLite test tone. This
closes the macOS end-to-end live-tone acceptance check. It is a user-reported
result, separate from the instrumented runs above; no additional performance
counters were supplied. See `local/pluto-controller/user-acceptance.json`.

Hardware-free framing/burst/drift tests passed locally, including simulated
+/-300 ppm clock differences. A GitHub Actions matrix is configured for the
portable core on macOS, Windows and Linux. Native stdio lifecycle/backpressure
tests and the existing Unix-socket backend suite passed. The user also confirmed
successful live NBFM reception and audible 600 Hz CaribouLite tone playback in
the Windows VM on the MacBook on 2026-12-29. This validates the Windows VM audio
path; no additional performance counters or physical Windows PC test were supplied.
The user subsequently confirmed the same audible live reception in the Ubuntu
UTM VM on the MacBook, using ALSA default output (device 8), after raising the
muted speaker volume. User-verified end-to-end reception now passes on macOS,
Windows VM and Ubuntu VM; VM tests do not establish physical-PC performance.
Ubuntu dependency installation required a temporary `enp0s1` MTU of 1400 after
PyPI TLS stalled; no persistent network change was configured. Packaged installers,
a graphical UI and long endurance remain future validation/work. Runtime evidence is in `local/pluto-controller/`;
Python environments, raw PCM and binaries remain ignored.

CI follow-up for code commit `4e531be`: the GitHub Windows and Ubuntu core jobs
passed. The GitHub macOS job was still queued at the last check; macOS core
tests passed locally. Do not equate this with a completed three-job CI run.
Run metadata is in `local/pluto-controller/ci-results.json` and at
<https://github.com/Habraken/PlutoSky-R1/actions/runs/52533795215>.

## Linux and firmware maintenance

The PlutoSky runs an embedded firmware stack, not a general-purpose Linux
distribution maintained through routine `apt upgrade` commands. Its Linux kernel,
Analog Devices radio drivers, FPGA design, device tree, U-Boot, and Buildroot
userspace must remain compatible. Maintain them through board-specific firmware
releases or a controlled rebuild of the documented source stack.

Observed serial-console output:

```text
Linux pluto 5.15.0 #15 SMP PREEMPT Tue Dec 16 18:08:53 PST 2025 armv7l GNU/Linux
Pluto firmware banner: v0.38-4-g95aad-dirty
```

The `5.15.0` release string and build date do not establish which security or bug
fixes are present. Vendor trees can backport fixes without updating the displayed
version. Likewise, the `dirty` suffix does not by itself establish a defect.

As checked on 2026-12-29, kernel.org lists Linux **5.15.227**, released
2026-12-01, as the final upstream 5.15 release, marked **EOL**. Continued support
by Analog Devices or the PlutoSky vendor has **not been confirmed**. Recheck
upstream and vendor status before future maintenance decisions.

Sources:

- [Kernel.org release status](https://www.kernel.org/)
- [Kernel maintenance explanation](https://www.kernel.org/category/releases.html)
- [Project firmware source and exact component revisions](firmware/source/README.md)
- [Firmware image descriptions](firmware/README.md)
- [Board boot and installation guide](docs/Quick-Start-Guide.md)

### Working maintenance policy

1. Retain the verified supplied-card backup as a recovery baseline. Its findings
   are recorded in [the local card review](local/card-review-20261228/README.md).
2. Prefer firmware explicitly built for this PlutoSky board and hardware revision.
3. Test updates on a second SD card; preserve the working card for rollback.
4. Validate boot, console access, Ethernet, radio configuration, tuning, and
   sustained reception after changes.
5. For custom builds, record source commits, board patches, toolchain versions,
   build commands, image checksums, and test results. The source README documents
   the v0.38 stack and Vivado/Vitis 2022.2 build requirements.
6. Treat migration to a newer kernel as a separate compatibility and validation
   project. Do not assume a generic ARM kernel image can replace this kernel.

## Meaning of SMP and PREEMPT

**SMP — Symmetric Multiprocessing:** the kernel is built to support multiple CPU
cores executing work concurrently. The label alone does not establish how many
cores are enabled or online. Inspect the running board with:

```sh
cat /sys/devices/system/cpu/online
```

**PREEMPT — kernel preemption:** the scheduler can interrupt eligible work running
in kernel context to run another task, improving responsiveness. Critical sections
still limit where preemption is permitted. This does not guarantee real-time
deadlines and is distinct from `PREEMPT_RT`. User-space scheduling and interrupts
also exist on kernels without this preemption model.

References:

- [Linux scheduler preemption documentation](https://www.kernel.org/doc/html/latest/scheduler/sched-preemption.html)
- [Linux 5.15 locking documentation, including SMP and preemption](https://docs.kernel.org/5.15/kernel-hacking/locking.html)

## Receive-stream investigation context

The kernel version is background information, not an established explanation for
the observed SDR++ streaming discontinuities. No kernel changes have been made.

- The Pluto Ethernet interface reported **1000 Mbit/s, full duplex**. The Mac
  was connected over Wi-Fi; the complete path's sustained throughput and jitter
  have not been established.
- At 1 MS/s, an onboard raw I/Q capture demodulated a clean 600 Hz FM test tone.
- The original SDR++ live recording had discontinuities at 5,000-sample receive
  boundaries. Increasing the plugin buffer from 5 ms to 50 ms and adding refill
  checks produced an audibly clean tone at 1 MS/s.
- A later 1.5 MS/s recording still contained 65 large phase discontinuities at
  75,000-sample boundaries between approximately 7.3 and 11.2 seconds. It did not
  establish a substantial RF frequency shift. Hardware readback confirmed
  1,500,000 samples/s and an RX LO of 430,150,000 Hz.
- These findings implicate block continuity in the live receive path. They do
  not isolate Wi-Fi, device/kernel buffering, libiio, or application scheduling
  as the cause. An audio-output-only underrun cannot explain discontinuities
  already present in recorded baseband.

Implementation, backup, and evidence:

- [SDR++ plugin fix and rollback notes](local/sdrpp-pluto-fix/README.md)
- [1.5 MS/s recording analysis](local/sdrpp-pluto-fix/recording-231045-analysis.md)

The modified plugin is installed in
`/Applications/SDR++.app/Contents/Plugins/plutosdr_source.dylib`. The original is
backed up under `local/sdrpp-pluto-fix/`. The sibling SDRPlusPlus source checkout
was not modified by this fix. Further buffering changes and refill timing
diagnostics were discussed but have **not** been implemented.

## Connection details that can change

The board has used self-assigned Ethernet addresses in `169.254.0.0/16`, and both
its observed address and MAC address have changed during the session. Do not
assume an old IP is still valid. Check through the serial console:

```sh
ip addr show eth0
```

Standalone macOS libiio tools previously failed to connect while SDR++ and some
other network tools could connect. The exact cause was not established; do not
record macOS Local Network permissions as a confirmed diagnosis.

## Minimal tunable receiver UI (2026-12-30)

The controller now has a local browser UI (`tools/pluto_controller/ui.py`)
with MHz tuning, NBFM/WBFM mono selection, start/stop, output-device selection,
volume/mute and health counters. Python/PortAudio still owns desktop audio;
the UI server binds only to loopback and uses a per-launch access token.
It uses the existing SSH stdio transport, with key authentication required.
Closing the browser tab does not stop RX; Stop or terminal Ctrl+C does.

The backend adds `configure HZ nbfm|wbfm`. Retuning stops/joins workers,
restores the saved radio baseline and starts the requested profile with a new
audio epoch. It verifies LO, sample rate, bandwidth, gain mode and port. Both
modes use 1 MS/s and fast-attack AGC; WBFM uses 250 kHz LO offset, mono decoding
and 50 microsecond de-emphasis. NBFM preserves the original 50 kHz offset.
Stereo/RDS, squelch, presets and manual RF gain remain future work.

Native and ARM builds succeeded. Seven portable Python tests pass. Generated
600 Hz FM signals decode in NBFM and WBFM with over 99.99% tone-band power,
without queue drops in the native two-second checks. The HTTP integration
check exercises both modes, retuning, invalid edits, restart, disconnect
reporting and local access controls using a discard sink. Existing native
backend and stdio lifecycle/backpressure regressions pass. Browser interaction
verified start, frequency/mode edits, Apply, Stop and reload on the development
Mac. Reports and build manifests are under `local/pluto-controller/` and
`local/pluto-rx-backend/`.

These are software/replay checks, not new live-station acceptance. Deployment
of the new binary, real-station listening, ARM WBFM runtime headroom and
Intel Mac end-to-end playback are not yet established. The current Pluto SSH
destination has been requested because its previous link-local address is
not a reliable deployment target. macOS hosted CI remains subject to GitHub's
runner capacity shortage; both Intel and Apple Silicon are required targets.

## Receiver deployment and cold-boot fix (2026-12-30)

Serial-console readback confirmed `pluto` at `169.254.10.187` and the RSA host
fingerprint `SHA256:OE5Q6yXmNOTCfZn9f5CUK1+LgusQuRqDlAcfU7Kjoh8`, matching
the network scan. Jan explicitly authorized a dedicated receiver SSH key;
its public key was added to `/root/.ssh/authorized_keys` and password-free
authentication was verified. The private key, verified known-host file and
Mac launcher are local/ignored under `local/pluto-controller/`. No credentials
are committed. Launch on this Mac with `local/pluto-controller/start-ui.sh`.
The current temporary remote executable is `/tmp/plutosky-rx-backend-ui`;
it must be copied again after a Pluto reboot. The IP may also change again.

Both generated three-second NBFM and WBFM replay tests passed on the actual
ARM CPU, with zero queue drops, gaps or processing-budget misses. WBFM DSP CPU
time was about 2.84 seconds for three seconds of input and its maximum block
processing time was 9.95 ms against a 10 ms budget: headroom is limited and
this is not an endurance result. See `ui-arm-replay-checks.json`.

Cold boot exposed a prior assumption: the AD9361 PHY starts at 30.72 MS/s with
its FIR disabled, and rejects 1 MS/s directly. The final adapter configures
8 MS/s at the PHY and selects the existing FPGA /8 decimator for 1 MS/s I/Q
delivery. It saves/restores both sample rates. Live NBFM start at 430.1 MHz,
retune to 430.2 MHz and stop passed with a discard sink; saved RX, FPGA and
FIR status readbacks matched afterward (`ui-live-control-checks.json`).

During diagnosis, an empty RX FIR bank was loaded with a 128-tap filter that
the RX-only clock chain could not enable. That bank remains loaded but
disabled and unused until reboot. Automatic approval review rejected a
proposed replacement with 96 taps; no replacement was applied. The final
FPGA-decimation solution does not load or enable either RX or TX FIR filters.
No firmware or TX-filter change was made.

The local UI was opened in DuckDuckGo with the verified SSH destination and
MacBook Pro Speakers selected, leaving reception stopped for Jan to choose
a station. Real-station listening and extended live WBFM acceptance remain
pending; generated replay and control checks are not substitutes for those.

## Upcoming account hardening (requested 2026-12-30)

Jan requested two near-term tasks; these are planned, not implemented:

1. Create a dedicated non-root PlutoSky account with a new user-chosen
   password. Move the controller's SSH login to that account and establish the
   minimum permissions needed for RX configuration, IIO capture and cleanup.
   Verify start, retune, stop and disconnect restoration under that account.
2. Change the root password from the factory default to a new user-chosen
   password after the new account's login and receiver access are verified.

Before implementation, determine how this Buildroot firmware persists accounts,
password hashes, home directories and SSH authorization across reboot. Keep
serial-console recovery available and test persistence before calling the
hardening complete. The user will choose and enter the new passwords; do not
put passwords in this repository, scripts, command arguments or test reports.
The existing root-authorized controller key must be reviewed as part of the
migration: changing the root password does not revoke SSH key access. Retire
that authorization once the replacement account and recovery path are verified.
No account, password or SSH authorization changes were made for this request.

## Audio silence fixed: verify stream timing, not just readback (2026-12-30)

Jan reported no audio from the UI. Active counters showed roughly 4 million
pairs/s despite an advertised 1 MS/s FPGA-decimation setting. The input queue
overflowed continuously; gaps repeatedly reset DSP and its settling mute,
and the playback buffer never primed. The earlier brief start/retune/stop
check verified settings and restoration but missed actual stream speed.
It did not establish a working FPGA /8 data path. The earlier clock-divider
and FIR-tap kernel errors came from prior rejected filter experiments, not
the final software-decimation path.

The final adapter now configures PHY and FPGA output at 4 MS/s (FPGA
decimation bypassed) and runs an original 64-tap Q15 Blackman-windowed-sinc
/4 filter in the acquisition thread. The existing DSP still consumes
1 MS/s on its separate worker. No RX/TX FIR bank is loaded or enabled.
A measured-rate guard faults after two seconds if delivered I/Q exceeds
the expected 1 MS/s by over 15%, rather than silently overflowing indefinitely.
Generated replay covers both 1 and 4 MS/s inputs in both receive modes;
the 4 MS/s WBFM case also includes a stronger signal that would alias into
the channel without anti-alias filtering.

Ten-second live discard-sink checks in NBFM and WBFM measured about
0.999 million pairs/s, with zero queue drops, application gaps, wire gaps,
playback underruns or overflows. WBFM had five individual DSP budget misses
but no lost application blocks; it still needs longer endurance validation.
The audible NBFM session subsequently ran for over 100 seconds with zero
queue/transport drops or playback/device underruns, and Jan explicitly
confirmed that audio/the test tone was audible. Reports are
`ui-live-rate-checks.json`, `ui-audible-status.json` and
`ui-audio-acceptance.json` under `local/pluto-controller/`.

The UI now exposes I/Q queue drops as well as transport drops. Audio output
indices changed when Apple TV disappeared, so the local launcher selects
MacBook Pro Speakers by name; the UI also accepts an initial device name
and volume. The currently running session was left receiving 430.1 MHz
NBFM at 14% playback volume after audible acceptance. WBFM broadcast-station
listening remains a separate user acceptance step.

## Repeater acceptance and low-band LO rounding (2026-12-30)

Jan confirmed reception of local repeater PI2NOS at 430.125 MHz using the
minimal controller. A subsequent attempt at 92.6 MHz WBFM failed with the
generic `RX readback mismatch` before any capture started. With capture
disabled, the requested WBFM LO of 92,850,000 Hz read back as 92,849,998 Hz;
PHY/FPGA rates and bandwidth matched exactly. A representative LO-only
sweep from 70.25 MHz to 6 GHz showed integer errors from -2 to +1 Hz.

The adapter now allows a narrowly bounded ±2 Hz LO readback difference,
including restoration, while keeping sample-rate/bandwidth verification exact.
Hardware status includes actual LO readback and error; future numeric mismatch
messages name the field and show both values. Native boundary checks accept
±2 Hz, reject ±3 Hz and negative readbacks, and preserve strict rate/bandwidth
comparisons. The new `--check-config SIGNAL_HZ nbfm|wbfm` path applies and
verifies settings, then restores them without creating a capture buffer.
The updated binary was deployed to the same temporary path. Configuration-only
probes at 92.6 MHz WBFM and 430.125 MHz NBFM passed and restored settings.
No WBFM broadcast audio was captured during agent verification; user listening
acceptance remains pending.

Jan subsequently confirmed successful WBFM broadcast reception and audible
playback of 3FM at 92.6 MHz after the LO rounding fix. This closes the minimal
UI's first real-station WBFM listening acceptance, alongside the confirmed
PI2NOS NBFM repeater reception at 430.125 MHz. The result is recorded in
`local/pluto-controller/ui-wbfm-acceptance.json`. It is user-reported acceptance,
not an additional instrumented performance or endurance measurement; the
receiver remains WBFM mono with 50 microsecond de-emphasis.

Jan reported good WBFM sound quality around ten minutes into a session while
routing through Loopback to Apple TV and AirPods Max, with ten playback
underruns and a 138 ms audio buffer. Later status snapshots at approximately
15.5 and 16.8 minutes showed no radio queue drops, application gaps or audio
transport drops. Desktop counters totaled ten jitter underruns and 23 jitter
overflows, but neither count nor discarded samples increased across the
78.8-second observation interval. Buffer occupancy moved from 145.8 to
153.5 ms around a 150 ms target; PortAudio device underruns remained zero.
Earlier desktop-buffer events may include routing transitions, but their
cause/timing was not established. Downstream wireless links are not covered
by these counters. See `local/pluto-controller/ui-loopback-endurance.json`.

## Adaptive desktop-buffer recovery (2026-12-30)

Jan reported that each playback-underrun increment coincided with an audible
interruption and buffer occupancy jumping above 200 ms. The previous renderer
discarded a partially usable callback on starvation, cleared the queue and
waited for a fresh 150 ms cushion. This explains part of the recovery pause;
it does not establish whether the initiating stall was packet delivery or
desktop callback scheduling. Radio/transport counters remained clean.

The renderer now plays the usable callback prefix, retains its final
interpolation sample, fades out and fades in over 5 ms after re-priming.
Each underrun raises the session target by 50 ms, from 150 ms up to 300 ms
by default, while capacity remains 500 ms. A higher user-configured target
is never reduced. The learned target persists across retunes but a newly
connected session starts at its configured base target. This trades bounded
latency for more tolerance of later stalls; it cannot conceal missing audio
indefinitely. Explicit discontinuities and overflow retain their reset policy.

Diagnostics now report the last underrun's available/missing audio duration,
time since the last packet, callback interval and target before recovery,
plus maximum packet/callback gaps. The UI shows the effective target beneath
buffer occupancy. Ten portable tests pass, including deterministic repeated
180 ms stalls that produce one initial underrun, learn 200 ms and then recover
without further underruns in the simulated minute. Native generated-signal
and HTTP receiver integration checks pass. These do not replace live listening
acceptance on the user's actual Loopback/wireless route.

Jan explicitly requested activation and said he would click Start again.
The prior session counters were saved in
`local/pluto-controller/ui-pre-adaptive-buffer-state.json`; the old session
was already stopped. The new controller was launched with 92.6 MHz WBFM,
Loopback Audio and volume 1.0 prefilled, and the browser UI was verified in
the stopped state. Initial controls can now be supplied with
`--frequency-mhz` and `--mode`. Live underrun recovery improvement remains
pending the user's next listening session.

Jan subsequently reported 800 seconds (13 minutes 20 seconds) with zero drops
or underruns. A counter snapshot at 836.7 seconds confirmed zero radio queue
drops, application/transport gaps, jitter underruns, jitter overflows, discarded
samples and device underruns during 92.6 MHz WBFM playback. The buffer target
was still 150 ms with zero adaptive increases; occupancy was 137.1 ms.
Maximum observed packet and callback intervals were 31.5 and 20.7 ms.
This establishes a clean sustained listening observation on the updated
controller, but does not exercise adaptive recovery or establish why previous
events disappeared. Evidence: `local/pluto-controller/ui-adaptive-clean-listening.json`.

## AirPods output-opening failure and mitigation (2026-12-30)

Jan reported `RawOutputStream` internal PortAudio error -9986 after selecting
AirPods Max. The radio had stopped cleanly. The old controller log contained
CoreAudio AUHAL `!obj` warnings and error -10851 (Invalid Property Value).
A fresh output-only probe found the AirPods advertised 48 kHz/two channels;
mono and stereo streams opened successfully with both the original fixed
480-frame format and host-selected high-latency settings. The precise prior
failure was not reproduced in a fresh process; stale/transient host-device
state remains a hypothesis, not a proven permanent format incompatibility.

The playback adapter retains its original successful format first, then
retries mono with host-selected callback sizes/high latency, and finally
stereo/high latency when supported. Stereo fallback duplicates mono audio.
Retries are bounded with a short delay, and failed/partially started streams
are closed before the next attempt. The UI now negotiates desktop output
before starting RX, so audio opening failure leaves the radio idle. Output
format, actual output latency and prior opening failures appear in Diagnostics.
Persistent errors advise selecting/reconnecting the device or restarting a
controller launched before the device connected; live hot-plug refresh is
not claimed. Fifteen portable tests pass, including bounded fallback, stream
cleanup, stereo duplication and preventing RX startup on audio failure.
Generated-signal/HTTP integration checks also pass.

The actual revised Playback adapter opened Jan's AirPods in a fresh process
using silence at 48 kHz mono/480 frames, with about 170 ms device latency and
no device underruns during the short probe (`ui-airpods-output-check.json`).
No microphone or radio audio was opened for the test. The failed controller
was restarted with AirPods Max, 92.6 MHz WBFM and volume 1.0 prefilled, leaving
RX stopped for Jan to start. Browser automation permissions were unavailable;
the new local URL was provided for manual opening. Audible AirPods reception
still requires user confirmation.

## Persistent non-root deployment and LAN identity (2026-12-30)

Jan authorized a dedicated `radio` account, separate new radio/root passwords,
retirement of the controller's root key, persistent backend deployment and
cold-start checks. He confirmed both passwords were saved and verified through
serial (`login radio`, then `su -`, with `id` reporting root). Passwords and
hashes were never exported. The controller key now authenticates only as
`radio` (UID/GID 1000, group `plutorx`); root authentication with it is denied.

`tools/pluto_install/` integrates with the inspected firmware's native
S21misc account/host-key restoration and S98autostart hook. Account generations
are saved behind an atomic pointer, with passwd/group 644 and shadow 600;
parent storage is root-only. The backend is stripped, compressed to about
86 KiB in JFFS2, checksum-verified and restored to `/run/plutosky/backend`.
Boot grants only required RX and ADC-buffer permissions to `plutorx`.
TX LO, password files and privileged executables/scripts remain protected.
The controller's backend default now uses that runtime path. A first reboot
verified restored account access, expected file modes, the backend, protected
shadow/TX attributes and a WBFM configuration-only check with restoration.
Pre-reboot non-root NBFM start/retune/stop discarded all audio and had zero
reported drops; evidence is `local/pluto-controller/nonroot-rx-checks.json`.

Jan's intended setup is Ethernet to the router/switch plus a separate USB
supply. The boot hook retains the inspected MAC `86:6e:20:16:a6:bb`, sets the
hostname `plutosky`, retries DHCP and restarts Avahi. The first reboot obtained
192.168.6.97 from the home router; `radio@plutosky.local` subsequently resolved
and connected. The previously verified server RSA identity remains pinned
under local HostKeyAlias `plutosky-r1`, independent of the current IP.
A router DHCP reservation is optional and has not been configured.
Jan confirmed the board was back up after switching to the separate supply.
The independent-power cold start preserved the hostname, MAC, DHCP address,
pinned SSH identity, radio account, permissions and backend. Root login with
the retired key remained denied. The WBFM configuration-only check passed
without capture and restored settings. NBFM start at 430.125 MHz, retune to
430.225 MHz, stop, reconnect and stop passed with discarded audio and zero
reported queue drops, gaps, errors or transport drops. Evidence:
`local/pluto-controller/nonroot-cold-start-checks.json`.

This check exposed an initial connection deadline bug: measured SSH startup
through `.local` took 5.572 seconds versus 0.506 seconds by IPv4, exceeding
the UI's five-second first-status deadline. The initial handshake now allows
30 seconds for resolution/login; steady-state status commands retain five
seconds. The complete check passed twice-connected through the hostname after
this correction. All fifteen portable controller tests still pass.

## Linux VM browser-UI playback investigation (2026-12-30)

Jan reports Mac playback remains uninterrupted when the macOS Sound panel is
left alone; opening that panel correlates with interruptions/underrun increments.
Treat this as an observed interaction, not a confirmed OS root cause.

Ubuntu VM is jan@192.168.64.11 with checkout ~/src/PlutoSky-R1. SSH server
on the VM is not listening and UTM automation/control permissions were denied;
Jan runs commands manually. VM .local discovery failed; use radio@192.168.6.97.
Jan verified the previously pinned RSA host fingerprint and installed a dedicated
VM receiver key ~/.ssh/plutosky_receiver. BatchMode radio login succeeds.
The VM initially had old main e7855a0; Jan subsequently launched the browser UI
from the feature branch with working receive audio through ALSA front.

At 334 seconds WBFM, front/mono/480-frame/low-latency output advertised 10 ms
latency. Diagnostics: 342 device underruns, 15 jitter overflows, 356173 discarded
samples, zero jitter underruns, zero radio queue or transport drops/gaps/errors.
Max packet/callback gaps were 76.36/80.31 ms; backend queue max 3. This points
to output pacing/starvation, but does not establish a single underlying cause.
Default output was silent even after raising unmuted PipeWire sink from 26%
to 60%. PipeWire showed an active, unmuted mono 48 kHz controller stream at 100%.
Jan confirmed speaker-test -D default -c 2 -t sine -l 1 was audible (stereo,
48000 Hz, period 12000, buffer 48000); its buffering differs substantially from
the controller's current settings. Mono incompatibility is not yet proven.

Added explicit --audio-profile buffered-stereo to CLI/UI: stereo duplication,
host-selected block size, high requested device latency. Auto remains unchanged.
Main UI now exposes Device underruns and Buffer overflows beside playback
underruns. Sixteen portable tests pass, including buffered stereo sample/volume
mapping and callback device-underflow accounting. Linux audible acceptance
of this new profile and sustained counters remain pending Jan's next run.

## Cross-platform browser-UI acceptance baseline (2026-12-30)

Jan accepted basic cross-platform functionality and elected to defer VM playback
optimization until physical Linux/Windows hosts can be tested. Ubuntu buffered
stereo/default output ran 900 seconds with four device underruns, each briefly
audible, and all other reported counters zero. Windows VM playback ran 801.7
seconds with two jitter underruns, one overflow, 23521 dropped samples, zero
device underruns and zero backend/transport drops or observed gaps. Maximum
packet gap was 511.87 ms and callback gap 68.91 ms; adaptive target rose to
250 ms. Some audible Windows interruptions had no counter increment. VM
mechanics are a hypothesis, not a confirmed root cause. Both VMs are now stopped.
Windows SSH setup required its encrypted receiver key in Windows ssh-agent;
public/private fingerprints matched the installed key. Windows line endings
were normalized on the board, but passphrase prompting was the actual remaining
BatchMode obstacle. Use tilde paths or SSH config for paths containing spaces.

## Shared PlutoSky / CaribouLite receiver UI (2026-12-30)

Jan authorized proceeding with the shared UI and powered on pi4f-trixie.
The receiver resolves to 192.168.6.163, with its previously trusted ED25519
host key. User pi has device access; /dev/smi is root:pi 660. No existing radio
backend/test_app was active. SDK checkout and installed library match local
commit e6d2cd8. Jan confirmed a receive antenna is connected to its HiF port.

`tools/cariboulite_rx_backend/` builds a source adapter against the existing
SDK, reusing backend.c, wire.c and the same DSP from the Pluto receiver.
First support is CaribouLite 6G, HiF, native 1 MS/s, NBFM/mono WBFM. No TX
commands, driver change or persistent firmware upgrade was added. SDK normal
initialization loads the embedded FPGA image if needed (observed first init).
Timed reads support cancellation; source cleanup restores valid post-init RX
settings, skips an untuned zero-Hz baseline and releases SDK ownership. Actual
LO readback is used for digital translation, and HiF spectrum inversion is
normalized. SDK signal-handler changes are restored so shared cleanup works.
Framed stdout uses a dedicated FD, with SDK diagnostic stdout sent to stderr.

The shared UI has a Radio selector and generic SSH/backend labels, and checks
remote radio identity before capture. The old deployed Pluto backend remains
compatible without a radio_type field. --ssh-config enables per-host usernames,
keys and pinned host identities in one controller. The default CaribouLite
backend is /home/pi/.local/bin/cariboulite-rx-backend; override for other users.
On Pi4f it is built in ~/src/plutosky-shared-ui-20261230 and installed there
under ~/.local/bin without root. The existing CaribouLite application, driver
and source checkout are unchanged. No boot service was created.

Hardware checks: configuration/readback/cleanup at 430.125 NBFM and 92.6 WBFM
(no broadcast capture), live test-band NBFM start/retune/stop/reconnect, second
owner rejection without disrupting the first, test-band WBFM, and device
reacquisition after abrupt SSH termination all passed with no reported radio
queue/transport drops or observed gaps. Test audio was discarded, not recorded.
One HTTP receiver instance then started/stopped CaribouLite followed by Pluto
through separate SSH profiles. Reports: local/pluto-controller/cariboulite-shared-*
and shared-radio-switch-checks.json. Eighteen portable tests, generated-tone
NBFM/WBFM at 1/4 MS/s, HTTP lifecycle/access checks, socket lifecycle/overload
checks and the Pluto ARM build pass. Audible broadcast and endurance acceptance
on CaribouLite remain pending Jan's manual Start/listening confirmation.

The prior idle Mac UI was stopped and replaced with the shared UI, initially
CaribouLite / cariboulite-receiver / 92.6 MHz WBFM / MacBook Pro Speakers, volume
40%, reception stopped. Local ignored launcher:
local/pluto-controller/start-shared-ui.sh; per-host SSH configuration:
local/pluto-controller/shared-ssh.conf. Aliases cariboulite-receiver and
plutosky-receiver use separate existing keys and host-key files; no credentials
are committed. After Stop, select the other Radio and enter its alias to switch.

Jan subsequently reported >680 seconds of CaribouLite listening through the
shared UI, all displayed counters zero and no audible interruptions. This
closes the first sustained audible acceptance check for the configured
CaribouLite 92.6-MHz WBFM session on the Mac. It is user-reported evidence;
no fresh diagnostic snapshot was collected and no other mode or desktop
platform is implied. Reception was left running. Evidence:
local/pluto-controller/cariboulite-shared-listening-acceptance.json.

## Saved connections and backend capabilities (2026-12-30)

Jan approved the shared-controller progression and clarified the inventory:
**five CaribouLite boards (four reconstructions, one original)** can be installed
on **pi0a-trixie, pi0b-trixie, pi4f-trixie and pi4g-trixie**. The controller must
not bind a board to a Pi or depend on a particular combination. IP-based targets
are acceptable; a uniform radio account is optional. No Pi accounts were created.
Pi4f still uses pi; Pluto uses radio. Only Pi4f's shared adapter is deployed/tested;
the other Pi names are inventory, not claims of provisioned receivers.

Implemented local saved connections in tools/pluto_controller/profiles.py:
versioned JSON, atomic replacement, editable name/family/SSH login and IP/backend/
optional identity-file reference, no passwords/private-key contents or board
binding. Default local/pluto-controller/profiles.local.json is explicitly ignored
by Git. The new primary Saved connection selector loads all endpoint fields
together, solving the earlier manual radio/destination switching confusion.
New/Save/Delete manage targets; switching/editing is locked during reception.
Per-profile -i arguments correctly preserve Windows paths with username spaces.
Existing per-host SSH configuration and agent authentication still work.

Both backends now include version-1 capabilities in their existing status frames:
model, board ID when available, hostname, implemented channel/modes/frequency
ranges/controls, fixed audio format and RX-only status. CaribouLite identity comes
from SDK boot-time HAT metadata, read without initialization/capture; it is fresh
for each new SSH session. The currently attached Pi4f board reports a UUID
(recorded in radio-capabilities-discovery-checks.json), with no original/rebuilt
classification or controller-side mapping inferred. Pluto exposes no serial in
the inspected firmware and reports an unavailable ID rather than inventing one.
The implemented CaribouLite adapter remains 6G/HiF/NBFM/mono-WBFM; capabilities
are the exposed adapter subset, not a claim of full SDK/hardware feature support.

Check connection performs SSH/status/disconnect without configuring RF, capturing
or opening audio. Start discovers again and checks capability versions, presence,
modes/ranges and PCM format before capture. Invalid capability-constrained retunes
or target edits preserve an existing working receiver. Old Pluto backends without
capabilities remain compatible with an explicit legacy notice. Changing the form
target clears its displayed board identity until checked. Contract and inventory:
docs/shared-controller-contract.md.

Pi4f's tested receiver was updated under ~/.local/bin with its previous executable
retained as cariboulite-rx-backend.pre-profiles. A separately built/validated Pluto
ARM candidate was staged in /tmp/plutosky-controller-update. Inspection found
/dev/null root:root 0660, preventing shell redirection by radio. The updated boot
hook restores standard 0666 character-device permissions. Jan entered root through
his own SSH/su terminal and applied the checksum-verified updater successfully;
no passwords were sent to chat. tools/pluto_install/upgrade.sh retains the prior
compressed release and atomically switches archive/checksum generations, updates
the runtime binary and can roll back on startup failure. Accounts, root keys,
networking, SDK driver and TX privileges are unchanged. Runtime binary checksum
matches the build manifest; radio redirection now works, backend/shadow remain
protected, and the controller's root key remains denied. No reboot was required;
a new cold-boot acceptance run was not performed for this update.

Validation: 26 portable tests (profile roundtrip/address edits/multiple Pi targets,
atomic-write failure, malformed entries, board rediscovery at the same host,
capability version/format/range checks, preserving active RX on rejected edits,
Windows spaced key paths), generated NBFM/WBFM at 1/4 MS/s, authenticated HTTP
profile CRUD/persistence/access checks, JavaScript syntax/DOM-model profile
switching checks and both hardware builds pass. No real-browser rendering test
was performed. Candidate and final installed backends passed actual-radio
check/start/stop via IP-based targets at 430.125 NBFM with discarded audio and
zero reported queue/transport drops, errors or observed gaps. Actual HTTP Check
connection on both saved targets reported capabilities with received_pairs=0.
Reports include profiles-installed-radio-checks.json and
profiles-capabilities-native-checks.json. New long listening acceptance is pending.

The previous Mac listening session was stopped cleanly, with its final state in
ui-pre-profiles-state.json. The replacement UI retains Loopback Audio, volume49%,
92.6 MHz WBFM and starts stopped with the PlutoSky LAN profile selected. Local
launcher remains local/pluto-controller/start-shared-ui.sh; profiles are editable
IPs radio@192.168.6.97 and pi@192.168.6.163, with host-specific trusted SSH settings.
The SSH config's IP targets really connect by IP; hostname aliases are separate.
The root terminal can be closed after verification. The RF comparison remains
parked until feature parity and a controlled RF setup are available.

## Pi0a shared-backend deployment (2026-12-30)

Jan requested deployment to pi0a-trixie. Existing trusted SSH identity via
~/.ssh/id_ed25519_pi0a_trixie reaches pi@pi0a-trixie.local / 192.168.6.69.
It is aarch64, SDK e6d2cd8, /home/pi/src/cariboulite/build/libcariboulite.so,
/dev/smi root:pi 660 with pi in the required device groups. An old root-owned
RX/TX backend was initially present, but disappeared before ownership testing;
no root stop command was issued (sudo -n requires a password). Later checks
showed no competing owner. The existing SDK/full application/driver are unchanged.
No radio account or startup service was created; the shared backend uses pi.

Built natively in ~/src/plutosky-shared-ui-20261230/build/cariboulite-rx-backend
and installed at /home/pi/.local/bin/cariboulite-rx-backend. Installed checksum
78a32032f69801c9b252a1e40487df1229a45d149316185b2ec2cead440e4ae1 matches
pi0a-shared-backend-build.json. Discovery reports CaribouLite 6G, HiF, UUID
c132d0e7-d7dd-457a-b105-4a5cd97e7e80; no host/board binding was introduced.

Before final installation, the host disappeared from IPv4, IPv6 and mDNS after
successful initial candidate checks. Pi4f and Pluto remained reachable. Jan
confirmed LEDs on and power-cycled Pi0a. It returned at the same address; SSH
was briefly slow during boot and then normal. No persistent previous-boot
journal exists, so the cause is unknown. Current get_throttled was 0x0 and
network checks responded normally. This does not rule out a prior power fault
or establish why connectivity was lost. The interrupted empty SCP output was
removed and its manifest was fetched successfully after recovery.

After recovery, installed NBFM and WBFM start/stop checks ran ten seconds each
with discarded audio and zero reported queue/transport drops, observed gaps or
errors. DSP maximums were 2.981 and 8.847 ms. A 92.6 MHz WBFM configuration-only
check passed with restored settings and no capture. The actual running UI then
inspected its saved target and reported the board identity with received_pairs=0.
Pi0a remained reachable after cleanup, with no receiver backend left running.
Long audible playback acceptance remains pending. Test evidence:
pi0a-shared-backend-checks.json (before outage), pi0a-installed-backend-checks.json
(after recovery), pi0a-profile-discovery-check.json and the build manifest, all
under local/pluto-controller/.

The local saved connection CaribouLite pi0a uses pi@192.168.6.69 and the installed
backend path, plus an identity-file reference. Ignored shared-ssh.conf pins its
existing host identity under HostKeyAlias pi0a-trixie.local. The target appears
in the running UI without restart. Select it from Saved connection, then Check
connection / Start. The old full RX/TX backend must remain stopped while this
backend owns the radio. Pi4f and Pi0a are now deployed; Pi0b and Pi4g remain future
deployment targets. Not all five-board/four-Pi combinations have been tested.

Jan subsequently confirmed Pi0a audible reception was working perfectly, then
reported 750 seconds and counting with one buffer overflow and one playback
underrun at the beginning of the session. No fresh diagnostic snapshot or other
counter values were supplied. Record this as sustained user-reported listening
with early playback events, not zero-event acceptance or proof of their cause.
Evidence: local/pluto-controller/pi0a-listening-acceptance.json. The listening
session was left running.

## Shared NBFM noise squelch (2026-12-30)

Jan explicitly approved squelch as the first common contract-extension test.
Implemented shared squelch.c/h around the existing SDK detector and raw 48-kHz
NBFM discriminator tap. Default off; detector stays warm while bypassed;
approximately 5-ms gate fades; a closed gate emits normal-rate zero PCM rather
than starving transport. WBFM bypasses the detector. No TX, RF-gain/bandwidth,
source ownership or SDK/driver behavior was added/changed for this feature.

The additive capabilities.noise_squelch.version=1 object advertises applicable
NBFM mode, default settings, integer 0.001 RMS units and validated limits.
RPC: squelch ENABLED OPEN_MILLI CLOSE_MILLI; 1<=open<close<=8000, current DSP
defaults200/300. Strict strtoul validation precedes mutation. The worker snapshots
coherent settings at block boundaries and reports requested/applied/pending,
gate/noise_rms and fully closed gain samples. Controller live updates wait for
applied readback, not merely a request echo. Stateless framed request rejection
uses CommandRejected and preserves the active receiver; genuine transport faults
or inconsistent applied readback still trigger cleanup. No retune or stream-epoch
change occurs for squelch updates. Retunes/gaps reset detector history normally.

The capability-driven UI has On/Off/Apply, advanced opening/closing noise RMS,
reported gate/pending state and measurement. Dirty edits survive polling; target
changes reset to off. WBFM disables the controls, absent/unsupported feature
versions hide them, and unverified/legacy starts omit squelch settings so backend
defaults remain authoritative. After discovery, actual reported settings populate
the form. Profiles remain connection-only, with no board binding or squelch data.

Validation: 33 portable tests pass, including capability versions/limits, strict
settings, live no-restart update, nonfatal rejection, legacy compatibility,
WBFM rejection and requested-only versus applied-readback mismatch. Generated
FM/noise tests confirm zero PCM while closed, clean-tone passage, bypass noise
restoration, seven malformed requests rejected, continuous PCM, unchanged epoch.
Existing generated NBFM/WBFM at 1/4 MS/s plus authenticated HTTP/profile checks
pass, now including actual API squelch readback/rejections with RX preserved.
JS syntax and DOM-model tests cover feature visibility, WBFM/legacy, pending,
edit preservation and negotiated defaults (no real-browser rendering claim).
Native, Cortex-A9 ARM and native Pi4f/Pi0a builds pass.

Candidates AND final installed builds on Pluto, Pi4f and Pi0a passed the same
actual-radio enable/threshold/bypass/readback/rejection/no-restart/WBFM/cleanup
checks at test-band frequencies, with discarded audio and zero reported queue/
transport drops, gaps or errors. Caribou SDK emits its existing already-initialized
warning on an intentional retune; squelch itself does not invoke SDK reinitialization.
User listening/gate acceptance on a real NBFM station remains pending.
Reports: local/pluto-controller/squelch-{native,regression,hardware-candidate,
hardware-installed,ui-negotiation}-checks.json and squelch-{pi0a,pi4f}-build.json.

Both Pis installed ~/.local/bin/cariboulite-rx-backend and retained
cariboulite-rx-backend.pre-squelch. Identical binary hashes:
82d63521ccb6b335eb48c4c12ceb09fbfe0a2f50734ebbbf604697d5201c5cde.
Jan applied the checksum-verified persistent Pluto updater through his own
root terminal (no password sent/stored); runtime hash verified as
9c5980926cc59a86e7cbc03f4a8af8baec49e346362eeba90a0f9bdaf726ba31.
Rollback release retained; boot script unchanged, /dev/null standard permissions,
backend root-owned/non-writable, shadow protected and controller root key still
denied. No account/network changes, driver update or reboot was required.
Update manifest: local/pluto-controller/squelch-update-manifest.json.

The old Pi0a WBFM listening session was stopped cleanly, with final counters in
ui-pre-squelch-state.json. The ignored start-shared-ui.sh launcher preserves its
Pi0a profile/IP/key reference, 92.6 WBFM, Loopback Audio, volume1. The finished UI
is running stopped; all three saved profiles negotiate the new squelch capability
with received_pairs=0 via actual HTTP inspection. User must select NBFM to use
squelch; there was no automatic broadcast reception. The root terminal may be
closed. Deployment is complete; no claim of updated VM audio acceptance or
long NBFM squelch listening is made.

## Shared RX hardware gain (2026-12-30)

Jan approved gain first and explicitly deferred bandwidth pending mode, sample
rate and frontend constraints. Added shared version-1 rx_gain capability and
`gain auto` / `gain manual SIGNED_MILLI_DB` RPC. New backend sessions start auto.
Manual limits are read for the running station; invalid range/step values are
rejected before writing. Fresh applied readback is verified; failed writes or
verification restore/verify the exact previous gain policy. Uncertain rollback
faults/stops RX. Gain changes preserve audio epoch, LO/rates and frontend BW.
Manual settings persist across same-session retunes and are revalidated before
capture; reconnect starts auto. Pluto uses fast_attack; Caribou uses modem AGC.
The UI hides unsupported/unknown gain contracts and file-input gain, shows live
readback/limits, preserves dirty edits, and applies via a separate Apply gain.
Connection profiles remain board-independent and contain no gain settings.

39 Python tests pass, including actual localhost HTTP gain API; C mock tests
cover step/range, write/readback failures, rollback failure and exact AGC policy
restoration. Generated FM/noise squelch regression passed without speakers.
JavaScript syntax and DOM-model gain tests passed (no rendered-browser claim).
All candidate and installed backends passed actual test-band NBFM checks with
PCM discarded: manual/auto readback, invalid setting preserves active RX, no live
epoch change, retained manual across retune, and squelch coexistence. Pluto
reported -1..73 dB/1 dB at tested 430.275-MHz station (RF LO offset applies);
both Pis 0..69 dB/3 dB. These are hardware gain, not calibrated signal strength.

Deployed Pi4f/Pi0a hash:
13d6efa803f1e676535e732dbf8da60ac84d10f8bd3ffd9f854d4926e6e5fbd5
Rollback retained as cariboulite-rx-backend.pre-gain. Existing SDK/library/driver
and original TX applications unchanged. Pluto root installer applied by Jan;
runtime hash 50f37379574ad6644517c52a8b878d1de1dfcb33592152e06f141381c813bf55.
Backend protected from radio writes; shadow unreadable; flash free324KiB.
No reboot/cold-boot claim for this update. Reports gain-hardware-{candidate,
installed}-checks.json, gain-{pi0a,pi4f}-build.json, gain-squelch-regression.json,
gain-update-manifest.json; build manifests under local/pluto-rx-backend.

Pre-update active Pi4f430.275 NBFM session saved ui-pre-gain-state.json. Cleanly
stopped before hardware tests. Launcher preserves target/station/output/volume;
UI restarts stopped, new gain automatic and squelch off by default. User starts
reception; no automatic broadcast playback or long listening acceptance claimed.

Gain UI visibility follow-up: Jan reported the section missing. Found final
file-replay cleanup had removed the assignment revealing the initially hidden
section. Fixed renderGain to set hidden on every render, verified transitions
hidden→supported→unsupported→supported. Restarted UI stopped. Shutdown reported
cleanup unconfirmed; checked remote Pi4f backend no longer running before restart.

## Shared receiver frontend profiles (2026-12-30)

Jan approved coordinated sample-rate/filter profiles, focusing on the frontend
rather than demodulator channel bandwidth. Added additive frontend_profiles v1
metadata and atomic `configure SIGNAL_HZ MODE [PROFILE_ID]`. Backend validates the
whole combination before stopping RX. Profile change restores/closes old source,
configures/verifies the new one and starts a new epoch with counters reset.
Hardware failure faults/stops with saved-source restoration attempted; no silent
fallback or automatic restart of the old stream. Gain/squelch requests persist.
Legacy configure remains accepted; an omitted ID retains the current profile.

Profiles on both families:
- wide: existing baseline, 1-MS/s DSP, 1-MHz full analog BW, both FM modes.
- voice: NBFM only, 500-kS/s DSP, 200-kHz full analog BW.
- broadcast: WBFM only, 1-MS/s DSP, 800-kHz full analog BW.
Pluto keeps verified 4-MS/s PHY/FPGA output and existing factor4 decimator.
Voice adds a factor2 64-tap Q15 Blackman sinc (nominal175-kHz cutoff) after1MS/s.
Caribou voice directly sets500kS/s with125-kHz digital post-filter cutoff; other
profiles use1MS/s and500-kHz cutoff. The SDK analog-BW setter resets digital
cutoff: apply BW first, then sample rate/cutoff. Cleanup uses the same order and
now verifies saved BW/rate/cutoff. Offset remains50kHz NBFM/250kHz WBFM and is
included in passband planning. These are nominal frontend values; no RF rejection
or calibrated passband comparison claimed. NBFM channel filter remains unchanged.

Reader timing, 10-ms frame size, mixer and DSP configuration now use the selected
DSP rate. PCM remains48kHz mono. Status frontend reports requested ID and fresh
verified hardware+compiled-software applied values; null idle/file/unavailable.
Current status payload measured<3KiB versus4096-byte protocol limit. UI reveals
profile selection after Check connection/Start, filters choices by mode, keeps
pending edits, shows planned/applied rates and filter widths, and hides hardware
controls on file input. Old/unknown feature backends retain legacy tuning. No
profile settings added to saved connection records or board UUID associations.

Validation:46 Python tests including frontend HTTP start/rejection and mismatched
readback cleanup; generated1kHz FM through wide/voice/broadcast and full4MS/s
cascaded voice replay; existing generated-FM/noise squelch regression. C voice
filter test:60-kHz amplitude -0.0003dB,300-kHz -81dB, Q15 accumulator bound and
complex chunk invariance. JS DOM-model checks initial visibility (including gain),
mode choices, pending edits, target changes and file hiding; no browser-rendering
claim. All candidate and installed hardware transitions passed on Pluto/Pi4f/Pi0a
at430.275MHz with audio discarded: fresh full frontend readback, PCM rate near48k,
new epoch, retained manual gain, squelch coexistence and invalid combo preservation.
Caribou SDK emits its existing 'already initialized' diagnostic during retunes;
readback/stream/stop checks pass. No listening acceptance or reboot test yet.

Installed Pi4f/Pi0a binary:
2c3c826cf721efdc6f7249d7b6ddabe26529635fa6af60a37f621790e26df3af
Rollback .pre-frontend retained. SDK/library/driver and original TX app unchanged.
Jan applied persistent Pluto update via manual root password step. Installed hash:
a8c2594ce41490b61aad427432aa8ace542b6fa0e35ec578ff43d02502fd77a5
Non-root binary/shadow protections verified. JFFS2 free232KiB after retaining
rollback; installer currently requires256KiB, so the NEXT update needs a deliberate
review/prune of older retained releases first (do not delete current/last rollback).
Evidence frontend-{native,hardware-candidate,hardware-installed,ui-negotiation}-
checks.json, frontend-{pi0a,pi4f}-build.json, frontend-squelch-regression.json and
frontend-update-manifest.json; native/ARM build manifests in local/pluto-rx-backend.

Saved the user's latest active Pluto92.6WBFM/system-default audio43% settings in
ui-pre-frontend-state.json, stopped cleanly before hardware QA, and restarted UI
stopped preserving those target/station/output/volume settings. All saved profiles
negotiate frontend v1; final checked target is the user's original Pluto. Fresh
session defaults wide/automatic gain/squelch off. User clicks Start to listen.
UI session66101: http://127.0.0.1:58372/ (private token in terminal output).

## Pi4f slight distortion observation — parked by Jan (2026-12-30)

User compared the same antenna on92.6MHz WBFM, NPO Radio2 (correcting the earlier
3FM label), both Wide baseline/AGC. Pi4f gain about66dB vs Pluto73dB; these are
not equivalent calibrated receiver gains. Lowering manual gain introduced hiss
around48dB on Pi4f and35dB on Pluto, while the slight distortion stayed similar.
Artifact described during quiet passages and possibly correlated with bass.
Powering down PlutoSky, Pi0a and RSP2pro in sequence did not change it. Remaining
network equipment stayed powered. Moving Pi4f about50cm from network/power gear
and changing Ethernet and power cables left distortion, with at most a subjective
slight reduction; antenna connection unchanged. No cause established. Jan says
it is barely noticeable in normal listening and explicitly parked investigation.
No clipping diagnostics, audio-filter changes or RF-comparison claims added.
Pi0a was powered off after this test and later powered on for the advanced frontend deployment.

## Advanced frontend controls (2026-12-30)

Jan approved Advanced frontend selectors while retaining presets. Implemented
optional additive capabilities.frontend_controls v1 (restart_required, option
groups by mode/DSP rate, each with PHY rate and exact analog-BW/digital-cutoff
lists). RPC extended atomically: configure HZ MODE custom RATE BW CUTOFF.
Strict integer/membership validation happens before stopping RX; no rounding.
Status frontend.configured is requested settings, separate from verified applied.
Python HTTP frontend accepts preset IDs or exactly {rate_hz,bandwidth_hz,
digital_cutoff_hz}; complete readback verified. Existing preset-only pairs work.
No device/Pi binding or per-board settings added to saved connection profiles.

Pluto retains 4 MS/s hardware. NBFM 1 MS/s digital 250/375/500 kHz uses factor4
compiled 64-tap Blackman/Q15 variants; 500 kS/s uses the original first stage plus
factor2 125/175 kHz. No new stage beyond the previous voice profile. Analog choices
200,250,300,350,400,500,600,700,800,900,1000 kHz. WBFM 1 MS/s / 500-kHz cutoff with
800/900/1000-kHz analog BW. Caribou NBFM 1 MS/s cuts 125/187.5/250/375/500 kHz;
500 kS/s cuts 93.75/125/187.5/250 kHz. Analog 160/200/250/320/400/500/630/800/1000 kHz.
WBFM 1 MS/s / 500-kHz cutoff with 800/1000-kHz analog BW. BW applied before sample
rate/cutoff, exact enum mapping and readback. Offset remains 50 kHz NBFM / 250 kHz
WBFM. Demodulator unchanged; the slight distortion investigation stays parked.

UI Advanced details: dependent sample-rate/BW/cutoff selectors; edit selects
Custom, preserves compatible values and replaces incompatible ones with an
advertised choice. Pending edits preserved; unchanged select options not rebuilt
on each poll. Apply station & frontend applies one atomic setting. Presets remain.
File replay hides hardware fields; unknown advanced versions hide just Advanced.
51 Python tests pass (HTTP included); JS DOM-model visibility/constraints/pending
edits/preset↔custom/legacy/file tests pass, no browser rendering claim. Native
4-MS/s generated 1-kHz FM through every Pluto cutoff and WBFM BW choice passes;
malformed args rejected without stream reset. Squelch generated-FM regression
passes. C filter checks all coefficient variants for symmetry/DC/int32 bound,
60-kHz passband and stopband rejection, complex chunk invariance and bit identity
of baseline selectors to previous routines. No listening/RF selectivity claim.

Candidate hardware checks passed Pluto/Pi4f/Pi0a for every advertised analog
choice and cutoff, using representative products rather than every Cartesian
combination. Actual readback, PCM continuity, manual gain and NBFM squelch
preservation, new epoch and invalid-combination preservation verified. Audio
was discarded on 430.275 MHz. All installed devices also passed the actual
Receiver controller path (500k/1M NBFM + WBFM, invalid-request preservation and
confirmed Stop cleanup). Largest observed status payload below 3.5 KiB against
4096-byte protocol limit. Existing SDK/library/driver and original TX app intact.

Pi0a was initially unreachable because of the earlier isolation test; Jan powered
it on and it was built/tested/deployed successfully. Both Pis installed atomically
with .pre-advanced rollback retained. Identical binary hashes:
61026bc141537276436131db73f7d28b749b49c68636b1c2d93ba5999fbf65e4
Candidates retained at ~/src/plutosky-shared-ui-advanced-20261230/backend.
Jan applied the prepared persistent Pluto installer via his root password terminal.
Installed runtime hash verified:
65d0dee3db7febdc9fcc2736e0132537492c05f04a936952b5e2bceea563edc3
Non-root backend/shadow protections verified. No reboot/cold-boot claim.

Pluto flash was 232 KiB, below the installer's 256-KiB minimum. Generated installer
first copied and verified candidate in root-owned RAM, verified current frontend
release receiver-53af8f31eaf30a38 and prior gain release receiver-a36e6c5111b3ef88,
then verified/deleted ONLY obsolete receiver-b914bacdcbd0656f (capability-era
backup). It checked free space and ran normal atomic update/rollback. Current
advanced release is receiver-afe66d2578287798; previous frontend/gain releases
retained. Flash now 224 KiB: future updates need another deliberate review/prune
of obsolete backups; never delete current/last rollback. Accounts/network unchanged.
Bundle /tmp/plutosky-advanced-update; manifest advanced-update-manifest.json
records hashes and retained/deleted release IDs. Root terminal may be closed.

Final UI session44369 at http://127.0.0.1:63812/ (private token in terminal output),
final HTML loaded. All three profiles negotiate advanced v1 with reception stopped;
final checked target restored to the user's original Pluto. Launcher preserves
Pluto 92.6 MHz WBFM / system-default audio / 43% volume from
ui-pre-advanced-frontend-state.json. Fresh session wide/auto gain/squelch off.
No automatic broadcast reception. User clicks Start to listen.

Reports: advanced-{native,hardware-candidate,installed-controller,ui-negotiation}-
checks.json; advanced-squelch-regression.json; advanced-{pi0a,pi4f}-build.json;
advanced-update-manifest.json; native/ARM build manifests in local/pluto-rx-backend.
Hardware script /private/tmp/check_advanced_hardware.py supports host lists,
--installed and --smoke; controller script /private/tmp/check_advanced_receiver.py
supports explicit host lists. Durable tests are under tools/pluto_controller/ and
check_frontend_filter.c. Implementation/docs/evidence ready for commit.

## Pluto advanced WBFM endurance (2026-12-31)

Jan reported 34480 seconds (9h34m40s) WBFM with11 playback underruns and6 buffer
overflows, target300ms. Read-only live UI check at34556.301s confirmed same11/6,
Pluto92.6MHz WBFM, custom1MS/s DSP/800kHz analogBW/500kHz digital cutoff,
4MS/s hardware, automatic gain (then63dB). Backend queue drops, audio transport
drops, observed gaps, DSP resets and errors all0; device underflows0. Actual
playback buffer303.96ms, target300ms. Max observed packet gap1004.09ms and callback
gap16.72ms are recorded, not attributed to a specific cause. Hardware lost-pair
counter remains unavailable. Audibility/event timing not supplied. Reception
left running with no setting changes. Evidence:
local/pluto-controller/advanced-wbfm-endurance-20261231.json.

## Numeric RSSI — complete (2026-12-31)

Jan requested live numeric readout only. Added read-only source_rssi_get and
capabilities.rssi v1: unit/reference/calibrated=false/decimal_places. Pluto keeps
positive relative dB word (2 decimals), Caribou SDK nominal modem-input dBm
(0 decimals). No absolute antenna-power calibration, sign inversion, S-meter/bar,
trend, RSSI squelch or hardware-setting changes. SDK returns cached value on error;
adapter checks return status and discards it. Failed/invalid/nonfinite reads are
null and do not fault RX. Idle/file has null. Reads run on control thread before
I/Q queue mutex. Existing status poll is used; no setter/RPC/calibration added.
Desktop backend_age_ms tracks monotonic reply age (not hardware-measurement age).
UI Receiver health RSSI metric clears idle/busy/missing/stale>2500ms/disconnected,
hides legacy/file metadata, shows Relative/Nominal and uncalibrated. Zero valid.
56 Python tests pass (HTTP included), DOM-model RSSI/gain/frontend tests pass,
native zero-IQ replay never invents RSSI. Candidate all3 hardware NBFM/WBFM and
manual/auto gain checks pass, unchanged settings/epochs, audio discarded at430MHz.
Actual status payloads below3.6KiB. No listening/signal-calibration claim.

Pis installed atomically, .pre-rssi rollback retained, identical hashes:
05fd0feeef7d2a11407334d37a362adcf59a22a68028d4b5ddec98db6200f207
Installed Pi4f/Pi0a Receiver-path RSSI/freshness/Stop clearing checks pass.
SDK/library/driver/original TX application unchanged. Candidates/build metadata
~/src/plutosky-shared-ui-rssi-20261231. Pluto candidate tested in RAM:
f091decdda8e047f9aeb753a631258ea2635ff5fb2cadee6afa5d53aeff4652d
Jan applied the persistent bundle /tmp/plutosky-rssi-update and confirmed it works.
Installed Pluto hash verified equal to the candidate above; backend non-writable
by radio, shadow unreadable, flash free220KiB. No reboot test claimed.
Apply hash b47539622965663bde5dfe88d1d9a5914dda72972f6f49d74d008fb0e189b5e4.
Installer verifies candidate in root-owned RAM, pins current Advanced release
receiver-afe66d2578287798 and previous frontend receiver-53af8f31eaf30a38, then
verifies/deletes ONLY obsolete gain receiver-a36e6c5111b3ef88 to free space.
Normal atomic install/rollback follows. Manifest rssi-update-manifest.json.
Root activation verified on2026-12-31. Current release receiver-c12db2ce9b46bd13.
Future updates need deliberate obsolete-backup review/pruning to meet256KiB minimum.

Old UI44369 at63812 cleanly stopped. RSSI UI1916 running at127.0.0.1:58363
(private token in terminal), final HTML loaded, reception stopped.
Latest saved pre-stop session ui-pre-rssi-state.json is Pi0a92.6WBFM, custom
1MS/s/800kHz/500kHz, outputdevice3 and43% volume; squelch requested400/700 true
but WBFM bypasses it. Ignored launcher preserves station/output/volume.
Fresh sessions use default wide/auto gain/squelch off; no automatic broadcast start.
Initial checked target was Pi0a. Both Pis negotiate nominal RSSI dBm metadata.
After activation Jan started Pluto92.6WBFM/Wide and confirmed the readout works.
Live UI check: RSSI95.75dB relative, reply age845.87ms, elapsed252.24s, backend
errors0. Reception left running unchanged. All3 deployed RSSI capability now
verified. No user passwords/root keys known.
Implementation/docs/evidence committed as55d2356; activation evidence recorded
in rssi-pluto-activation-checks.json. Installed Pluto Stop check was not repeated
to avoid interrupting the confirmed live session; candidate Stop clearing was
already covered. Hardware script /private/tmp/check_rssi_hardware.py supports
explicit hosts / --installed; candidate checks complete.
Reports rssi-{native,hardware-candidate,installed-controller,ui-negotiation}-checks.json,
rssi-{pi0a,pi4f}-build.json; native/ARM manifests local/pluto-rx-backend.

## Pluto hardware I/Q rate + clock diagnostics (2026-12-31)

Jan approved actual clock-chain diagnostics followed by one additional validated
hardware-rate option. Added Pluto3MS/s alongside proven4MS/s (preset/fresh default).
Caribou independent hardware selection remains absent;500k/1M DSP setting manages
its modem output. Native1MS/s hardware/FIR loading remains future work. No kernel,
FPGA, SDK/driver, FIR-bank loading or original TX application changes.

Read-only clock_chain v1 exposes AD9361 driver RX/TX path arrays [BBPLL,ADC/DAC,
R2/T2,R1/T1,RF/TF,RXSAMP/TXSAMP], actual capture rate and FIR booleans. Caribou
kind at86rf215_fixed_sdk reports documented32→4MS/s fixed architecture and SDK-
verified500k/1M output, empty TX path, null programmable-FIR flags. UI Clock &
filter chain details distinguish these bases and clear stale/idle/busy/file/
disconnected data. Hardware I/Q selector appears only with advertised metadata;
presets choose4MS/s, editing selectsCustom, DSP rate/filter controls remain linked.

Optional hardware_iq_rates v1 advertises default_hz and exact rates_hz. Configure
syntax adds optional PHY_HZ after custom DSP/BW/cutoff. JSON custom frontend may
include integer phy_rate_hz; older backends keep their legacy command when no
independent rate is supported. Invalid/unadvertised values rejected before stop;
applied hardware rate verified. Capture restart resets counters/audio epoch.

Pluto3MS/s driver readback: BBPLL1152MHz, ADC36MS/s,36→12→6→3MS/s, TX same rate,
RX/TX programmable FIR bypassed.4MS/s reads BBPLL1024MHz, ADC32MS/s,32→16→8→4.
3MS/s uses original new64-tap Q15 Blackman factor3 coefficients250/375/500kHz to
1MS/s, then existing factor2 stage for500kS/s. Baseline4M path remains bit-identical.
Adapter saves TX rate/BW/FIR flags, requires equal saved RX/TX rates and bypassed
FIRs before changing anything, restores RX/capture settings and verifies coupled
TX rate/BW/FIR state. No direct writes to TX attributes. Reversible sysfs preflight
and capture tests verified original30.72MS/s/18MHz RX/TX state restored afterward.

Validation:60 Python tests including metadata/types, extended/legacy serialization,
prevalidation/default roundtrip and hardware-readback mismatch cleanup. JS DOM-
model tests hardware selector3/4, mode/DSP changes, preset restoration, managed
Caribou mode, clock kinds/stale states and RSSI/gain/frontend regressions pass.
No rendered-browser claim. Native generated1kHz FM through all software cutoffs
at3M and4M passes; malformed inputs rejected. C FIR tests symmetry/DC/int32 bound,
complex chunk invariance and baseline bit identity pass.3M WBFM filter checked
at350kHz passband and650kHz stopband. Actual status serializer capacity test emits
complete fault JSON instead of truncation. Observed live status payloads<3.8KiB
against4096-byte wire limit. Caribou candidate/installed checks pass, RSSI preserved.

Short test-band WBFM A–B–A benchmark (20s each, audio discarded):4M reader CPU
0.5581,3M0.4951,4M0.5588 of one core. DSP CPU0.9781/0.9614/0.9758.3M delivered
~1MS/s post-decimation and48kPCM/s, NBFM500k also verified. No I/Q/transport drops,
gaps or backend errors. This indicates~11.3% lower reader CPU, modest total CPU
saving, and25% lower hardware I/Q traffic. ADC clock increases32→36MS/s; no power
consumption claim. Benchmark exact candidate hash is recorded; final binary adds
only the status-capacity guard afterward and passes installed controller checks.
No long3MS/s soak/listening acceptance yet;4MS/s remains baseline.

All3 backends deployed. Pis atomic install with .pre-rate rollback retained;
identical hashes901993894df773139a283e197ebdccbb8f8401ada827c5d4efef4bdd045dc3d8.
Pluto installed hashcc27524b4e963b9e4fe778fafa67a4948def3fa6f3e2956e68b88b34200a03a6.
Non-root backend/shadow protections verified. Jan ran persistent root installer;
first attempt verified/deleted ONLY older frontend receiver-53af8f31eaf30a38 then
stopped at minimum-space guard because JFFS2 had not yet reported reclaimed blocks.
Runtime RSSI version remained intact. Once312KiB free was visible, Jan reran the
same verified installer and it completed. Current release receiver-5d7896ff306bbaaf;
prior RSSI receiver-c12db2ce9b46bd13 and Advanced receiver-afe66d2578287798 retained.
Flash now216KiB: next update needs deliberate obsolete-backup review/pruning.
Canonical upgrade.sh now waits up to9 one-second pauses for space, still requires
256KiB, and fails boundedly. check_upgrade_space.py simulates ready/delayed/low
space; tests pass. This fix is for future bundles: this deployed apply.sh used
the original immediate guard and succeeded on retry. Future private prepare
scripts must move the entire new marked bounded-space block after verified prune,
rather than match the old two-line guard. No reboot/cold-boot claim.

Final UI85561 at http://127.0.0.1:61597/ (private token in terminal output), stopped
on original Pluto92.6WBFM, saved output/43% volume. All3 readonly UI capability
checks pass; final checked targetPluto. Actual installed controller path3MS/s
NBFM/WBFM and both managed-rate Pis verified; cleanStop confirmed. User starts
reception; no automatic broadcast playback. Root terminal may be closed.
Reports hardware-rate-{preflight,pluto-candidate,candidate-controller,
installed-controller,ui-negotiation,native-3m,native-4m}-checks.json (preflight
file is hardware-rate-preflight.json), hardware-rate-{pi0a,pi4f}-build.json and
hardware-rate-update-manifest.json. Build manifests under local/pluto-rx-backend.
Private QA scripts /private/tmp/check_rate_hardware.py and check_rate_receiver.py.
