/* Exercise the actual status serializer with a deliberately small buffer. */
#define main backend_program_main
#include "backend.c"
#undef main
#include <assert.h>
int main(void) {
    backend b={.mutex=PTHREAD_MUTEX_INITIALIZER,.available=PTHREAD_COND_INITIALIZER,
               .capacity=32,.state="idle",.signal_hz=430100000,.mode=AUDIO_DEMOD_NBFM};
    b.frontend=find_frontend("wide");b.gain_requested.automatic=true;
    b.squelch_requested=rx_squelch_defaults();char text[96];
    status(&b,text,sizeof(text));assert(strstr(text,"Status payload exceeds wire capacity"));
    assert(text[strlen(text)-1]=='}');puts(text);return 0;
}
