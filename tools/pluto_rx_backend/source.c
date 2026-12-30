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
    static const source_profile profile={"pluto",4000000,4};
    return &profile;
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
    bool decimate;
    rx_decimator decimator;
#ifdef WITH_IIO
    struct iio_context *ctx;
    struct iio_device *adc;
    struct iio_channel *rx, *lo, *i, *q;
    struct iio_buffer *buffer;
    long long rate, adc_rate, frequency, bandwidth;
    long long buffer_length, watermark;
    char mode[64], port[64];
    double gain;
    bool saved, channels_saved, buffer_saved, watermark_saved, fast;
    bool *enabled;
    unsigned channels;
#endif
};
#ifdef WITH_IIO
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
radio_source *source_open(const char *file,long long lo_hz,unsigned input_rate,bool capture,char *error,size_t capacity) {
    radio_source *s=calloc(1,sizeof(*s));if(!s)return NULL;s->fd=-1;
    const char *why="source initialization failed";
    char detail[128];
    if(file) {
        s->decimate=input_rate==4000000;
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
    struct iio_device *phy=iio_context_find_device(s->ctx,"ad9361-phy");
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
    s->lo=iio_device_find_channel(phy,"altvoltage0",true);
    s->i=iio_device_find_channel(s->adc,"voltage0",false);
    s->q=iio_device_find_channel(s->adc,"voltage1",false);
    if(!s->rx||!s->lo||!s->i||!s->q){why="RX channels missing";goto fail;}
    if(iio_channel_attr_read_longlong(s->rx,"sampling_frequency",&s->rate)<0||
       iio_channel_attr_read_longlong(s->i,"sampling_frequency",&s->adc_rate)<0||
       iio_channel_attr_read_longlong(s->lo,"frequency",&s->frequency)<0||
       iio_channel_attr_read_longlong(s->rx,"rf_bandwidth",&s->bandwidth)<0||
       iio_channel_attr_read(s->rx,"gain_control_mode",s->mode,sizeof(s->mode))<0||
       iio_channel_attr_read(s->rx,"rf_port_select",s->port,sizeof(s->port))<0||
       iio_channel_attr_read_double(s->rx,"hardwaregain",&s->gain)<0){why="cannot save RX configuration";goto fail;}
    s->saved=true;
    /* Bypass the board's mismatched advertised FPGA decimation. Filter and
     * decimate 4 MS/s to 1 MS/s in this acquisition thread instead. */
    s->decimate=true;
    if(iio_channel_attr_write_longlong(s->rx,"sampling_frequency",4000000)<0||
       iio_channel_attr_write_longlong(s->i,"sampling_frequency",4000000)<0||
       iio_channel_attr_write_longlong(s->lo,"frequency",lo_hz)<0||
       iio_channel_attr_write_longlong(s->rx,"rf_bandwidth",1000000)<0||
       iio_channel_attr_write(s->rx,"gain_control_mode","fast_attack")<0||
       iio_channel_attr_write(s->rx,"rf_port_select","A_BALANCED")<0){why="RX configuration rejected";goto fail;}
    if(verify_channel(s->rx,"sampling_frequency","PHY rate",4000000,0,detail,sizeof(detail))<0||
       verify_channel(s->i,"sampling_frequency","FPGA rate",4000000,0,detail,sizeof(detail))<0||
       verify_channel(s->lo,"frequency","RX LO",lo_hz,RX_LO_READBACK_TOLERANCE_HZ,detail,sizeof(detail))<0||
       verify_channel(s->rx,"rf_bandwidth","RX bandwidth",1000000,0,detail,sizeof(detail))<0) {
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
        return (ssize_t)(s->decimate?decimator_process(&s->decimator,out,used/4):used/4);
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
    return (ssize_t)decimator_process(&s->decimator,out,n);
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
