/* LS-only platform exports kept separate from address-bound SND overrides. */
#ifdef VOID_LIFESTORIES
#include "host.h"

/* Windows dsound.dll ordinal 1 is DirectSoundCreate (three stdcall args).
 * Match the shared port's existing sims2_audio.c no-driver contract. The
 * original LS error handling decides whether to continue without audio. */
WINAPI_ORDINAL("dsound.dll", LifeStoriesDirectSoundCreate, 1, 3)
{
    void_log("[lifestories] DirectSoundCreate: DirectSound is unavailable (DSERR_NODRIVER)");
    if(ARG(1) && void_vm_writable(ARG(1),4)) MEM32(ARG(1))=0;
    return 0x88780078u;
}
#endif
