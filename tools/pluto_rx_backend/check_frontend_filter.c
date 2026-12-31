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
static void check_variant(const int16_t *taps,unsigned factor,unsigned rate,unsigned cutoff) {
    int sum=0,bound=0;
    for(int j=0;j<64;j++){assert(taps[j]==taps[63-j]);sum+=taps[j];bound+=abs(taps[j]);}
    assert(abs(sum-32768)<=4);assert((int64_t)bound*32768<INT32_MAX);
    enum {N=64000};iq16_t *x=malloc(N*sizeof(*x));assert(x);
    for(int test=0;test<2;test++) {
        double hz=test?(factor>2?750000:300000):60000;
        for(int j=0;j<N;j++)x[j]=(iq16_t){(int16_t)lround(10000*cos(2*acos(-1.0)*hz*j/rate)),0};
        rx_decimator d={0};size_t n=factor==3?decimator_input(&d,x,N,cutoff,3000000):factor==4?decimator_select(&d,x,N,cutoff):decimator_half_select(&d,x,N,cutoff);
        assert(n==N/factor);double power=0;
        for(size_t j=100;j<n;j++)power+=(double)x[j].i*x[j].i;
        double amplitude=sqrt(2*power/(n-100))/10000;
        if(test)assert(amplitude<.002);else assert(fabs(20*log10(amplitude))<.1);
    }
    iq16_t input[1001],whole[1001],chunked[1001],reference[1001];
    for(int j=0;j<1001;j++)input[j]=(iq16_t){(int16_t)(j*31-16000),(int16_t)(16000-j*29)};
    memcpy(whole,input,sizeof(input));rx_decimator a={0},b={0},c={0};
    size_t total=decimator_stage(&a,whole,1001,taps,factor),used=0;
    for(size_t j=0;j<1001;){size_t n=37;if(n>1001-j)n=1001-j;iq16_t block[37];memcpy(block,input+j,n*sizeof(*input));size_t out=decimator_stage(&b,block,n,taps,factor);memcpy(chunked+used,block,out*sizeof(*input));used+=out;j+=n;}
    assert(total==used&&!memcmp(whole,chunked,total*sizeof(*input)));
    if(cutoff==500000&&factor==4){memcpy(reference,input,sizeof(input));size_t n=decimator_process(&c,reference,1001);assert(n==total&&!memcmp(whole,reference,n*sizeof(*input)));}
    if(cutoff==175000&&factor==2){memcpy(reference,input,sizeof(input));size_t n=decimator_half_process(&c,reference,1001);assert(n==total&&!memcmp(whole,reference,n*sizeof(*input)));}
    free(x);
}
static double response_3m(double hz) {
    double re=0,im=0;
    for(int j=0;j<64;j++){double a=2*acos(-1.0)*hz*j/3000000;re+=decimator_3m_500000[j]*cos(a);im+=decimator_3m_500000[j]*sin(a);}
    return 20*log10(hypot(re,im)/32768);
}
int main(void) {
    assert(fabs(response_3m(350000))<.1);assert(response_3m(650000)< -50);
    check_variant(decimator_3m_250000,3,3000000,250000);
    check_variant(decimator_3m_375000,3,3000000,375000);
    check_variant(decimator_3m_500000,3,3000000,500000);
    check_variant(decimator_taps,4,4000000,500000);
    check_variant(decimator_half_taps,2,1000000,175000);
    check_variant(decimator_250_taps,4,4000000,250000);
    check_variant(decimator_375_taps,4,4000000,375000);
    check_variant(decimator_half_125_taps,2,1000000,125000);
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
    printf("All frontend variants passed; baseline voice: passband %.4f dB; stopband %.1f dB; chunk invariance; int32 bound.\n",20*log10(pass),20*log10(stop));
}
