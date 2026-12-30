#include "decimator.h"
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static double response(double hz) {
    enum {N=64000};iq16_t *x=malloc(N*sizeof(*x));assert(x);
    for(int j=0;j<N;j++)x[j]=(iq16_t){(int16_t)lround(10000*cos(2*acos(-1.0)*hz*j/1000000)),0};
    rx_decimator d={0};size_t n=decimator_half_process(&d,x,N);assert(n==N/2);
    double power=0;for(size_t j=100;j<n;j++)power+=(double)x[j].i*x[j].i;
    free(x);return sqrt(2*power/(n-100))/10000;
}
int main(void) {
    int sum=0,bound=0;
    for(int j=0;j<64;j++){assert(decimator_half_taps[j]==decimator_half_taps[63-j]);sum+=decimator_half_taps[j];bound+=abs(decimator_half_taps[j]);}
    assert(abs(sum-32768)<=4);assert((int64_t)bound*32768<INT32_MAX);
    double pass=response(60000),stop=response(300000);
    assert(fabs(20*log10(pass))<.1);assert(stop<.001);
    iq16_t x[1001],whole[1001],chunked[1001];
    for(int j=0;j<1001;j++)x[j]=(iq16_t){(int16_t)(j*31-16000),(int16_t)(16000-j*29)};
    memcpy(whole,x,sizeof(x));rx_decimator a={0},b={0};size_t total=decimator_half_process(&a,whole,1001),used=0;
    for(size_t j=0;j<1001;) {size_t n=37;if(n>1001-j)n=1001-j;iq16_t block[37];memcpy(block,x+j,n*sizeof(*x));size_t out=decimator_half_process(&b,block,n);memcpy(chunked+used,block,out*sizeof(*x));used+=out;j+=n;}
    assert(used==total&&!memcmp(whole,chunked,total*sizeof(*x)));
    printf("Voice decimator passed: passband %.4f dB; stopband %.1f dB; chunk invariance; int32 bound.\n",20*log10(pass),20*log10(stop));
}
