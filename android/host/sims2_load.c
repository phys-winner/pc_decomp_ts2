/* Loading's byte-prefix and ASCII comparisons. Edition-specific register,
 * stack and flag contracts are checked against the original x86 by Unicorn.
 * No allocation, locale/TLS shortcut, resource cache or scheduler change. */
#include "host.h"

static int load_may_yield(uint32_t edges)
{
    return recomp_yield_hook && (edges >= RECOMP_YIELD_EVERY ||
                                 g_backedges >= RECOMP_YIELD_EVERY - edges);
}

static int load_span(uint32_t address, uint32_t size, uint32_t frame)
{
    uint64_t end = (uint64_t)address + size;
    return end <= UINT32_MAX && g_esp >= frame &&
           (end <= g_esp - frame || address >= (uint64_t)g_esp + 16);
}

/* No overread: word loads require eight remaining accessible bytes. The two
 * inputs may overlap, including a compressor's short-distance matches. */
static uint32_t load_prefix(uint32_t a, uint32_t b, uint32_t n)
{
    const uint8_t *x = GPTR(a), *y = GPTR(b);
    uint32_t i = 0;
    while (n - i >= 8) {
        uint64_t u, v;
        memcpy(&u, x + i, 8);
        memcpy(&v, y + i, 8);
        if (u != v) return i + (uint32_t)__builtin_ctzll(u ^ v) / 8;
        i += 8;
    }
    while (i < n && x[i] == y[i]) ++i;
    return i;
}

void sub_A0896960_lifted(void);
void sub_A0896960(void)
{
    uint32_t sp = g_esp, a = MEM32(sp + 4), b = MEM32(sp + 8), n = MEM32(sp + 12);
    if (MEM32(sp) != RECOMP_RETADDR || load_may_yield(n) ||
        !load_span(a,n,8) || !load_span(b,n,8) ||
        !void_vm_readable(a,n) || !void_vm_readable(b,n)) {
        sub_A0896960_lifted();
        return;
    }
    uint32_t count = load_prefix(a,b,n);
    if (n) {
        MEM32(sp - 4) = g_esi;
        MEM32(sp - 8) = g_edi;
        g_ecx = a + (count < n ? count : count - 1);
    }
    if (count < n) {
        g_flag_k = FK_NARROW(FK_CMP,24);
        g_flag_a = (uint32_t)MEM8(a + count) << 24;
        g_flag_b = (uint32_t)MEM8(b + count) << 24;
    } else {
        g_flag_k = FK_CMP;
        g_flag_a = count;
        g_flag_b = n;
    }
    g_flag_cf = g_flag_a < g_flag_b;
    g_backedges += count;
    g_eax = g_edx = count;
    g_esp = sp + 4;
}

/* Base's CRT returns a byte difference; CS returns -1/0/1 and retains the
 * upper 24 bits of ECX. Neither is libc strcasecmp's unspecified magnitude. */
static uint32_t load_fold(uint32_t c) { return c - 'A' < 26u ? c + 32 : c; }

/* Equal nonzero bytes need no case folding. Stop before the terminal word
 * so the edition-specific scalar tail still supplies scratch state/flags.
 * Both callers validate the entire page-bounded span before these loads. */
static uint32_t load_equal_string_prefix(uint32_t a, uint32_t b, uint32_t limit)
{
    uint32_t i = 0;
    while (limit - i >= 8) {
        uint64_t x, y;
        memcpy(&x, (const uint8_t *)GPTR(a) + i, 8);
        memcpy(&y, (const uint8_t *)GPTR(b) + i, 8);
        if (x != y || ((x - UINT64_C(0x0101010101010101)) & ~x &
                       UINT64_C(0x8080808080808080))) break;
        i += 8;
    }
    return i;
}

