/* Native loops that replace lifted ones take part in the hand-over of the machine.
 *
 * A lifted loop counts its backward jumps, and after RECOMP_YIELD_EVERY of them the thread lets others run
 * (RECOMP_BACKEDGE, recomp_types.h); threads.c raises the count when the audio is in a hurry. A native loop cannot
 * hand over in the middle. It asks here before it starts: 1 = the jumps are counted and the loop may run,
 * 0 = the hand-over would fall into this loop, so the lifted loop has to run and does it at the right place. */
#pragma once
#include "recomp_types.h"

static inline int s2_backedge_room(uint32_t jumps)
{
    if (!recomp_yield_hook) return 1;
    const uint32_t now = __atomic_load_n(&g_backedges, __ATOMIC_RELAXED);
    if (jumps >= RECOMP_YIELD_EVERY || now >= RECOMP_YIELD_EVERY - jumps) return 0;
    __atomic_fetch_add(&g_backedges, jumps, __ATOMIC_RELAXED);   /* another thread may raise it at any time */
    return 1;
}
/* Jumps of a short inner loop, known only afterwards: the next lifted loop hands over if it is due. */
static inline void s2_backedge_spend(uint32_t jumps)
{
    __atomic_fetch_add(&g_backedges, jumps, __ATOMIC_RELAXED);
}
