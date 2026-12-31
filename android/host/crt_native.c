/* Native replacements for the static VS2022 CRT's memory and string
 * primitives in Sims2EP9.exe (found by their opening bytes, tools notes in
 * STATE.md). The lifted bodies go through per-instruction SSE2 emulation and
 * jump tables for the tail bytes; bionic's versions are NEON. Same contracts:
 * cdecl, the result in EAX, callee-saved registers untouched.
 *
 * tools/build_android.py NATIVE_OVERRIDES renames the lifted bodies to
 * <name>_lifted; every call and the dispatch table bind to these. */
#include "host.h"
#include "edition_va.h"
#include <string.h>

/* memcpy and memmove share one body (vcruntime memcpy.asm):
 * 57 56 8B 74 24 10 8B 4C 24 14 8B 7C 24 0C = push edi; push esi; mov esi,[esp+10h]; ... */
void sub_A08264A0_lifted(void);
void sub_A08264A0(void)
{
    uint32_t dst = MEM32(g_esp + 4), src = MEM32(g_esp + 8), count = MEM32(g_esp + 12);
    if (count) memmove(GPTR(dst), GPTR(src), count);
    g_eax = dst;
    g_esp += 4;   /* ret: the caller pops the arguments */
}

/* memset (vcruntime memset.asm): 8B 4C 24 0C 0F B6 44 24 08 8B D7 8B 7C 24 04. */
void sub_A08281E0_lifted(void);
void sub_A08281E0(void)
{
    uint32_t dst = MEM32(g_esp + 4), value = MEM32(g_esp + 8), count = MEM32(g_esp + 12);
    if (count) memset(GPTR(dst), (int)(value & 0xFFu), count);
    g_eax = dst;
    g_esp += 4;
}

/* strlen (ucrt strlen.asm): 8B 4C 24 04 F7 C1 03 00 00 00 74 ... */
void sub_A0831280_lifted(void);
void sub_A0831280(void)
{
    g_eax = (uint32_t)strlen((const char *)GPTR(MEM32(g_esp + 4)));
    g_esp += 4;
}

/* The scene graph's material command parser (a lot's zoom-out, rotation and
 * floor-change frames: 70% material creation on the Huawei POT-LX1,
 * 2026-11-25) scans its text with these four; lifted, each byte cost a
 * dozen guest operations (the SSE2/AVX2 forms through per-instruction
 * emulation). Same contracts as the originals; ECX/EDX are scratch to every
 * caller. */

/* strncmp (ucrt strncmp.asm): 0 when equal within the count or up to the
 * terminator, else -1 or 1 by the first differing byte, unsigned (sbb/or). */
void sub_A08318B0_lifted(void);
void sub_A08318B0(void)
{
    const uint8_t *a = (const uint8_t *)GPTR(MEM32(g_esp + 4)), *b = (const uint8_t *)GPTR(MEM32(g_esp + 8));
    uint32_t count = MEM32(g_esp + 12), result = 0;
    for (uint32_t i = 0; i < count; ++i) {
        uint8_t x = a[i], y = b[i];
        if (x != y) { result = x < y ? 0xFFFFFFFFu : 1u; break; }
        if (!x) break;
    }
    g_eax = result;
    g_esp += 4;
}

/* memchr (vcruntime memchr.asm): the first byte equal to (unsigned char)value
 * in the count, or NULL. */
void sub_A0828340_lifted(void);
void sub_A0828340(void)
{
    uint32_t buf = MEM32(g_esp + 4), count = MEM32(g_esp + 12), result = 0;
    if (count) {
        const uint8_t *p = (const uint8_t *)GPTR(buf);
        const uint8_t *hit = (const uint8_t *)memchr(p, (int)(MEM32(g_esp + 8) & 0xFFu), count);
        if (hit) result = buf + (uint32_t)(hit - p);
    }
    g_eax = result;
    g_esp += 4;
}

/* strcspn (ucrt strcspn.asm): the length of the leading span without any
 * byte of the control string (a 256-bit set, so bytes above 0x7F count). */
