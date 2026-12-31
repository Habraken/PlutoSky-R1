#pragma once
#include "iq16.h"
#include "gain.h"
#include <stddef.h>
#include <stdbool.h>
#include <sys/types.h>
typedef struct radio_source radio_source;
typedef struct {
    const char *name;
    unsigned phy_rate_hz, software_decimation;
    const char *rssi_unit,*rssi_reference;
    unsigned rssi_decimal_places;
} source_profile;
/* Rates are complex I/Q pairs/s. bandwidth_hz is full analog bandwidth;
 * digital_cutoff_hz is the one-sided nominal digital low-pass cutoff. */
typedef struct {
    const char *id, *label;
    bool nbfm, wbfm;
    unsigned phy_rate_hz, rate_hz, bandwidth_hz, digital_cutoff_hz;
} source_frontend;
typedef struct {
    unsigned phy_rate_hz, rate_hz, bandwidth_hz, digital_cutoff_hz;
} source_frontend_state;
/* Each option group is a Cartesian product of explicitly supported settings. */
typedef struct {
    bool nbfm,wbfm;
    unsigned phy_rate_hz,rate_hz;
    const unsigned *bandwidths,*cutoffs;
    size_t bandwidth_count,cutoff_count;
} source_frontend_options;
const unsigned *source_hardware_rates(size_t *count);
bool source_hardware_rate_valid(unsigned nominal,unsigned requested);
typedef struct {
    const char *kind;
    unsigned long long rx[6],tx[6];
    unsigned rx_count,tx_count,capture_hz;
    int rx_fir,tx_fir;
} source_clocks;
int source_clocks_get(radio_source *,source_clocks *);
const source_frontend_options *source_frontend_choices(size_t *count);
static inline bool source_frontend_valid(const source_frontend *p,bool wbfm) {
    size_t count;const source_frontend_options *options=source_frontend_choices(&count);
    for(size_t j=0;j<count;j++) {
        const source_frontend_options *o=&options[j];
        if((wbfm?!o->wbfm:!o->nbfm)||o->rate_hz!=p->rate_hz||!source_hardware_rate_valid(o->phy_rate_hz,p->phy_rate_hz))continue;
        bool bandwidth=false,cutoff=false;
        for(size_t k=0;k<o->bandwidth_count;k++)if(o->bandwidths[k]==p->bandwidth_hz)bandwidth=true;
        for(size_t k=0;k<o->cutoff_count;k++)if(o->cutoffs[k]==p->digital_cutoff_hz)cutoff=true;
        if(bandwidth&&cutoff)return true;
    }
    return false;
}
const source_frontend *source_frontends(size_t *count);
int source_frontend_get(radio_source *,source_frontend_state *);
const source_profile *source_get_profile(void);
/* Read-only identity discovery, before initialization/capture. False means
 * this adapter cannot operate the currently detected hardware. */
bool source_identify(char *model, size_t model_size, char *device_id, size_t id_size);
/* A null file selects the hardware adapter linked into this RX backend. */
radio_source *source_open(const char *file, long long lo_hz, unsigned input_rate, bool capture,
                         const rx_gain_settings *gain, const source_frontend *frontend, char *error, size_t capacity);
/* Read fresh hardware state/limits. These calls are owned by the control thread.
 * Set returns 0 verified, 1 rejected or verified rollback, -1 uncertain hardware.
 * Gain never changes sample rate, frequency or bandwidth. */
/* A successful attribute/register read, not an absolute-power calibration.
 * Failure must not stop RX or reuse the last good value. */
int source_rssi_get(radio_source *,double *value);
int source_gain_get(radio_source *, rx_gain_state *);
int source_gain_set(radio_source *, rx_gain_settings, char *error, size_t capacity);
/* Zero for file input; hardware value verified before capture is enabled. */
long long source_lo_readback(const radio_source *);
ssize_t source_read(radio_source *, iq16_t *, size_t capacity);
void source_cancel(radio_source *);
/* Destroys the buffer and restores saved RX settings; negative on failure. */
int source_close(radio_source *);
