---
title: PlutoSky 7020 AD936X SDR Quick Start Guide
product: PlutoSky 7020 AD936X SDR
doc_id: OSSDRLAB-PlutoSky-7020-QSG
version: 1.1
date: 2026-12-22
repo: https://github.com/OpenSourceSDRLab/PlutoSky-R1
---

<!-- ossl:header -->
<p><a href="https://www.opensourcesdrlab.com"><img src="../images/OpenSourceSDRLab-banner.jpg" alt="OpenSourceSDRLab" width="100%"></a></p>

# PlutoSky 7020 AD936X SDR Quick Start Guide

| Product | Document | Version | Date |
|---|---|---|---|
| PlutoSky 7020 AD936X SDR | OSSDRLAB-PlutoSky-7020-QSG | 1.1 | 2026-12-22 |
<!-- /ossl:header -->

## 1. Overview

The PlutoSky 7020 AD936X SDR is a software-defined radio based on the Analog Devices ADALM-PLUTO design, with a larger Zynq XC7Z020-CLG400, 1 GB DDR3, an AD9361 transceiver (2R2T), PGA-102+ transmit amplifiers and Gigabit Ethernet. It runs a port of the Analog Devices PlutoSDR firmware v0.38 and works with PlutoSDR software over USB or Ethernet.

This guide shows how to start the board from an SD card or the QSPI flash and connect to it.

## 2. What you need