void sub_A08413C0_lifted(void);
void sub_A08413C0(void)
{
    g_eax = (uint32_t)strcspn((const char *)GPTR(MEM32(g_esp + 4)), (const char *)GPTR(MEM32(g_esp + 8)));
    g_esp += 4;
}

/* std::find for a byte range (__std_find_trivial_impl<_Find_traits_1,
 * unsigned char>, __stdcall first, last, value, `retn 0Ch`): the first byte
 * equal to value in [first, last), else last. */
void sub_A08212F0_lifted(void);
void sub_A08212F0(void)
{
    uint32_t first = MEM32(g_esp + 4), last = MEM32(g_esp + 8), result = last;
    if (last > first) {
        const uint8_t *p = (const uint8_t *)GPTR(first);
        const uint8_t *hit = (const uint8_t *)memchr(p, (int)(MEM32(g_esp + 12) & 0xFFu), last - first);
        if (hit) result = first + (uint32_t)(hit - p);
    }
    g_eax = result;
    g_esp += 16;
}

#if defined(VOID_HAS_CASTAWAY) || defined(STORIES_KERNELS)
#include "sims2_cs_native_trace.h"

/* CS cdecl call sites also observe scratch registers and arithmetic flags.
 * Guest continuations with a real return PC stay in the original body. */
static int cs_crt_span(uint32_t address, uint32_t size, uint32_t frame)
{
    uint64_t end = (uint64_t)address + size;
    return end <= UINT32_MAX && g_esp >= frame &&
           (end <= g_esp - frame || address >= (uint64_t)g_esp + 16);
}

/* A scheduler callback must never observe temporarily shortened arguments. */
static int cs_crt_may_yield(uint32_t edges)
{
    return recomp_yield_hook && (edges >= RECOMP_YIELD_EVERY ||
                                 g_backedges >= RECOMP_YIELD_EVERY - edges);
}

#include "stories_material.h"

void sub_00CFF130_lifted(void);
void sub_00D006B0_lifted(void);

static void cs_copy(void (*lifted)(void), unsigned *hits, const char *name)
{
    uint32_t dst = MEM32(g_esp + 4), src = MEM32(g_esp + 8), n = MEM32(g_esp + 12);
    if (MEM32(g_esp) != RECOMP_RETADDR || n < 4 || !cs_crt_span(src, n, 12) ||
        !cs_crt_span(dst, n, 12) || !void_vm_readable(src,n) || !void_vm_writable(dst,n)) {
        lifted();
        return;
    }
    int backward = dst > src && dst - src < n;
    uint32_t peel = backward ? ((dst + n) & 3u) : ((0u - dst) & 3u);
    uint32_t words = (n - peel) / 4;
    MEM32(g_esp - 4) = g_ebp;
    MEM32(g_esp - 8) = g_edi;
    MEM32(g_esp - 12) = g_esi;
    sub_A08264A0();
    g_edx = (n - peel) & 3u;
    g_ecx = 0;
    g_flag_k = FK_CMP; g_flag_a = words; g_flag_b = 8; g_flag_cf = words < 8;
    if (words < 8) {
        /* The unrolled word tail leaves its signed word index in ECX.
         * Its final ADD advances (or retreats) EDI before the byte tail. */
        g_ecx = backward ? 0u - words : words;
        if (words) {
            g_flag_k = FK_ADD;
            g_flag_a = backward ? dst + n - 4u - peel : dst + peel;
            g_flag_b = g_ecx * 4u;
            g_flag_cf = g_flag_a + g_flag_b < g_flag_a;
        } else if (backward) {
            g_flag_k = FK_TEST; g_flag_a = g_flag_b = g_flag_cf = 0;
        }
    }
    cs_native_active(hits, name);
}

void sub_00CFF130(void)
{
    static unsigned hits;
    cs_copy(sub_00CFF130_lifted, &hits, "memcpy");
}

void sub_00D006B0(void)
{
    static unsigned hits;
    cs_copy(sub_00D006B0_lifted, &hits, "memmove");
}

