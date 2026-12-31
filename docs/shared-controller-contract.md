# Shared receiver contract and connection profiles

## Inventory and independence

Jan has **five CaribouLite boards: four reconstructions and one original**.
They can be installed on **pi0a-trixie, pi0b-trixie, pi4f-trixie or
pi4g-trixie**. There is no permanent board-to-Pi assignment in the controller.
Pi4f and Pi0a have been deployed and checked with the shared adapter; Pi0b and
Pi4g have not yet been provisioned or tested for it. This is not validation of
every board/Pi combination.

A saved connection describes a host endpoint, not a particular board:

```json
{
  "id": "controller-generated-identifier",
  "name": "CaribouLite on a Pi",
  "radio": "cariboulite",
  "host": "pi@192.0.2.10",
  "backend": "/home/pi/.local/bin/cariboulite-rx-backend",
  "identity_file": ""
}
```

Names, logins, IPs or SSH aliases, backend paths and optional local identity-file
paths are editable. Board UUID, Raspberry Pi model, construction type and
calibration do not belong in this schema. The backend/SDK handles hardware
specifics. Moving a board requires no new controller implementation; edit the
endpoint only if its connection changes.

The local JSON file has `version: 1` and `profiles: []`. Writes use a flushed,
closed temporary file and atomic replacement. The default is
`local/pluto-controller/profiles.local.json`, excluded from Git; `--profiles PATH`
selects another file. No passwords or private-key contents are saved. An identity
file is a reference for SSH, not a key copied into the profile. Each desktop
keeps its own profiles and credentials.

## Backend capabilities

PSR1 framing and receiver-control version 1 remain unchanged. `status` now adds
`capabilities` with its own `version: 1`:

| Field | Meaning |
| --- | --- |
| `available` | This adapter supports the detected product |
| `model`, `device_id` | Reported model and board identity when available |
| `host` | Backend host's hostname, separate from board identity |
| `channel` | Channel implemented by this adapter: RX1 or HiF |
| `modes` | Receive modes implemented by the backend |
| `frequency_ranges_hz` | Inclusive signal-frequency ranges implemented by this adapter/contract |
| `controls` | Implemented controls; currently RX, frequency and mode |
| `audio_rate_hz`, `audio_channels` | Wire PCM format: 48000 Hz, mono |
| `tx` | False for this receive-only implementation |

These describe the implemented adapter, not every hardware/SDK feature. The
first CaribouLite adapter still supports 6G/HiF, NBFM and mono WBFM only. Other
products, channels, modes, controls and TX need their own work and validation.

CaribouLite discovery reads the SDK's boot-time device-tree HAT metadata without
initializing radio hardware. Every new SSH session discovers the attached board;
no Pi-name lookup table or saved board assignment is used. A board change is
reflected after the host boots with it. Pluto firmware may expose no board serial;
an empty ID is shown as unavailable, not replaced with the host address.

The controller checks control/capability versions, availability, frequency
ranges, modes and PCM format before capture. The backend also validates requests
and actual readback. Unsupported retunes are rejected without stopping a working
session. Older Pluto backends without capabilities retain basic reception with
an explicit legacy notice. Unknown capability versions and incompatible audio
formats fail clearly before capture.

## Noise-squelch extension (feature version 1)

Backends advertise `noise_squelch` in `controls` and provide a separate
`capabilities.noise_squelch` object. It declares feature `version: 1`, applicable
`modes: ["nbfm"]`, default enabled=false, default opening/closing values, and
integer min/max/step limits. Version 1 uses **0.001 normalized noise RMS** units:
`open_milli=200` means 0.200 RMS. These are discriminator-noise values, not dBm,
RF sensitivity claims or desktop audio levels. Valid values satisfy
`1 <= open_milli < close_milli <= 8000`; defaults are 200/300 in the current DSP.

The ordered control request is:

```text
squelch ENABLED OPEN_MILLI CLOSE_MILLI
```

`ENABLED` is 0 or 1. Parsing/range validation completes before any state changes.
Enabling is rejected in WBFM; disabling may clear the saved NBFM preference.
The DSP reads a coherent setting set at a block boundary without stopping RF or
changing the stream epoch. Status reports:

