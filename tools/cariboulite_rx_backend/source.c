#define _POSIX_C_SOURCE 200809L
#include "source.h"
#include "cariboulite.h"
#include "radio_profile.h"
#include <errno.h>
#include <math.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>

/* First shared-UI adapter: HiF/6G receive only, native 1 MS/s. */
struct radio_source {
    cariboulite_radio_state_st *radio;
    bool initialized, saved, frequency_saved, activation_attempted, inverted;
    atomic_bool cancelled;
    double frequency;
    long long lo_readback;
    const source_frontend *frontend;
    bool agc;
    int gain;
    cariboulite_radio_rx_bw_en bandwidth;
    cariboulite_radio_sample_rate_en rate;
    cariboulite_radio_f_cut_en cutoff;
    cariboulite_sample_complex_int16 *samples;
    size_t sample_capacity;
};
const source_profile *source_get_profile(void) {
    static const source_profile profile={"cariboulite",1000000,1,"dBm","nominal_input",0};
    return &profile;
}
const source_frontend *source_frontends(size_t *count) {
    static const source_frontend profiles[]={
        {"wide","Wide baseline",true,true,1000000,1000000,1000000,500000},
        {"voice","NBFM narrow frontend",true,false,500000,500000,200000,125000},
        {"broadcast","WBFM frontend",false,true,1000000,1000000,800000,500000}
    };
    *count=sizeof(profiles)/sizeof(profiles[0]);return profiles;
}
const source_frontend_options *source_frontend_choices(size_t *count) {
    static const unsigned bandwidths[]={160000,200000,250000,320000,400000,500000,630000,800000,1000000},broadcast_bw[]={800000,1000000};
    static const unsigned wide_cutoffs[]={125000,187500,250000,375000,500000},voice_cutoffs[]={93750,125000,187500,250000},broadcast_cutoffs[]={500000};
#define N(a) (sizeof(a)/sizeof((a)[0]))
    static const source_frontend_options options[]={
        {true,false,1000000,1000000,bandwidths,wide_cutoffs,N(bandwidths),N(wide_cutoffs)},
        {true,false,500000,500000,bandwidths,voice_cutoffs,N(bandwidths),N(voice_cutoffs)},
        {false,true,1000000,1000000,broadcast_bw,broadcast_cutoffs,N(broadcast_bw),N(broadcast_cutoffs)}
    };
#undef N
    *count=sizeof(options)/sizeof(options[0]);return options;
}
const unsigned *source_hardware_rates(size_t *count){*count=0;return NULL;}
bool source_hardware_rate_valid(unsigned nominal,unsigned requested){return nominal==requested;}
bool source_identify(char *model,size_t model_size,char *device_id,size_t id_size) {
    cariboulite_version_en version=cariboulite_unknown;
    char name[64]={0},uuid[128]={0};
    bool detected=cariboulite_detect_connected_board(&version,name,uuid);
    snprintf(model,model_size,"%s",detected?name:"CaribouLite not detected");
    snprintf(device_id,id_size,"%s",detected?uuid:"");
    return detected&&version==cariboulite_full;
}
long long source_lo_readback(const radio_source *s){return s?s->lo_readback:0;}
void source_cancel(radio_source *s){if(s)atomic_store(&s->cancelled,true);}

