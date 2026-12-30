#include "readback.h"
#include <assert.h>
#include <stdio.h>
int main(void) {
    const long long frequencies[]={70000000,92850000,430175000,6000000000LL};
    for(unsigned i=0;i<sizeof(frequencies)/sizeof(*frequencies);i++) {
        long long hz=frequencies[i];
        for(int delta=-2;delta<=2;delta++)assert(rx_readback_matches(hz+delta,hz,RX_LO_READBACK_TOLERANCE_HZ));
        assert(!rx_readback_matches(hz-3,hz,RX_LO_READBACK_TOLERANCE_HZ));
        assert(!rx_readback_matches(hz+3,hz,RX_LO_READBACK_TOLERANCE_HZ));
    }
    assert(!rx_readback_matches(-1,92850000,2));
    assert(rx_readback_matches(4000000,4000000,0));
    assert(!rx_readback_matches(3999999,4000000,0));
    assert(!rx_readback_matches(1000001,1000000,0));
    puts("LO rounding boundaries and strict sample-rate/bandwidth checks passed");
    return 0;
}
