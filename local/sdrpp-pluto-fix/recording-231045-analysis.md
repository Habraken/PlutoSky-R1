# 1.5 MS/s follow-up capture

File: `/Users/janhabraken/Library/Application Support/sdrpp/recordings/baseband_430150000Hz_23-10-45_28-12-2026.wav`

Float32 interleaved I/Q, 1,500,000 samples/s, 23,475,000 pairs, 15.65 s.
All values finite. Direct FM demodulation recovers approximately 600 Hz.
RF carrier offset remains approximately -49,954 Hz: an absolute frequency near
430.100046 MHz with the LO at 430.150 MHz. No large persistent frequency shift
is supported by this recording.

The first seven seconds and final four seconds have a clean, narrow tone.
Between 7.30 and 11.20 seconds, 65 phase discontinuities greater
than 0.3 rad residual occur exactly on 75,000-sample boundaries (50 ms).
There are 7 isolated threshold outliers elsewhere; these alone are not proof
of dropped samples. In the affected one-second windows, 74–83% of the
100–5000 Hz demodulated spectral power is within 590–610 Hz, compared with
approximately 99.2% in the clean windows (Hann-windowed FFT after 6 kHz channel
filtering and decimation to 50 kHz).

Conclusion: the audible middle disturbance coincides with discontinuities
already present in recorded baseband at receive block boundaries. This rules
out an audio-output-only underrun as the sole explanation. It is consistent
with intermittent receive overrun or other block-boundary loss; the recording
alone cannot attribute the loss to Wi-Fi, device/kernel buffering, libiio, or
application scheduling. Larger application buffers improved the earlier issue
but did not fully eliminate it at 1.5 MS/s.
