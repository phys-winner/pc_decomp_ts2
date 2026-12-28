/* Loading's byte-prefix and ASCII comparisons. Edition-specific register,
 * stack and flag contracts are checked against the original x86 by Unicorn.
 * No allocation, locale/TLS shortcut, resource cache or scheduler change. */
#include "host.h"
#include "edition_va.h"
#ifdef __ANDROID__
#include <sys/system_properties.h>
#endif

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

/* The QFS (RefPack) compressor of the package library: one function in Castaway, Pet Stories and Life Stories,
 * three copies in Legacy. Its hash chain has no depth limit: every earlier position with the same hash in a
 * 128 KB window is visited, per input position. The lifted compressor is entered here at its first prefix
 * comparison and nothing else calls the prefix function; the rest of the stream is written natively with the
 * same rules, so it is the same byte for byte, and the caller is left with its last step: the literals after
 * the last match. The rules: a longer match wins only when it saves more than the kept one; a match costs 2, 3
 * or 4 bytes by distance and length; 1028 bytes end a search; the quick mode enters only a match's first byte
 * into the tables. The caller's frame is recognised by its own values: when they disagree only the comparison
 * is done. Offsets from this function's stack pointer. */
typedef struct {
    uint32_t src, left, quick, pos, match, limit, best, cost, head, prev, run, from, to;
    uint32_t tail;    /* bytes at the end that are left out of "left" and of every match */
} pack_frame;
static const pack_frame pack_frames[] = {
#if defined(VOID_HAS_CASTAWAY) || defined(STORIES_KERNELS)
    { 0x64, 0x68, 0x74, 0x38, 0x44, 0x34, 0x24, 0x4C, 0x2C, 0x48, 0x58, 0x54, 0, 0 },     /* 00E50C26; output in edi */
#endif
#ifndef STORIES_KERNELS
    { 0x6C, 0x70, 0x7C, 0x44, 0x40, 0x48, 0x30, 0x38, 0x2C, 0x34, 0x28, 0x54, 0x3C, 0 },  /* A09CC611, A09CF4F3 */
    { 0x6C, 0x70, 0x7C, 0x48, 0x4C, 0x60, 0x30, 0x44, 0x40, 0x3C, 0x2C, 0x28, 0x38, 4 },  /* A089698A */
#endif
};
enum { PACK_WINDOW = 0x20000, PACK_LONGEST = 0x404 };

/* The machine is offered as often as the lifted loops would offer it; only host locals are live here. */
static void pack_edges(uint32_t n)
{
    uint32_t total = __atomic_load_n(&g_backedges, __ATOMIC_RELAXED) + n;
    if (total >= RECOMP_YIELD_EVERY && recomp_yield_hook) {
        g_backedges = 0;
        recomp_yield_hook();
    } else {
        g_backedges = total;
    }
}

static int32_t pack_cost(int32_t distance, int32_t length)
{
    return distance < 0x400 && length <= 10 ? 2 : distance < 0x4000 && length <= 0x43 ? 3 : 4;
}

/* The shortest match that would replace the kept one (saving: its length minus its cost) at this distance.
 * It never shrinks with the distance. */
static int32_t pack_need(int32_t distance, int32_t best, int32_t saving)
{
    int32_t need = best + 1;
    while (need - pack_cost(distance, need) <= saving) ++need;
    return need;
}

static int pack_equal_end(const uint8_t *x, const uint8_t *y, int32_t need)
{
    uint32_t u, v;
    if (need < 4) return !((x[0] ^ y[0]) | (x[1] ^ y[1]) | (x[2] ^ y[2]));
    memcpy(&u, x + need - 4, 4);
    memcpy(&v, y + need - 4, 4);
    return u == v;
}

static uint32_t pack_hash(const uint8_t *p) { return ((uint32_t)p[0] << 8 | p[2]) ^ (uint32_t)p[1] << 4; }

