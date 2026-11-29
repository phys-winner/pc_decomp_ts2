/* Castaway retains the SND mixer ABI; its PC driver uses this same output. */
#ifdef VOID_HAS_CASTAWAY
#define S2_CASTAWAY_AUDIO
#include "sims2_audio.c"
#endif