void sub_00CFFC90_lifted(void);
void sub_00CFFC90(void)
{
    static unsigned hits;
    uint32_t dst = MEM32(g_esp + 4), n = MEM32(g_esp + 12);
    if (MEM32(g_esp) != RECOMP_RETADDR || !cs_crt_span(dst, n, 4) ||
        (n && !void_vm_writable(dst, n))) { sub_00CFFC90_lifted(); return; }
    if (n) MEM32(g_esp - 4) = g_edi;
    sub_A08281E0();
    g_ecx = n < 4 ? dst : 0;
    g_edx = 0;
    g_flag_k = FK_TEST; g_flag_a = g_flag_b = g_flag_cf = 0;
    cs_native_active(&hits, "memset");
}

void sub_00CFF0A0_lifted(void);
void sub_00CFF0A0(void)
{
    static unsigned hits;
    if (MEM32(g_esp) != RECOMP_RETADDR) { sub_00CFF0A0_lifted(); return; }
    uint32_t start = MEM32(g_esp + 4);
    sub_A0831280();
    uint32_t end = start + g_eax;
    if ((start >> 2) != (end >> 2) || !(start & 3))
        g_edx = 0x7efefeffu + MEM32(end & ~3u);
    g_ecx = start;
    g_flag_k = FK_CMP; g_flag_a = end; g_flag_b = start; g_flag_cf = end < start;
    cs_native_active(&hits, "strlen");
}

#ifdef STORIES_KERNELS
/* The Type 1 reader repeatedly searches the whole font for "dup " when
 * a glyph is missing from Encoding. High-density UI clones multiply this
 * cost. Keep parsing in the guest. The search returns the address AFTER
 * the match and leaves the offset, prefix length and last flags live. */
void sub_00E2DB74_lifted(void);
void sub_00E2DB74(void)
{
    static unsigned hits;
    if (MEM32(g_esp) != RECOMP_RETADDR || !cs_crt_span(g_esi, 5, 32) ||
        !void_vm_readable(g_esi, 5) ||
        memcmp(GPTR(g_esi), "dup ", 5) || !void_vm_readable(g_eax, 12))
        goto original;
    uint32_t base = MEM32(g_eax + 8), pos = ARG(0), end = ARG(1);
    if (pos >= end || end > (4u << 20) || !cs_crt_span(base, end, 32) ||
        !void_vm_readable(base + pos, end - pos))
        goto original;

    const unsigned char *data = GPTR(base);
    uint32_t prefix = g_esi;  /* pop ecx after strlen */
    for (;;) {
        const unsigned char *p = memchr(data + pos, 'd', end - pos);
        if (!p) {
            g_eax = 0; g_edx = end; g_ecx = prefix;
            g_flag_k = FK_CMP; g_flag_a = end; g_flag_b = end; g_flag_cf = 0;
            break;
        }
        pos = (uint32_t)(p - data);
        /* The guest can compare beyond the last allowed starting byte. */
        if (end - pos < 4 && (!cs_crt_span(base, pos + 4, 32) ||
                              !void_vm_readable(base + pos, 4))) goto original;
        for (prefix = 1; prefix < 4 && p[prefix] == "dup "[prefix]; ++prefix) {}
        if (prefix == 4) {
            g_eax = base + pos + 4; g_edx = pos; g_ecx = prefix;
            g_flag_k = FK_ADD; g_flag_a = pos + 4; g_flag_b = base; g_flag_cf = 0;
            break;
        }
        ++pos;
    }
    g_esp += 4;
    cs_native_active(&hits, "font encoding search");
    return;
original:
    sub_00E2DB74_lifted();
}
#endif

/* _ftol2: st0 truncated to a 64-bit integer in EDX:EAX, st0 popped. The movie
 * colour conversion calls it for every component of every pixel. As in the
 * original, the value is first rounded by the control word and then corrected by
 * the sign of the rest, so EAX, EDX, ECX and the overflow/NaN result are the same;
 * only the arithmetic flags, which no caller reads after a conversion, are not. */
