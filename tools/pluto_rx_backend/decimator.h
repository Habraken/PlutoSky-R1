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

/* Second stage for voice: 1 MS/s -> 500 kS/s. Original 64-tap
 * Blackman-windowed sinc, nominal cutoff 175 kHz. Q15, linear phase. */
static const int16_t decimator_half_taps[64]={
0,0,1,0,-5,-7,3,21,20,-16,-56,-39,50,122,59,-125,-231,-68,270,397,41,-534,-643,71,1018,1025,-391,-2074,-1841,1556,6869,10889,10889,6869,1556,-1841,-2074,-391,1025,1018,71,-643,-534,41,397,270,-68,-231,-125,59,122,50,-39,-56,-16,20,21,3,-7,-5,0,1,0,0
};
static inline size_t decimator_half_process(rx_decimator *d,iq16_t *samples,size_t count) {
    size_t produced=0;
    for(size_t j=0;j<count;j++) {
        unsigned p=d->position;
        d->i[p]=d->i[p+64]=samples[j].i;d->q[p]=d->q[p+64]=samples[j].q;
        d->position=(p+1)&63;
        if(++d->phase<2)continue;
        d->phase=0;
        const int16_t *i=d->i+d->position,*q=d->q+d->position;
        int32_t vi=0,vq=0;
        for(unsigned k=0;k<64;k++){vi+=(int32_t)i[k]*decimator_half_taps[k];vq+=(int32_t)q[k]*decimator_half_taps[k];}
        samples[produced++]=(iq16_t){decimator_quantize(vi),decimator_quantize(vq)};
    }
    return produced;
}

static const int16_t decimator_250_taps[64]={
0,0,-1,-3,-6,-8,-8,-4,6,23,47,72,94,101,85,37,-46,-162,-295,-422,-509,-520,-419,-177,215,749,1392,2092,2779,3380,3827,4064,4064,3827,3380,2779,2092,1392,749,215,-177,-419,-520,-509,-422,-295,-162,-46,37,85,101,94,72,47,23,6,-4,-8,-8,-6,-3,-1,0,0
};

static const int16_t decimator_375_taps[64]={
0,0,-1,-3,-3,1,9,21,29,27,6,-35,-84,-121,-119,-56,69,225,353,379,245,-61,-478,-870,-1055,-855,-164,1005,2499,4047,5325,6049,6049,5325,4047,2499,1005,-164,-855,-1055,-870,-478,-61,245,379,353,225,69,-56,-119,-121,-84,-35,6,27,29,21,9,1,-3,-3,-1,0,0
};

static const int16_t decimator_half_125_taps[64]={
0,0,-1,-1,2,9,14,8,-12,-39,-52,-28,37,113,142,73,-91,-269,-328,-165,199,578,696,348,-422,-1246,-1547,-816,1085,3757,6365,7974,7974,6365,3757,1085,-816,-1547,-1246,-422,348,696,578,199,-165,-328,-269,-91,73,142,113,37,-28,-52,-39,-12,8,14,9,2,-1,-1,0,0
};

/* Same work per output as the baseline: select coefficients before processing. */
static inline size_t decimator_stage(rx_decimator *d,iq16_t *samples,size_t count,const int16_t *taps,unsigned factor) {
    size_t produced=0;
    for(size_t j=0;j<count;j++) {
        unsigned p=d->position;
        d->i[p]=d->i[p+64]=samples[j].i;d->q[p]=d->q[p+64]=samples[j].q;d->position=(p+1)&63;
        if(++d->phase<factor)continue;d->phase=0;
        const int16_t *i=d->i+d->position,*q=d->q+d->position;int32_t vi=0,vq=0;
        for(unsigned k=0;k<64;k++){vi+=(int32_t)i[k]*taps[k];vq+=(int32_t)q[k]*taps[k];}
        samples[produced++]=(iq16_t){decimator_quantize(vi),decimator_quantize(vq)};
    }
    return produced;
}
static inline size_t decimator_select(rx_decimator *d,iq16_t *x,size_t n,unsigned cutoff) {
    return decimator_stage(d,x,n,cutoff==250000?decimator_250_taps:cutoff==375000?decimator_375_taps:decimator_taps,4);
}
static inline size_t decimator_half_select(rx_decimator *d,iq16_t *x,size_t n,unsigned cutoff) {
    return decimator_stage(d,x,n,cutoff==125000?decimator_half_125_taps:decimator_half_taps,2);
}

static const int16_t decimator_3m_250000[64]={
0,0,0,2,6,9,10,6,-8,-30,-54,-71,-68,-32,40,136,229,281,251,111,-134,-443,-728,-878,-779,-349,434,1509,2738,3929,4873,5395,5395,4873,3929,2738,1509,434,-349,-779,-878,-728,-443,-134,111,251,281,229,136,40,-32,-68,-71,-54,-30,-8,6,10,9,6,2,0,0,0
};

static const int16_t decimator_3m_375000[64]={
0,0,-1,-1,2,9,14,8,-12,-39,-52,-28,37,113,142,73,-91,-269,-328,-165,199,578,696,348,-422,-1246,-1547,-816,1085,3757,6365,7974,7974,6365,3757,1085,-816,-1547,-1246,-422,348,696,578,199,-165,-328,-269,-91,73,142,113,37,-28,-52,-39,-12,8,14,9,2,-1,-1,0,0
};

static const int16_t decimator_3m_500000[64]={
0,0,-1,-3,-3,5,15,11,-15,-42,-28,37,96,61,-77,-192,-119,146,355,215,-260,-626,-377,455,1102,674,-837,-2133,-1417,2033,6890,10420,10420,6890,2033,-1417,-2133,-837,674,1102,455,-377,-626,-260,215,355,146,-119,-192,-77,61,96,37,-28,-42,-15,11,15,5,-3,-3,-1,0,0
};

static inline size_t decimator_input(rx_decimator *d,iq16_t *x,size_t n,unsigned cutoff,unsigned input_rate) {
    if(input_rate==4000000)return decimator_select(d,x,n,cutoff);
    const int16_t *taps=cutoff==250000?decimator_3m_250000:cutoff==375000?decimator_3m_375000:decimator_3m_500000;
    return decimator_stage(d,x,n,taps,3);
}