/* The kept match's length, 2 when there is none. */
static int32_t pack_search(uint32_t src, const uint32_t *prev, int32_t pos, int32_t at, int32_t most,
                           int32_t *distance, uint32_t *edges)
{
    const uint8_t *base = (const uint8_t *)GPTR(src), *here = base + pos;
    int32_t limit = pos >= PACK_WINDOW ? pos - (PACK_WINDOW - 1) : 0;
    int32_t best = 2, cost = 2, bound = pos, need = 3;     /* need holds for candidates at or above bound */
    while (at >= limit) {
        if (at < bound) {
            int32_t far = pos - at - 1;
            need = pack_need(far, best, best - cost);
            bound = far < 0x400 ? pos - 0x400 : far < 0x4000 ? pos - 0x4000 : 0;
            if (need > most) break;      /* nor can any candidate farther away */
        }
        if (pack_equal_end(here, base + at, need)) {
            int32_t same = (int32_t)load_prefix(src + (uint32_t)pos, src + (uint32_t)at, (uint32_t)most);
            *edges += (uint32_t)same;
            if (same >= need) {
                best = same;
                *distance = pos - at - 1;
                cost = pack_cost(*distance, same);
                if (same >= PACK_LONGEST) break;
                bound = pos;             /* a new need */
            }
        }
        if (++*edges >= 4096u) { pack_edges(*edges); *edges = 0; }
        at = (int32_t)prev[at & (PACK_WINDOW - 1)];
    }
    return best;
}

static int pack_rest(uint32_t sp, uint32_t a, uint32_t b, uint32_t n)
{
    const pack_frame *f = pack_frames, *end = f + sizeof pack_frames / sizeof *pack_frames;
    uint32_t src = 0;
    for (; f < end; ++f) {
        src = MEM32(sp + f->src);
        if (a > b && b >= src && MEM32(sp + f->match) == b && MEM32(sp + f->pos) == a - src) break;
    }
    if (f == end) return 0;
    int32_t pos = (int32_t)(a - src), left = (int32_t)MEM32(sp + f->left), run = (int32_t)MEM32(sp + f->run);
    uint32_t guest_head = MEM32(sp + f->head), guest_prev = MEM32(sp + f->prev), from = MEM32(sp + f->from);
    uint32_t to = f->to ? MEM32(sp + f->to) : g_edi, edges = 0;
    int quick = MEM32(sp + f->quick) != 0;
    if (pos <= 0 || left < 0 || n != (uint32_t)(left < PACK_LONGEST ? left : PACK_LONGEST) || run < 0 || from + (uint32_t)run != a ||
        MEM32(sp + f->limit) != (uint32_t)(pos >= PACK_WINDOW ? pos - (PACK_WINDOW - 1) : 0) ||
        MEM32(sp + f->best) != 2 || MEM32(sp + f->cost) != 2 || !guest_head || !guest_prev ||
        ((guest_head | guest_prev) & 3u)) return 0;

    const uint8_t *base = (const uint8_t *)GPTR(src);
    uint32_t *head = (uint32_t *)GPTR(guest_head), *prev = (uint32_t *)GPTR(guest_prev);
    uint8_t *out = (uint8_t *)GPTR(to), *start = out;
    const int32_t last = f->tail ? 0 : 1;      /* the loop's least "left" */
    while (left >= last) {
        uint32_t *slot = head + pack_hash(base + pos);
        int32_t distance = 0, most = left < PACK_LONGEST ? left : PACK_LONGEST;
        int32_t length = pack_search(src, prev, pos, (int32_t)*slot, most, &distance, &edges);
        if (length == 2 || left < (int32_t)f->tail) {
            prev[pos & (PACK_WINDOW - 1)] = *slot;
            *slot = (uint32_t)pos;
            ++pos; ++run; --left; ++edges;
            continue;
        }
        const uint8_t *literal = base + pos - run;
        while (run > 3) {
            int32_t part = run > 0x70 ? 0x70 : run & ~3;
            *out++ = (uint8_t)((part >> 2) - 0x21);
            memcpy(out, literal, (size_t)part);
            out += part; literal += part; run -= part;
        }
        int32_t cost = pack_cost(distance, length);
        if (cost == 2) {
            *out++ = (uint8_t)((distance >> 3 & 0xE0) + ((length - 3) << 2) + run);
            *out++ = (uint8_t)distance;
        } else if (cost == 3) {
            *out++ = (uint8_t)(length + 0x7C);
            *out++ = (uint8_t)((distance >> 8) + (run << 6));
            *out++ = (uint8_t)distance;
        } else {
            *out++ = (uint8_t)((distance >> 12 & 0xF0) + ((length - 5) >> 6 & 0xFC) + run - 0x40);
            *out++ = (uint8_t)(distance >> 8);
            *out++ = (uint8_t)distance;
            *out++ = (uint8_t)(length - 5);
        }
        while (run) { *out++ = *literal++; --run; }
        for (int32_t i = 0; i < (quick ? 1 : length); ++i) {
            slot = head + pack_hash(base + pos + i);
            prev[(pos + i) & (PACK_WINDOW - 1)] = *slot;
            *slot = (uint32_t)(pos + i);
        }
        pos += length; left -= length;
        edges += quick ? 1u : (uint32_t)length;
    }
    pack_edges(edges);
    /* The caller finds no match here, counts one literal, sees the end of its input and writes the last run. */
    run += left + (int32_t)f->tail;
    MEM32(sp + f->run) = (uint32_t)(run - 1 - (f->tail ? (int32_t)f->tail - 1 : 0));
    MEM32(sp + f->from) = src + (uint32_t)(pos + left + (int32_t)f->tail - run);
    MEM32(sp + f->left) = f->tail ? 0u : 1u;
    MEM32(sp + f->limit) = 0x7FFFFFFFu;
    to += (uint32_t)(out - start);
    if (f->to) MEM32(sp + f->to) = to; else g_edi = to;
    g_eax = g_ecx = g_edx = 0;
    g_flag_k = FK_CMP; g_flag_a = 0; g_flag_b = n; g_flag_cf = 0 < n;
    g_esp = sp + 4;
    return 1;
}