void sub_A0845760_lifted(void);
void sub_A0845760(void)
{
    uint32_t sp = g_esp, a = MEM32(sp + 4), b = MEM32(sp + 8);
    uint32_t limit_a = 4096 - (a & 4095u), limit_b = 4096 - (b & 4095u);
    uint32_t limit = limit_a < limit_b ? limit_a : limit_b;
    if (MEM32(sp) != RECOMP_RETADDR || load_may_yield(limit) ||
        !load_span(a,limit,12) || !load_span(b,limit,12) ||
        !void_vm_readable(a,limit) || !void_vm_readable(b,limit)) goto lifted;
    for (uint32_t i = load_equal_string_prefix(a,b,limit); i < limit; ++i) {
        uint32_t x = load_fold(MEM8(a+i)), y = load_fold(MEM8(b+i));
        if (x != y || !x) {
            MEM32(sp - 4) = g_ebp;
            MEM32(sp - 8) = g_esi;
            MEM32(sp - 12) = g_edi;
            g_eax = x-y; g_ecx = x; g_edx = y;
            g_flag_k = x == y ? FK_TEST : FK_CMP;
            g_flag_a = x; g_flag_b = x == y ? x : y; g_flag_cf = x < y;
            g_backedges += i + (x == y);
            g_esp = sp + 4;
            return;
        }
    }
lifted:
    sub_A0845760_lifted();
}

#ifdef VOID_HAS_CASTAWAY
#include "sims2_cs_native_trace.h"
void sub_00E50BFE_lifted(void);
void sub_00E50BFE(void)
{
    static unsigned hits;
    uint32_t sp = g_esp, a = MEM32(sp + 4), b = MEM32(sp + 8), n = MEM32(sp + 12);
    if (MEM32(sp) != RECOMP_RETADDR || load_may_yield(n) ||
        !load_span(a,n,8) || !load_span(b,n,8) ||
        !void_vm_readable(a,n) || !void_vm_readable(b,n)) {
        sub_00E50BFE_lifted();
        return;
    }
    uint32_t count = load_prefix(a,b,n);
    MEM32(sp - 4) = g_edi;
    if (n) {
        MEM32(sp - 8) = g_esi;
        uint32_t read = count < n ? count + 1 : count;
        g_ecx = b + read;
        g_edx = (g_edx & 0xFFFFFF00u) | MEM8(b + read - 1);
    }
    if (count < n) {
        g_flag_k = FK_NARROW(FK_CMP,24);
        g_flag_a = (uint32_t)MEM8(a + count) << 24;
        g_flag_b = (uint32_t)MEM8(b + count) << 24;
    } else {
        g_flag_k = FK_CMP;
        /* Zero-length entry compares n,0; both are zero. */
        g_flag_a = count; g_flag_b = n;
    }
    g_flag_cf = g_flag_a < g_flag_b;
    g_backedges += count;
    g_eax = count;
    g_esp = sp + 4;
    cs_native_active(&hits,"compression-prefix");
}

void sub_00D148B0_lifted(void);
void sub_00D148B0(void)
{
    static unsigned hits;
    uint32_t sp = g_esp, a = MEM32(sp + 4), b = MEM32(sp + 8);
    uint32_t limit_a = 4096 - (a & 4095u), limit_b = 4096 - (b & 4095u);
    uint32_t limit = limit_a < limit_b ? limit_a : limit_b;
    if (MEM32(sp) != RECOMP_RETADDR || load_may_yield(limit*2) ||
        !load_span(a,limit,16) || !load_span(b,limit,16) ||
        !void_vm_readable(a,limit) || !void_vm_readable(b,limit)) goto lifted;
    uint32_t first = load_equal_string_prefix(a,b,limit);
    uint32_t edges = first, ecx_low = g_ecx & 255u;
    for (uint32_t i = first; i < limit; ++i) {
        uint32_t x = MEM8(a+i), y = MEM8(b+i);
        ++edges;
        if (x != y) {
            ecx_low = x - 'A' < 26u ? 32 : 0;
            x = load_fold(x); y = load_fold(y);
            ++edges;
        }
        if (x != y || !x) {
            MEM32(sp - 4) = g_ebp;
            MEM32(sp - 8) = g_edi;
            MEM32(sp - 12) = g_esi;
            MEM32(sp - 16) = g_ebx;
            g_ecx = (g_ecx & 0xFFFFFF00u) | ecx_low;
            g_eax = x == y ? 0 : x < y ? UINT32_MAX : 1;
            /* OR AL,AL on equality; otherwise the final two 8-bit SBBs.
             * Preserve actual narrow x86 flags (not a 32-bit SBB surrogate). */
            g_flag_k = FK_EFLAGS;
            g_flag_a = x == y ? 0x44u : x < y ? 0x95u : 0x11u;
            g_flag_b = 0; g_flag_cf = x != y;
            g_backedges += edges;
            g_esp = sp + 4;
            cs_native_active(&hits,"ascii-stricmp");
            return;
        }
    }
lifted:
    sub_00D148B0_lifted();
}
#endif
