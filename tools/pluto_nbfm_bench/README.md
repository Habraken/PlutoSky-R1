# Pluto NBFM reuse benchmark

This is the first receive-only feasibility step for running the CaribouLite
backend/DSP near the Pluto radio. It compiles the existing CaribouLite public
audio-demodulator API and DSP sources unchanged, without linking its hardware
library, SMI driver, ALSA, controller, or SDR++.

## Contract and scope

- Raw little-endian signed16 interleaved I/Q input (four bytes per pair).
  The verified Pluto capture contains sign-extended 12-bit values in these words;
  no additional gain scaling is needed for this NBFM tone check.
- Start at 1 MS/s, a rate supported by both projects. The existing DSP does not
  support arbitrary Pluto rates, including 1.5 MS/s.
- A separate optional frequency translator precedes the unchanged DSP. Its
  offset argument is signal frequency minus LO: `--offset -50000` translates a
  signal 50 kHz below the LO to zero. Oscillator state persists across chunks.
- Default blocks are 10,000 pairs, representing 10 ms at 1 MS/s. Set block size
  explicitly at other rates if 10 ms blocks are wanted.
- Optional output is **raw mono S16 PCM at 48 kHz**, not a WAV file.
- No transmitter access, playback, scheduling changes or radio configuration
  occur in the executable. It reads a file or stdin. Capturing live samples is a
  separate producer process for this first milestone.

The JSON reports thread CPU time, processing wall time (including translation),
DSP/mixer wall time, per-block mean/p99/max and missed signal-duration budgets.
File/pipe reading and PCM writing are outside processing timing; total elapsed
time includes them. Percent CPU is processing CPU seconds divided by delivered
signal seconds, expressed as a percentage of one core. This is not whole-system
CPU utilization or an endurance guarantee. Clock-call overhead is included.
Per-block timings are retained for the first 100,000 blocks; aggregate counters
continue thereafter. Repeated replay resets DSP/NCO at each file boundary;
it is a CPU workload, not a phase-continuous concatenated RF recording.

Input without hardware sequence/timestamp metadata cannot establish how many
samples were lost upstream. A blocked input read is not by itself proof of a
hardware overrun. This harness does not yet implement a live bounded queue or
an IIO adapter with device error/continuity metadata.

## Build and offline checks on the Mac

From the PlutoSky-R1 root, with the sibling CaribouLite checkout present:

```sh
python3 tools/pluto_nbfm_bench/build.py --output local/pluto-nbfm-bench/bench-macos
python3 tools/pluto_nbfm_bench/check.py local/pluto-nbfm-bench/bench-macos \
  --capture /tmp/pluto-rx1.iq --report local/pluto-nbfm-bench/offline-checks.json
```

`check.py` requires NumPy. It verifies synthetic FM, the optional real capture,
byte-identical PCM across regular and odd input chunk sizes, and rejection of
empty, incomplete-pair and unsupported-rate inputs. Build manifests record the
compiler, command, CaribouLite commit, source/header hashes and binary hash.
Use `--cariboulite PATH` to select another checkout; source files are not copied
or modified. Their existing licensing continues to apply.

## ARM Linux build

The first build used the official Zig 0.15.2 macOS ARM64 compiler package, saved
under `local/toolchains/` and verified against the SHA-256 from the official
download index. Zig supplies the cross compiler and musl runtime; nothing was
installed globally. This static binary needs no new libraries on the Pluto.

```sh
ZIG_GLOBAL_CACHE_DIR=/private/tmp/plutosky-zig-cache \
ZIG_LOCAL_CACHE_DIR=/private/tmp/plutosky-zig-local \
python3 tools/pluto_nbfm_bench/build.py \
  --cc 'local/toolchains/zig-aarch64-macos-0.15.2/zig cc -target arm-linux-musleabihf -mcpu=cortex_a9' \
  --static --output local/pluto-nbfm-bench/bench-armv7
```

The target is 32-bit ARM Cortex-A9 Linux hard-float, not ARM64. The ELF was
successfully executed on the actual Pluto. No explicit NEON rewrite or
`-ffast-math` was introduced; benchmark the actual build, not a presumed
optimization level.

## Running on Pluto

The initial deployment is temporary:
`/tmp/plutosky-nbfm-bench-20261229`. Firmware and boot files are unchanged.
Use the board's current IP for SSH/SCP; it has changed during this project.

File replay in the Pluto shell:

```sh
/tmp/plutosky-nbfm-bench-20261229 --input /tmp/pluto-rx1.iq \
  --rate 1000000 --offset -50000 --repeat 30
```

Live RX requires all other radio clients to be stopped, the hardware rate checked
at 1 MS/s, and a known LO/offset. Do not silently use the selected GUI rate or
reconfigure a radio currently owned by another client. Once configured, a first
local pipeline is provided by `run_live.sh`, copied to the board separately:

