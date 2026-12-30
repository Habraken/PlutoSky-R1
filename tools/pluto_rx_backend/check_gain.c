#include "gain.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

typedef struct {
    rx_gain_state state;
    unsigned reads,writes,restores;
    bool fail_write,fail_restore,wrong_readback;
} mock;
static int read_gain(void *context,rx_gain_state *out) {
    mock *m=context;m->reads++;*out=m->state;
    if(m->wrong_readback&&m->writes&&!m->restores)out->gain_mdb+=1000;
    return 0;
}
static int write_gain(void *context,rx_gain_settings value) {
    mock *m=context;m->writes++;m->state.automatic=value.automatic;
    m->state.automatic_variant=value.automatic?1:0;
    if(!value.automatic)m->state.gain_mdb=value.gain_mdb;
    return m->fail_write?-1:0;
}
static int restore_gain(void *context,rx_gain_state old) {
    mock *m=context;m->restores++;
    if(m->fail_restore)return -1;
    m->state=old;return 0;
}
static mock setup(void) {
    return (mock){.state={.available=true,.limits_valid=true,.gain_mdb=12000,
                         .min_mdb=0,.max_mdb=69000,.step_mdb=3000}};
}
int main(void) {
    char error[128];mock m=setup();
    rx_gain_settings value={false,15000};
    assert(rx_gain_transaction(&m,read_gain,write_gain,restore_gain,value,error,sizeof(error))==0);
    assert(m.writes==1&&m.restores==0&&m.state.gain_mdb==15000);
    m=setup();value.gain_mdb=13000;
    assert(rx_gain_transaction(&m,read_gain,write_gain,restore_gain,value,error,sizeof(error))==1);
    assert(!m.writes&&!m.restores&&m.state.gain_mdb==12000);
    m=setup();m.fail_write=true;value.gain_mdb=15000;
    assert(rx_gain_transaction(&m,read_gain,write_gain,restore_gain,value,error,sizeof(error))==1);
    assert(m.restores==1&&m.state.gain_mdb==12000&&strstr(error,"restored"));
    m=setup();m.wrong_readback=true;
    assert(rx_gain_transaction(&m,read_gain,write_gain,restore_gain,value,error,sizeof(error))==1);
    assert(m.restores==1&&m.state.gain_mdb==12000);
    m=setup();m.fail_write=true;m.fail_restore=true;
    assert(rx_gain_transaction(&m,read_gain,write_gain,restore_gain,value,error,sizeof(error))==-1);
    m=setup();m.state.automatic=true;m.state.automatic_variant=2;m.fail_write=true;
    assert(rx_gain_transaction(&m,read_gain,write_gain,restore_gain,value,error,sizeof(error))==1);
    assert(m.state.automatic&&m.state.automatic_variant==2);
    m=setup();m.state.limits_valid=false;value=(rx_gain_settings){true,0};
    assert(rx_gain_transaction(&m,read_gain,write_gain,restore_gain,value,error,sizeof(error))==0);
    assert(m.state.automatic&&m.state.automatic_variant==1);
    rx_gain_state pluto={.available=true,.limits_valid=true,.min_mdb=-3000,.max_mdb=71000,.step_mdb=1000};
    assert(rx_gain_valid(pluto,(rx_gain_settings){false,-3000}));
    assert(!rx_gain_valid(pluto,(rx_gain_settings){false,-2500}));
    puts("Gain transaction tests passed: limits, step, readback, rollback, rollback failure, AGC-policy restoration.");
}
