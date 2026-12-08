/* Only the EP9 image moves in the ARM32 host address space. Guest VAs,
 * including absolute pointers stored in the image, never change. */
#ifndef SIMS2_ARM32_IMAGE_H
#define SIMS2_ARM32_IMAGE_H
#include <stdint.h>
#include <stddef.h>

#define S2_ARM32_IMAGE_BASE 0xA0000000u
#define S2_ARM32_IMAGE_SIZE 0x0120F000u
extern __attribute__((visibility("hidden"))) uint32_t s2_arm32_image_delta;

static inline uint32_t s2_arm32_image_host(void)
{
    return S2_ARM32_IMAGE_BASE + s2_arm32_image_delta;
}
static inline uintptr_t s2_arm32_addr(uint32_t va)
{
    return (uint32_t)(va + (va - S2_ARM32_IMAGE_BASE < S2_ARM32_IMAGE_SIZE ?
                            s2_arm32_image_delta : 0u));
}
static inline uint32_t s2_arm32_gva(uintptr_t pointer)
{
    uint32_t p = (uint32_t)pointer;
    return p - (p - s2_arm32_image_host() < S2_ARM32_IMAGE_SIZE ?
                s2_arm32_image_delta : 0u);
}
/* Guest identity addresses covering W are permanently unavailable. Include
 * the last partial allocation granule so an adjacent allocation cannot alias. */
static inline int s2_arm32_image_alias(uint32_t va, uint32_t size)
{
    uint64_t host = s2_arm32_image_host();
    uint64_t end = host + ((S2_ARM32_IMAGE_SIZE + 0xFFFFu) & ~0xFFFFu);
    return (uint64_t)va < end && (uint64_t)va + size > host;
}
#endif
