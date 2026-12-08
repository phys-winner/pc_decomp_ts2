/* Bounded memoization of the pure native BC1 calculation. Exact byte equality
 * decides a hit; the hash selects a slot only. The guest-machine lock also
 * protects the existing encoder and this table. No guest pointers are retained.
 * FP status is part of the key and its exact result is replayed on a hit. */
#ifndef SIMS2_BC1_CACHE_H
#define SIMS2_BC1_CACHE_H

typedef struct {
    float pixels[16][4], luminance[6];
    uint8_t block[8];
    uint32_t color_key, dither;
    uint64_t fpcr, status_in, status_out;
    int valid;
} bc1_memo_entry;

static bc1_memo_entry bc1_memo[256];
static uint64_t bc1_memo_hits, bc1_memo_misses;

static inline uint64_t bc1_memo_status(void)
{
#if defined(__arm__)
    /* FPSCR also carries VFP comparison flags and exception enables. Include
     * the complete register, and replay it, rather than only cumulative bits. */
    uint32_t value;
    __asm__ volatile("vmrs %0, fpscr" : "=r"(value) :: "memory");
    return value;
#else
    return void_host_fpsr();
#endif
}

static inline void bc1_memo_status_set(uint64_t value)
{
#if defined(__arm__)
    __asm__ volatile("vmsr fpscr, %0" :: "r"((uint32_t)value) : "memory");
#else
    void_host_fpsr_set(value);
#endif
}

static bc1_memo_entry *bc1_memo_slot(const float px[16][4])
{
    /* Four independent chains keep hashing a 256-byte block inexpensive.
     * Equal inputs always choose the same slot; collisions just miss. */
    uint64_t h[4] = {UINT64_C(0xCBF29CE484222325), UINT64_C(0x84222325CBF29CE4),
                     UINT64_C(0x9E3779B97F4A7C15), UINT64_C(0xD6E8FEB86659FD93)};
    for (unsigned i = 0; i < 32; ++i) {
        uint64_t word;
        memcpy(&word, (const uint8_t *)px + i * 8, 8);
        h[i & 3] = (h[i & 3] ^ word) * UINT64_C(0x100000001B3);
    }
    uint64_t hash = h[0] ^ h[1] ^ h[2] ^ h[3];
    hash ^= hash >> 32;
    hash ^= hash >> 16;
    hash ^= hash >> 8;
    return &bc1_memo[hash & 255];
}

static int bc1_memo_equal(const bc1_memo_entry *entry, const float px[16][4],
                          const float luminance[6], uint32_t color_key,
                          uint32_t dither, uint64_t fpcr, uint64_t status)
{
    return entry->valid && entry->color_key == color_key && entry->dither == dither &&
        entry->fpcr == fpcr && entry->status_in == status &&
        !memcmp(entry->pixels, px, sizeof entry->pixels) &&
        !memcmp(entry->luminance, luminance, sizeof entry->luminance);
}

static void bc1_memo_store(bc1_memo_entry *entry, const float px[16][4],
                           const float luminance[6], const uint8_t block[8],
                           uint32_t color_key, uint32_t dither, uint64_t fpcr,
                           uint64_t status_in, uint64_t status_out)
{
    memcpy(entry->pixels, px, sizeof entry->pixels);
    memcpy(entry->luminance, luminance, sizeof entry->luminance);
    memcpy(entry->block, block, sizeof entry->block);
    entry->color_key = color_key; entry->dither = dither;
    entry->fpcr = fpcr; entry->status_in = status_in; entry->status_out = status_out;
    entry->valid = 1;
}
#endif
