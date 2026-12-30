#pragma once
#include "noise_squelch.h"
#include <stddef.h>
#include <stdint.h>
typedef struct { bool enabled; unsigned open_milli, close_milli; } rx_squelch_settings;
typedef struct { noise_squelch_t detector; float gain; } rx_squelch;
typedef struct {
    bool valid, detector_open, gate_open;
    float noise_rms;
    size_t muted_samples;
} rx_squelch_result;
rx_squelch_settings rx_squelch_defaults(void);
bool rx_squelch_valid(rx_squelch_settings settings);
void rx_squelch_reset(rx_squelch *s, rx_squelch_settings settings);
rx_squelch_result rx_squelch_process(rx_squelch *s, rx_squelch_settings settings,
                                    const float *raw, int16_t *pcm, size_t count);
