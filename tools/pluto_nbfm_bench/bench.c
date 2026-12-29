#define _POSIX_C_SOURCE 200809L
#include "audio_demod.h"
#include <errno.h>
#include <inttypes.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

/* No device writes, playback, TX, or scheduler changes. Input is raw LE IQ16.
 * Output, when requested, is raw LE mono S16 at 48 kHz. */
static double now(clockid_t clock) {
    struct timespec t;
    if (clock_gettime(clock, &t)) { perror("clock_gettime"); exit(1); }
    return t.tv_sec + t.tv_nsec * 1e-9;
}
static int order(const void *a, const void *b) {
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}
static double number(const char *s) {
    char *end; errno = 0;
    double n = strtod(s, &end);
    if (errno || !*s || *end || !isfinite(n)) {
        fprintf(stderr, "Invalid number: %s\n", s); exit(2);
    }
    return n;
}
static int16_t quantize(double x) {
    if (x > 32767) return 32767;
    if (x < -32768) return -32768;
    return (int16_t)lrint(x);
}
int main(int argc, char **argv) {
    const char *path = NULL, *output = NULL;
    unsigned rate = 1000000, block = 10000, repeats = 1;
    double offset = 0;
    for (int i = 1; i < argc; ++i) {
        if (i + 1 == argc) goto usage;
        const char *key = argv[i], *value = argv[++i];
        if (!strcmp(key, "--input")) path = value;
        else if (!strcmp(key, "--output")) output = value;
        else if (!strcmp(key, "--offset")) offset = number(value);
        else {
            double n = number(value);
            if (n < 1 || n > 10000000 || n != floor(n)) goto usage;
            if (!strcmp(key, "--rate")) rate = (unsigned)n;
            else if (!strcmp(key, "--block")) block = (unsigned)n;
            else if (!strcmp(key, "--repeat")) repeats = (unsigned)n;
            else goto usage;
        }
    }
    if (!path || block > 1000000 || repeats > 10000 || fabs(offset) >= rate / 2.0)
        goto usage;
    const uint16_t endian = 1;
    if (*(const unsigned char *)&endian != 1 || sizeof(iq16_t) != 4) {
        fprintf(stderr, "This harness requires little-endian IQ16\n"); return 1;
    }
    FILE *input = !strcmp(path, "-") ? stdin : fopen(path, "rb");
    if (!input) { perror(path); return 1; }
    if (input == stdin && repeats != 1) goto usage;
    FILE *out = output ? fopen(output, "wb") : NULL;
    if (output && !out) { perror(output); return 1; }
    size_t pcm_capacity = (size_t)ceil(block * 48000.0 / rate) + 32;
    iq16_t *iq = malloc((size_t)block * sizeof(*iq));
    int16_t *pcm = malloc(pcm_capacity * sizeof(*pcm));
    /* Bounded statistics storage; timings continue after storage fills. */
    const size_t timing_capacity = 100000;
    double *timings = malloc(timing_capacity * sizeof(*timings));
    if (!iq || !pcm || !timings) { fprintf(stderr, "Allocation failed\n"); return 1; }
    audio_demod_config_t cfg = {.rf_rate=rate, .audio_rate=48000,
                                .deemph_tau=0, .pcm_gain=12000};
    audio_demod_t *dsp = audio_demod_create(AUDIO_DEMOD_NBFM, &cfg);
    if (!dsp) { perror("audio_demod_create (unsupported rate?)"); return 1; }
    double total_wall = 0, total_cpu = 0, mix_wall = 0, dsp_wall = 0;
    double max_wall = 0, max_read = 0, start = now(CLOCK_MONOTONIC);
    uint64_t pairs = 0, audio = 0, blocks = 0, over_budget = 0;
    size_t stored = 0;
    const double angle = -2 * acos(-1.0) * offset / rate;
    const double step_i = cos(angle), step_q = sin(angle);
    double osc_i = 1, osc_q = 0;
    uint64_t oscillator_samples = 0;
    for (unsigned pass = 0; pass < repeats; ++pass) {
        if (pass) {
            if (fseek(input, 0, SEEK_SET)) { perror("rewind"); return 1; }
            audio_demod_reset(dsp); osc_i=1; osc_q=0; oscillator_samples=0;
        }
        for (;;) {
            double read_start = now(CLOCK_MONOTONIC);
            size_t bytes = fread(iq, 1, (size_t)block * sizeof(*iq), input);
            double read_time = now(CLOCK_MONOTONIC) - read_start;
            if (read_time > max_read) max_read = read_time;
            if (ferror(input)) { perror("read"); return 1; }
            if (bytes % sizeof(*iq)) {
                fprintf(stderr, "Truncated I/Q pair at EOF\n"); return 1;
            }
            size_t count = bytes / sizeof(*iq);
            if (!count) break;
            double cpu_start = now(CLOCK_THREAD_CPUTIME_ID);
            double processing_start = now(CLOCK_MONOTONIC);
            if (offset != 0) {
                for (size_t j=0; j<count; ++j) {
                    double i=iq[j].i, q=iq[j].q;
                    iq[j].i=quantize(i*osc_i-q*osc_q);
                    iq[j].q=quantize(i*osc_q+q*osc_i);
                    double next_i=osc_i*step_i-osc_q*step_q;
                    osc_q=osc_i*step_q+osc_q*step_i; osc_i=next_i;
                    if ((++oscillator_samples & 4095) == 0) {
                        double norm=hypot(osc_i,osc_q); osc_i/=norm; osc_q/=norm;
                    }
                }
            }
            double after_mix = now(CLOCK_MONOTONIC);
            audio_demod_result_t r = audio_demod_process(dsp,iq,count,pcm,pcm_capacity,0);
            double end = now(CLOCK_MONOTONIC);
            double cpu = now(CLOCK_THREAD_CPUTIME_ID)-cpu_start;
            if (r.error || r.consumed != count || r.produced > pcm_capacity) {
                fprintf(stderr,"DSP error %d, consumed %zu/%zu\n",r.error,r.consumed,count);
                return 1;
            }
            double wall=end-processing_start;
            total_wall+=wall; total_cpu+=cpu;
            mix_wall+=after_mix-processing_start; dsp_wall+=end-after_mix;
            if (wall>max_wall) max_wall=wall;
            if (wall>count/(double)rate) ++over_budget;
            if (stored<timing_capacity) timings[stored++]=wall;
            if (out && fwrite(pcm,sizeof(*pcm),r.produced,out)!=r.produced) {
                perror("write PCM");return 1;
            }
            pairs+=count; audio+=r.produced; ++blocks;
        }
    }
    double elapsed=now(CLOCK_MONOTONIC)-start;
    if (!pairs) { fprintf(stderr,"Empty input\n");return 1; }
    if (out && fclose(out)) { perror("close PCM");return 1; }
    qsort(timings,stored,sizeof(*timings),order);
    double duration=pairs/(double)rate;
    printf("{\n  \"rate_hz\": %u, \"block_pairs\": %u, \"offset_hz\": %.6f,\n"
           "  \"iq_pairs\": %" PRIu64 ", \"pcm_samples\": %" PRIu64 ", \"blocks\": %" PRIu64 ",\n"
           "  \"signal_seconds\": %.6f, \"elapsed_seconds\": %.6f,\n"
           "  \"processing_wall_seconds\": %.6f, \"processing_cpu_seconds\": %.6f,\n"
           "  \"mixer_wall_seconds\": %.6f, \"dsp_wall_seconds\": %.6f,\n"
           "  \"processing_cpu_percent_of_one_core\": %.3f,\n"
           "  \"block_wall_mean_ms\": %.6f, \"block_wall_p99_ms\": %.6f,\n"
           "  \"block_wall_max_ms\": %.6f, \"blocks_over_signal_budget\": %" PRIu64 ",\n"
           "  \"max_input_read_ms\": %.6f, \"timing_samples_stored\": %zu\n}\n",
           rate,block,offset,pairs,audio,blocks,duration,elapsed,total_wall,total_cpu,
           mix_wall,dsp_wall,100*total_cpu/duration,1000*total_wall/blocks,
           1000*timings[(stored-1)*99/100],1000*max_wall,over_budget,1000*max_read,stored);
    audio_demod_destroy(dsp);if(input!=stdin)fclose(input);
    free(iq);free(pcm);free(timings);return 0;
usage:
    fprintf(stderr,"Usage: %s --input IQ16_FILE|- [--rate 1000000] [--block 10000]\n"
        "  [--offset SIGNAL_OFFSET_HZ] [--repeat N] [--output PCM_S16_FILE]\n"
        "Offset is signal frequency minus RX LO; negative offsets mix upward.\n",argv[0]);
    return 2;
}
