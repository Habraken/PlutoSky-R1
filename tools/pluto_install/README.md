# Persistent non-root receiver deployment

This installer targets the inspected PlutoSky Buildroot firmware (v0.38,
Linux 5.15) with its mounted `/mnt/jffs2` and `S21misc`/`S98autostart` hooks.
It does not flash firmware, format storage or install a setuid receiver.
Review the live filesystem and retain serial-console recovery before use.

## Layout and privileges

- `radio`, UID 1000, primary group `plutorx`, GID 1000, is the SSH receiver
  operator. It has no wheel/root membership or unrestricted sudo.
- Its home and authorized public key persist under
  `/mnt/jffs2/plutosky/home/radio/`. The private controller key stays on the
  desktop and is excluded from Git.
- Only required RX attributes, ADC scan/buffer controls and the RX IIO
  character device receive group write access. TX LO, TX attenuation,
  DAC devices, FIR controls, password files and privileged scripts remain
  unavailable for writing by `radio`. AD9361 sample-rate changes still affect
  shared hardware clocks, as they do in the root receiver implementation.
- A stripped, compressed backend is stored in persistent flash, verified
  against its SHA-256 manifest and extracted as root to
  `/run/plutosky/backend` on boot. The executable and directory are not
  writable by the receiver account. RX starts only on a controller command.
- `boot.sh` reapplies RX permissions after device creation. If the expected
  account was not restored, it refuses RX setup and stops SSH; serial recovery
  is required. After finalization it also checks that both account passwords
  use the configured SHA-512 format.

## Account and host-key persistence

The firmware's existing `S21misc` checks `/mnt/jffs2/etc/password.md5` and
restores `passwd`, `shadow` and `group` before SSH startup. `save-accounts.sh`
stores coherent generations in two root-only slots and atomically switches
`current`. Fixed symlinks expose the selected generation to the native hook.
The MD5 file is the firmware's existing file-checksum format, not a password
hash selection. Passwords are entered through `passwd -a sha512`.

Existing server host keys are copied internally to the native persistent
location; private host keys and password hashes are never exported to the
desktop or committed. The initial account-file backup remains root-only on
the board. Administrative password changes must be followed by
`/mnt/jffs2/plutosky/save-accounts.sh` before reboot.

## Installation

Build on the development Mac:

```sh
python3 tools/pluto_rx_backend/build.py --arm --strip --output local/pluto-rx-backend/backend-install-arm
gzip -c -9 local/pluto-rx-backend/backend-install-arm > local/pluto-rx-backend/backend-install-arm.gz
```

Upload the scripts in this directory, the gzip file named `backend.gz`, and
the existing controller **public** key named `controller-key.pub` to a private
temporary directory on the board. Run `sh install.sh` there as root. The
installer refuses an existing custom `autorun.sh` or completed installation;
review upgrades rather than overwriting them. It checks flash space and
prepares the account and boot hook without changing the live network.

Test `radio` SSH login and RX start/retune/stop, plus denial of TX and secret
file access. Set `nonroot-rx-verified` as root only after those checks pass.

The user must then enter and save passwords in their own root serial console:

```sh
passwd -a sha512 radio
passwd -a sha512 root
/mnt/jffs2/plutosky/save-accounts.sh
```

Choose separate passwords; do not put them in command arguments, scripts,
chat, logs or this repository. Verify the new passwords before retiring the
temporary controller root key. `retire-root-key.sh` requires the non-root
verification marker and SHA-512 password entries; it removes only the
controller's public key from root's runtime/persistent authorizations,
preserving other keys. It then saves the account generation and marks the
hardening complete.

## Updating the receiver

For receiver updates, `upgrade.sh BUNDLE_DIR EXPECTED_GZIP_SHA256 EXPECTED_BOOT_SHA256`
verifies copied inputs in root-owned staging, retains the previous release,
atomically switches the compressed-backend/checksum generation and refreshes the
runtime executable. Stop RX first and verify the updater itself against a trusted
checksum before running it as root. The updated boot hook also restores standard
`/dev/null` permissions needed by the non-root account. No account or network
changes are made by this updater.

## Stable LAN identity and independent power

`network.conf` records hostname `plutosky` and retains the Ethernet MAC seen
at installation. The tested board generated a different MAC each boot despite
an `ethaddr` boot variable, so the boot hook reapplies this fixed identity.
No bootloader environment change is required. On first reboot the hook
restarts Ethernet DHCP with retry/background behavior and restarts Avahi
under the final hostname. Link-local fallback remains the firmware's native
DHCP-script behavior. The intended desktop target is `radio@plutosky.local`.

The user can reserve an IPv4 address for this MAC in the home router. A
reservation is optional when mDNS is available; retain the assigned IPv4
address as a fallback on systems without working `.local` resolution.
Use a pinned SSH `HostKeyAlias` plus the verified host-key file so a legitimate
address change does not require trusting a new server identity.

After the first controlled reboot succeeds, test with Ethernet connected to
the home router/switch, a suitable separate USB supply on the board's DEBUG
power connector, and no USB connection to the Mac. The DEBUG connector also
carries serial/JTAG, so reconnect it to the Mac if serial recovery is needed.
Use the board's power requirements; this task does not select or qualify a
power-supply model. Do not remove or alter the boot SD card for this deployment.

Verify after cold start: unchanged server identity, non-root UID/groups,
persisted passwords/key, root-controller-key rejection, stable MAC/hostname,
DHCP address, RX permissions, RX start/retune/stop and restored radio settings.

The updater waits briefly (up to nine one-second pauses) for JFFS2 to report
reclaimed space, while retaining the 256-KiB minimum and bounded failure. The
hardware-rate rollout exposed delayed accounting after a verified obsolete
backup was removed: the first attempt stopped safely at the space guard, and a
retry succeeded once 312 KiB was reported. This wait does not delete backups or
relax the required free space. Run `python3 tools/pluto_install/check_upgrade_space.py`
to verify immediate space, delayed reclamation and persistent low-space failure.