| Item | Notes |
|---|---|
| PlutoSky 7020 AD936X SDR | |
| USB-C cables | one for the **OTG** port (data), one for the **DEBUG** port (power, serial console, JTAG) |
| microSD card | 1 GB or larger, FAT32 |
| Ethernet cable | optional, for the Ethernet connection |
| PC | Windows, Linux or macOS |
| Firmware | `PlutoSky-7020_SD-card-firmware_v0.38.zip` or `PlutoSky-7020_QSPI-flash-firmware_v0.38.zip` from the [Releases](https://github.com/OpenSourceSDRLab/PlutoSky-R1/releases) page |
| PlutoSDR USB drivers (Windows), libiio, IIO Oscilloscope | from Analog Devices: <https://wiki.analog.com/university/tools/pluto/users> |
| Serial terminal | for example PuTTY or SecureCRT, 115200 baud |
| Vivado or Vitis (only for writing the QSPI flash) | from AMD: <https://www.xilinx.com/support/download.html> |

## 3. Board connectors

| Connector | Function |
|---|---|
| TX1, RX1, TX2, RX2 | SMA RF ports of the AD9361 (TX outputs through the PGA-102+ amplifiers) |
| USB (OTG, USB-C) | USB network adapter, USB drive and serial console of the PlutoSDR firmware |
| DEBUG (USB-C) | board power, JTAG and UART console (FT2232H) |
| ETH | Gigabit Ethernet |
| Boot switch | selects the boot source: SD card or QSPI flash ("10") |
| GPIO header | expansion I/O |
| microSD slot | SD-card boot |

> **Tip:** The board gets warm. For long sessions keep the enclosure fan running or use the aluminium case as a heat sink.

## 4. Starting the board

### 4.1 From the SD card

1. Format the microSD card as FAT32 and copy all files from `PlutoSky-7020_SD-card-firmware_v0.38.zip` to it.
2. Insert the card, set the boot switch to SD-card boot and connect the USB or Ethernet cable, then power the board.
3. Continue with section 5.

### 4.2 From the QSPI flash

1. Unzip `PlutoSky-7020_QSPI-flash-firmware_v0.38.zip`.
2. Connect the **DEBUG** port. In Vivado Hardware Manager (or Vitis, *Program Flash*), write `boot.bin` to the QSPI flash: flash type `qspi-x4-single`, initialization (FSBL) file `fsbl.elf`.
3. Power off, set the boot switch to QSPI ("10") and connect the **USB** port to the PC: the board starts in DFU mode.
4. Run `program_dfu.bat` (Windows; it uses `dfu-util` from the PlutoSDR USB drivers). On Linux run the two commands in the script with `dfu-util` directly.
5. When it reports *Done*, power-cycle the board and continue with section 5.

> **Tip:** If the board reports `tuning failed` for the AD9361, use the `-no-tuning` firmware files from the Releases page instead.

## 5. Connecting

**USB**

1. Windows: install the PlutoSDR USB drivers from Analog Devices first.
2. Connect the **USB** (OTG) port. The board appears as a network adapter (board `192.168.2.1`), a USB drive and a serial port.
3. Check: `iio_info -u ip:192.168.2.1`, then use IIO Oscilloscope, GNU Radio or another PlutoSDR program.

**Ethernet**

1. Connect the Ethernet port and the **DEBUG** port.
2. Open the DEBUG serial port at 115200 baud and log in: user `root`, password `analog`.
3. Set an address in your network, for example:

    ```
    ifconfig eth0 192.168.1.10
    ```

4. Connect your software to `ip:192.168.1.10`.

> **Note:** All boards running this firmware report the same USB serial number. To use several boards on one PC, give each board its own IP address (`config.txt` on the board's USB drive) and connect by IP.

## 6. Files in this repository

| Path | Contents |
|---|---|
| `hardware/PlutoSky-7020_Schematic_PA.pdf` | Schematic, current revision, version with PA |
| `hardware/PlutoSky-7020_Schematic_PA-bypass.pdf` | Same board, PA-bypass assembly variant |
| `hardware/PlutoSky-7020_Schematic_2025-05.pdf` | Earlier board revision (May 2025) |
| `firmware/source/` | Firmware source changes against Analog Devices plutosdr-fw v0.38, with build steps |
| `vivado/` | Bare-metal Vivado/Vitis 2021.1 test designs (section 7) |
| `3D case/` | Enclosure CAD files |

## 7. Bare-metal test designs (Vivado/Vitis 2021.1)

The `vivado/` folder has three bare-metal designs for this board. They are for hardware bring-up and FPGA development, not for normal PlutoSDR use. Running them does not change the QSPI flash: set the boot switch back to QSPI to start the PlutoSDR firmware again.

The prebuilt files are attached to release v1.1 on the [Releases](https://github.com/OpenSourceSDRLab/PlutoSky-R1/releases) page:

| File | Contents |
|---|---|
| `PlutoSky-7020_Peripheral-Test_prebuilt_Vivado2021.1.zip` | Zynq PS configuration for this board, FSBL and five test programs |
| `PlutoSky-7020_AD936X_prebuilt_Vivado2021.1.zip` | Analog Devices `fmcomms2` HDL design and no-OS AD9361 application, adapted to this board |
| `PlutoSky-7020_AD936X-PL-only_prebuilt_Vivado2021.1.zip` | Logic-only AD936X test: bitstream and ILA probes file, no processor software |

The two processor designs contain a `boot.bif` instead of a ready-made `BOOT.bin`. To boot from the microSD card, run `bootgen -arch zynq -image boot.bif -o BOOT.bin -w` in the unzipped folder (or use Vitis *Create Boot Image*), copy `BOOT.bin` to a FAT32 microSD card and set the boot switch to SD-card boot. To run over JTAG instead, set the boot switch to JTAG boot, program the `.bit` file and run an `.elf` from Vitis (platform from the `.xsa`, processor `ps7_cortexa9_0`).

The console of these programs is the **DEBUG** port (FT2232H UART), **115200 baud, 8N1**.

**Peripheral tests**

| Program | What it does |
|---|---|
| `LED.elf` | toggles PS MIO 0 once a second and prints `Hello World`; booted by the `boot.bif` in the zip |
| `DDR_Test.elf` | Zynq DRAM diagnostics: a menu on the console for a memory test and read/write eye measurements |
| `xusbps_intr_example_1.elf` | USB device example: connect the **OTG** port to the PC and the board appears as a small USB mass-storage device |
| `ETH_FreeRTOS.elf` | Gigabit Ethernet TCP throughput server (Xilinx lwIP example on FreeRTOS). It asks for an address by DHCP and falls back to `192.168.1.10`; measure with `iperf -c <address> -i 5 -t 30` (iperf 2, port 5001) |
| `EMMC_Test.elf` | microSD card test: writes `OSS.txt` to the card and reads it back |

> **Caution:** `EMMC_Test.elf` formats the microSD card (FAT32) if it cannot mount it. Use an empty card, not the card with the PlutoSDR firmware.

**AD936X reference design**

The application initialises the AD9361 (2 RX / 2 TX, 1 GHz RX and TX local oscillators, 40 MHz reference), transmits a test waveform from the TX ports, captures a receive buffer into DDR memory and prints the samples on the console as lines of the form `ADC1_I=…,ADC1_Q=…,ADC2_I=…,ADC2_Q=…`.

> **Caution:** the TX ports transmit as soon as the program starts. Connect TX to a 50 Ω load or to RX through an attenuator of at least 30 dB; do not connect an antenna.

The radio settings are in `vivado/AD936X/AD936X_PS/AD936X/src/main.c` (`default_init_param`); the example options are in `src/app_config.h`.

**Logic-only AD936X test**

The FPGA logic configures the AD9361 over SPI from a register table (40 MHz reference, 2.4 GHz RX and TX local oscillators, LVDS interface), sends 1 MHz and 2 MHz test tones to the transmit path and captures the receive samples in an integrated logic analyser (ILA). Set the boot switch to JTAG boot, program `system_top.bit` in the Vivado Hardware Manager with `system_top.ltx` as the probes file, and look at the ILA window. The same TX caution applies. The register table is `vivado/AD936X_only_PL/Src/AD936X_lut.v`; the sine table `DDS_Form/9361.coe` is generated by `DDS_Form/WaveForm.m`.

### Rebuilding the designs

These steps follow the Analog Devices and AMD tools. OpenSourceSDRLab has not yet rebuilt the projects from this repository in Vivado; please report problems to support.

| Folder | Contents |
|---|---|
| `vivado/AD936X/AD936X_PL/library/` | Analog Devices HDL IP library (`hdl_2021_r1`) with the packaged IP definitions the project needs |
| `vivado/AD936X/AD936X_PL/projects/fmcomms2/zc702/` | Vivado project `zc702.xpr`. The folder keeps the name of the Analog Devices ZC702 project it was derived from; it targets the XC7Z020-2CLG400 of this board |
| `vivado/AD936X/AD936X_PS/` | `system_top.xsa` and the application sources in `AD936X/` |
| `vivado/AD936X_only_PL/` | Vivado project `AD936X_only_PL.xpr`, Verilog sources in `Src/`, sine table in `DDS_Form/` |
| `vivado/Peripheral_Test/Test_PL/` | Vivado project `Test_PL.xpr` (Zynq processing system configured for this board) |
| `vivado/Peripheral_Test/Test_PS/` | `design_1_wrapper.xsa` and the `src/` folders of the five test programs |

AD936X design:

1. Open `vivado/AD936X/AD936X_PL/projects/fmcomms2/zc702/zc702.xpr` in Vivado 2021.1. The project finds the Analog Devices IP in `../../../library`.
2. Run **Generate Bitstream**, then **File › Export › Export Hardware** (include the bitstream).
3. In Vitis 2021.1, create a platform project from the exported `.xsa` (standalone, `ps7_cortexa9_0`), then an empty C application.
4. Copy the folders from `vivado/AD936X/AD936X_PS/AD936X/` into the application, add each folder to the include paths, use `src/lscript.ld` as the linker script, and build.

If Vivado reports missing or locked Analog Devices IP, rebuild the IP library with the Analog Devices HDL make flow (`make` in the `library` folder, see <https://wiki.analog.com/resources/fpga/docs/build>).

Logic-only test: open `vivado/AD936X_only_PL/AD936X_only_PL.xpr`, let Vivado regenerate the four IP cores (clock wizard, SelectIO, block RAM, ILA) if it asks, and run **Generate Bitstream**.

Peripheral tests:

1. Open `vivado/Peripheral_Test/Test_PL/Test_PL.xpr`, generate the block design wrapper if Vivado asks for it, generate the bitstream and export the hardware.
2. In Vitis, create a platform from the `.xsa` (standalone domain; for `ETH_FreeRTOS` add a FreeRTOS domain with the lwIP library).
3. Create one application per test from the matching Vitis template (empty application for `LED`, the USB example and `EMMC_Test` with the `xilffs` library, Zynq DRAM tests for `DDR_Test`, FreeRTOS lwIP TCP perf server for `ETH_FreeRTOS`) and replace its `src/` folder with the one from this repository.

## 8. Support

- Product page: <https://opensourcesdrlab.com/products/opensourcesdrlab-new-plutosky>
- Email: support@opensourcesdrlab.com
- Forum: <https://forum.opensourcesdrlab.com>
- Discord: <https://discord.gg/nnxY6DkmvT>

<!-- ossl:footer -->
---
<sub>© 2026 OpenSourceSDRLab. All rights reserved. · <a href="https://www.opensourcesdrlab.com">www.opensourcesdrlab.com</a></sub>
<!-- /ossl:footer -->
