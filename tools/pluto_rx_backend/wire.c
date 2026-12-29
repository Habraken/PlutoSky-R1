#define _POSIX_C_SOURCE 200809L
#include "wire.h"
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

enum { CAPACITY=128, PAYLOAD=4096, HEADER=24 };
typedef struct { size_t length;unsigned char bytes[HEADER+PAYLOAD]; } message;
struct wire {
    pthread_mutex_t mutex;
    pthread_cond_t available;
    pthread_t writer;
    int fd, old_flags;
    bool failed, closing;
    double close_deadline;
    uint64_t audio_drops;
    size_t head,count;
    message queue[CAPACITY];
};
static double now(void) { struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec+t.tv_nsec*1e-9; }
static bool write_message(wire *w,const message *m) {
    size_t used=0;double deadline=now()+2;
    while(used<m->length) {
        pthread_mutex_lock(&w->mutex);
        if(w->closing&&w->close_deadline<deadline)deadline=w->close_deadline;
        pthread_mutex_unlock(&w->mutex);
        double left=deadline-now();if(left<=0)return false;
        struct pollfd p={w->fd,POLLOUT,0};int n=poll(&p,1,(int)(left*1000)+1);
        if(n<0){if(errno==EINTR)continue;return false;}
        if(n==0||p.revents&(POLLERR|POLLHUP|POLLNVAL))return false;
        ssize_t bytes=write(w->fd,m->bytes+used,m->length-used);
        if(bytes<0){if(errno==EAGAIN||errno==EINTR)continue;return false;}
        if(!bytes)return false;used+=(size_t)bytes;
    }
    return true;
}
static void *writer(void *arg) {
    wire *w=arg;message m;
    for(;;) {
        pthread_mutex_lock(&w->mutex);
        while(!w->count&&!w->closing&&!w->failed)pthread_cond_wait(&w->available,&w->mutex);
        if(w->failed||(!w->count&&w->closing)){pthread_mutex_unlock(&w->mutex);break;}
        m=w->queue[w->head];w->head=(w->head+1)%CAPACITY;w->count--;
        pthread_mutex_unlock(&w->mutex);
        if(!write_message(w,&m)) {
            pthread_mutex_lock(&w->mutex);w->failed=true;pthread_mutex_unlock(&w->mutex);break;
        }
    }
    return NULL;
}
wire *wire_open(int fd) {
    wire *w=calloc(1,sizeof(*w));if(!w)return NULL;
    w->fd=fd;w->old_flags=fcntl(fd,F_GETFL);
    if(w->old_flags<0||fcntl(fd,F_SETFL,w->old_flags|O_NONBLOCK)){free(w);return NULL;}
    pthread_mutex_init(&w->mutex,NULL);pthread_cond_init(&w->available,NULL);
    if(pthread_create(&w->writer,NULL,writer,w)) {
        fcntl(fd,F_SETFL,w->old_flags);pthread_cond_destroy(&w->available);pthread_mutex_destroy(&w->mutex);free(w);return NULL;
    }
    return w;
}
bool wire_send(wire *w,unsigned type,unsigned flags,uint32_t epoch,uint64_t sequence,const void *payload,size_t length) {
    if(!w||length>PAYLOAD)return false;
    pthread_mutex_lock(&w->mutex);
    if(w->failed||w->closing){pthread_mutex_unlock(&w->mutex);return false;}
    /* Leave room for control replies even when audio is backpressured. */
    if(type==1&&w->count>=CAPACITY-8) {
        w->audio_drops++;pthread_mutex_unlock(&w->mutex);return false;
    }
    if(w->count==CAPACITY){w->failed=true;pthread_cond_signal(&w->available);pthread_mutex_unlock(&w->mutex);return false;}
    message *m=&w->queue[(w->head+w->count)%CAPACITY];unsigned char *h=m->bytes;
    memcpy(h,"PSR1",4);h[4]=(unsigned char)type;h[5]=(unsigned char)flags;h[6]=h[7]=0;
    for(unsigned j=0;j<4;j++)h[8+j]=(unsigned char)(length>>(24-8*j));
    for(unsigned j=0;j<8;j++)h[12+j]=(unsigned char)(sequence>>(56-8*j));
    for(unsigned j=0;j<4;j++)h[20+j]=(unsigned char)(epoch>>(24-8*j));
    memcpy(h+HEADER,payload,length);m->length=HEADER+length;
    w->count++;pthread_cond_signal(&w->available);pthread_mutex_unlock(&w->mutex);return true;
}
bool wire_failed(wire *w) {
    pthread_mutex_lock(&w->mutex);bool value=w->failed;pthread_mutex_unlock(&w->mutex);return value;
}
uint64_t wire_audio_drops(wire *w) {
    if(!w)return 0;
    pthread_mutex_lock(&w->mutex);uint64_t value=w->audio_drops;pthread_mutex_unlock(&w->mutex);return value;
}
void wire_close(wire *w) {
    if(!w)return;
    pthread_mutex_lock(&w->mutex);w->closing=true;w->close_deadline=now()+2;
    pthread_cond_signal(&w->available);pthread_mutex_unlock(&w->mutex);
    pthread_join(w->writer,NULL);fcntl(w->fd,F_SETFL,w->old_flags);
    pthread_cond_destroy(&w->available);pthread_mutex_destroy(&w->mutex);free(w);
}
