#pragma once
#include "iq16.h"
#include <stddef.h>
#include <stdint.h>

/* Original 64-tap Blackman-windowed sinc, cutoff 500 kHz at 4 MS/s.
 * Q15 coefficients; DC sum 32766. Relative response: -0.02 dB at 350 kHz,
 * -53 dB at 650 kHz. Symmetry gives linear phase. Accumulator bound for any
 * int16 input is 52834 * 32768 = 1731264512, within signed int32.
 */
static const int16_t decimator_taps[64] = {
 0,0,-1,-1,2,9,14,8,-12,-39,-52,-28,37,113,142,73,
 -91,-269,-328,-165,199,578,696,348,-422,-1246,-1547,-816,1085,3757,6365,7974,
 7974,6365,3757,1085,-816,-1547,-1246,-422,348,696,578,199,-165,-328,-269,-91,
 73,142,113,37,-28,-52,-39,-12,8,14,9,2,-1,-1,0,0
};
typedef struct { int16_t i[128],q[128]; unsigned position,phase; } rx_decimator;
static inline int16_t decimator_quantize(int32_t value) {
    value/=32768;
    return value>32767?32767:value< -32768?-32768:(int16_t)value;
}
/* In-place processing is supported; output never overtakes unread input. */
static inline size_t decimator_process(rx_decimator *d,iq16_t *samples,size_t count) {
    size_t produced=0;
    for(size_t j=0;j<count;j++) {
        unsigned p=d->position;
        d->i[p]=d->i[p+64]=samples[j].i;
        d->q[p]=d->q[p+64]=samples[j].q;
        d->position=(p+1)&63;
        if(++d->phase<4)continue;
        d->phase=0;
        const int16_t *i=d->i+d->position,*q=d->q+d->position;
        int32_t vi=0,vq=0;
        for(unsigned k=0;k<64;k++) {
            vi+=(int32_t)i[k]*decimator_taps[k];
            vq+=(int32_t)q[k]*decimator_taps[k];
        }
        samples[produced++]=(iq16_t){decimator_quantize(vi),decimator_quantize(vq)};
    }
    return produced;
}