| `squelch` field | Meaning |
| --- | --- |
| `supported` | Whether the current mode supports the detector |
| `requested` | Accepted enabled/open/close settings |
| `applied` | Settings actually processed by the DSP; null while idle/inapplicable |
| `pending` | Active NBFM DSP has not yet acknowledged the latest settings |
| `gate` | off, open, closed, idle, pending or not_applicable |
| `noise_rms` | Current normalized detector measurement; null when unavailable |
| `muted_samples` | Samples processed with the squelch gain fully closed |

The controller waits for applied readback on live updates, rather than treating
an echoed request as proof of application. Framed command rejections are
nonfatal and leave the existing stream/settings usable; transport faults or
inconsistent applied readback still trigger cleanup. The UI distinguishes
unapplied edits, pending application and the reported gate state. It hides the
control for absent/unsupported feature versions and disables it in WBFM.

Both radio adapters use the existing CaribouLite NBFM noise detector: raw 48-kHz
discriminator samples before de-emphasis, audio filtering/gain and desktop volume,
20-ms noise-power averaging, opening/closing qualification and hysteresis.
Gate transitions fade over approximately 5 ms. Detection continues while bypassed;
closed squelch transmits silence at the normal PCM rate, preserving playback
clocking. Gaps/restarts reset detector history. WBFM bypasses the detector.
Settings are session controls, not saved board assignments or profile credentials.
New connections default off unless the user explicitly supplies enabled settings.

## UI and SSH behavior

Select **Saved connection** to populate family, address, login, backend and
identity-file reference together. Switching/editing is disabled while receiving.
**New connection** makes an independent target from the current fields;
**Save connection** persists it and **Delete saved connection** removes only
that local entry.

**Check connection** queries status over SSH, displays the attached board/host
and supported modes/ranges, then disconnects without configuring/capturing RF or
opening audio. Start always discovers again. Editing/switching a target clears
its displayed identity until the new target is checked. Requested station values
remain separate from verified running values.

SSH authenticates the host. A board UUID identifies attached hardware and never
replaces host authentication. Use per-host SSH configuration or an optional
profile identity-file reference for different keys. An IP-based target connects
to that IP; a separate SSH alias may resolve a hostname.

## Accounts and deployment

A uniform `radio` account on the Pis is an optional deployment convention, not a
controller requirement. Pluto currently uses `radio`; Pi4f and Pi0a use `pi`. No Pi users
were created for this milestone. A future receiver account needs the SDK's
device permissions and a readable matching library/backend; neither identical
UIDs across hosts nor unrestricted root access is required. Update the target's
login/path when provisioning it.

The Pluto upgrade retains a previous compressed-backend generation, switches
archive/checksum pointers together and refreshes the runtime binary with RX
stopped. It also reapplies standard `/dev/null` permissions at boot: the inspected
firmware's root:root 0660 prevented shell redirection by `radio`. Root installation
is separate from ordinary controller access; accounts, keys, networking and TX
permissions are unchanged.

## Feature progression

Define shared semantics/readback, add backend capabilities and adapter support,
then expose controls when supported. Run common protocol/controller tests plus
actual-radio tuning, cleanup and listening checks. Track adapter validation and
desktop-platform validation separately. The receiver-quality comparison remains
parked until suitable feature parity and a controlled RF setup are available.

### RX hardware gain, version 1

`capabilities.rx_gain` advertises `version:1`, `modes:["auto","manual"]`,
`default_mode:"auto"`, `units:"milli_db"`, `live:true` and
`limits_scope:"running_station"`; `controls` includes `rx_gain`. Unknown versions
hide gain controls. File replay has no hardware gain. Every fresh backend session
starts automatic; gain is not stored in connection profiles.

RPC: `gain auto` or `gain manual SIGNED_MILLI_DB`. Status `gain` contains
`available`, `requested:{mode,gain_mdb}`, `applied:{mode,gain_mdb}` (or null),
`limits:{min_mdb,max_mdb,step_mdb}` (or null), and `limits_frequency_hz` (RF LO).
Automatic requested gain is null; applied gain is the current hardware readback
and may vary. Manual values must match the current range and step exactly.
Start reception in automatic mode to discover limits. Missing limits disable
manual control while automatic control remains available with valid readback.

The adapter validates before writing, verifies the hardware afterward, and
restores/verifies the previous setting if the update fails. A verified rejection
preserves RX; uncertain rollback faults and stops RX. Live gain changes do not
retune, change sample rate/frontend bandwidth, or restart the audio epoch.
Manual settings persist across retunes within the same backend session and are
revalidated against the new station before capture. An unsupported setting faults
that retune; reconnecting starts automatic again.

