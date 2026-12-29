#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
typedef struct wire wire;
wire *wire_open(int fd);
bool wire_send(wire *, unsigned type, unsigned flags, uint32_t epoch,
               uint64_t sequence, const void *payload, size_t length);
bool wire_failed(wire *);
uint64_t wire_audio_drops(wire *);
void wire_close(wire *);
