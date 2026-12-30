#pragma once
#include "iq16.h"
#include <stddef.h>
#include <stdbool.h>
#include <sys/types.h>
typedef struct radio_source radio_source;
/* A null file selects local IIO. No TX configuration is ever touched. */
radio_source *source_open(const char *file, long long lo_hz, unsigned input_rate, bool capture, char *error, size_t capacity);
/* Zero for file input; hardware value verified before capture is enabled. */
long long source_lo_readback(const radio_source *);
ssize_t source_read(radio_source *, iq16_t *, size_t capacity);
void source_cancel(radio_source *);
/* Destroys the buffer and restores saved RX settings; negative on failure. */
int source_close(radio_source *);
