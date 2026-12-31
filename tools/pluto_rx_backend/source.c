#define _POSIX_C_SOURCE 200809L
#include "source.h"
#include "decimator.h"
#include "readback.h"
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/stat.h>
const source_profile *source_get_profile(void) {
    static const source_profile profile={"pluto",4000000,4,"dB","relative",2};
    return &profile;
}
const source_frontend *source_frontends(size_t *count) {
    static const source_frontend profiles[]={
        {"wide","Wide baseline",true,true,4000000,1000000,1000000,500000},
        {"voice","NBFM narrow frontend",true,false,4000000,500000,200000,175000},
        {"broadcast","WBFM frontend",false,true,4000000,1000000,800000,500000}
    };
    *count=sizeof(profiles)/sizeof(profiles[0]);return profiles;
}
const source_frontend_options *source_frontend_choices(size_t *count) {
    static const unsigned bandwidths[]={200000,250000,300000,350000,400000,500000,600000,700000,800000,900000,1000000},broadcast_bw[]={800000,900000,1000000};
    static const unsigned wide_cutoffs[]={250000,375000,500000},voice_cutoffs[]={125000,175000},broadcast_cutoffs[]={500000};
#define N(a) (sizeof(a)/sizeof((a)[0]))
    static const source_frontend_options options[]={
        {true,false,4000000,1000000,bandwidths,wide_cutoffs,N(bandwidths),N(wide_cutoffs)},
        {true,false,4000000,500000,bandwidths,voice_cutoffs,N(bandwidths),N(voice_cutoffs)},
        {false,true,4000000,1000000,broadcast_bw,broadcast_cutoffs,N(broadcast_bw),N(broadcast_cutoffs)}
    };
#undef N
    *count=sizeof(options)/sizeof(options[0]);return options;
}
const unsigned *source_hardware_rates(size_t *count) {
    static const unsigned rates[]={3000000,4000000};*count=2;return rates;
}
bool source_hardware_rate_valid(unsigned nominal,unsigned requested) {
    return nominal==4000000&&(requested==3000000||requested==4000000);
}
bool source_identify(char *model,size_t model_size,char *device_id,size_t id_size) {
    snprintf(model,model_size,"PlutoSky / AD9361");
    if(id_size)device_id[0]=0;
    FILE *f=fopen("/sys/firmware/devicetree/base/serial-number","r");
    if(f){if(id_size&&fgets(device_id,(int)id_size,f))device_id[strcspn(device_id,"\r\n")]=0;fclose(f);}
#ifdef WITH_IIO
    return true;
#else
    return false;
#endif
}
#ifdef WITH_IIO
#include <iio.h>
#endif
struct radio_source {
    int fd;
    long long lo_readback;
    const source_frontend *frontend;
    unsigned input_rate;
    rx_decimator decimator,half_decimator;
#ifdef WITH_IIO
    struct iio_context *ctx;
    struct iio_device *adc,*phy;
    struct iio_channel *rx, *tx, *lo, *i, *q;
    struct iio_buffer *buffer;
    long long rate, adc_rate, frequency, bandwidth,tx_rate,tx_bandwidth;
    int rx_fir,tx_fir;
    long long buffer_length, watermark;
    char mode[64], port[64];
    double gain;
    bool saved, channels_saved, buffer_saved, watermark_saved, fast;
    bool *enabled;
    unsigned channels;
#endif
};
#ifdef WITH_IIO
static int read_fir(radio_source *s,const char *name,int *out) {
    char path[256];snprintf(path,sizeof(path),"/sys/bus/iio/devices/%s/%s",iio_device_get_id(s->phy),name);
    FILE *f=fopen(path,"r");int value=-1;if(!f)return -1;
    int n=fscanf(f,"%d",&value);fclose(f);if(n!=1||(value!=0&&value!=1))return -1;*out=value;return 0;
}
static int read_path(radio_source *s,const char *attribute,bool tx,unsigned long long *out) {
    char text[256],tail;int rc=iio_device_attr_read(s->phy,attribute,text,sizeof(text)-1);
    if(rc<0)return -1;text[rc]=0;
    int n=tx?sscanf(text,"BBPLL:%llu DAC:%llu T2:%llu T1:%llu TF:%llu TXSAMP:%llu %c",out,out+1,out+2,out+3,out+4,out+5,&tail):
             sscanf(text,"BBPLL:%llu ADC:%llu R2:%llu R1:%llu RF:%llu RXSAMP:%llu %c",out,out+1,out+2,out+3,out+4,out+5,&tail);
    if(n!=6)return -1;for(unsigned j=0;j<6;j++)if(!out[j]||out[j]>2000000000ULL)return -1;
    return 0;
}
static void enable_path(radio_source *s,struct iio_channel *c,char *path,size_t size) {
    snprintf(path,size,"/sys/bus/iio/devices/%s/scan_elements/%s_%s_en",
        iio_device_get_id(s->adc),iio_channel_is_output(c)?"out":"in",iio_channel_get_id(c));
}
static int restore_buffer_attr(radio_source *s,const char *name,long long saved) {
    long long value;
    int rc=iio_device_buffer_attr_read_longlong(s->adc,name,&value);
    /* Some DMA-driver buffer attributes are readable but not writable. If the
     * value never changed, no write is needed (or permitted) to restore it. */
    if(rc>=0&&value==saved)return 0;
    if(rc>=0)rc=iio_device_buffer_attr_write_longlong(s->adc,name,saved);
    if(rc>=0)rc=iio_device_buffer_attr_read_longlong(s->adc,name,&value);
    if(rc>=0&&value==saved)return 0;
    fprintf(stderr,"Failed to restore buffer attribute %s (IIO status %d)\n",name,rc);
    return -EIO;
}
static int verify_channel(struct iio_channel *channel,const char *attribute,
        const char *label,long long expected,long long tolerance,char *error,size_t capacity) {
    long long actual;
    int rc=iio_channel_attr_read_longlong(channel,attribute,&actual);
    if(rc<0)snprintf(error,capacity,"%s readback failed (%d)",label,rc);
    else if(!rx_readback_matches(actual,expected,tolerance))
        snprintf(error,capacity,"%s mismatch: requested %lld Hz, read %lld Hz",label,expected,actual);
    else return 0;
    return -EIO;
}
#endif
int source_close(radio_source *s) {
    if(!s)return 0;
    int error=0;
#ifdef WITH_IIO
    if(s->buffer)iio_buffer_destroy(s->buffer);
    if(s->channels_saved)for(unsigned j=0;j<s->channels;j++) {
        struct iio_channel *c=iio_device_get_channel(s->adc,j);
        if(!iio_channel_is_scan_element(c))continue;
        if(s->enabled[j])iio_channel_enable(c);else iio_channel_disable(c);
        char path[320];enable_path(s,c,path,sizeof(path));FILE *f=fopen(path,"w");
        if(!f)error=-EIO;
        else {if(fprintf(f,"%d\n",s->enabled[j]?1:0)<0)error=-EIO;if(fclose(f))error=-EIO;}
    }
    if(s->buffer_saved&&restore_buffer_attr(s,"length",s->buffer_length)<0)error=-EIO;
    if(s->watermark_saved&&restore_buffer_attr(s,"watermark",s->watermark)<0)error=-EIO;
    if(s->saved) {
        if(iio_channel_attr_write_longlong(s->rx,"sampling_frequency",s->rate)<0)error=-EIO;
        if(iio_channel_attr_write_longlong(s->i,"sampling_frequency",s->adc_rate)<0)error=-EIO;
        if(iio_channel_attr_write_longlong(s->lo,"frequency",s->frequency)<0)error=-EIO;
        if(iio_channel_attr_write_longlong(s->rx,"rf_bandwidth",s->bandwidth)<0)error=-EIO;
        if(iio_channel_attr_write(s->rx,"gain_control_mode",s->mode)<0)error=-EIO;
        if(!strcmp(s->mode,"manual")&&iio_channel_attr_write_double(s->rx,"hardwaregain",s->gain)<0)error=-EIO;
        if(iio_channel_attr_write(s->rx,"rf_port_select",s->port)<0)error=-EIO;
        long long value;
        if(iio_channel_attr_read_longlong(s->rx,"sampling_frequency",&value)<0||value!=s->rate)error=-EIO;
        if(iio_channel_attr_read_longlong(s->i,"sampling_frequency",&value)<0||value!=s->adc_rate)error=-EIO;
        if(iio_channel_attr_read_longlong(s->lo,"frequency",&value)<0||
           !rx_readback_matches(value,s->frequency,RX_LO_READBACK_TOLERANCE_HZ))error=-EIO;
        if(iio_channel_attr_read_longlong(s->rx,"rf_bandwidth",&value)<0||value!=s->bandwidth)error=-EIO;
        char mode[64];
        if(iio_channel_attr_read(s->rx,"gain_control_mode",mode,sizeof(mode))<0||strcmp(mode,s->mode))error=-EIO;
        if(iio_channel_attr_read(s->rx,"rf_port_select",mode,sizeof(mode))<0||strcmp(mode,s->port))error=-EIO;
        int rf,tf;
        if(iio_channel_attr_read_longlong(s->tx,"sampling_frequency",&value)<0||value!=s->tx_rate||
           iio_channel_attr_read_longlong(s->tx,"rf_bandwidth",&value)<0||value!=s->tx_bandwidth||
           read_fir(s,"in_voltage_filter_fir_en",&rf)||rf!=s->rx_fir||
           read_fir(s,"out_voltage_filter_fir_en",&tf)||tf!=s->tx_fir)error=-EIO;
        double gain;
        if(!strcmp(s->mode,"manual")&&(iio_channel_attr_read_double(s->rx,"hardwaregain",&gain)<0||fabs(gain-s->gain)>.001))error=-EIO;
    }
    free(s->enabled);
    if(s->ctx)iio_context_destroy(s->ctx);
#endif
    if(s->fd>=0)close(s->fd);
    free(s);return error;
}
long long source_lo_readback(const radio_source *s){return s?s->lo_readback:0;}
int source_clocks_get(radio_source *s,source_clocks *out) {
#ifdef WITH_IIO
    if(!s||!s->phy||s->fd>=0)return -1;
    source_clocks c={.kind="ad9361_driver",.rx_count=6,.tx_count=6};long long capture;
    if(read_path(s,"rx_path_rates",false,c.rx)||read_path(s,"tx_path_rates",true,c.tx)||
       read_fir(s,"in_voltage_filter_fir_en",&c.rx_fir)||read_fir(s,"out_voltage_filter_fir_en",&c.tx_fir)||
       iio_channel_attr_read_longlong(s->i,"sampling_frequency",&capture)<0||capture<=0||capture>64000000)return -1;
    c.capture_hz=(unsigned)capture;*out=c;return 0;
#else
    (void)s;(void)out;return -1;
#endif
}
int source_frontend_get(radio_source *s,source_frontend_state *out) {
#ifdef WITH_IIO
    if(!s||!s->rx||s->fd>=0)return -1;
    long long phy,fpga,bw;
    if(iio_channel_attr_read_longlong(s->rx,"sampling_frequency",&phy)<0||
       iio_channel_attr_read_longlong(s->i,"sampling_frequency",&fpga)<0||
       iio_channel_attr_read_longlong(s->rx,"rf_bandwidth",&bw)<0||
       phy!=s->frontend->phy_rate_hz||fpga!=phy||bw!=s->frontend->bandwidth_hz)return -1;
    *out=(source_frontend_state){(unsigned)phy,s->frontend->rate_hz,(unsigned)bw,s->frontend->digital_cutoff_hz};return 0;
#else
    (void)s;(void)out;return -1;
#endif
}
int source_rssi_get(radio_source *s,double *value) {
#ifdef WITH_IIO
    double measured;
    if(!s||!s->rx||s->fd>=0||iio_channel_attr_read_double(s->rx,"rssi",&measured)<0||
       !isfinite(measured)||measured< -1000||measured>1000)return -1;
    *value=measured;return 0;
#else
    (void)s;(void)value;return -1;
#endif
}
int source_gain_get(radio_source *s,rx_gain_state *out) {
    *out=(rx_gain_state){0};
#ifdef WITH_IIO
    if(!s||!s->rx||s->fd>=0)return 1;
    char mode[64]={0},limits[256]={0};double gain;
    if(iio_channel_attr_read(s->rx,"gain_control_mode",mode,sizeof(mode)-1)<0||
       iio_channel_attr_read_double(s->rx,"hardwaregain",&gain)<0||
       !isfinite(gain)||fabs(gain)>200)return -1;
    if(strcmp(mode,"manual")&&strcmp(mode,"fast_attack")&&strcmp(mode,"slow_attack")&&strcmp(mode,"hybrid"))return -1;
    out->available=true;out->automatic=strcmp(mode,"manual")!=0;out->gain_mdb=(int)lround(gain*1000);
    out->automatic_variant=!strcmp(mode,"manual")?0:!strcmp(mode,"fast_attack")?1:!strcmp(mode,"slow_attack")?2:3;
    if(iio_channel_attr_read(s->rx,"hardwaregain_available",limits,sizeof(limits)-1)>=0) {
        const char *p=limits;while(*p==' ')p++;
        if(*p++!='[')return 0;
        double values[3];
        for(unsigned j=0;j<3;j++) {
            char *end;errno=0;values[j]=strtod(p,&end);
            if(errno||end==p||!isfinite(values[j])||fabs(values[j])>400)return 0;
            double milli=values[j]*1000;
            if(fabs(milli-lround(milli))>.0001)return 0;
            p=end;
        }
        while(*p==' ')p++;
        if(*p++!=']')return 0;
        while(*p==' '||*p=='\n')p++;
        if(*p)return 0;
        out->min_mdb=(int)lround(values[0]*1000);out->step_mdb=(int)lround(values[1]*1000);out->max_mdb=(int)lround(values[2]*1000);
        out->limits_valid=true;out->limits_valid=rx_gain_limits_valid(*out);
    }
    return 0;
#else
    (void)s;return 1;
#endif
}
#ifdef WITH_IIO
static int gain_read(void *s,rx_gain_state *state){return source_gain_get(s,state);}
static int gain_write(void *context,rx_gain_settings requested) {
    radio_source *s=context;
    if(iio_channel_attr_write(s->rx,"gain_control_mode",requested.automatic?"fast_attack":"manual")<0)return -1;
    return requested.automatic||iio_channel_attr_write_double(s->rx,"hardwaregain",requested.gain_mdb/1000.0)>=0?0:-1;
}
static int gain_restore(void *context,rx_gain_state before) {
    radio_source *s=context;
    const char *modes[]={"manual","fast_attack","slow_attack","hybrid"};
    if(before.automatic_variant<0||before.automatic_variant>3)return -1;
    if(iio_channel_attr_write(s->rx,"gain_control_mode",modes[before.automatic_variant])<0)return -1;
    return before.automatic||iio_channel_attr_write_double(s->rx,"hardwaregain",before.gain_mdb/1000.0)>=0?0:-1;
}
#endif
int source_gain_set(radio_source *s,rx_gain_settings requested,char *error,size_t capacity) {
#ifdef WITH_IIO
    return rx_gain_transaction(s,gain_read,gain_write,gain_restore,requested,error,capacity);
#else
    (void)s;(void)requested;snprintf(error,capacity,"Hardware gain unavailable for file input");return 1;
#endif
}
radio_source *source_open(const char *file,long long lo_hz,unsigned input_rate,bool capture,
                         const rx_gain_settings *gain_request,const source_frontend *frontend,char *error,size_t capacity) {
    radio_source *s=calloc(1,sizeof(*s));if(!s)return NULL;s->fd=-1;s->frontend=frontend;
    const char *why="source initialization failed";
    char detail[128];
    if(file) {
        if(gain_request&&!gain_request->automatic){why="Hardware gain unavailable for file input";goto fail;}
        s->input_rate=input_rate;
        if(input_rate!=1000000&&input_rate!=frontend->phy_rate_hz){why="Replay hardware I/Q rate mismatch";goto fail;}
        s->fd=open(file,O_RDONLY);
        struct stat st;
        if(s->fd<0||fstat(s->fd,&st)||!S_ISREG(st.st_mode)||st.st_size%4) {
            why="input must be a readable regular IQ16 file with complete pairs";goto fail;
        }
        return s;
    }
#ifdef WITH_IIO
    s->ctx=iio_create_context_from_uri("local:");
    if(!s->ctx){why="cannot open local IIO context";goto fail;}
    struct iio_device *phy=iio_context_find_device(s->ctx,"ad9361-phy");s->phy=phy;
    s->adc=iio_context_find_device(s->ctx,"cf-ad9361-lpc");
    if(!phy||!s->adc){why="AD9361 IIO devices not found";goto fail;}
    /* Check kernel ownership before changing any attributes. Other clients must
     * remain stopped; this is not a shared lock with unrelated IIO clients. */
    char path[256];snprintf(path,sizeof(path),"/sys/bus/iio/devices/%s/buffer/enable",iio_device_get_id(s->adc));
    FILE *f=fopen(path,"r");int active=-1;
    if(f){if(fscanf(f,"%d",&active)!=1)active=-1;fclose(f);}
    if(active!=0){why="RX device occupied or ownership cannot be checked";goto fail;}
    if(iio_device_buffer_attr_read_longlong(s->adc,"length",&s->buffer_length)<0){why="cannot save RX buffer length";goto fail;}
    s->buffer_saved=true;
    s->watermark_saved=iio_device_buffer_attr_read_longlong(s->adc,"watermark",&s->watermark)==0;
    s->rx=iio_device_find_channel(phy,"voltage0",false);
    s->tx=iio_device_find_channel(phy,"voltage0",true);
    s->lo=iio_device_find_channel(phy,"altvoltage0",true);
    s->i=iio_device_find_channel(s->adc,"voltage0",false);
    s->q=iio_device_find_channel(s->adc,"voltage1",false);
    if(!s->rx||!s->tx||!s->lo||!s->i||!s->q){why="RX channels missing";goto fail;}
    if(iio_channel_attr_read_longlong(s->rx,"sampling_frequency",&s->rate)<0||
       iio_channel_attr_read_longlong(s->i,"sampling_frequency",&s->adc_rate)<0||
       iio_channel_attr_read_longlong(s->lo,"frequency",&s->frequency)<0||
       iio_channel_attr_read_longlong(s->rx,"rf_bandwidth",&s->bandwidth)<0||
       iio_channel_attr_read(s->rx,"gain_control_mode",s->mode,sizeof(s->mode))<0||
       iio_channel_attr_read(s->rx,"rf_port_select",s->port,sizeof(s->port))<0||
       iio_channel_attr_read_double(s->rx,"hardwaregain",&s->gain)<0||
       iio_channel_attr_read_longlong(s->tx,"sampling_frequency",&s->tx_rate)<0||
       iio_channel_attr_read_longlong(s->tx,"rf_bandwidth",&s->tx_bandwidth)<0||
       read_fir(s,"in_voltage_filter_fir_en",&s->rx_fir)||read_fir(s,"out_voltage_filter_fir_en",&s->tx_fir)){why="cannot save RX configuration";goto fail;}
    if(s->rate!=s->tx_rate||s->rx_fir||s->tx_fir){why="Current RX/TX rate or FIR state is unsupported; configuration unchanged";goto fail;}
    s->saved=true;
    /* Keep FPGA acquisition undecimated. Filter the selected 3/4 MS/s
     * hardware stream to 1 MS/s, then optionally to 500 kS/s in software. */
    s->input_rate=frontend->phy_rate_hz;
    if(iio_channel_attr_write_longlong(s->rx,"sampling_frequency",frontend->phy_rate_hz)<0||
       iio_channel_attr_write_longlong(s->i,"sampling_frequency",frontend->phy_rate_hz)<0||
       iio_channel_attr_write_longlong(s->lo,"frequency",lo_hz)<0||
       iio_channel_attr_write_longlong(s->rx,"rf_bandwidth",frontend->bandwidth_hz)<0||
       iio_channel_attr_write(s->rx,"gain_control_mode","fast_attack")<0||
       iio_channel_attr_write(s->rx,"rf_port_select","A_BALANCED")<0){why="RX configuration rejected";goto fail;}
    if(verify_channel(s->rx,"sampling_frequency","PHY rate",frontend->phy_rate_hz,0,detail,sizeof(detail))<0||
       verify_channel(s->i,"sampling_frequency","FPGA rate",frontend->phy_rate_hz,0,detail,sizeof(detail))<0||
       verify_channel(s->lo,"frequency","RX LO",lo_hz,RX_LO_READBACK_TOLERANCE_HZ,detail,sizeof(detail))<0||
       verify_channel(s->rx,"rf_bandwidth","RX bandwidth",frontend->bandwidth_hz,0,detail,sizeof(detail))<0) {
        why=detail;goto fail;
    }
    if(iio_channel_attr_read_longlong(s->lo,"frequency",&s->lo_readback)<0) {
        why="RX LO readback failed";goto fail;
    }
    char applied[64];
    if(iio_channel_attr_read(s->rx,"gain_control_mode",applied,sizeof(applied))<0||strcmp(applied,"fast_attack")||
       iio_channel_attr_read(s->rx,"rf_port_select",applied,sizeof(applied))<0||strcmp(applied,"A_BALANCED")) {
        why="RX gain or port readback mismatch";goto fail;
    }
    if(gain_request&&!gain_request->automatic&&source_gain_set(s,*gain_request,error,capacity)) {
        why="Manual RX gain invalid or unverified at this frequency; restart with automatic gain";goto fail;
    }
    source_clocks clocks;
    if(source_clocks_get(s,&clocks)||clocks.rx[5]!=frontend->phy_rate_hz||clocks.tx[5]!=frontend->phy_rate_hz||
       clocks.capture_hz!=frontend->phy_rate_hz||clocks.rx_fir||clocks.tx_fir){why="RX/TX clock-chain verification failed";goto fail;}
    if(!capture)return s;
    s->channels=iio_device_get_channels_count(s->adc);
    s->enabled=calloc(s->channels,sizeof(bool));if(!s->enabled)goto fail;
    for(unsigned j=0;j<s->channels;j++) {
        struct iio_channel *c=iio_device_get_channel(s->adc,j);
        if(!iio_channel_is_scan_element(c))continue;
        char path[320];enable_path(s,c,path,sizeof(path));FILE *f=fopen(path,"r");int value=-1;
        if(f){if(fscanf(f,"%d",&value)!=1)value=-1;fclose(f);}
        if(value!=0&&value!=1){why="cannot save kernel scan-channel mask";goto fail;}
        s->enabled[j]=value!=0;
    }
    s->channels_saved=true;
    for(unsigned j=0;j<s->channels;j++)iio_channel_disable(iio_device_get_channel(s->adc,j));
    iio_channel_enable(s->i);iio_channel_enable(s->q);
    s->buffer=iio_device_create_buffer(s->adc,65536,false);
    if(!s->buffer){why="cannot create RX buffer";goto fail;}
    const struct iio_data_format *a=iio_channel_get_data_format(s->i),*b=iio_channel_get_data_format(s->q);
    s->fast=a->length==16&&b->length==16&&a->is_signed&&b->is_signed&&
        a->is_fully_defined&&b->is_fully_defined&&!a->is_be&&!b->is_be&&a->shift==0&&b->shift==0;
    if(a->length!=16||b->length!=16){why="only 16-bit IIO storage is supported";goto fail;}
    return s;
#else
    (void)lo_hz;
    (void)capture;
    (void)detail;
    why="this build supports file input only";
#endif
fail:
    snprintf(error,capacity,"%s",why);
    if(source_close(s)<0)snprintf(error,capacity,"%s; RX restore failed",why);
    return NULL;
}
ssize_t source_read(radio_source *s,iq16_t *out,size_t capacity) {
    if(s->fd>=0) {
        size_t used=0;
        while(used<capacity*4) {
            ssize_t n=read(s->fd,(char*)out+used,capacity*4-used);
            if(n<0){if(errno==EINTR)continue;return -errno;}
            if(!n)break;used+=(size_t)n;
        }
        if(used%4)return -EINVAL;
        size_t n=s->input_rate>1000000?decimator_input(&s->decimator,out,used/4,s->frontend->rate_hz==1000000?s->frontend->digital_cutoff_hz:500000,s->input_rate):used/4;
        if(s->frontend->rate_hz==500000)n=decimator_half_select(&s->half_decimator,out,n,s->frontend->digital_cutoff_hz);
        return (ssize_t)n;
    }
#ifdef WITH_IIO
    ssize_t bytes=iio_buffer_refill(s->buffer);if(bytes<=0)return bytes;
    ptrdiff_t step=iio_buffer_step(s->buffer);
    char *i=iio_buffer_first(s->buffer,s->i),*q=iio_buffer_first(s->buffer,s->q);
    if(step<4||bytes%step||bytes/step>(ssize_t)capacity||!i||!q)return -EPROTO;
    size_t n=(size_t)(bytes/step);
    if(s->fast&&step==4&&q==i+2)memcpy(out,i,n*4);
    else for(size_t j=0;j<n;j++,i+=step,q+=step) {
        int16_t vi,vq;
        iio_channel_convert(s->i,&vi,i);iio_channel_convert(s->q,&vq,q);
        out[j]=(iq16_t){vi,vq};
    }
    n=decimator_input(&s->decimator,out,n,s->frontend->rate_hz==1000000?s->frontend->digital_cutoff_hz:500000,s->input_rate);
    if(s->frontend->rate_hz==500000)n=decimator_half_select(&s->half_decimator,out,n,s->frontend->digital_cutoff_hz);
    return (ssize_t)n;
#else
    return -ENOSYS;
#endif
}
void source_cancel(radio_source *s) {
#ifdef WITH_IIO
    if(s&&s->buffer)iio_buffer_cancel(s->buffer);
#else
    (void)s;
#endif
}
