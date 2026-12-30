# CaribouLite adapter for the shared receiver UI

This RX-only executable links the common receiver engine and PSR1 SSH framing
from `../pluto_rx_backend/` to a CaribouLite SDK source adapter. The same browser
UI, commands, desktop audio and queue telemetry serve both radios. It does not
wrap or replace the existing CaribouLite terminal RX/TX application.

First supported configuration: CaribouLite **6G**, **HiF antenna port**, native
**1 MS/s**, NBFM and mono WBFM. The shared UI currently accepts 70–5999.75 MHz;
the SDK additionally validates the actual offset tuner frequency. S1G/ISM,
additional modes, carrier/selective squelch, TX and full control parity remain future work.
The shared NBFM noise squelch uses the same detector on CaribouLite and Pluto,
with live verified settings and uninterrupted PCM framing while the gate is closed.

## Build and install

Build on the Linux Pi against its existing checkout, library and matching
installed driver. No root build, driver reload or firmware upgrade is needed.
Normal SDK initialization may load the board's embedded FPGA image when needed.
The account must already have the SDK's required SMI/SPI/GPIO permissions.

```sh
python3 tools/cariboulite_rx_backend/build.py \
  --cariboulite ~/src/cariboulite \
  --output build/cariboulite-rx-backend
mkdir -p ~/.local/bin
install -m 755 build/cariboulite-rx-backend ~/.local/bin/cariboulite-rx-backend
```

Use `--library PATH` for an SDK library outside the checkout's `build/` directory.
The build records source/library/binary hashes and embeds the library directory
as its runtime search path. Do not mix an unrelated SDK library or driver ABI.
Installation creates no boot service; the controller launches the executable
through SSH and the radio stays stopped until Start.

## Desktop connection

Saved connection profiles identify the host endpoint, not a particular board
or Raspberry Pi model. Select a saved target to load its IP/login/backend
together, then Check connection to discover the currently attached board UUID
from the host's boot-time HAT metadata. Moving an original or reconstructed
board between compatible Pis needs no controller-specific mapping. Current
adapter limits still apply. See the [shared contract and inventory](../../docs/shared-controller-contract.md).

```sh
python3 tools/pluto_controller/ui.py \
  --radio cariboulite --host pi@CARIBOULITE_HOST \
  --backend /home/pi/.local/bin/cariboulite-rx-backend
```

SSH keys must already work without an interactive prompt. Use `--ssh-config`
with a normal OpenSSH config to give each radio its own username, key and pinned
host identity. Example (replace paths and destinations; verify host keys first):

```sshconfig
Host cariboulite-receiver
    HostName CARIBOULITE_HOST
    User pi
    IdentityFile ~/.ssh/cariboulite_receiver
    IdentitiesOnly yes
    StrictHostKeyChecking yes
Host plutosky-receiver
    HostName plutosky.local
    User radio
    IdentityFile ~/.ssh/plutosky_receiver
    IdentitiesOnly yes
    StrictHostKeyChecking yes
```

Launch with `--ssh-config /path/to/config --host cariboulite-receiver`.
After Stop, choose the other Radio and enter its SSH destination. The Radio
selector supplies the usual backend path; adjust it in Advanced settings when
the remote account/path differs. Backend identity is checked before starting
capture; old deployed Pluto receivers without the new identity field remain
compatible. SSH options supplied globally apply to both destinations, so use
per-host configuration for different keys or host-key aliases.

## Ownership and cleanup

The SDK claims `/dev/smi` before hardware initialization. A competing owner is
rejected rather than stopped. Keep other radio applications stopped. The adapter
requests RX only; the shared protocol has no TX commands. Configuration uses
actual frequency/rate readback. Digital translation accounts for actual LO
rounding; the HiF spectrum convention is normalized by the adapter.

Timed hardware reads make cancellation bounded. Stop, EOF/SSH disconnect and
signals stop RX, join workers and release SDK/device ownership. SDK-installed
termination handlers are replaced by the shared backend's graceful handlers.
The adapter restores valid RX settings saved **after SDK initialization**;
an initially untuned 0-Hz frequency is not sent back as a tuner request. This
does not promise restoration of register state from before SDK initialization.
Framed stdout uses a dedicated descriptor; SDK stdout diagnostics go to stderr.

## Validation

On Pi4f, SDK commit `e6d2cd8`: live NBFM start/retune/stop/reconnect, competing
owner rejection, WBFM on a test-band frequency, and reacquisition after abrupt
SSH termination passed with no reported queue/transport drops or observed gaps.
A 92.6-MHz WBFM configuration-only check passed without capture. One HTTP UI
instance successfully switched between CaribouLite and the deployed Pluto
receiver using separate SSH profiles. Test audio was discarded, not recorded.
Reports are in `local/pluto-controller/cariboulite-shared-*.json` and
`shared-radio-switch-checks.json`.

Jan subsequently confirmed more than 680 seconds of shared-UI CaribouLite
listening with all displayed counters at zero and no audible interruptions.
This is user-reported sustained playback acceptance in the configured
92.6-MHz WBFM session, not a separately captured diagnostic snapshot or
validation of every mode/platform. Evidence:
`local/pluto-controller/cariboulite-shared-listening-acceptance.json`.

Pi0a-trixie was subsequently built/deployed against its existing SDK `e6d2cd8`
under the `pi` account. Ten-second NBFM and WBFM receive/stop checks passed after
a recovery power cycle with zero reported drops, gaps or errors. Installed
identity discovery and the 92.6-MHz configuration-only check passed too; long
audible Pi0a playback remains pending. An earlier network disappearance has no
confirmed cause because prior-boot logs were unavailable. Reports are
`local/pluto-controller/pi0a-*.json`. Pi0b/Pi4g remain deployment targets.

Jan subsequently confirmed working audible reception on Pi0a, then reported
750 seconds and counting with one buffer overflow and one playback underrun,
both at the beginning of the session. This is sustained listening acceptance
with early playback events, not a zero-event run or a proven startup cause.
Evidence: `local/pluto-controller/pi0a-listening-acceptance.json`.

Shared noise-squelch candidates and final installed builds subsequently passed
the same live enable/threshold/bypass/readback tests on Pi4f, Pi0a and Pluto.
Invalid commands preserved reception, squelch changes kept the stream epoch,
and WBFM correctly bypassed/rejected enabling it. No reported queue/transport
drops or gaps occurred in these test-band checks; audio was discarded. Reports:
`local/pluto-controller/squelch-hardware-*-checks.json`. Audible squelch behavior
on real stations remains a user acceptance check.