void sub_00CFFD48_lifted(void);
void sub_00CFFD48(void)
{
    static unsigned hits;
    if (MEM32(g_esp) != RECOMP_RETADDR) { sub_00CFFD48_lifted(); return; }
    int64_t shadow = g_st_i64[0];
    double value = fp_pop();
    int64_t rounded = fp_st0_to_i64(value, shadow, g_fpu_cw);
    if ((uint32_t)rounded || ((uint64_t)rounded >> 32 & 0x7fffffffu)) {
        float single = (float)value, rest = (float)(value - (double)rounded);
        uint32_t sign, bits;
        memcpy(&sign, &single, 4);
        memcpy(&bits, &rest, 4);
        if (sign >> 31) {
            bits ^= 0x80000000u;
            rounded = (int64_t)((uint64_t)rounded + (bits > 0x80000000u));
        } else {
            rounded = (int64_t)((uint64_t)rounded - (bits > 0x80000000u));
        }
        g_ecx = bits + 0x7fffffffu;
    }
    g_eax = (uint32_t)rounded;
    g_edx = (uint32_t)((uint64_t)rounded >> 32);
    g_esp += 4;
    cs_native_active(&hits, "ftol2");
}

/* Admit only complete aligned word hits. Replay the terminal word with the
 * original code so byte-lane tests and scratch state stay edition-specific. */
void sub_00D03730_lifted(void);
void sub_00D03730(void)
{
    static unsigned hits;
    uint32_t sp = g_esp, src = MEM32(sp + 4), n = MEM32(sp + 12);
    if (MEM32(sp) != RECOMP_RETADDR || (src & 3) || n < 8 ||
        cs_crt_may_yield(n) || !cs_crt_span(src,n,8) || !void_vm_readable(src,n)) { sub_00D03730_lifted(); return; }
    uint32_t eax = g_eax;
    sub_A0828340();
    uint32_t word = g_eax ? (g_eax & ~3u) : src + ((n - 4u) & ~3u);
    g_esp = sp; g_eax = eax;
    if (word <= src || word - src > n - 4) { sub_00D03730_lifted(); return; }
    MEM32(sp + 4) = word; MEM32(sp + 12) = n - (word - src);
    sub_00D03730_lifted();
    MEM32(sp + 4) = src; MEM32(sp + 12) = n;
    cs_native_active(&hits, "memchr");
}
/* Keep the temporary argument and pushed registers disjoint from both
 * strings. A cross-page string remains eligible for the original path. */
static int cs_page_string(uint32_t src)
{
    uint32_t limit = 4096u - (src & 4095u);
    return cs_crt_span(src, limit, 40) && void_vm_readable(src, limit) &&
           memchr(GPTR(src), 0, limit) != NULL;
}

void sub_A08287A0(void);
void sub_00D04A80_lifted(void);
void sub_00D04A80(void)
{
    static unsigned hits;
    uint32_t sp = g_esp, src = MEM32(sp + 4);
    if (MEM32(sp) != RECOMP_RETADDR || (src & 3) || cs_crt_may_yield(4096) || !cs_page_string(src)) {
        sub_00D04A80_lifted();
        return;
    }
    uint32_t eax = g_eax;
    sub_A08287A0();
    uint32_t word = g_eax & ~3u;
    g_esp = sp; g_eax = eax;
    if (word <= src) { sub_00D04A80_lifted(); return; }
    MEM32(sp + 4) = word;
    sub_00D04A80_lifted();
    MEM32(sp + 4) = src;
    cs_native_active(&hits, "strchr");
}

void sub_00D05190_lifted(void);
void sub_00D05190(void)
{
    static unsigned hits;
    uint32_t sp = g_esp, src = MEM32(sp + 4), reject = MEM32(sp + 8);
    if (MEM32(sp) != RECOMP_RETADDR || cs_crt_may_yield(8192) || !cs_page_string(src) || !cs_page_string(reject)) {
        sub_00D05190_lifted();
        return;
    }
    sub_A08413C0();
    uint32_t length = g_eax;
    g_esp = sp;
    MEM32(sp + 4) = src + length;
    sub_00D05190_lifted();  /* build the original stack bitmap and final flags */
    MEM32(sp + 4) = src;
    g_ecx = g_eax = length;
    cs_native_active(&hits, "strcspn");
}
#endif
