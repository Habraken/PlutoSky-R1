# Pluto Sky R1 supplied SD card verification — 28 December 2026

Original card: 125,829,120 bytes, MBR, one FAT32 partition named NO NAME.
macOS reported the medium hardware read-only. Original unmounted before imaging;
inspection used a read-only mount of card-backup.dmg. No card files executed,
no repairs or writes issued. Original and backup mount safely ejected afterward.

Whole-device backup: card-backup.dmg (macOS UDRO image). hdiutil verify passed.
FAT check using fsck_msdos -n on the backup passed without repair requests.
Kernel and RAM-disk legacy uImage header and payload CRCs passed; sizes match.

Reference: https://github.com/OpenSourceSDRLab/PlutoSky-R1/releases/tag/v1.0
Archive: PlutoSky-7020_SD-card-firmware_v0.38.zip
Downloaded archive SHA-256 matched the vendor SHA256SUMS.txt:
76e39f675a47efa1fc34353ceb7a3ac5a1a974cc3acd5db22f28f94608b25588

BOOT.bin, devicetree.dtb, uEnv.txt and uImage match vendor files byte for byte.
uramdisk.image.gz differs, but both decompressed CPIO archives have 706 entries.
Only two file contents differ: lib/libstdc++.so.6.0.24-gdb.py (44 bytes), and
usr/lib/libfftw3.so.3.6.10 (22 bytes). All differences are three embedded build
paths: vendor /home/ubuntu/OpenSourceSDRLab_build/plutosdr-fw-7020-SDR versus
card /home/ubuntu/SDR_pluto_Prj/Fish-Wan-plutosdr-fw-7020-SDR.
Replacing the vendor path with the card path makes the ENTIRE decompressed
CPIO archive byte-identical, including metadata. This supports a build-path-only
variation, not random payload corruption. The card also contains two Windows
System Volume Information metadata files; the vendor README is absent.

Conclusion: readable card with consistent firmware containers and contents
matching the vendor release apart from embedded build paths. This is not a
malware-free certification, hardware boot test, or exhaustive flash-capacity test.
No destructive capacity testing performed.

See file-manifest.json, vendor-comparison.json and ramdisk-differences.json.