Pluto uses fast-attack AGC and frequency-dependent driver limits. CaribouLite uses
its modem AGC and SDK limits (currently 0–69 dB in 3 dB steps). These are different
AGC implementations, not interchangeable calibration references. Gain is not
signal strength or desktop audio volume. Channel/frontend bandwidth selection
remains deferred until mode, sample rate and hardware constraints are specified.

### Receiver frontend profiles, version 1

`capabilities.frontend_profiles` advertises `version:1`, `default:"wide"`,
`restart_required:true`, and `profiles`. `controls` includes `frontend_profiles`.
Each profile contains `id`, `label`, `modes`, `phy_rate_hz` (hardware complex I/Q
output rate, not internal ADC clock), `rate_hz` (DSP input), `bandwidth_hz` (full
analog bandwidth), and `digital_cutoff_hz` (one-sided nominal low-pass cutoff,
not a guaranteed flat passband). IDs are bounded ASCII tokens. Unknown versions
or malformed metadata hide the control. Profiles belong to the backend/radio
family, never a particular board UUID or Pi host.

| Profile | Modes | Pluto hardware → DSP | CaribouLite hardware → DSP | Analog bandwidth |
|---|---|---|---|---|
| `wide` (baseline/default) | NBFM, WBFM | 4 → 1 MS/s | 1 → 1 MS/s | 1 MHz |
| `voice` | NBFM | 4 → 0.5 MS/s | 0.5 → 0.5 MS/s | 200 kHz |
| `broadcast` | WBFM | 4 → 1 MS/s | 1 → 1 MS/s | 800 kHz |

Pluto retains the proven 4-MS/s PHY/FPGA configuration. Its existing factor-four
FIR produces 1 MS/s; voice adds a factor-two 64-tap Q15 Blackman sinc with nominal
175-kHz cutoff. CaribouLite voice uses the modem's 500-kS/s output and 125-kHz
post-filter cutoff. Other profiles use nominal 500-kHz digital cutoff. These
filters differ in response; equal labels do not imply equal RF performance.
Hardware readback/configuration validation is not a calibrated selectivity test.

The station offset remains +50 kHz for NBFM and +250 kHz for WBFM; frontend
profiles include room for that offset and the wanted modulation. The NBFM voice
frontend is still much wider than the demodulator's channel filter. It changes
acquisition filtering/rate, not NBFM channel bandwidth or desktop audio rate.
PCM remains 48 kHz mono. Frame duration remains 10 ms at either DSP rate.

RPC: `configure SIGNAL_HZ MODE [PROFILE_ID]`. An omitted ID retains the current
profile (fresh session: `wide`). The complete station/mode/profile combination is
validated before stopping RX. A valid change stops capture, restores saved source
settings, configures/reopens the selected frontend, verifies hardware state and
starts a new audio epoch. Counters reset. Manual gain and squelch requests persist
within the session. A hardware apply/readback/restore failure faults and stops
RX; the source attempts restoration of saved hardware settings. It does not
silently substitute a different profile or automatically resume an old stream.

Status `frontend` contains `requested:PROFILE_ID` and `applied` (null when idle,
replaying a file or hardware readback unavailable). Applied contains the ID and
all four numeric profile fields. The desktop validates applied values against
the advertised selection. Driver rates, analog bandwidth and CaribouLite digital
cutoff are read back; software rate/cutoff report the selected compiled filter.
CaribouLite must apply bandwidth before rate/cutoff because the SDK bandwidth
setter resets cutoff; cleanup uses the same order and verifies saved values.

The HTTP Start/Apply station actions accept `frontend:PROFILE_ID`. New backends
receive the atomic extended configure request; legacy backends receive the old
command when no explicit profile is requested. The UI preserves pending edits,
limits options by mode, shows planned/applied values, and hides hardware frontend
controls for file replay. Native file replay can exercise digital profiles for
regression tests; it never claims analog settings were applied.

### Advanced frontend controls, version 1