static cariboulite_radio_f_cut_en frontend_cutoff(const source_frontend *f) {
    uint64_t cut=f->digital_cutoff_hz,rate=f->rate_hz;
    if(cut*8==rate)return cariboulite_radio_rx_f_cut_0_25_half_fs;
    if(cut*16==rate*3)return cariboulite_radio_rx_f_cut_0_375_half_fs;
    if(cut*4==rate)return cariboulite_radio_rx_f_cut_0_5_half_fs;
    if(cut*8==rate*3)return cariboulite_radio_rx_f_cut_0_75_half_fs;
    return cariboulite_radio_rx_f_cut_half_fs;
}
static cariboulite_radio_rx_bw_en frontend_bandwidth(unsigned hz) {
    switch(hz){case 160000:return cariboulite_radio_rx_bw_160KHz;
        case 200000:return cariboulite_radio_rx_bw_200KHz;
        case 250000:return cariboulite_radio_rx_bw_250KHz;
        case 320000:return cariboulite_radio_rx_bw_320KHz;
        case 400000:return cariboulite_radio_rx_bw_400KHz;
        case 500000:return cariboulite_radio_rx_bw_500KHz;
        case 630000:return cariboulite_radio_rx_bw_630KHz;
        case 800000:return cariboulite_radio_rx_bw_800KHz;
        default:return cariboulite_radio_rx_bw_1000KHz;}
}
int source_frontend_get(radio_source *s,source_frontend_state *out) {
    if(!s||!s->radio)return -1;
    float rate=0,bw=0;cariboulite_radio_sample_rate_en sr;cariboulite_radio_f_cut_en cut;
    if(cariboulite_radio_get_rx_bandwidth_flt(s->radio,&bw)||
       cariboulite_radio_get_rx_samp_cutoff(s->radio,&sr,&cut)||
       cariboulite_radio_get_rx_sample_rate_flt(s->radio,&rate)||!isfinite(rate)||!isfinite(bw)||
       fabs(rate-s->frontend->rate_hz)>1||fabs(bw-s->frontend->bandwidth_hz)>1||
       cut!=frontend_cutoff(s->frontend))return -1;
    *out=(source_frontend_state){(unsigned)lround(rate),(unsigned)lround(rate),(unsigned)lround(bw),s->frontend->digital_cutoff_hz};return 0;
}
int source_clocks_get(radio_source *s,source_clocks *out) {
    source_frontend_state f;if(source_frontend_get(s,&f))return -1;
    *out=(source_clocks){.kind="at86rf215_fixed_sdk",.rx={32000000,4000000,f.phy_rate_hz},.rx_count=3,
                         .capture_hz=f.phy_rate_hz,.rx_fir=-1,.tx_fir=-1};return 0;
}
int source_rssi_get(radio_source *s,double *value) {
    float measured;
    /* SDK returns the previous number on failure: honor its return status. */
    if(!s||!s->radio||cariboulite_radio_get_rssi(s->radio,&measured)||
       !isfinite(measured)||measured< -127||measured>4)return -1;
    *value=measured;return 0;
}
int source_gain_get(radio_source *s,rx_gain_state *out) {
    *out=(rx_gain_state){0};if(!s||!s->radio)return 1;
    bool automatic;int gain,minimum,maximum,step;
    if(cariboulite_radio_get_rx_gain_control(s->radio,&automatic,&gain)||
       cariboulite_radio_get_rx_gain_limits(s->radio,&minimum,&maximum,&step)||
       gain<-200||gain>200||minimum<-200||maximum>200||step<=0||step>400)return -1;
    *out=(rx_gain_state){.available=true,.limits_valid=true,.automatic=automatic,
                        .gain_mdb=gain*1000,.min_mdb=minimum*1000,.max_mdb=maximum*1000,.step_mdb=step*1000,
                        .automatic_variant=automatic?1:0};
    out->limits_valid=rx_gain_limits_valid(*out);return 0;
}
static int gain_read(void *s,rx_gain_state *out){return source_gain_get(s,out);}
static int gain_write(void *context,rx_gain_settings requested) {
    radio_source *s=context;
    return cariboulite_radio_set_rx_gain_control(s->radio,requested.automatic,requested.gain_mdb/1000);
}
static int gain_restore(void *context,rx_gain_state before) {
    radio_source *s=context;
    return cariboulite_radio_set_rx_gain_control(s->radio,before.automatic,before.gain_mdb/1000);
}
int source_gain_set(radio_source *s,rx_gain_settings requested,char *error,size_t capacity) {
    return rx_gain_transaction(s,gain_read,gain_write,gain_restore,requested,error,capacity);
}

/* The SDK installs process signal handlers during init. Keep the shared
 * backend's graceful stop handlers, including across retunes/reinitialization. */
static int initialize(radio_source *s) {
    const int signals[]={SIGINT,SIGTERM,SIGHUP};
    struct sigaction saved[3];sigset_t block,previous;
    sigemptyset(&block);
    for(unsigned i=0;i<3;i++) {
        if(sigaction(signals[i],NULL,&saved[i]))return -1;
        sigaddset(&block,signals[i]);
    }
    if(pthread_sigmask(SIG_BLOCK,&block,&previous))return -1;
    int rc=cariboulite_init(false,cariboulite_log_level_none);
    s->initialized=rc==0;
    for(unsigned i=0;i<3;i++)if(sigaction(signals[i],&saved[i],NULL))rc=-1;
    if(pthread_sigmask(SIG_SETMASK,&previous,NULL))rc=-1;
    return rc;
}

int source_close(radio_source *s) {
    if(!s)return 0;
    int rc=0;
    if(s->radio&&s->activation_attempted&&
       cariboulite_radio_activate_channel(s->radio,cariboulite_channel_dir_rx,false))rc=-1;
    if(s->saved) {
        double restored=s->frequency,actual=0;float rate=0;
        cariboulite_radio_rx_bw_en bw;cariboulite_radio_sample_rate_en sr;cariboulite_radio_f_cut_en cut;
        /* SDK initialization can leave an untuned (0 Hz) baseline. It is not
         * a valid tuner request; leave RX off and release that session. */
        if(s->frequency_saved&&cariboulite_radio_set_frequency(s->radio,true,&restored))rc=-1;
        if(cariboulite_radio_set_rx_bandwidth(s->radio,s->bandwidth))rc=-1;
        if(cariboulite_radio_set_rx_samp_cutoff(s->radio,s->rate,s->cutoff))rc=-1;
        if(cariboulite_radio_set_rx_gain_control(s->radio,s->agc,s->gain))rc=-1;
        if(s->frequency_saved&&(cariboulite_radio_get_frequency(s->radio,&actual,NULL,NULL)||!isfinite(actual)||fabs(actual-s->frequency)>1000))rc=-1;
        if(cariboulite_radio_get_rx_sample_rate_flt(s->radio,&rate)||
           !isfinite(rate)||!s->rate||fabs(rate-4000000.0/(unsigned)s->rate)>1)rc=-1;
        if(cariboulite_radio_get_rx_bandwidth(s->radio,&bw)||bw!=s->bandwidth||
           cariboulite_radio_get_rx_samp_cutoff(s->radio,&sr,&cut)||sr!=s->rate||cut!=s->cutoff)rc=-1;
    }
    if(s->initialized)cariboulite_close();
    free(s->samples);free(s);return rc;
}

