#pragma once
#include <stdbool.h>

/* AD9361 LO readback on this board can differ by up to two integer Hz after
 * PLL/clock rounding. This allowance is not used for sample rate/bandwidth. */
enum { RX_LO_READBACK_TOLERANCE_HZ=2 };
static inline bool rx_readback_matches(long long actual,long long requested,long long tolerance) {
    if(actual<0||requested<0||tolerance<0)return false;
    return (actual>=requested?actual-requested:requested-actual)<=tolerance;
}
