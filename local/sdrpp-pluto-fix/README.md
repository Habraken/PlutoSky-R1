# Pluto SDR++ streaming diagnostic fix — 2026-12-28

Original plugin backed up as `plutosdr_source.original.dylib` from
`/Applications/SDR++.app/Contents/Plugins/plutosdr_source.dylib`.
The sibling SDRPlusPlus source checkout has not been modified.

## Evidence

Onboard capture `/tmp/pluto-rx1.iq`: signed little-endian 12-bit data,
properly sign-extended in 16-bit words, one million complex samples at 1 MS/s.
Direct FM demodulation recovers a 600 Hz tone.

SDR++ float32 stereo baseband recording:
`~/Library/Application Support/sdrpp/recordings/baseband_430150000Hz_22-40-34_28-12-2026.wav`.
11.05 seconds at 1 MS/s. Values agree with expected signed16 / 32768 scaling.
In the first second, 174 of 199 boundaries at multiples of 5,000 samples
have residual phase jumps greater than 0.3 rad after removing the approximately
-49,953 Hz carrier offset. None of the other 999,800 transitions do.
The onboard capture has zero such jumps at either set of positions.
This localizes discontinuities to live block delivery; it does not prove which
layer drops samples or establish that a larger buffer fixes them.

## Changes

- Receive blocks target 50 ms instead of 5 ms, capped to STREAM_BUFFER_SIZE.
- Check negative/zero refill results and report IIO errors.
- Check interleaved I/Q stride, Q offset, and returned byte length.
- Convert and forward the returned sample count, never an assumed full block.
- Disable channels if buffer creation fails.

## Build and validation

`build-command.json` contains the exact compiler/linker arguments. The plugin
links to the installed application's bundled libraries; Mach-O dependency names
are normalized to the application's existing @rpath layout and the module is
ad-hoc signed. Compilation and RTLD_NOW dynamic-load/symbol-resolution passed.
Warnings originate from existing upstream headers and sprintf calls.

Hardware validation remains pending: restart SDR++, reconnect to the board's
current IP, use NFM/12 kHz/squelch off and repeat the same baseband recording.
Confirm the audible 600 Hz tone and compare boundary continuity.

## Rollback

Quit SDR++, replace the installed plugin with `plutosdr_source.original.dylib`,
then refresh the application's ad-hoc signature with
`codesign --force --sign - /Applications/SDR++.app` and reopen SDR++.
