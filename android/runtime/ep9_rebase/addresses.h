/* Certified build-copy addresses. Include only for an explicitly rebased ARM32 cohort. */
#ifndef S2_EP9_REBASE_H
#define S2_EP9_REBASE_H
#include <stdint.h>
#if defined(RECOMP_EP9_REBASE) && RECOMP_EP9_REBASE && defined(__arm__) && !defined(__aarch64__)
#define S2_EP9_OLD_BASE 0xA0000000u
#define S2_EP9_NEW_BASE 0x04000000u
#define S2_EP9_IMAGE_SIZE 0x0120F000u
/* Only certified address literals are wrapped. In particular, IDs and masks
 * in the old image interval must never go through this macro. */
#define S2_EP9_VA(value) ((uint32_t)(value) + (S2_EP9_NEW_BASE - S2_EP9_OLD_BASE))
static inline uint32_t s2_ep9_guest_va(uint32_t value)
{
    return value - S2_EP9_OLD_BASE < S2_EP9_IMAGE_SIZE ? S2_EP9_VA(value) : value;
}
static inline uint32_t s2_ep9_original_va(uint32_t value)
{
    return value - S2_EP9_NEW_BASE < S2_EP9_IMAGE_SIZE ?
        value + (S2_EP9_OLD_BASE - S2_EP9_NEW_BASE) : value;
}
#endif
#endif
