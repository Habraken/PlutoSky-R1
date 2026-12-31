#define _GNU_SOURCE
#define _DARWIN_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#include "audio_demod.h"
#include "source.h"
#include "wire.h"
#include "squelch.h"
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <math.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

enum { BLOCK=10000, READ_CAP=65536, AUDIO_CAP=512 };
typedef struct { uint64_t index; size_t count; iq16_t iq[BLOCK]; } frame;
typedef struct {
    uint64_t received, enqueued, processed, processed_pairs, pcm, drops, dropped_pairs;
    uint64_t reads, errors, gaps, resets, muted, budget_misses, cancelled;
    size_t max_depth;
    double read_max, dsp_max, dsp_wall, reader_cpu, dsp_cpu, elapsed;
} statistics;
typedef struct {
    pthread_mutex_t mutex;
    pthread_cond_t available;
    atomic_bool stop, worker_done;
    bool producer_done, active;
    frame *queue;
    size_t capacity, head, count;
    statistics stats;
    radio_source *source;
    audio_demod_t *dsp;
    pthread_t reader, worker;
    FILE *pcm;
    const char *input, *pcm_path;
    unsigned seconds, diagnostic_delay_ms, input_rate;
    const char *state;
    char error[128];
    char control_error[128];
    double started;
    wire *remote;
    uint32_t epoch;
    long long signal_hz;
    audio_demod_mode_t mode;
    const source_frontend *frontend;
    source_frontend custom_frontend;
    rx_gain_settings gain_requested;
    rx_squelch_settings squelch_requested, squelch_applied;
    rx_squelch_result squelch_result;
    uint64_t squelch_revision, squelch_applied_revision, squelch_muted;
} backend;
static unsigned rf_rate(const backend *b){return b->frontend->rate_hz;}
static size_t block_size(const backend *b){return rf_rate(b)/100;}
static const source_frontend *find_frontend(const char *id) {
    size_t count;const source_frontend *profiles=source_frontends(&count);
    for(size_t j=0;j<count;j++)if(!strcmp(profiles[j].id,id))return &profiles[j];
    return NULL;
}
static bool decimal_unsigned(const char *text,unsigned *value) {
    if(!*text)return false;unsigned long n=0;
    for(const char *p=text;*p;p++){if(*p<'0'||*p>'9'||n>6400000)return false;n=n*10+(unsigned)(*p-'0');}
    if(n>64000000)return false;*value=(unsigned)n;return true;
}
static bool append_json(char *out,size_t cap,size_t *used,const char *format,...) {
    if(*used>=cap)return false;va_list args;va_start(args,format);
    int n=vsnprintf(out+*used,cap-*used,format,args);va_end(args);
    if(n<0||(size_t)n>=cap-*used)return false;*used+=(size_t)n;return true;
}
static bool frontend_options_json(char *out,size_t cap) {
    size_t count,used=0;const source_frontend_options *options=source_frontend_choices(&count);
    for(size_t j=0;j<count;j++) {
        const source_frontend_options *o=&options[j];
        if(!append_json(out,cap,&used,"%s{\"modes\":[%s%s%s],\"phy_rate_hz\":%u,\"rate_hz\":%u,\"bandwidths_hz\":[",
            j?",":"",o->nbfm?"\"nbfm\"":"",o->nbfm&&o->wbfm?",":"",o->wbfm?"\"wbfm\"":"",o->phy_rate_hz,o->rate_hz))return false;
        for(size_t k=0;k<o->bandwidth_count;k++)if(!append_json(out,cap,&used,"%s%u",k?",":"",o->bandwidths[k]))return false;
        if(!append_json(out,cap,&used,"],\"digital_cutoffs_hz\":["))return false;
        for(size_t k=0;k<o->cutoff_count;k++)if(!append_json(out,cap,&used,"%s%u",k?",":"",o->cutoffs[k]))return false;
        if(!append_json(out,cap,&used,"]}"))return false;
    }
    return true;
}
static long long offset_hz(const backend *b){return b->mode==AUDIO_DEMOD_WBFM?250000:50000;}
static volatile sig_atomic_t interrupted;
static void on_signal(int sig){(void)sig;interrupted=1;}
static double now(clockid_t clock) {
    struct timespec t;if(clock_gettime(clock,&t)){perror("clock_gettime");exit(1);}
    return t.tv_sec+t.tv_nsec*1e-9;
}
static void pause_ms(unsigned ms) {
    struct timespec t={(time_t)(ms/1000),(long)(ms%1000)*1000000};
    while(nanosleep(&t,&t)&&errno==EINTR){}
}
static void fail(backend *b,const char *error) {
    pthread_mutex_lock(&b->mutex);
    snprintf(b->error,sizeof(b->error),"%s",error);b->stats.errors++;
    pthread_mutex_unlock(&b->mutex);
}
static void enqueue(backend *b,const frame *f) {
    pthread_mutex_lock(&b->mutex);
    if(b->count==b->capacity){b->stats.drops++;b->stats.dropped_pairs+=f->count;}
    else {
        b->queue[(b->head+b->count)%b->capacity]=*f;
        b->count++;b->stats.enqueued++;
        if(b->count>b->stats.max_depth)b->stats.max_depth=b->count;
        pthread_cond_signal(&b->available);
    }
    pthread_mutex_unlock(&b->mutex);
}
static void *reader_main(void *arg) {
    backend *b=arg;
    iq16_t *samples=malloc(READ_CAP*sizeof(*samples));
    frame *partial=calloc(1,sizeof(*partial));
    if(!samples||!partial){fail(b,"reader allocation failed");goto finished;}
    double cpu=now(CLOCK_THREAD_CPUTIME_ID),start=now(CLOCK_MONOTONIC);
    uint64_t index=0,limit=(uint64_t)b->seconds*rf_rate(b);
    while(!atomic_load(&b->stop)) {
        double t=now(CLOCK_MONOTONIC);
        ssize_t n=source_read(b->source,samples,READ_CAP);
        double elapsed=now(CLOCK_MONOTONIC)-t;
        pthread_mutex_lock(&b->mutex);
        b->stats.reads++;if(elapsed>b->stats.read_max)b->stats.read_max=elapsed;
        pthread_mutex_unlock(&b->mutex);
        if(n<0){if(!atomic_load(&b->stop))fail(b,"source read failed (continuity unknown)");break;}
        if(!n)break;
        if(limit&&index+(uint64_t)n>limit)n=(ssize_t)(limit-index);
        pthread_mutex_lock(&b->mutex);b->stats.received+=(uint64_t)n;
        b->stats.reader_cpu=now(CLOCK_THREAD_CPUTIME_ID)-cpu;pthread_mutex_unlock(&b->mutex);
        size_t used=0;
        while(used<(size_t)n&&!atomic_load(&b->stop)) {
            if(!partial->count)partial->index=index;
            size_t take=block_size(b)-partial->count;if(take>(size_t)n-used)take=(size_t)n-used;
            memcpy(partial->iq+partial->count,samples+used,take*sizeof(*samples));
            partial->count+=take;index+=take;used+=take;
            if(partial->count==block_size(b)){enqueue(b,partial);partial->count=0;}
        }
        /* Pace only the file adapter; hardware capture supplies its own clock. */
        if(b->input)while(!atomic_load(&b->stop)&&now(CLOCK_MONOTONIC)-start<index/(double)rf_rate(b))pause_ms(1);
        if(!b->input&&now(CLOCK_MONOTONIC)-start>2&&
           index>1.15*rf_rate(b)*(now(CLOCK_MONOTONIC)-start)) {
            fail(b,"actual input rate exceeds 1 MS/s; radio/FPGA rate mismatch");break;
        }
        if(limit&&index>=limit)break;
    }
    if(partial->count&&!atomic_load(&b->stop))enqueue(b,partial);
    pthread_mutex_lock(&b->mutex);b->stats.reader_cpu=now(CLOCK_THREAD_CPUTIME_ID)-cpu;pthread_mutex_unlock(&b->mutex);
finished:
    free(partial);free(samples);
    pthread_mutex_lock(&b->mutex);b->producer_done=true;pthread_cond_broadcast(&b->available);pthread_mutex_unlock(&b->mutex);
    return NULL;
}
static int16_t quantize(double x){return x>32767?32767:x< -32768?-32768:(int16_t)lrint(x);}
static void *worker_main(void *arg) {
    backend *b=arg;frame *f=malloc(sizeof(*f));int16_t pcm[AUDIO_CAP];float raw[AUDIO_CAP];
    if(!f){fail(b,"DSP allocation failed");atomic_store(&b->worker_done,true);return NULL;}
    uint64_t expected=0,osc_samples=0,audio_sequence=0;size_t warmup=4800;
    const double mix_hz=b->input?offset_hz(b):source_lo_readback(b->source)-b->signal_hz;
    const double angle=2*acos(-1.0)*mix_hz/rf_rate(b);
    const double ci=cos(angle),cq=sin(angle);
    double oi=1,oq=0,cpu=now(CLOCK_THREAD_CPUTIME_ID);
    rx_squelch detector;
    pthread_mutex_lock(&b->mutex);rx_squelch_settings sq=b->squelch_requested;pthread_mutex_unlock(&b->mutex);
    rx_squelch_reset(&detector,sq);
    for(;;) {
        pthread_mutex_lock(&b->mutex);
        while(!b->count&&!b->producer_done&&!atomic_load(&b->stop))pthread_cond_wait(&b->available,&b->mutex);
        if(atomic_load(&b->stop)||(!b->count&&b->producer_done)){pthread_mutex_unlock(&b->mutex);break;}
        *f=b->queue[b->head];b->head=(b->head+1)%b->capacity;b->count--;
        sq=b->squelch_requested;uint64_t sq_revision=b->squelch_revision;
        pthread_mutex_unlock(&b->mutex);
        double start=now(CLOCK_MONOTONIC);
        bool gap=f->index!=expected;
        if(gap) {
            audio_demod_reset(b->dsp);oi=1;oq=0;osc_samples=0;warmup=4800;
            rx_squelch_reset(&detector,sq);
            pthread_mutex_lock(&b->mutex);b->stats.gaps++;b->stats.resets++;pthread_mutex_unlock(&b->mutex);
        }
        expected=f->index+f->count;
        for(size_t j=0;j<f->count;j++) {
            double i=f->iq[j].i,q=f->iq[j].q;
            f->iq[j].i=quantize(i*oi-q*oq);f->iq[j].q=quantize(i*oq+q*oi);
            double next=oi*ci-oq*cq;oq=oi*cq+oq*ci;oi=next;
            if((++osc_samples&4095)==0){double norm=hypot(oi,oq);oi/=norm;oq/=norm;}
        }
        bool nbfm=b->mode==AUDIO_DEMOD_NBFM;
        audio_demod_result_t r=audio_demod_process_with_raw(b->dsp,f->iq,f->count,pcm,nbfm?raw:NULL,AUDIO_CAP,0);
        if(r.error||r.consumed!=f->count){fail(b,"DSP progress error");break;}
        rx_squelch_result sq_result={0};
        if(nbfm)sq_result=rx_squelch_process(&detector,sq,raw,pcm,r.produced);
        size_t muted=r.produced<warmup?r.produced:warmup;
        memset(pcm,0,muted*sizeof(*pcm));warmup-=muted;
        double elapsed=now(CLOCK_MONOTONIC)-start;
        if(b->diagnostic_delay_ms)pause_ms(b->diagnostic_delay_ms);
        if(b->pcm&&fwrite(pcm,sizeof(*pcm),r.produced,b->pcm)!=r.produced){fail(b,"PCM write failed");break;}
        if(b->remote&&r.produced) {
            wire_send(b->remote,1,gap?1:0,b->epoch,audio_sequence,pcm,r.produced*sizeof(*pcm));
            audio_sequence+=r.produced;
        }
        pthread_mutex_lock(&b->mutex);
        b->squelch_applied=sq;b->squelch_applied_revision=sq_revision;
        b->squelch_result=sq_result;b->squelch_muted+=sq_result.muted_samples;
        b->stats.processed++;b->stats.processed_pairs+=f->count;b->stats.pcm+=r.produced;b->stats.muted+=muted;
        b->stats.dsp_wall+=elapsed;if(elapsed>b->stats.dsp_max)b->stats.dsp_max=elapsed;
        if(elapsed>f->count/(double)rf_rate(b))b->stats.budget_misses++;
        b->stats.dsp_cpu=now(CLOCK_THREAD_CPUTIME_ID)-cpu;
        pthread_mutex_unlock(&b->mutex);
    }
    free(f);atomic_store(&b->worker_done,true);return NULL;
}
static void stop_backend(backend *b,bool abort) {
    if(!b->active){if(abort&&!b->error[0])b->state="idle";return;}
    pthread_mutex_lock(&b->mutex);bool done=b->producer_done;pthread_mutex_unlock(&b->mutex);
    /* A failed consumer must also cancel a producer blocked in a refill. */
    if(atomic_load(&b->worker_done)&&!done)abort=true;
    if(abort) {
        atomic_store(&b->stop,true);source_cancel(b->source);
        pthread_mutex_lock(&b->mutex);pthread_cond_broadcast(&b->available);pthread_mutex_unlock(&b->mutex);
    }
    pthread_join(b->reader,NULL);pthread_join(b->worker,NULL);
    pthread_mutex_lock(&b->mutex);b->stats.elapsed=now(CLOCK_MONOTONIC)-b->started;
    b->stats.cancelled+=b->count;b->count=0;pthread_mutex_unlock(&b->mutex);
    if(source_close(b->source)<0)fail(b,"RX configuration restore failed");b->source=NULL;
    if(b->pcm&&fclose(b->pcm))fail(b,"PCM close failed");b->pcm=NULL;
    audio_demod_destroy(b->dsp);b->dsp=NULL;
    b->active=false;b->state=b->error[0]?"fault":abort?"idle":"completed";
}
static FILE *open_pcm(backend *b) {
    int fd=open(b->pcm_path,O_WRONLY|O_CREAT|O_NOFOLLOW|O_NONBLOCK,0600);
    if(fd<0)return NULL;
    struct stat out,in;
    if(fstat(fd,&out)||!S_ISREG(out.st_mode)||
        (b->input&&!stat(b->input,&in)&&in.st_dev==out.st_dev&&in.st_ino==out.st_ino)) {
        close(fd);errno=EINVAL;return NULL;
    }
    if(ftruncate(fd,0)){close(fd);return NULL;}
    FILE *f=fdopen(fd,"wb");if(!f)close(fd);return f;
}
static void start_backend(backend *b) {
    if(b->active)return;
    b->state="idle";b->error[0]=0;b->stats=(statistics){0};b->head=b->count=0;b->producer_done=false;
    b->squelch_applied_revision=0;b->squelch_result=(rx_squelch_result){0};b->squelch_muted=0;
    atomic_store(&b->stop,false);atomic_store(&b->worker_done,false);
    b->source=source_open(b->input,b->signal_hz+offset_hz(b),b->input_rate,true,&b->gain_requested,b->frontend,b->error,sizeof(b->error));
    if(!b->source){b->state="fault";return;}
    audio_demod_config_t cfg={.rf_rate=rf_rate(b),.audio_rate=48000,
        .deemph_tau=b->mode==AUDIO_DEMOD_WBFM?50e-6f:0,.pcm_gain=12000};
    b->dsp=audio_demod_create(b->mode,&cfg);
    if(b->pcm_path)b->pcm=open_pcm(b);
    if(!b->dsp||(b->pcm_path&&!b->pcm)) {
        snprintf(b->error,sizeof(b->error),"DSP or output initialization failed");
        if(b->pcm)fclose(b->pcm);b->pcm=NULL;audio_demod_destroy(b->dsp);b->dsp=NULL;
        if(source_close(b->source)<0)snprintf(b->error,sizeof(b->error),"RX restore failed");
        b->source=NULL;b->state="fault";return;
    }
    b->started=now(CLOCK_MONOTONIC);
    b->epoch++;
    int rc=pthread_create(&b->worker,NULL,worker_main,b);
    if(!rc) {
        rc=pthread_create(&b->reader,NULL,reader_main,b);
        if(rc){atomic_store(&b->stop,true);pthread_mutex_lock(&b->mutex);pthread_cond_broadcast(&b->available);pthread_mutex_unlock(&b->mutex);pthread_join(b->worker,NULL);}
    }
    if(rc) {
        snprintf(b->error,sizeof(b->error),"worker creation failed");
        if(source_close(b->source)<0)snprintf(b->error,sizeof(b->error),"RX restore failed");
        b->source=NULL;if(b->pcm)fclose(b->pcm);b->pcm=NULL;
        audio_demod_destroy(b->dsp);b->dsp=NULL;b->state="fault";return;
    }
    b->active=true;b->state="running";
}
static void status(backend *b,char *out,size_t cap) {
    const source_profile *profile=source_get_profile();
    char clocks_json[480]="null",hardware_json[180]="null";source_clocks clocks;
    if(b->active&&!b->input&&!source_clocks_get(b->source,&clocks)) {
        size_t used=0;bool ok=append_json(clocks_json,sizeof(clocks_json),&used,"{\"kind\":\"%s\",\"rx_hz\":[",clocks.kind);
        for(unsigned j=0;j<clocks.rx_count&&ok;j++)ok=append_json(clocks_json,sizeof(clocks_json),&used,"%s%llu",j?",":"",clocks.rx[j]);
        if(ok)ok=append_json(clocks_json,sizeof(clocks_json),&used,"],\"tx_hz\":[");
        for(unsigned j=0;j<clocks.tx_count&&ok;j++)ok=append_json(clocks_json,sizeof(clocks_json),&used,"%s%llu",j?",":"",clocks.tx[j]);
        if(ok)ok=append_json(clocks_json,sizeof(clocks_json),&used,"],\"capture_hz\":%u,\"rx_fir\":%s,\"tx_fir\":%s}",clocks.capture_hz,
            clocks.rx_fir<0?"null":clocks.rx_fir?"true":"false",clocks.tx_fir<0?"null":clocks.tx_fir?"true":"false");
        if(!ok)strcpy(clocks_json,"null");
    }
    size_t hardware_count;const unsigned *hardware_rates=source_hardware_rates(&hardware_count);
    if(hardware_count) {
        size_t used=0;bool ok=append_json(hardware_json,sizeof(hardware_json),&used,"{\"version\":1,\"default_hz\":4000000,\"rates_hz\":[");
        for(size_t j=0;j<hardware_count&&ok;j++)ok=append_json(hardware_json,sizeof(hardware_json),&used,"%s%u",j?",":"",hardware_rates[j]);
        if(ok)ok=append_json(hardware_json,sizeof(hardware_json),&used,"]}");
        if(!ok)strcpy(hardware_json,"null");
    }
    double rssi;char rssi_value[40]="null";
    if(b->active&&!b->input&&!source_rssi_get(b->source,&rssi)&&isfinite(rssi)&&rssi>=-1000&&rssi<=1000)
        snprintf(rssi_value,sizeof(rssi_value),"%.2f",rssi);
    rx_gain_state gain={0};source_frontend_state frontend_state={0};
    bool frontend_applied=b->active&&!b->input&&!source_frontend_get(b->source,&frontend_state);
    char frontend_report[640],frontend_values[256]="null",frontend_configured[256],frontend_profiles[1400]="",frontend_options[1024]="";
    if(!frontend_options_json(frontend_options,sizeof(frontend_options))){snprintf(out,cap,"{\"error\":\"Frontend metadata overflow\"}");return;}
    if(frontend_applied)snprintf(frontend_values,sizeof(frontend_values),
        "{\"id\":\"%s\",\"phy_rate_hz\":%u,\"rate_hz\":%u,\"bandwidth_hz\":%u,\"digital_cutoff_hz\":%u}",
        b->frontend->id,frontend_state.phy_rate_hz,frontend_state.rate_hz,frontend_state.bandwidth_hz,frontend_state.digital_cutoff_hz);
    snprintf(frontend_configured,sizeof(frontend_configured),"{\"id\":\"%s\",\"phy_rate_hz\":%u,\"rate_hz\":%u,\"bandwidth_hz\":%u,\"digital_cutoff_hz\":%u}",
        b->frontend->id,b->frontend->phy_rate_hz,b->frontend->rate_hz,b->frontend->bandwidth_hz,b->frontend->digital_cutoff_hz);
    snprintf(frontend_report,sizeof(frontend_report),"{\"requested\":\"%s\",\"configured\":%s,\"applied\":%s}",b->frontend->id,frontend_configured,frontend_values);
    size_t profile_count,used=0;const source_frontend *options=source_frontends(&profile_count);
    for(size_t j=0;j<profile_count;j++) {
        const source_frontend *p=&options[j];
        int n=snprintf(frontend_profiles+used,sizeof(frontend_profiles)-used,
            "%s{\"id\":\"%s\",\"label\":\"%s\",\"modes\":[%s%s%s],\"phy_rate_hz\":%u,\"rate_hz\":%u,\"bandwidth_hz\":%u,\"digital_cutoff_hz\":%u}",
            j?",":"",p->id,p->label,p->nbfm?"\"nbfm\"":"",p->nbfm&&p->wbfm?",":"",p->wbfm?"\"wbfm\"":"",
            p->phy_rate_hz,p->rate_hz,p->bandwidth_hz,p->digital_cutoff_hz);
        if(n<0||(size_t)n>=sizeof(frontend_profiles)-used){frontend_profiles[0]=0;break;}used+=(size_t)n;
    }

    if(b->active&&!b->input&&source_gain_get(b->source,&gain))gain.available=false;
    /* Identity is read once per SSH session, without initializing the radio.
     * A fresh connection always discovers the currently attached board. */
    static bool described=false,available=false;
    static char model[96],device_id[128],hostname[128];
    if(!described) {
        available=source_identify(model,sizeof(model),device_id,sizeof(device_id));
        if(gethostname(hostname,sizeof(hostname)-1))hostname[0]=0;
        /* Identity strings are labels, never unescaped JSON or control text. */
        char *fields[]={model,device_id,hostname};
        for(unsigned j=0;j<3;j++)for(char *p=fields[j];*p;p++)
            if((unsigned char)*p<32||*p=='"'||*p=='\\')*p='_';
        described=true;
    }
    pthread_mutex_lock(&b->mutex);statistics s=b->stats;size_t depth=b->count;
    char gain_applied[128]="null",gain_limits[160]="null",gain_requested[128],gain_report[640];
    if(gain.available)snprintf(gain_applied,sizeof(gain_applied),"{\"mode\":\"%s\",\"gain_mdb\":%d}",gain.automatic?"auto":"manual",gain.gain_mdb);
    if(rx_gain_limits_valid(gain))snprintf(gain_limits,sizeof(gain_limits),"{\"min_mdb\":%d,\"max_mdb\":%d,\"step_mdb\":%d}",gain.min_mdb,gain.max_mdb,gain.step_mdb);
    if(b->gain_requested.automatic)strcpy(gain_requested,"{\"mode\":\"auto\",\"gain_mdb\":null}");
    else snprintf(gain_requested,sizeof(gain_requested),"{\"mode\":\"manual\",\"gain_mdb\":%d}",b->gain_requested.gain_mdb);
    snprintf(gain_report,sizeof(gain_report),"{\"available\":%s,\"requested\":%s,\"applied\":%s,\"limits\":%s,\"limits_frequency_hz\":%lld}",
             gain.available?"true":"false",gain_requested,gain_applied,gain_limits,
             b->active&&!b->input?source_lo_readback(b->source):0);
    bool sq_supported=b->mode==AUDIO_DEMOD_NBFM;
    bool sq_pending=b->active&&sq_supported&&b->squelch_applied_revision!=b->squelch_revision;
    rx_squelch_settings desired=b->squelch_requested,applied=b->squelch_applied,defaults=rx_squelch_defaults();
    char sq_applied[160]="null",sq_rms[32]="null",sq_report[640];
    if(b->active&&sq_supported&&b->squelch_applied_revision)
        snprintf(sq_applied,sizeof(sq_applied),"{\"enabled\":%s,\"open_milli\":%u,\"close_milli\":%u}",
                 applied.enabled?"true":"false",applied.open_milli,applied.close_milli);
    if(b->active&&sq_supported&&b->squelch_result.valid)
        snprintf(sq_rms,sizeof(sq_rms),"%.6f",b->squelch_result.noise_rms);
    const char *sq_gate=!sq_supported?"not_applicable":!b->active?"idle":sq_pending?"pending":
                        !applied.enabled?"off":b->squelch_result.gate_open?"open":"closed";
    snprintf(sq_report,sizeof(sq_report),"{\"supported\":%s,\"requested\":{\"enabled\":%s,\"open_milli\":%u,\"close_milli\":%u},"
        "\"applied\":%s,\"pending\":%s,\"gate\":\"%s\",\"noise_rms\":%s,\"muted_samples\":%"PRIu64"}",
        sq_supported?"true":"false",desired.enabled?"true":"false",desired.open_milli,desired.close_milli,
        sq_applied,sq_pending?"true":"false",sq_gate,sq_rms,b->squelch_muted);
    char lo_actual[32]="null",lo_error[32]="null";
    if(b->active&&!b->input) {
        long long actual=source_lo_readback(b->source);
        snprintf(lo_actual,sizeof(lo_actual),"%lld",actual);
        snprintf(lo_error,sizeof(lo_error),"%lld",actual-b->signal_hz-offset_hz(b));
    }
    int written=snprintf(out,cap,"{\"schema_version\":1,\"receiver_control_version\":1,\"radio_type\":\"%s\",\"state\":\"%s\",\"error\":\"%s\",\"rate_hz\":%u,\"phy_rate_hz\":%u,\"hardware_decimation\":1,\"software_decimation\":%u,\"lo_hz\":%lld,"
        "\"signal_hz\":%lld,\"lo_readback_hz\":%s,\"lo_error_hz\":%s,\"mode\":\"%s\",\"deemphasis_us\":%d,\"settings_applied\":%s,\"queue_capacity\":%zu,\"queue_depth\":%zu,\"queue_max\":%zu,"
        "\"received_pairs\":%"PRIu64",\"enqueued_blocks\":%"PRIu64",\"processed_blocks\":%"PRIu64","
        "\"processed_pairs\":%"PRIu64",\"pcm_samples\":%"PRIu64",\"queue_drops\":%"PRIu64",\"dropped_pairs\":%"PRIu64","
        "\"observed_gaps\":%"PRIu64",\"dsp_resets\":%"PRIu64",\"muted_samples\":%"PRIu64","
        "\"read_calls\":%"PRIu64",\"errors\":%"PRIu64",\"cancelled_blocks\":%"PRIu64","
        "\"processing_budget_misses\":%"PRIu64",\"processing_max_ms\":%.6f,"
        "\"processing_wall_seconds\":%.6f,\"dsp_cpu_seconds\":%.6f,\"reader_cpu_seconds\":%.6f,"
        "\"read_max_ms\":%.6f,\"elapsed_seconds\":%.6f,\"audio_transport_drops\":%"PRIu64",\"hardware_lost_pairs\":null,\"clocks\":%s,\"rssi\":{\"value\":%s},\"squelch\":%s,\"gain\":%s,\"frontend\":%s,"
        "\"capabilities\":{\"version\":1,\"available\":%s,\"model\":\"%s\",\"device_id\":\"%s\",\"host\":\"%s\","
        "\"channel\":\"%s\",\"modes\":[\"nbfm\",\"wbfm\"],\"frequency_ranges_hz\":[[70000000,5999750000]],"
        "\"controls\":[\"rx\",\"frequency\",\"mode\",\"noise_squelch\",\"rx_gain\",\"frontend_profiles\",\"frontend_controls\"],"
        "\"clock_chain\":{\"version\":1},\"hardware_iq_rates\":%s,"
        "\"rssi\":{\"version\":1,\"unit\":\"%s\",\"reference\":\"%s\",\"calibrated\":false,\"decimal_places\":%u},"
        "\"frontend_controls\":{\"version\":1,\"restart_required\":true,\"options\":[%s]},"
        "\"frontend_profiles\":{\"version\":1,\"default\":\"wide\",\"restart_required\":true,\"profiles\":[%s]},"
        "\"rx_gain\":{\"version\":1,\"modes\":[\"auto\",\"manual\"],\"default_mode\":\"auto\",\"units\":\"milli_db\",\"live\":true,\"limits_scope\":\"running_station\"},"
        "\"noise_squelch\":{\"version\":1,\"modes\":[\"nbfm\"],\"default_enabled\":false,\"default_open_milli\":%u,"
        "\"default_close_milli\":%u,\"min_milli\":1,\"max_milli\":8000,\"step_milli\":1},"
        "\"audio_rate_hz\":48000,\"audio_channels\":1,\"tx\":false}}\n",
        profile->name,b->state,b->error,rf_rate(b),b->input?b->input_rate:b->frontend->phy_rate_hz,
        b->input?b->input_rate/b->frontend->rate_hz:b->frontend->phy_rate_hz/b->frontend->rate_hz,
        b->signal_hz+offset_hz(b),b->signal_hz,lo_actual,lo_error,audio_demod_mode_name(b->mode),
        b->mode==AUDIO_DEMOD_WBFM?50:0,b->active&&!b->input?"true":"false",
        b->capacity,depth,s.max_depth,s.received,s.enqueued,s.processed,s.processed_pairs,s.pcm,
        s.drops,s.dropped_pairs,s.gaps,s.resets,s.muted,s.reads,s.errors,s.cancelled,
        s.budget_misses,s.dsp_max*1000,s.dsp_wall,s.dsp_cpu,s.reader_cpu,s.read_max*1000,
        b->active?now(CLOCK_MONOTONIC)-b->started:s.elapsed,wire_audio_drops(b->remote),clocks_json,rssi_value,sq_report,gain_report,frontend_report,
        (b->input||available)?"true":"false",model,device_id,hostname,
        !strcmp(profile->name,"cariboulite")?"HiF":"RX1",hardware_json,profile->rssi_unit,profile->rssi_reference,profile->rssi_decimal_places,frontend_options,frontend_profiles,defaults.open_milli,defaults.close_milli);
    pthread_mutex_unlock(&b->mutex);
    if(written<0||(size_t)written>=cap)snprintf(out,cap,"{\"state\":\"fault\",\"error\":\"Status payload exceeds wire capacity\"}");
}
static int address(const char *path,struct sockaddr_un *a) {
    if(strlen(path)>=sizeof(a->sun_path))return -1;
    memset(a,0,sizeof(*a));a->sun_family=AF_UNIX;strcpy(a->sun_path,path);return 0;
}
static int client(const char *path,const char *command) {
    struct sockaddr_un a;if(address(path,&a))return 2;
    int fd=socket(AF_UNIX,SOCK_STREAM,0);if(fd<0||connect(fd,(struct sockaddr*)&a,sizeof(a))){perror("connect");return 1;}
    char line[128];int n=snprintf(line,sizeof(line),"%s\n",command);if(n<0||(size_t)n>=sizeof(line))return 2;
    if(write(fd,line,(size_t)n)!=n)return 1;
    char buf[4096];ssize_t got;
    while((got=read(fd,buf,sizeof(buf)))>0)if(fwrite(buf,1,(size_t)got,stdout)!=(size_t)got)return 1;
    close(fd);return got<0?1:0;
}
static bool dispatch(backend *b,const char *command,bool *quit) {
    b->control_error[0]=0;
    if(!strncmp(command,"gain ",5)) {
        if(!b->active||b->input)return false;
        rx_gain_settings requested={.automatic=true};
        if(strcmp(command,"gain auto")) {
            if(strncmp(command,"gain manual ",12))return false;
            const char *p=command+12;char *end;
            if(*p=='-')p++;
            if(*p<'0'||*p>'9')return false;
            errno=0;long value=strtol(command+12,&end,10);
            if(errno||*end||value<-200000||value>200000)return false;
            requested=(rx_gain_settings){false,(int)value};
        }
        rx_gain_state current;
        if(source_gain_get(b->source,&current)||!rx_gain_valid(current,requested)) {
            snprintf(b->control_error,sizeof(b->control_error),"RX gain unavailable or outside current frequency range/step");return false;
        }
        char error[128];int result=source_gain_set(b->source,requested,error,sizeof(error));
        if(result>0){snprintf(b->control_error,sizeof(b->control_error),"%s",error);return false;}
        if(result<0){fail(b,error);stop_backend(b,true);return true;}
        pthread_mutex_lock(&b->mutex);b->gain_requested=requested;pthread_mutex_unlock(&b->mutex);
    }
    else if(!strncmp(command,"squelch ",8)) {
        unsigned values[3];const char *p=command+8;
        for(unsigned j=0;j<3;j++) {
            if(*p<'0'||*p>'9')return false;
            char *end;errno=0;unsigned long value=strtoul(p,&end,10);
            if(errno||value>8000||*end!=(j==2?'\0':' '))return false;
            values[j]=(unsigned)value;p=end+(j!=2);
        }
        if(values[0]>1)return false;
        rx_squelch_settings sq={values[0]!=0,values[1],values[2]};
        if(!rx_squelch_valid(sq)||(sq.enabled&&b->mode!=AUDIO_DEMOD_NBFM))return false;
        pthread_mutex_lock(&b->mutex);
        b->squelch_requested=sq;b->squelch_revision++;
        pthread_mutex_unlock(&b->mutex);
    }
    else if(!strncmp(command,"configure ",10)) {
        char *end;audio_demod_mode_t parsed;errno=0;
        long long hz=strtoll(command+10,&end,10);
        char mode[8],id[24],numbers[4][24],tail;
        int fields=sscanf(end," %7s %23s %23s %23s %23s %23s %c",mode,id,numbers[0],numbers[1],numbers[2],numbers[3],&tail);
        if(errno||command[10]<'0'||command[10]>'9'||*end!=' '||hz<70000000||hz>5999750000LL||
           (fields!=1&&fields!=2&&fields!=5&&fields!=6)||!audio_demod_mode_parse(mode,&parsed)||
           (parsed!=AUDIO_DEMOD_NBFM&&parsed!=AUDIO_DEMOD_WBFM))return false;
        const source_frontend *selected=fields==1?b->frontend:find_frontend(id);
        source_frontend custom={.id="custom",.label="Custom",.nbfm=true,.wbfm=true};
        if(fields==5||fields==6) {
            if(strcmp(id,"custom")||!decimal_unsigned(numbers[0],&custom.rate_hz)||
               !decimal_unsigned(numbers[1],&custom.bandwidth_hz)||!decimal_unsigned(numbers[2],&custom.digital_cutoff_hz))return false;
            size_t count;const source_frontend_options *options=source_frontend_choices(&count);
            for(size_t j=0;j<count;j++)if(options[j].rate_hz==custom.rate_hz&&
                (parsed==AUDIO_DEMOD_WBFM?options[j].wbfm:options[j].nbfm))custom.phy_rate_hz=options[j].phy_rate_hz;
            if(fields==6&&!decimal_unsigned(numbers[3],&custom.phy_rate_hz))return false;
            selected=&custom;
        }
        if(!selected||(parsed==AUDIO_DEMOD_NBFM?!selected->nbfm:!selected->wbfm)||
           !source_frontend_valid(selected,parsed==AUDIO_DEMOD_WBFM)) {
            snprintf(b->control_error,sizeof(b->control_error),"Frontend combination unavailable for this mode");return false;
        }
        source_frontend chosen=*selected;
        bool restart=b->active;
        stop_backend(b,true);
        if(b->error[0])return true;
        b->signal_hz=hz;b->mode=parsed;
        if(!strcmp(chosen.id,"custom")){b->custom_frontend=chosen;b->frontend=&b->custom_frontend;}
        else b->frontend=selected;
        if(restart)start_backend(b);
    }
    else if(!strcmp(command,"start"))start_backend(b);
    else if(!strcmp(command,"stop"))stop_backend(b,true);
    else if(!strcmp(command,"quit")){stop_backend(b,true);*quit=true;}
    else if(strcmp(command,"status"))return false;
    return true;
}
static int stdio_session(backend *b) {
    if(isatty(STDOUT_FILENO)){fprintf(stderr,"Framed stdout requires a pipe, not a terminal\n");return 2;}
    /* SDK diagnostics must never be mixed with the framed audio/control pipe. */
    int protocol_fd=dup(STDOUT_FILENO);
    if(protocol_fd<0)return 1;
    if(dup2(STDERR_FILENO,STDOUT_FILENO)<0){close(protocol_fd);return 1;}
    b->remote=wire_open(protocol_fd);if(!b->remote){close(protocol_fd);return 1;}
    char line[128];size_t used=0;double deadline=0;bool quit=false;uint64_t reply=0;
    while(!quit&&!interrupted&&!wire_failed(b->remote)) {
        if(b->active&&atomic_load(&b->worker_done)) {
            stop_backend(b,false);char report[4096];status(b,report,sizeof(report));
            if(!wire_send(b->remote,2,0,b->epoch,0,report,strlen(report)))break;
        }
        if(used&&now(CLOCK_MONOTONIC)>deadline)break;
        struct pollfd p={STDIN_FILENO,POLLIN,0};int ready=poll(&p,1,100);
        if(ready<0){if(errno==EINTR)continue;break;}
        if(!ready)continue;
        char ch;ssize_t n=read(STDIN_FILENO,&ch,1);
        if(n<=0)break;
        if(!used)deadline=now(CLOCK_MONOTONIC)+1;
        if(ch!='\n') {
            if(used==sizeof(line)-1)break;
            line[used++]=ch;continue;
        }
        line[used]=0;used=0;char report[4096];
        if(dispatch(b,line,&quit))status(b,report,sizeof(report));
        else snprintf(report,sizeof(report),"{\"error\":\"%s\"}\n",b->control_error[0]?b->control_error:"unknown command");
        if(!wire_send(b->remote,2,0,b->epoch,++reply,report,strlen(report)))break;
    }
    stop_backend(b,true);wire_close(b->remote);b->remote=NULL;close(protocol_fd);
    return b->error[0]?1:0;
}
int main(int argc,char **argv) {
    backend b={.mutex=PTHREAD_MUTEX_INITIALIZER,.available=PTHREAD_COND_INITIALIZER,.capacity=32,
        .state="idle",.signal_hz=430100000,.mode=AUDIO_DEMOD_NBFM,.input_rate=1000000};
    atomic_init(&b.stop,false);atomic_init(&b.worker_done,false);
    b.frontend=find_frontend("wide");
    b.gain_requested=(rx_gain_settings){.automatic=true};
    b.squelch_requested=rx_squelch_defaults();b.squelch_revision=1;
    const char *path=NULL,*command=NULL;
    bool stdio=false,check_config=false;
    for(int i=1;i<argc;i++) {
        if(!strcmp(argv[i],"--stdio")){stdio=true;continue;}
        if(!strcmp(argv[i],"--check-config")) {
            if(i+2>=argc)goto usage;
            char text[128];bool quit=false;
            int n=snprintf(text,sizeof(text),"configure %s %s",argv[i+1],argv[i+2]);
            if(n<0||(size_t)n>=sizeof(text)||!dispatch(&b,text,&quit))goto usage;
            i+=2;check_config=true;continue;
        }
        if(i+1==argc)goto usage;const char *key=argv[i],*value=argv[++i];
        if(!strcmp(key,"--socket"))path=value;
        else if(!strcmp(key,"--input"))b.input=value;
        else if(!strcmp(key,"--pcm"))b.pcm_path=value;
        else if(!strcmp(key,"--command"))command=value;
        else if(!strcmp(key,"--input-rate")) {
            if(!strcmp(value,"1000000"))b.input_rate=1000000;
            else if(!strcmp(value,"4000000"))b.input_rate=4000000;
            else if(!strcmp(value,"3000000"))b.input_rate=3000000;
            else goto usage;
        }
        else {
            char *end;errno=0;unsigned long n=strtoul(value,&end,10);
            if(errno||!*value||*end||n>3600)goto usage;
            if(!strcmp(key,"--queue-blocks")&&n>=1&&n<=256)b.capacity=n;
            else if(!strcmp(key,"--seconds"))b.seconds=n;
            else if(!strcmp(key,"--diagnostic-delay-ms")&&n<=1000)b.diagnostic_delay_ms=n;
            else goto usage;
        }
    }
    if(check_config) {
        if(stdio||path||command||b.input||b.pcm_path)goto usage;
        radio_source *s=source_open(NULL,b.signal_hz+offset_hz(&b),b.input_rate,false,&b.gain_requested,b.frontend,b.error,sizeof(b.error));
        if(!s){fprintf(stderr,"%s\n",b.error);return 1;}
        long long actual=source_lo_readback(s);int rc=source_close(s);
        printf("{\"signal_hz\":%lld,\"mode\":\"%s\",\"requested_lo_hz\":%lld,\"lo_readback_hz\":%lld,\"lo_error_hz\":%lld,\"capture_started\":false,\"restored\":%s}\n",
            b.signal_hz,audio_demod_mode_name(b.mode),b.signal_hz+offset_hz(&b),actual,
            actual-b.signal_hz-offset_hz(&b),rc<0?"false":"true");
        return rc<0?1:0;
    }
    if(stdio&&(path||command))goto usage;
    if(!b.input&&b.input_rate!=1000000)goto usage;
    if(!path&&!stdio)goto usage;if(command)return client(path,command);
    if(stdio) {
        b.queue=calloc(b.capacity,sizeof(frame));if(!b.queue)return 1;
        signal(SIGINT,on_signal);signal(SIGTERM,on_signal);signal(SIGHUP,on_signal);signal(SIGPIPE,SIG_IGN);
        int rc=stdio_session(&b);free(b.queue);
        pthread_cond_destroy(&b.available);pthread_mutex_destroy(&b.mutex);return rc;
    }
    /* A private directory plus same-UID socket access forms the local boundary.
     * There is intentionally no TCP listener in this milestone. */
    char dir[sizeof(((struct sockaddr_un*)0)->sun_path)];
    if(strlen(path)>=sizeof(dir))goto usage;strcpy(dir,path);
    char *slash=strrchr(dir,'/');if(!slash||slash==dir)goto usage;*slash=0;
    struct stat st;if(lstat(dir,&st)||!S_ISDIR(st.st_mode)||st.st_uid!=getuid()||(st.st_mode&077)!=0){fprintf(stderr,"Socket directory must be owned by this user with mode 0700\n");return 1;}
    struct sockaddr_un addr;if(address(path,&addr))goto usage;
    if(lstat(path,&st)==0||errno!=ENOENT){fprintf(stderr,"Socket path already exists or cannot be checked\n");return 1;}
    b.queue=calloc(b.capacity,sizeof(frame));if(!b.queue)return 1;
    umask(077);int server=socket(AF_UNIX,SOCK_STREAM,0);
    if(server<0||bind(server,(struct sockaddr*)&addr,sizeof(addr))||listen(server,4)){perror("listen");return 1;}
    struct stat owned;if(lstat(path,&owned))return 1;
    signal(SIGINT,on_signal);signal(SIGTERM,on_signal);signal(SIGHUP,on_signal);signal(SIGPIPE,SIG_IGN);
    bool quit=false;
    while(!quit&&!interrupted) {
        if(b.active&&atomic_load(&b.worker_done))stop_backend(&b,false);
        struct pollfd p={server,POLLIN,0};int ready=poll(&p,1,100);
        if(ready<0){if(errno==EINTR)continue;fail(&b,"control poll failed");break;}
        if(!ready)continue;
        int fd=accept(server,NULL,NULL);if(fd<0)continue;
#ifdef __linux__
        struct ucred credentials;socklen_t credentials_size=sizeof(credentials);
        if(getsockopt(fd,SOL_SOCKET,SO_PEERCRED,&credentials,&credentials_size)||credentials.uid!=getuid()){close(fd);continue;}
#elif defined(__APPLE__)
        uid_t peer_uid;gid_t peer_gid;
        if(getpeereid(fd,&peer_uid,&peer_gid)||peer_uid!=getuid()){close(fd);continue;}
#endif
        char line[128];size_t used=0;bool complete=false;
        double deadline=now(CLOCK_MONOTONIC)+1;
        while(used<sizeof(line)-1&&now(CLOCK_MONOTONIC)<deadline) {
            struct pollfd peer={fd,POLLIN,0};if(poll(&peer,1,100)<=0)continue;
            ssize_t n=read(fd,line+used,1);if(n<=0)break;
            if(line[used++]=='\n'){complete=true;break;}
        }
        line[used]=0;
        if(complete) {
            line[used-1]=0;
            if(!dispatch(&b,line,&quit)){char e[192];int n=snprintf(e,sizeof(e),"{\"error\":\"%s\"}\n",b.control_error[0]?b.control_error:"unknown command");(void)write(fd,e,(size_t)n);close(fd);continue;}
            char report[4096];status(&b,report,sizeof(report));(void)write(fd,report,strlen(report));
        }
        close(fd);
    }
    stop_backend(&b,true);close(server);
    if(!lstat(path,&st)&&st.st_dev==owned.st_dev&&st.st_ino==owned.st_ino)unlink(path);
    free(b.queue);pthread_cond_destroy(&b.available);pthread_mutex_destroy(&b.mutex);
    return b.error[0]?1:0;
usage:
    fprintf(stderr,"Usage: %s --socket PRIVATE_DIR/control.sock [--input IQ16_FILE]\n"
      " [--pcm OUTPUT_S16] [--seconds N] [--queue-blocks 32]\n"
      " [--diagnostic-delay-ms N] | --socket PATH --command start|stop|status|quit\n"
      " or --stdio [--input IQ16_FILE] [--input-rate 1000000|4000000] [--seconds N]\n"
      " or --check-config SIGNAL_HZ nbfm|wbfm (no capture)\n",argv[0]);return 2;
}