/* Development switch, read once: debug.s2.packsearch=original keeps the lifted compressor. */
static int pack_native(void)
{
    static int state;
    if (!state) {
        state = 1;
#ifdef __ANDROID__
        char value[92] = "";
        __system_property_get("debug.s2.packsearch", value);
        if (!strcmp(value, "original")) state = -1;
        void_log("[native] package compressor: %s", state > 0 ? "native" : "original");
#endif
    }
    return state > 0;
}
/* A frame pack_rest does not know: the original code goes on, and the log says so once. */
static int pack_refused(uint32_t n)
{
    static int told;
    if (!told) {
        told = 1;
        void_log("[native] package compressor: frame not recognised (n=%u), original code used", n);
    }
    return 0;
}

void sub_A0896960_lifted(void);
void sub_A0896960(void)
{
    uint32_t sp = g_esp, a = MEM32(sp + 4), b = MEM32(sp + 8), n = MEM32(sp + 12);
    if (MEM32(sp) == RECOMP_RETADDR && pack_native() && void_vm_readable(a,n) &&
        (pack_rest(sp,a,b,n) || pack_refused(n))) return;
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

#if defined(VOID_HAS_CASTAWAY) || defined(STORIES_KERNELS)
#include "sims2_cs_native_trace.h"
void sub_00E50BFE_lifted(void);
void sub_00E50BFE(void)
{
    static unsigned hits;
    uint32_t sp = g_esp, a = MEM32(sp + 4), b = MEM32(sp + 8), n = MEM32(sp + 12);
    if (MEM32(sp) == RECOMP_RETADDR && pack_native() && void_vm_readable(a,n) &&
        (pack_rest(sp,a,b,n) || pack_refused(n))) return;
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
