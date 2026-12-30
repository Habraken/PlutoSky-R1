#include "squelch.h"
#include <math.h>

rx_squelch_settings rx_squelch_defaults(void) {
    uint32_t levels=noise_squelch_default_levels();
    return (rx_squelch_settings){false,levels>>16,levels&65535u};
}
bool rx_squelch_valid(rx_squelch_settings v) {
    return v.open_milli>0&&v.open_milli<v.close_milli&&v.close_milli<=8000;
}
void rx_squelch_reset(rx_squelch *s,rx_squelch_settings v) {
    noise_squelch_reset(&s->detector);
    noise_squelch_set_thresholds(&s->detector,v.open_milli/1000.f,v.close_milli/1000.f);
    s->gain=v.enabled?0.f:1.f;
}
rx_squelch_result rx_squelch_process(rx_squelch *s,rx_squelch_settings v,
                                    const float *raw,int16_t *pcm,size_t count) {
    rx_squelch_result r={.valid=count>0};
    noise_squelch_set_thresholds(&s->detector,v.open_milli/1000.f,v.close_milli/1000.f);
    for(size_t j=0;j<count;j++) {
        bool detected=noise_squelch_process(&s->detector,raw[j]);
        if(!isfinite(raw[j]))r.valid=false;
        bool open=!v.enabled||detected;
        /* 5 ms fades avoid a hard sample discontinuity at gate transitions. */
        s->gain=fmaxf(0.f,fminf(1.f,s->gain+(open?1.f:-1.f)/240.f));
        if(s->gain<1.f)pcm[j]=(int16_t)lrintf(pcm[j]*s->gain);
        if(s->gain==0.f)r.muted_samples++;
        r.detector_open=detected;r.gate_open=open;
    }
    r.noise_rms=sqrtf(s->detector.power);
    if(!isfinite(r.noise_rms)){r.valid=false;r.noise_rms=0;}
    return r;
}
