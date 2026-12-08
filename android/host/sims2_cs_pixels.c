/* Exact CS 00CE17D0 MMX bitmap interpolation, accelerated one read-only
 * source row at a time. The lifted function keeps every frame and every
 * cooperative yield; unsupported aliases/memory/state retain its pixel loop. */
#include "host.h"
#include <stdint.h>
#ifdef __ARM_NEON
#include <arm_neon.h>
#endif

int s2_cs_blend_mode = 1;
unsigned s2_cs_blend_segments, s2_cs_blend_pixels;

static uint32_t blend_pixel(uint32_t source, uint32_t dest, int coefficient, uint64_t *product)
{
    uint32_t result = 0;
    uint64_t high = 0;
    for (unsigned c = 0; c < 4; ++c) {
        int a = (source >> (c * 8)) & 255, b = (dest >> (c * 8)) & 255;
        int value = ((a - b) * 2 * coefficient) >> 16;
        high |= (uint64_t)(uint16_t)value << (c * 16);
        result |= (uint32_t)(b - value) << (c * 8);
    }
    *product = high;
    return result;
}
#ifdef __ARM_NEON
static uint8x8_t blend_eight(uint8x8_t source, uint8x8_t dest, int16x8_t coefficient)
{
    int16x8_t a = vreinterpretq_s16_u16(vmovl_u8(source));
    int16x8_t b = vreinterpretq_s16_u16(vmovl_u8(dest));
    int16x8_t delta = vaddq_s16(vsubq_s16(a,b),vsubq_s16(a,b));
    int16x8_t high = vcombine_s16(vshrn_n_s32(vmull_s16(vget_low_s16(delta),vget_low_s16(coefficient)),16),
                                 vshrn_n_s32(vmull_s16(vget_high_s16(delta),vget_high_s16(coefficient)),16));
    /* coefficient in [-32768,0] makes the exact interpolant stay in 0..255.
     * Plain narrowing matches PACKUSWB here without changing FPSR.QC. */
    return vmovn_u16(vreinterpretq_u16_s16(vsubq_s16(b,high)));
}
#endif
int s2_cs_blend_row(void)
{
    uint32_t bytes = 0u - g_eax, n = bytes >> 2;
    uint16_t lane = (uint16_t)g_mm[4];
    uint64_t repeated = (uint64_t)lane * UINT64_C(0x0001000100010001);
    if (s2_cs_blend_mode < 0 || !bytes || (bytes & 3) || bytes > 65536 ||
        g_ecx < bytes || g_edx < bytes || g_mm[7] || g_mm[4] != repeated || (int16_t)lane > 0 ||
        (recomp_yield_hook && (n >= RECOMP_YIELD_EVERY || g_backedges >= RECOMP_YIELD_EVERY - n))) return 0;
    uint32_t source = g_ecx - bytes, dest = g_edx - bytes;
    if (((source | dest) & 3) || (uint64_t)source + bytes > UINT32_MAX ||
        (uint64_t)dest + bytes > UINT32_MAX ||
        ((uint64_t)source < (uint64_t)dest + bytes && (uint64_t)dest < (uint64_t)source + bytes) ||
        !void_vm_readable(source, bytes) || !void_vm_writable(dest, bytes)) return 0;
    uint32_t last_source = MEM32(source + bytes - 4), last_dest = MEM32(dest + bytes - 4);
    int coefficient = (int16_t)lane;
    uint32_t i = 0;
#ifdef __ARM_NEON
    int16x8_t weight = vdupq_n_s16((int16_t)coefficient);
    for (; n - i >= 4; i += 4) {
        uint8x16_t a = vld1q_u8((const uint8_t *)GPTR(source + i * 4));
        uint8x16_t b = vld1q_u8((const uint8_t *)GPTR(dest + i * 4));
        uint8x16_t result = vcombine_u8(blend_eight(vget_low_u8(a),vget_low_u8(b),weight),
                                       blend_eight(vget_high_u8(a),vget_high_u8(b),weight));
        vst1q_u8((uint8_t *)GPTR(dest + i * 4), result);
    }
#endif
    uint64_t product;
    for (; i < n; ++i) MEM32(dest + i * 4) = blend_pixel(MEM32(source + i * 4),MEM32(dest + i * 4),coefficient,&product);
    uint32_t result = blend_pixel(last_source,last_dest,coefficient,&product);
    g_mm[0] = product; g_mm[1] = (uint64_t)result | ((uint64_t)result << 32);
    g_eax = 0; g_backedges += n;
    ++s2_cs_blend_segments; s2_cs_blend_pixels += n;
    return 1;
}
