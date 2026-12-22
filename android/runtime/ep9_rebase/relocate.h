/* EP9 relocation: validate the entire HIGHLOW directory before changing bytes.
 * No allocation, no OS dependency, no modification on a rejected directory.
 * The loader must validate the original file pin BEFORE calling this helper. */
#ifndef S2_EP9_RELOC_H
#define S2_EP9_RELOC_H
#include <stdint.h>
#include <stddef.h>

static uint16_t s2_ep9_u16(const uint8_t *p)
{
    return (uint16_t)p[0] | (uint16_t)((uint16_t)p[1] << 8);
}
static uint32_t s2_ep9_u32(const uint8_t *p)
{
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 |
           (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static void s2_ep9_store32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16); p[3] = (uint8_t)(v >> 24);
}

enum {
    S2_EP9_RELOC_OK = 0,
    S2_EP9_RELOC_DIRECTORY = 1,
    S2_EP9_RELOC_BLOCK = 2,
    S2_EP9_RELOC_TYPE = 3,
    S2_EP9_RELOC_TARGET = 4,
    S2_EP9_RELOC_ORDER = 5,
    S2_EP9_RELOC_SELF = 6
};

static int s2_ep9_apply_highlow(uint8_t *image, uint32_t image_size,
                              uint32_t directory, uint32_t bytes, uint32_t delta)
{
    if (!delta) return S2_EP9_RELOC_OK;
    if (!image || !bytes || directory > image_size || bytes > image_size - directory)
        return S2_EP9_RELOC_DIRECTORY;
    uint32_t limit = directory + bytes, previous = 0;
    int have_previous = 0;
    /* Enforce the pinned EP9 directory's sorted, nonoverlapping fields. This
     * also excludes duplicate relocations, which would add the delta twice. */
    for (uint32_t at = directory; at < limit;) {
        if (limit - at < 8) return S2_EP9_RELOC_BLOCK;
        uint32_t page = s2_ep9_u32(image + at), block = s2_ep9_u32(image + at + 4);
        if ((page & 0xFFFu) || block < 8 || (block & 1u) || block > limit - at)
            return S2_EP9_RELOC_BLOCK;
        for (uint32_t e = at + 8; e < at + block; e += 2) {
            uint16_t word = s2_ep9_u16(image + e);
            if (!(word >> 12)) continue;
            if ((word >> 12) != 3) return S2_EP9_RELOC_TYPE;
            uint64_t target = (uint64_t)page + (word & 0xFFFu);
            if (target + 4 > image_size) return S2_EP9_RELOC_TARGET;
            if (have_previous && target < (uint64_t)previous + 4) return S2_EP9_RELOC_ORDER;
            if (target < limit && target + 4 > directory) return S2_EP9_RELOC_SELF;
            previous = (uint32_t)target; have_previous = 1;
        }
        at += block;
    }
    for (uint32_t at = directory; at < limit;) {
        uint32_t page = s2_ep9_u32(image + at), block = s2_ep9_u32(image + at + 4);
        for (uint32_t e = at + 8; e < at + block; e += 2) {
            uint16_t word = s2_ep9_u16(image + e);
            if ((word >> 12) != 3) continue;
            uint32_t target = page + (word & 0xFFFu);
            s2_ep9_store32(image + target, s2_ep9_u32(image + target) + delta);
        }
        at += block;
    }
    return S2_EP9_RELOC_OK;
}
#endif
