<p><a href="https://www.opensourcesdrlab.com"><img src="images/OpenSourceSDRLab-banner.jpg" alt="OpenSourceSDRLab" width="100%"></a></p>

# PlutoSky-R1

This project's source of truth is **[Habraken/PlutoSky-R1](https://github.com/Habraken/PlutoSky-R1)**,
a public fork of [OpenSourceSDRLab/PlutoSky-R1](https://github.com/OpenSourceSDRLab/PlutoSky-R1).
Development code, decisions and compact test evidence are maintained here.
Vendor firmware and prebuilt hardware designs remain available from the
[upstream releases](https://github.com/OpenSourceSDRLab/PlutoSky-R1/releases).

Hardware files, firmware and documentation for the **OpenSourceSDRLab PlutoSky 7020 AD936X SDR** ("New PlutoSky"), a PlutoSDR-compatible software-defined radio with a Zynq-7020, an AD9361 transceiver, transmit amplifiers and Gigabit Ethernet.

<p align="center">
  <img src="images/PlutoSky-7020-top.jpg" alt="PlutoSky 7020 AD936X SDR, top view with fan and GPIO header" width="45%">
  <img src="images/PlutoSky-7020-side.jpg" alt="PlutoSky 7020 AD936X SDR, Ethernet, DEBUG and USB ports" width="45%">
</p>

## Product link

<https://opensourcesdrlab.com/products/opensourcesdrlab-new-plutosky>

## About the board

- RF transceiver: Analog Devices **AD9361** (2 transmit, 2 receive, 70 MHz–6 GHz, up to 56 MHz bandwidth); TX1/RX1/TX2/RX2 on SMA connectors
- Transmit amplifiers (PGA-102+) on both TX outputs; a PA-bypass assembly variant exists (see `hardware/`)
- SoC: Xilinx Zynq **XC7Z020-CLG400**, 1 GB DDR3, 16 MB QSPI flash, microSD slot
- Interfaces: **Gigabit Ethernet**, USB-C **OTG** (USB 2.0), USB-C **DEBUG** (JTAG + UART, power), GPIO expansion header, external LO and reference clock inputs
- Firmware: port of the Analog Devices PlutoSDR firmware v0.38; works with libiio, IIO Oscilloscope, GNU Radio, MATLAB and other PlutoSDR software
- Aluminium enclosure with fan; CAD files in `3D case/`
- PCB and mechanical files for the board in `hardware/PCB/`: 3D model (STEP), outline drawing (DWG) and the connector-layout PCB (Altium PcbDoc)

## Quick start

1. Download `PlutoSky-7020_SD-card-firmware_v0.38.zip` from the [Releases](https://github.com/OpenSourceSDRLab/PlutoSky-R1/releases) page and copy its files to a FAT32 microSD card.
2. Set the boot switch to SD boot, insert the card and connect the **OTG** port (USB) or the Ethernet port.
3. Over USB the board is `192.168.2.1`; check with `iio_info -u ip:192.168.2.1`.

The full steps and the bare-metal Vivado/Vitis test designs are in the **[Quick Start Guide](docs/Quick-Start-Guide.md)** ([PDF](docs/Quick-Start-Guide.pdf)).

## Repository layout

Project development notes: [context and measured findings](CONTEXT.md),
[CaribouLite reuse plan](docs/cariboulite-reuse-plan.md), and
[local NBFM DSP benchmark](tools/pluto_nbfm_bench/README.md).
The next implementation is the [persistent local RX backend](tools/pluto_rx_backend/README.md),
with direct IIO capture, a bounded queue and local lifecycle/status commands.
The [portable desktop controller](tools/pluto_controller/README.md) adds SSH
control/audio, PortAudio playback and a minimal local browser UI for tunable
NBFM/WBFM reception, targeting macOS, Windows and Linux, including Intel and
Apple Silicon Macs.
The [persistent deployment notes](tools/pluto_install/README.md) describe the
non-root receiver login, durable backend, password persistence and stable LAN identity.
The same desktop UI also supports the
[CaribouLite 6G HiF receiver adapter](tools/cariboulite_rx_backend/README.md) over SSH.
Saved host connections and backend capability reporting follow the
[shared controller contract](docs/shared-controller-contract.md), independently
of which CaribouLite board is installed on a Raspberry Pi.
Small diagnostic reports and build manifests are versioned under `local/`;
recordings, firmware backups, compiled binaries and downloaded toolchains remain
local and are excluded by `.gitignore`.

| Path | Contents |
|---|---|
| `hardware/` | Schematics: current revision with PA, PA-bypass variant, and the earlier 2025-05 revision (PDF) |
| `hardware/PCB/` | Board 3D model (`PlutoSky-R1_3D.step`), outline drawing (`PlutoSky-R1_outline.dwg`) and connector-layout PCB (`PlutoSky-R1_interface-layout.PcbDoc`, Altium Designer) |
| `firmware/` | Where to get the prebuilt firmware; `firmware/source/` has the firmware source changes |
| `vivado/AD936X/` | Bare-metal AD936X reference design: Analog Devices HDL library and `fmcomms2` project adapted to this board (`AD936X_PL/projects/fmcomms2/zc702/zc702.xpr`), no-OS AD9361 application sources and `system_top.xsa` (`AD936X_PS/`) |
| `vivado/AD936X_only_PL/` | Logic-only AD936X test: Verilog that sets up the AD9361 over SPI and sends test tones, Vivado project `AD936X_only_PL.xpr` |
| `vivado/Peripheral_Test/` | Vivado project with the Zynq PS configuration of this board (`Test_PL/`), test program sources and `design_1_wrapper.xsa` (`Test_PS/`) |
| `3D case/` | Enclosure CAD files (STEP, DWG) |
| `docs/` | Quick Start Guide (Markdown and PDF) |
| `images/` | Product photos |

## Downloads (Releases)

Large files are attached to the [Releases](https://github.com/OpenSourceSDRLab/PlutoSky-R1/releases) page instead of being stored in the repository:

| File | Contents |
|---|---|
| `PlutoSky-7020_SD-card-firmware_v0.38.zip` | SD-card boot files (PlutoSDR firmware v0.38 port) |
| `PlutoSky-7020_QSPI-flash-firmware_v0.38.zip` | QSPI flash firmware and DFU script |
| `PlutoSky-7020_SD-card-firmware_v0.38-no-tuning.zip`, `PlutoSky-7020_QSPI-flash-firmware_v0.38-no-tuning.zip` | The same firmware for boards that report `tuning failed` |
| `PlutoSky-7020_AD936X_prebuilt_Vivado2021.1.zip` | Bare-metal AD936X design: bitstream, `.xsa`, FSBL, application `.elf` and `boot.bif` (release v1.1) |
| `PlutoSky-7020_AD936X-PL-only_prebuilt_Vivado2021.1.zip` | Logic-only AD936X test: bitstream and ILA probes file (release v1.1) |
| `PlutoSky-7020_Peripheral-Test_prebuilt_Vivado2021.1.zip` | Bare-metal peripheral tests: bitstream, `.xsa`, FSBL, LED / DDR / USB / Ethernet / microSD test `.elf` files and `boot.bif` (release v1.1) |
| `SHA256SUMS.txt` | SHA-256 checksums of the files in each release |

Check a download with `shasum -a 256 -c SHA256SUMS.txt` (macOS / Linux) or `certutil -hashfile <file> SHA256` (Windows).

## Licence

Files created by OpenSourceSDRLab are released under the [Apache License 2.0](LICENSE). The firmware is built from Analog Devices PlutoSDR firmware, Linux, U-Boot and buildroot and remains under their own licences (mostly GPL). The sources in `vivado/` come mostly from Analog Devices and Xilinx/AMD and keep their own licences. See [NOTICE.md](NOTICE.md).

## Support

- Email: support@opensourcesdrlab.com
- Forum: <https://forum.opensourcesdrlab.com>
- Discord: <https://discord.gg/nnxY6DkmvT>
- Blog and user manuals: <https://blog.opensourcesdrlab.com>

---
<sub>© 2026 OpenSourceSDRLab. All rights reserved. · <a href="https://www.opensourcesdrlab.com">www.opensourcesdrlab.com</a></sub>
