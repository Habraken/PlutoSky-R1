#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
/* Nominal hardware gain in 0.001 dB units; never an RF signal-level reading. */
typedef struct { bool automatic; int gain_mdb; } rx_gain_settings;
typedef struct {
    bool available, limits_valid, automatic;
    int gain_mdb, min_mdb, max_mdb, step_mdb;
    /* 0=manual, 1=adapter's preferred automatic policy; other values are
     * adapter-specific snapshots used only to restore the previous policy. */
    int automatic_variant;
} rx_gain_state;
static inline bool rx_gain_limits_valid(rx_gain_state s) {
    return s.available&&s.limits_valid&&s.min_mdb>=-200000&&s.max_mdb<=200000&&
           s.min_mdb<=s.max_mdb&&s.step_mdb>0&&s.step_mdb<=400000;
}
typedef int (*rx_gain_read_fn)(void *,rx_gain_state *);
typedef int (*rx_gain_write_fn)(void *,rx_gain_settings);
typedef int (*rx_gain_restore_fn)(void *,rx_gain_state);
/* 0 verified; 1 rejected or verified rollback; -1 rollback uncertain. */
int rx_gain_transaction(void *,rx_gain_read_fn,rx_gain_write_fn,rx_gain_restore_fn,
                        rx_gain_settings,char *error,size_t capacity);
static inline bool rx_gain_valid(rx_gain_state s,rx_gain_settings r) {
    return s.available&&(r.automatic||(rx_gain_limits_valid(s)&&r.gain_mdb>=s.min_mdb&&
           r.gain_mdb<=s.max_mdb&&((int64_t)r.gain_mdb-s.min_mdb)%s.step_mdb==0));
}