radio_source *source_open(const char *file,long long lo_hz,unsigned input_rate,
                          bool capture,const rx_gain_settings *gain_request,const source_frontend *frontend,char *error,size_t capacity) {
    radio_source *s=calloc(1,sizeof(*s));if(!s)return NULL;s->frontend=frontend;
    atomic_init(&s->cancelled,false);
    const char *why="CaribouLite initialization failed (check radio ownership and device access)";
    if(file||input_rate!=1000000){why="CaribouLite adapter requires live native 1 MS/s input";goto fail;}
    if(initialize(s))goto fail;
    if(cariboulite_get_version()!=cariboulite_full) {
        why="This first adapter requires a CaribouLite 6G board on its HiF port";goto fail;
    }
    s->radio=cariboulite_get_radio(cariboulite_channel_hif);
    if(!s->radio)goto fail;
    if(!radio_profile_frequency_valid(cariboulite_channel_hif,cariboulite_full,(double)lo_hz)) {
        why="Requested tuner frequency is outside the CaribouLite HiF range";goto fail;
    }
    if(s->radio->active){why="CaribouLite channel is already active";goto fail;}
    why="Cannot save CaribouLite RX configuration";
    if(cariboulite_radio_get_frequency(s->radio,&s->frequency,NULL,NULL)||
       cariboulite_radio_get_rx_gain_control(s->radio,&s->agc,&s->gain)||
       cariboulite_radio_get_rx_bandwidth(s->radio,&s->bandwidth)||
       cariboulite_radio_get_rx_samp_cutoff(s->radio,&s->rate,&s->cutoff))goto fail;
    s->saved=true;
    s->frequency_saved=radio_profile_frequency_valid(cariboulite_channel_hif,cariboulite_full,s->frequency);
    double actual=(double)lo_hz;float rate=0;
    why="CaribouLite RX configuration or readback failed";
    if(cariboulite_radio_set_rx_bandwidth(s->radio,frontend_bandwidth(frontend->bandwidth_hz))||
       cariboulite_radio_set_rx_samp_cutoff(s->radio,frontend->rate_hz==500000?cariboulite_radio_rx_sample_rate_500khz:cariboulite_radio_rx_sample_rate_1000khz,
                                            frontend_cutoff(frontend))||
       cariboulite_radio_set_rx_gain_control(s->radio,true,0)||
       cariboulite_radio_set_frequency(s->radio,true,&actual)||
       cariboulite_radio_get_frequency(s->radio,&actual,NULL,NULL)||
       cariboulite_radio_get_rx_sample_rate_flt(s->radio,&rate)||
       !isfinite(actual)||!isfinite(rate)||fabs(actual-lo_hz)>1000||fabs(rate-frontend->rate_hz)>1)goto fail;
    source_frontend_state checked;
    if(source_frontend_get(s,&checked))goto fail;
    s->lo_readback=llround(actual);
    s->inverted=radio_profile_rx_spectrum_inverted(cariboulite_channel_hif,actual);
    if(gain_request&&!gain_request->automatic&&source_gain_set(s,*gain_request,error,capacity)) {
        why="Manual RX gain invalid or unverified at this frequency; restart with automatic gain";goto fail;
    }
    if(capture) {
        s->sample_capacity=65536;
        s->samples=malloc(s->sample_capacity*sizeof(*s->samples));
        if(!s->samples){why="CaribouLite sample allocation failed";goto fail;}
        s->activation_attempted=true;
        if(cariboulite_radio_activate_channel(s->radio,cariboulite_channel_dir_rx,true)) {
            why="Cannot start CaribouLite RX";goto fail;
        }
    }
    return s;
fail:
    snprintf(error,capacity,"%s",why);
    if(source_close(s)<0)snprintf(error,capacity,"CaribouLite RX cleanup failed");
    return NULL;
}

ssize_t source_read(radio_source *s,iq16_t *out,size_t capacity) {
    if(capacity>s->sample_capacity)capacity=s->sample_capacity;
    if(!capacity){errno=EINVAL;return -1;}
    while(!atomic_load(&s->cancelled)) {
        int n=cariboulite_radio_read_samples_timed(s->radio,s->samples,NULL,capacity,100000);
        if(n<0||(size_t)n>capacity){errno=EIO;return -1;}
        if(!n)continue; /* A timed read is not end-of-stream. */
        for(int i=0;i<n;i++) {
            out[i].i=s->samples[i].i;
            int q=s->samples[i].q;
            out[i].q=s->inverted?(q==-32768?32767:-q):q;
        }
        return n;
    }
    return 0;
}