```sh
sh /tmp/plutosky-run-live-20261229.sh /tmp/plutosky-nbfm-bench-20261229 -50000 30000000
```

The runner discovers the IIO devices, refuses an active buffer, checks both
reported sample rates, creates a private temporary FIFO and runs acquisition
and DSP separately. It checks both exit codes and preserves metrics and
acquisition errors and demodulated PCM in a unique temporary directory. It does not configure the
radio or start a transmitter. Clients must remain stopped throughout the run;
the initial idle check is not a cross-application ownership lock. The runner is
paired with `session.sh` for the conducted 430.100 MHz tone test. That wrapper
saves the existing RX rate, LO, bandwidth and gain mode, applies 1 MS/s,
430.150 MHz LO, 1 MHz bandwidth and fast-attack AGC, then restores saved settings
on completion or error. It changes no TX settings. The scripts use temporary
paths on the tested board and are a benchmark, not a production radio owner.

## First measured results, 2026-12-29

- Native acceptance checks passed, including recovery of the captured 600 Hz
  tone and exact PCM equivalence across 10,000- and 997-pair chunks.
- Actual Pluto replay: 30 million pairs, 3,000 blocks, 30 seconds represented.
  Processing required **42.449% of one core**, including the general double-
  precision frequency translator. Mean block wall time **4.239 ms**, p99
  **4.355 ms**, max **4.548 ms**, zero blocks exceeding 10 ms.
- Mixer and DSP wall totals were approximately equal (6.326 s and 6.392 s).
  This identifies a future optimization opportunity; it is not a requirement
  to optimize before measuring the complete live path.
- A separate short Pluto run used 48.284% of one core, max block 5.832 ms;
  results depend on load and run conditions. A radio receive buffer was active
  at 1.5 MS/s during the follow-up state check; replay did not interrupt it.
- PCM generated by the ARM executable was copied back and measured:
  **600.014 Hz**, approximately **99.48%** of the 100–5000 Hz spectral power
  within 590–610 Hz after settling. Mac and ARM outputs agree in tone quality.
- Queue occupancy, long-duration behavior and network audio are not established
  by these replay measurements. The first live result follows below.

Evidence is in `local/pluto-nbfm-bench/`, including build manifests,
`offline-checks.json`, `pluto-replay.json`, and `pluto-audio-check.json`.

## First local live RX result, 2026-12-29

Jan stopped SDR++, then enabled a CaribouLite NBFM tone at 430.100 MHz, reported
TX level -12 dBm through a nominal 70 dB link (nominal -82 dBm at RX, not an
independent power measurement). The receiver was verified idle before the run.
The session wrapper temporarily changed RX from 1.5 to 1 MS/s and bandwidth
from 1.5 to 1 MHz; LO remained 430.150 MHz and gain mode fast_attack.

Acquisition ran on Pluto using local IIO, 65,536-pair capture buffers and a
private FIFO into 10,000-pair DSP blocks. No raw IQ crossed Ethernet. Wi-Fi/SSH
was used only for control and later evidence transfer. Both producer and DSP
returned exit status 0; acquisition stderr was empty.

| Measurement | Result |
| --- | --- |
| Delivered IQ | 30,000,000 pairs at 1 MS/s |
| Demodulated PCM | 1,439,999 samples at 48 kHz |
| Acquisition/DSP elapsed time | 30.111 seconds |
| Translation + DSP CPU | 42.303% of one core |
| Processing block mean / p99 / max | 4.226 / 4.382 / 5.172 ms |
| Blocks exceeding 10 ms processing budget | 0 of 3,000 |
| Tone after startup | 600 Hz in all 298 evaluated 100 ms windows |
| Minimum 590–610 Hz spectral fraction in those windows | 99.31% of 100–5000 Hz power |
| PCM RMS range in those windows | 3214–3224 counts |

There were 18 full-scale PCM samples between 0.167 and 0.771 ms after startup,
consistent with a startup transient. No subsequent clipping was found; do not
describe the entire capture as transient-free. A future playback backend needs
an explicit settling/mute policy. The post-settling audio checks found no
interruption comparable to the prior SDR++ recording. They are not an exact
hardware lost-sample counter or proof of arbitrary-duration continuity.

The longest input-read wait was 134 ms, including startup/burst delivery. Input
read timing is not audio latency. The 42.303% figure excludes the separate
iio_readdev process, kernel acquisition work, audio output and network services.

Readback after cleanup confirmed the original rate 1.5 MS/s, LO 430.150 MHz,
bandwidth 1.5 MHz, gain mode fast_attack, and buffer disabled. The radio was
left idle. No firmware, kernel, or persistent configuration was changed.

Evidence: `local/pluto-nbfm-bench/live-test-setup.json` and
`local/pluto-nbfm-bench/pluto-nbfm-live.iBBBBB/` containing metrics, acquisition
log, raw PCM, a WAV wrapper for listening, audio checks, and session results.
