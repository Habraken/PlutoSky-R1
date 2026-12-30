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