The optional additive `capabilities.frontend_controls` object contains
`version:1`, `restart_required:true`, and `options`. `controls` includes
`frontend_controls`. Each option group advertises `modes`, `phy_rate_hz`,
`rate_hz`, sorted unique `bandwidths_hz` and `digital_cutoffs_hz` arrays. Every
bandwidth/cutoff pair in that group is supported for its rate and modes. A
mode/rate pair appears only once. Values are integer Hz; sample rates count
complex I/Q pairs. Unknown/malformed versions hide Advanced frontend, while
version-1 presets remain usable.

RPC: `configure SIGNAL_HZ MODE custom RATE_HZ BANDWIDTH_HZ CUTOFF_HZ`.
The backend checks exact membership in its advertised groups before stopping RX.
It neither rounds nor clamps unsupported values. Negative, fractional, overflowing,
incomplete and trailing arguments are rejected. The complete configuration is
atomic with station tuning, has the same capture-restart/verification/failure
semantics as presets, and produces a new audio epoch. `frontend.configured`
always reports the selected ID/rates/widths, including when idle; this requested
configuration is separate from fresh `frontend.applied` hardware verification.
Custom ID is `custom`; preset IDs and the older configure syntax remain valid.

HTTP Start/Apply station accept `frontend` as a preset ID or exactly
`{rate_hz,bandwidth_hz,digital_cutoff_hz}`. JSON booleans/floats/strings are not
accepted as integer settings. The controller derives hardware I/Q rate from the
matched option group, sends one configure command, and verifies all applied
values. Custom settings remain desktop session defaults; saved connection
profiles remain connection-only and board-independent.

Current explicit scope:

| Family / mode | DSP rate | Analog full bandwidths | One-sided nominal digital cutoffs |
|---|---|---|---|
| Pluto NBFM | 1 MS/s | 200, 250, 300, 350, 400, 500, 600, 700, 800, 900, 1000 kHz | 250, 375, 500 kHz |
| Pluto NBFM | 500 kS/s | same | 125, 175 kHz |
| Pluto WBFM | 1 MS/s | 800, 900, 1000 kHz | 500 kHz |
| CaribouLite NBFM | 1 MS/s | 160, 200, 250, 320, 400, 500, 630, 800, 1000 kHz | 125, 187.5, 250, 375, 500 kHz |
| CaribouLite NBFM | 500 kS/s | same | 93.75, 125, 187.5, 250 kHz |
| CaribouLite WBFM | 1 MS/s | 800, 1000 kHz | 500 kHz |

Pluto retains 4 MS/s hardware output. Its factor-four FIR selects compiled
250/375/500-kHz coefficient sets at 1 MS/s output; 500 kS/s uses the existing first
stage followed by a factor-two 125/175-kHz filter. Selection adds no filtering
stage beyond the previous profile implementation. CaribouLite maps the exact
post-filter ratios to SDK enums, with analog bandwidth applied before rate/cutoff.
WBFM remains restricted to wider settings; NBFM choices include margin for the
+50-kHz tuning offset and wanted modulation. WBFM offset remains +250 kHz.
No claim is made that equal cutoffs across radio families have equal responses.
This extends frontend controls only; demodulation/audio/channel filtering are
unchanged. Native 4 MS/s replay exercises the full compiled software filter chain;
1 MS/s replay represents input after the hardware-rate first stage.

The UI retains presets and shows Advanced frontend with dependent selectors.
Editing any selector chooses Custom. Changing mode/rate preserves compatible
values and selects an advertised replacement for incompatible ones. All changes
remain pending until Start or Apply station & frontend; status polling preserves
pending edits. The applied-state line continues to report actual readback while
edits are staged. File replay hides hardware controls.

### Numeric RSSI telemetry, version 1

Optional `capabilities.rssi` describes `version:1`, `unit`, `reference`,
`calibrated:false`, and `decimal_places`. Supported combinations are Pluto
`dB / relative / 2` and CaribouLite `dBm / nominal_input / 0`. The latter is the
SDK's nominal modem-input report; neither family has end-to-end calibration at
the antenna connector. The positive AD9361 relative word is preserved directly,
without negation or conversion to dBm. This is a measurement capability, not a
new entry in the writable-controls list.

Each status contains `rssi:{value:NUMBER_OR_NULL}`. While live capture is active,
the control thread reads the hardware attribute/register before taking the I/Q
queue mutex. No RSSI measurement is invented for idle, failed, or file input.
Invalid/nonfinite/failed reads produce null without faulting RX or reusing an old
value. In particular, the Caribou SDK returns a cached number on failure; the
adapter honors its failure status and discards that number. No RSSI setter,
calibration, measurement-mode, gain, squelch, clock or filter changes are made.

