# Reusing the CaribouLite radio architecture

Date: 2026-12-29. Status: initial source assessment and proposed migration plan.
No CaribouLite source or radio firmware has been changed for this plan.

## Goal and scope

Jan's objective is to reproduce the functionality of the existing CaribouLite
radio application on PlutoSky, reusing as much existing code as practical.
SDR++ is a diagnostic tool, not the target application. Further SDR++ tuning is
secondary unless it supplies evidence needed by the new application.

The architecture should allow an Ethernet connection between components. The
Jan subsequently expressed a preference for the Controller ↔ Backend split,
with DSP near the radio and control/status/audio crossing Ethernet. The first
on-board feasibility measurement is recorded below. This does not yet validate
every mode or the complete live backend.

## Initial implementation progress

The [NBFM benchmark](../tools/pluto_nbfm_bench/README.md) compiles unchanged
CaribouLite DSP sources through the public audio API. Native offline checks and
an actual Cortex-A9 replay run passed. Translation plus DSP used about 42–48%
of one core at 1 MS/s, with no 10 ms processing budget misses in those runs.
The ARM output recovered the captured 600 Hz tone. A guarded 30-second local
live test then passed at 1 MS/s: 42.3% of one core for translation plus DSP,
zero 10 ms processing-budget misses, and stable 600 Hz audio after settling.
A sub-millisecond startup clipping transient needs a future playback mute policy.
Original RX settings were restored and the receiver left idle. No full shared device
abstraction, controller network service, or live queue instrumentation is yet
implemented.

Subsequent implementation: [the persistent RX backend](../tools/pluto_rx_backend/README.md)
now owns local IIO capture directly, queues framed IQ to the reused DSP, exposes
local lifecycle/status commands, and restores RX settings on stop. Native
overload/lifecycle tests and actual-board DMA capture/cleanup checks passed.
Recorded-file tone recovery passed. After Jan confirmed the transmitter was on,
the new backend also passed a 30-second live 600 Hz tone check, with no
application queue drops, observed gaps, clipping or processing-budget misses.
The first [portable SSH controller and audio path](../tools/pluto_controller/README.md)
is now implemented. Its controller must deploy on macOS, Windows and Linux;
the hardware-specific backend remains Linux software. Mac playback and
disconnect cleanup have been tested, and the user confirmed live CaribouLite
test-tone reception and demodulation from the MacBook controller on 2026-12-29.
The user also confirmed live NBFM reception and audible 600 Hz tone playback
in both Windows and Ubuntu UTM VMs on the MacBook, completing user-verified
live reception on all three target platforms. Native packaging remains pending. TX and full mode/control parity are still future steps.

## Existing implementation reviewed

Update 2026-12-30: the browser receiver UI now selects PlutoSky or CaribouLite.
The [CaribouLite HiF adapter](../tools/cariboulite_rx_backend/README.md) reuses the
receiver engine, SSH audio framing and desktop playback with a separate SDK
source implementation. On Pi4f, NBFM/WBFM test-band receive, retuning, stop,
reconnect, ownership exclusion and SSH-disconnect cleanup passed. One HTTP UI
instance switched between both actual radios. These checks discarded audio;
audible CaribouLite broadcast acceptance remains pending. TX and full mode/control
parity remain future work. The initial assessments below are historical.

The sibling checkout is `/Users/janhabraken/src/cariboulite`.

| Area | Evidence in that checkout | Reuse assessment |
| --- | --- | --- |
| Independent controller/backend | `docs/radio-control.md`, `software/libcariboulite/tools/radio_backend/` | Preserve command semantics and lifecycle where applicable. Current command/status transport is local AF_UNIX/SOCK_SEQPACKET, with same-UID checks; it is not already an Ethernet service. |
| Standalone receive DSP | `software/libcariboulite/src/audio_demod.h` | Device-independent processing interface with consumed/produced counts and explicit reset. Current interface enumerates NBFM, WBFM, AM, USB, LSB, CW. Validate each reused mode independently. |
| Transmit DSP | `software/libcariboulite/src/audio_mod.h` and waveform implementations | Reuse algorithms and tests; current interface includes NBFM, AM, USB, LSB, CW. Older architecture research describing NBFM-only TX is historical. |
| Audio/IQ representation and queues | `iq16.h`, `pipeline_transport.h`, audio source/sink interfaces | Useful contracts: signed I-then-Q pairs and 48 kHz mono audio in 10 ms frames. Define scaling explicitly; a matching C struct does not establish a portable wire format. |
| RX/TX pipelines | `rx_pipeline.h/.c`, `tx_pipeline.h/.c`, workers | Refactor rather than copy unchanged: direct CaribouLite handles, SMI operations, modem/FPGA control, calibration assumptions and scheduling remain embedded. |
| Rate policy | `radio_rates.h` | Current native rates derive from 4 MHz / divider. Do not treat arbitrary Pluto rates as supported by existing DSP. Start at the already shared 1 MS/s rate. |
| Audio and platform integration | ALSA source/sink and Linux runtime helpers | Reusable on suitable Linux hosts; a Mac backend needs audio/platform adapters. |

