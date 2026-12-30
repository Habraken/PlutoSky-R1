#include "gain.h"
#include <stdio.h>

int rx_gain_transaction(void *context,rx_gain_read_fn read,rx_gain_write_fn write,
                        rx_gain_restore_fn restore,rx_gain_settings requested,
                        char *error,size_t capacity) {
    rx_gain_state before={0},after={0};
    if(!read||!write||!restore||read(context,&before)||!rx_gain_valid(before,requested)) {
        snprintf(error,capacity,"RX gain unavailable or outside current frequency range/step");return 1;
    }
    if(!write(context,requested)&&!read(context,&after)&&after.available&&
       after.automatic==requested.automatic&&
       (requested.automatic?after.automatic_variant==1:after.gain_mdb==requested.gain_mdb))return 0;
    bool restored=restore(context,before)==0;
    if(read(context,&after)||!after.available||after.automatic!=before.automatic||
       (before.automatic?after.automatic_variant!=before.automatic_variant:after.gain_mdb!=before.gain_mdb))restored=false;
    snprintf(error,capacity,restored?"RX gain update rejected; previous setting restored":"RX gain update/rollback failed");
    return restored?1:-1;
}