The desktop exposes validated `rssi_feature` metadata and `backend_age_ms`, using
a local monotonic clock since the last backend reply. Unrelated UI changes do
not reset the age. This is reply age, not a timestamp of the chip's internal RSSI
measurement; hardware reporting follows the existing driver/SDK configuration.
The numeric readout updates with normal status polling. Unknown/legacy metadata
or file input hides it. Idle, busy, missing, stale (>2500ms) or disconnected data
clears the number. Units and an explicit Relative/Nominal, uncalibrated label are
shown beside valid values. Zero is a valid number. UI connection failure clears
the readout immediately. Read failures leave reception running.

This addition contains only the live numeric readout: no level bar, trend,
S-meter, RSSI squelch, signal-quality inference or calibration facility. Readings
from the two radio families are not presented as calibrated antenna-power
comparisons.

### Hardware I/Q rate and clock diagnostics, version 1

Optional `capabilities.hardware_iq_rates` contains `version:1`, `default_hz` and
sorted unique `rates_hz`. Pluto advertises 3 and 4 MS/s; 4 MS/s remains the preset and
fresh-session baseline. CaribouLite reports null: its hardware rate continues to
follow the existing 500k/1M DSP-rate groups. The Advanced frontend Hardware I/Q
output rate selector appears only for supported metadata. Editing it selects
Custom; presets reset to their existing hardware rates.

The extended request is `configure HZ MODE custom DSP_HZ BW_HZ CUTOFF_HZ [PHY_HZ]`.
Without PHY_HZ the existing per-mode/group hardware rate is used. HTTP custom
frontend objects may include integer `phy_rate_hz`; explicit unsupported values
are rejected before stopping RX. The controller sends the extra argument only
when advertised by a compatible backend, and verifies the applied hardware rate.
Older preset/advanced backends retain their previous command syntax. This is one
atomic frontend update, with the same restart/counter-reset semantics as before.

Pluto uses 3 MS/s with a compiled 64-tap Q15 Blackman factor3 filter producing 1 MS/s;
500kS/s adds the existing factor2 stage. All previous analog/cutoff options remain
supported at 3 and 4 MS/s. New first-stage coefficients cover 250/375/500 kHz nominal
cutoffs; DSP/audio/channel filtering after acquisition is unchanged. RX and TX
programmable FIRs remain bypassed; no FIR bank is loaded or enabled. The adapter
requires matching saved RX/TX rates and bypassed FIRs before changing configuration,
verifies RX/TX/capture rates after setup, and verifies saved TX rate/bandwidth and
both FIR states after restoring RX settings. It does not write TX attributes.
This supports a bounded additional configuration, not arbitrary sampling clocks.

`capabilities.clock_chain:{version:1}` enables read-only `clocks` status, null
when idle/file or unavailable. AD9361 `kind:"ad9361_driver"` contains six-element
`rx_hz` [BBPLL,ADC,R2,R1,RF,RXSAMP] and `tx_hz` [BBPLL,DAC,T2,T1,TF,TXSAMP],
`capture_hz`, and boolean `rx_fir`/`tx_fir`. Values come from driver path-rate,
FIR-state and acquisition-rate readback. TX clock reporting does not indicate
that the application is transmitting. Current 3 MS/s configuration reads ADC 36 MS/s
with 36→12→6→3 MS/s; 4 MS/s reads ADC 32 MS/s with 32→16→8→4 MS/s.
CaribouLite `kind:"at86rf215_fixed_sdk"` uses three-element `rx_hz`
[32000000,4000000,HARDWARE_RATE], empty `tx_hz`, null FIR flags and verified SDK
`capture_hz`. Its first two rates describe fixed chip architecture, not independent
clock measurements. No CaribouLite clock configuration was added.

The Clock & filter chain details show actual hardware state separately from
planned frontend settings, clear stale/busy/idle/disconnected values, and hide
unsupported/file metadata. Existing `hardware_decimation:1` continues to mean the
FPGA acquisition path has no additional decimation; it does not describe the
AD9361's internal converter-to-I/Q decimation. If a status reply exceeds the 4096-
byte wire limit, the serializer returns a complete fault response rather than
truncated JSON.