## Two independent boundaries

### Radio hardware versus application backend

Introduce a narrow radio-device interface for capabilities, checked configuration,
actual rate/frequency readback, RX reads, TX writes, stream start/stop, partial I/O,
discontinuity reporting and statistics.

Implementations can include:

- CaribouLite adapter, containing its SMI, FPGA, modem, calibration and sample
  packing details.
- Pluto adapter, using libiio locally or its existing IP backend. Remote IIO
  already provides a first Ethernet path; a custom IQ protocol is not required
  for the first prototype.
- File adapter for deterministic playback and offline regression checks.

The shared DSP receives a documented sample format and scale. Hardware-specific
TX marker bits and RF control operations must stay outside portable modulation.
Expose hardware capabilities rather than pretending both radios have identical
gain, power, channel, duplex, frequency or timing behavior.

### User-facing controller/audio versus radio backend

Two deployment options should remain explicit:

1. **Backend and DSP near the radio:** Ethernet carries commands, status and
   demodulated audio/microphone audio. At 48 kHz mono S16, each audio direction
   requires 768 kbit/s of payload. A separate, reduced-rate spectrum stream can
   be added when needed. Running this backend on Pluto itself requires a cross
   build, dependency audit and CPU/memory measurements; it is not yet validated.
   A Linux companion host is another placement.
2. **Backend and DSP on a remote host:** Ethernet carries radio control and IQ,
   initially through libiio for Pluto. Signed16 IQ costs 32 Mbit/s at 1 MS/s and
   128 Mbit/s at 4 MS/s before overhead, per direction/channel. This keeps DSP
   off the embedded board but makes sustained network delivery important.

These are deployment choices over shared interfaces, not necessarily different
DSP implementations. Keeping UI remote does not require keeping DSP remote.

## Contracts needed before a network implementation

- Explicit sample encoding, endianness, I/Q order, amplitude scale and actual
  sample rate, including exact fractional rates where relevant.
- Bounded queues, target latency, overrun/underrun counters, partial I/O rules,
  cancellation and recovery behavior.
- Stream epochs and explicit discontinuities after restart, retune or rate
  change. Sequence/sample indices where available; do not claim exact lost
  sample counts or hardware timestamps if the hardware does not provide them.
- DSP reset/recovery policy on gaps, independent of packet sizes. Larger
  transport reads may feed the existing smaller processing frames.
- Hardware-paced TX and radio-side TX-off behavior on disconnect or starvation,
  with single-owner control. Reuse lifecycle semantics without transferring
  CaribouLite-specific driver assumptions to Pluto.
- Audio clock adaptation for independent capture, playback and radio clocks.
- For a custom network control/audio service, versioned framing, bounded inputs,
  client authorization and reconnection behavior. Existing Unix socket peer
  credentials do not translate into network authentication.

## Proposed implementation order

1. Inventory the current application's modes and controls as the parity baseline;
   distinguish portable behavior from CaribouLite-only functions.
2. Build an offline RX harness using the existing CaribouLite NBFM DSP against
   the verified Pluto IQ capture. Establish scaling, rate, output tone, and
   arbitrary-chunk processing equivalence before adding live transport.
3. Implement an RX-only Pluto/libiio adapter at 1 MS/s, feeding that same DSP
   through bounded queues with explicit stream statistics. Verify the 600 Hz
   conducted test and gap handling without SDR++ in the path.
4. Bind the existing control/status semantics through the hardware interface;
   choose the first host/audio placement and implement its platform adapters.
5. Add TX through the same abstraction, starting with controlled conducted tone
   tests, explicit TX-off, partial writes, underrun and disconnect behavior.
6. Add the remaining modes and controls against the parity baseline, preserving
   existing CaribouLite regression tests and validating each hardware adapter.
7. Introduce a new Ethernet command/audio or IQ protocol only where the chosen
   deployment needs it and established transports do not meet the requirements.

The first acceptance milestone is clean 600 Hz NBFM reception through reused
CaribouLite DSP from Pluto samples, with measured continuity and no SDR++
dependency. Existing SDR++ buffer fixes are evidence, not the final architecture.
