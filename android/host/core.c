/* Register file, dispatch, CPUID, x87 helpers and fatal diagnostics. */
#define _GNU_SOURCE
#include "host.h"
#include "game_alert.h"
#include <errno.h>
#include <signal.h>
#include <stdatomic.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/mman.h>
#include <dlfcn.h>
#include <unwind.h>
#ifdef __ANDROID__
#include <android/log.h>
#endif

/* ------------------------------------------------------------ register file */
#ifdef S2_SHARED_SUPPORT
#include "state_storage.h"
#else
#include "state_storage.inc"
#endif

int void_verbose;

void void_regs_save(void_regs *r)
{
    r->eax = g_eax; r->ecx = g_ecx; r->edx = g_edx; r->ebx = g_ebx;
    r->esp = g_esp; r->ebp = g_ebp; r->esi = g_esi; r->edi = g_edi;
    r->fs = g_fs_base; r->cur = g_cur_func;
    r->flag_k = g_flag_k; r->flag_a = g_flag_a; r->flag_b = g_flag_b; r->flag_cf = g_flag_cf;
    r->flag_ac_id = g_flag_ac_id;
    memcpy(r->st, g_stp, sizeof r->st);          /* ST(0)..ST(7) */
    memcpy(r->st_i64, X87_SHADOW(g_stp), sizeof r->st_i64);
    r->fp_top = X87_DEPTH(g_stp); r->fpu_cmp = void_fpu_cmp; r->fpu_cw = g_fpu_cw;
    r->fpu_sw=g_fpu_sw; r->fpu_tw=g_fpu_tw; r->fpu_top_bias=g_fpu_top_bias;
    memcpy(r->mm, g_mm, sizeof g_mm);
    memcpy(r->xmm, g_xmm, sizeof g_xmm);
    r->mxcsr = g_mxcsr;
    r->eh_frames = g_eh_frames; r->eh_obj = g_eh_obj; r->eh_info = g_eh_info;
}

void void_regs_load(const void_regs *r)
{
    g_eax = r->eax; g_ecx = r->ecx; g_edx = r->edx; g_ebx = r->ebx;
    g_esp = r->esp; g_ebp = r->ebp; g_esi = r->esi; g_edi = r->edi;
    g_fs_base = r->fs; g_cur_func = r->cur;
    g_flag_k = r->flag_k; g_flag_a = r->flag_a; g_flag_b = r->flag_b; g_flag_cf = r->flag_cf;
    recomp_restore_ac_id(r->flag_ac_id);
    g_stp = g_stbuf + X87_CENTRE;
    memcpy(g_stp, r->st, sizeof r->st);
    memcpy(X87_SHADOW(g_stp), r->st_i64, sizeof r->st_i64);
    g_fp_bias = r->fp_top; void_fpu_cmp = r->fpu_cmp; g_fpu_cw = r->fpu_cw;
    g_fpu_sw=r->fpu_sw; g_fpu_tw=r->fpu_tw; g_fpu_top_bias=r->fpu_top_bias;
    memcpy(g_mm, r->mm, sizeof g_mm);
    memcpy(g_xmm, r->xmm, sizeof g_xmm);
    g_mxcsr = r->mxcsr;
    g_eh_frames = (recomp_ehframe_t *)r->eh_frames; g_eh_obj = r->eh_obj; g_eh_info = r->eh_info;
}

/* --------------------------------------------------------------- logging */
/* log_in_signal is set from the host signal handler in this file. The queue lives in log_queue.inc. */
static int log_in_signal;
#include "log_queue.inc"

/* ------------------------------------------------------------- dispatch */
typedef struct { uint32_t va; void_fn fn; } slot_t;
static slot_t *table;
static uint32_t table_mask, table_used;
static uint32_t image_lo[64], image_hi[64];
static int image_count;

static inline uint32_t hash_va(uint32_t va) { return (va * 0x9E3779B1u) >> 7; }

static void table_grow(void)
{
    uint32_t capacity = table ? (table_mask + 1) * 2 : 1u << 18;
    slot_t *old = table;
    uint32_t old_capacity = table ? table_mask + 1 : 0;
    table = (slot_t *)calloc(capacity, sizeof *table);
    if (!table) void_fatal("dispatch table allocation failed");
    table_mask = capacity - 1;
    table_used = 0;
    for (uint32_t i = 0; i < old_capacity; ++i)
        if (old[i].va) void_dispatch_add(old[i].va, old[i].fn);
    free(old);
}

/* A direct-mapped cache in front of the table for void_resolve. Indirect
 * calls (C++ virtual calls above all) hit the same few thousand targets over
 * and over, and the table (megabytes) misses the data cache on nearly every
 * probe. Only the thread holding the machine resolves, so plain stores do. */
#define RESOLVE_CACHE_BITS 12
static struct { uint32_t va; void_fn fn; } resolve_cache[1u << RESOLVE_CACHE_BITS];
static inline uint32_t resolve_slot(uint32_t va) { return (va * 0x9E3779B1u) >> (32 - RESOLVE_CACHE_BITS); }

void void_dispatch_add(uint32_t va, void_fn fn)
{
    if (!va) void_fatal("dispatch: VA 0 cannot be registered");
    resolve_cache[resolve_slot(va)].va = 0;   /* a re-registered VA must not keep its old target */
    ++g_dispatch_gen;                           /* nor any call site's inline cache */
    if (!table || (table_used + 1) * 2 > table_mask + 1) table_grow();
    for (uint32_t i = hash_va(va) & table_mask;; i = (i + 1) & table_mask) {
        if (table[i].va == va) { table[i].fn = fn; return; }
        if (!table[i].va) { table[i].va = va; table[i].fn = fn; ++table_used; return; }
    }
}

void_fn void_dispatch_find(uint32_t va)
{
    if (!va || !table) return NULL;
    for (uint32_t i = hash_va(va) & table_mask;; i = (i + 1) & table_mask) {
        if (table[i].va == va) return table[i].fn;
        if (!table[i].va) return NULL;
    }
}

void void_dispatch_image(uint32_t lo, uint32_t hi)
{
    if (image_count < 64) { image_lo[image_count] = lo; image_hi[image_count] = hi; ++image_count; }
}

static int in_image(uint32_t va)
{
    for (int i = 0; i < image_count; ++i) if (va >= image_lo[i] && va < image_hi[i]) return 1;
    return 0;
}

void void_dispatch_init(void)
{
#ifdef S2_SHARED_SUPPORT
    void_host_support_bind();
#endif
    for (uint32_t i = 0; i < recomp_dispatch_count; ++i) {
        if (i && recomp_dispatch_table[i].address <= recomp_dispatch_table[i - 1].address)
            void_fatal("dispatch table not strictly sorted at %u", i);
        void_dispatch_add(recomp_dispatch_table[i].address, recomp_dispatch_table[i].func);
    }
    void_log("[void] dispatch: %u lifted entries", recomp_dispatch_count);
}

/* Synthetic VAs. Each thunk owns 16 bytes of a reserved, inaccessible range,
 * so a stray data access through one faults instead of reading garbage. */
#define MAX_THUNKS ((GUEST_THUNK_LIMIT - GUEST_THUNK_BASE) / 16u)
static const char **thunk_names;
static uint32_t thunk_count;

uint32_t void_thunk(void_fn fn, const char *name)
{
    if (!thunk_names) thunk_names = (const char **)calloc(MAX_THUNKS, sizeof *thunk_names);
    if (thunk_count >= MAX_THUNKS) void_fatal("thunk space exhausted");
    uint32_t va = GUEST_THUNK_BASE + 16u * thunk_count;
    thunk_names[thunk_count++] = name;
    void_dispatch_add(va, fn);
    return va;
}

const char *void_thunk_name(uint32_t va)
{
    if (va < GUEST_THUNK_BASE || va >= GUEST_THUNK_BASE + 16u * thunk_count || (va & 15u)) return NULL;
    return thunk_names[(va - GUEST_THUNK_BASE) / 16u];
}

/* x86 recomp_lookup*: the host code ported from Windows asks by kind. */
recomp_func_t recomp_lookup(uint32_t va)
{
    return in_image(va) ? (recomp_func_t)void_dispatch_find(va) : NULL;
}

recomp_func_t recomp_lookup_import(uint32_t va)
{
    return void_thunk_name(va) ? (recomp_func_t)void_dispatch_find(va) : NULL;
}

recomp_func_t recomp_lookup_manual(uint32_t va)
{
    (void)va;
    return NULL;
}

/* VOID_COUNT_THUNKS=1: count guest calls into each host thunk (Win32 and COM
 * methods all go through void_resolve) and log the busiest per frame. */
static int count_thunks = -1;
static uint32_t *thunk_calls;

void void_thunk_stats(uint32_t frames)
{
    if (count_thunks <= 0 || !thunk_calls || !frames) return;
    for (int rank = 0; rank < 12; ++rank) {
        uint32_t best = 0, best_i = 0;
        for (uint32_t i = 0; i < thunk_count; ++i) if (thunk_calls[i] > best) { best = thunk_calls[i]; best_i = i; }
        if (!best) break;
        void_log("[thunks] %8.1f/frame %s", (double)best / frames, thunk_names[best_i]);
        thunk_calls[best_i] = 0;
    }
    memset(thunk_calls, 0, thunk_count * sizeof *thunk_calls);
}

/* VOID_TRACE_CALLS=va[,va...] (hex, up to 8): indirect calls to these guest
 * functions log the object (ECX), the calling function and the EAX returned,
 * whenever the result for that object changes. Only the machine holder runs
 * guest code, so the bookkeeping needs no lock. */
#define TRACE_MAX 8
#define TRACE_OBJECTS 32
static int trace_n = -1;
static uint32_t trace_va[TRACE_MAX];
static void_fn trace_real[TRACE_MAX];
static struct { uint32_t ecx, eax, calls; } trace_obj[TRACE_MAX][TRACE_OBJECTS];

/* A guest argument as text when it points at a printable C string. */
static void trace_arg_text(uint32_t va, char *out, size_t cap)
{
    out[0] = 0;
    if (va < 0x10000u || !void_vm_readable(va, 1)) return;
    size_t n = 0;
    out[n++] = '"';
    for (uint32_t i = 0; i < 96 && n < cap - 6 && void_vm_readable(va + i, 1); ++i) {
        uint8_t c = MEM8(va + i);
        if (!c) break;
        if (c < 32 || c >= 127) { out[0] = 0; return; }
        out[n++] = (char)c;
    }
    out[n++] = '"';
    out[n] = 0;
}

static void trace_call(int k)
{
#ifdef VOID_PETSTORIES
    extern void petstories_snapshot_trace(uint32_t entry);
    petstories_snapshot_trace(trace_va[k]);
    if (getenv("PS_TRACE_STACK")) {
        void_log("[ps-trace] enter %08X from %08X esp=%08X eax=%08X ecx=%08X esi=%08X",trace_va[k],g_cur_func,g_esp,g_eax,g_ecx,g_esi);
        if (void_vm_readable(g_esp,64)) void_log("[ps-trace] stack: %08X %08X %08X %08X %08X %08X %08X %08X %08X %08X %08X %08X %08X %08X %08X %08X",MEM32(g_esp),MEM32(g_esp+4),MEM32(g_esp+8),MEM32(g_esp+12),MEM32(g_esp+16),MEM32(g_esp+20),MEM32(g_esp+24),MEM32(g_esp+28),MEM32(g_esp+32),MEM32(g_esp+36),MEM32(g_esp+40),MEM32(g_esp+44),MEM32(g_esp+48),MEM32(g_esp+52),MEM32(g_esp+56),MEM32(g_esp+60));
    }
#endif
    uint32_t ecx = g_ecx, caller = g_cur_func;
    if (getenv("VOID_TRACE_ARGS")) {
        char a1[128], a2[128], a3[128];
        trace_arg_text(MEM32(g_esp + 4), a1, sizeof a1);
        trace_arg_text(MEM32(g_esp + 8), a2, sizeof a2);
        trace_arg_text(MEM32(g_esp + 12), a3, sizeof a3);
        void_log("[trace] %08X(ecx=%08X; %08X %s, %08X %s, %08X %s) from %08X", trace_va[k], ecx, MEM32(g_esp + 4), a1,
            MEM32(g_esp + 8), a2, MEM32(g_esp + 12), a3, caller);
    }
    if (trace_va[k] == 0x11102B30u) {
        /* Engine CGestures::recognize(callback, count, CVector2<float> *points, float threshold). */
        uint32_t count = MEM32(g_esp + 8), points = MEM32(g_esp + 12), threshold = MEM32(g_esp + 16);
        float t;
        memcpy(&t, &threshold, 4);
        uint32_t callback = MEM32(g_esp + 4);
        void_log("[trace] recognize: %u points at %08X, threshold %g, callback %08X (vtbl[2] %08X)", count, points,
            (double)t, callback, callback ? MEM32(MEM32(callback) + 8) : 0);
        char line[2048];
        size_t n = 0;
        for (uint32_t i = 0; i < count && n < sizeof line - 32; i += count > 48 ? count / 48 : 1) {
            float x, y;
            uint32_t ux = MEM32(points + 8 * i), uy = MEM32(points + 8 * i + 4);
            memcpy(&x, &ux, 4);
            memcpy(&y, &uy, 4);
            n += (size_t)snprintf(line + n, sizeof line - n, " %.0f,%.0f", (double)x, (double)y);
        }
        void_log("[trace] recognize points:%s", line);
        /* Templates: [this+8] count, [this+0xC] array of 0x1C-byte entries, points count +0x14, data +0x18. */
        uint32_t templates = MEM32(ecx + 8), base = MEM32(ecx + 0xC);
        for (uint32_t t = 0; t < templates && t < 3; ++t) {
            uint32_t entry = base + 0x1C * t, pc = MEM32(entry + 0x14), pd = MEM32(entry + 0x18);
            float lo_x = 1e30f, lo_y = 1e30f, hi_x = -1e30f, hi_y = -1e30f;
            for (uint32_t i = 0; i < pc && i < 4096; ++i) {
                float x, y;
                uint32_t ux = MEM32(pd + 8 * i), uy = MEM32(pd + 8 * i + 4);
                memcpy(&x, &ux, 4);
                memcpy(&y, &uy, 4);
                if (x < lo_x) lo_x = x;
                if (x > hi_x) hi_x = x;
                if (y < lo_y) lo_y = y;
                if (y > hi_y) hi_y = y;
            }
            void_log("[trace] template %u of %u: %u points, x %g..%g, y %g..%g, words %08X %08X %08X %08X %08X",
                t, templates, pc, (double)lo_x, (double)hi_x, (double)lo_y, (double)hi_y,
                MEM32(entry), MEM32(entry + 4), MEM32(entry + 8), MEM32(entry + 0xC), MEM32(entry + 0x10));
        }
    }
    uint32_t arg0 = MEM32(g_esp + 4);
    trace_real[k]();
#ifdef VOID_PETSTORIES
    if (getenv("PS_TRACE_STACK")) void_log("[ps-trace] leave %08X esp=%08X eax=%08X ecx=%08X esi=%08X",trace_va[k],g_esp,g_eax,g_ecx,g_esi);
#endif
    uint32_t eax = g_eax;
    if (trace_va[k] == 0x11102B30u && arg0) {
        /* The callback keeps the first matching template in [+8] (-1: none); recognize returns true only
         * when a template of another gesture matched too. The gesture class is word 2 of the template. */
        uint32_t first = MEM32(arg0 + 8);
        uint32_t cls = first != 0xFFFFFFFFu ? MEM32(MEM32(ecx + 0xC) + 0x1C * first + 8) : 0xFFFFFFFFu;
        void_log("[trace] recognize -> %u (ambiguous if 1), first template %d, gesture class %d", eax & 0xFF,
            (int)first, (int)cls);
    }
    int i = 0;
    while (i < TRACE_OBJECTS - 1 && trace_obj[k][i].ecx && trace_obj[k][i].ecx != ecx) ++i;
    if (trace_obj[k][i].ecx != ecx || trace_obj[k][i].eax != eax || !trace_obj[k][i].calls) {
        char peek[80] = "";
        if (eax >= 0x10000u && void_vm_readable(eax, 32)) {
            /* What the result points at: printable bytes, '.' for the rest (UTF-16 shows as "n.a.m.e."). */
            size_t n = (size_t)snprintf(peek, sizeof peek, " [");
            for (uint32_t b = 0; b < 32 && n < sizeof peek - 2; ++b) {
                uint8_t c = MEM8(eax + b);
                peek[n++] = (char)(c >= 32 && c < 127 ? c : '.');
            }
            peek[n++] = ']';
            peek[n] = 0;
        }
        void_log("[trace] %08X(ecx=%08X) from %08X -> %08X after %u calls%s", trace_va[k], ecx, caller, eax,
            trace_obj[k][i].calls, peek);
        trace_obj[k][i].ecx = ecx;
        trace_obj[k][i].eax = eax;
        trace_obj[k][i].calls = 0;
    }
    ++trace_obj[k][i].calls;
}

#define TRACE_TRAMPOLINE(k) static void trace_trampoline##k(void) { trace_call(k); }
TRACE_TRAMPOLINE(0) TRACE_TRAMPOLINE(1) TRACE_TRAMPOLINE(2) TRACE_TRAMPOLINE(3)
TRACE_TRAMPOLINE(4) TRACE_TRAMPOLINE(5) TRACE_TRAMPOLINE(6) TRACE_TRAMPOLINE(7)
static const void_fn trace_trampolines[TRACE_MAX] = {
    trace_trampoline0, trace_trampoline1, trace_trampoline2, trace_trampoline3,
    trace_trampoline4, trace_trampoline5, trace_trampoline6, trace_trampoline7,
};

static void_fn trace_wrap(uint32_t va, void_fn fn)
{
    if (trace_n < 0) {
        trace_n = 0;
        const char *env = getenv("VOID_TRACE_CALLS");
        for (char *end; env && *env && trace_n < TRACE_MAX; env = *end ? end + 1 : end) {
            uint32_t v = (uint32_t)strtoul(env, &end, 16);
            if (end == env) break;
            trace_va[trace_n++] = v;
        }
    }
    for (int k = 0; k < trace_n; ++k) {
        if (trace_va[k] != va) continue;
        trace_real[k] = fn;
        return trace_trampolines[k];
    }
    return fn;
}


/* Native pure-call specializations must leave observers and rebindings alone. */
int void_native_call_allowed(uint32_t va, recomp_func_t expected)
{
    return expected && count_thunks == 0 && trace_n == 0 && void_dispatch_find(va) == expected;
}

void void_unresolved_target(uint32_t va)
{
    if (va == RECOMP_RETADDR) void_lift_trap(va, "return-address marker used as a call target");
    if (va < 0x10000u) void_lift_trap(va, "null or low guest control-flow target");
    if (in_image(va)) void_lift_trap(va, "unresolved guest control-flow target (not lifted)");
    void_lift_trap(va, "control-flow target outside every lifted image and thunk");
}

/* The generation the call sites' inline caches check (RECOMP_RESOLVE_CACHED).
 * Observers (thunk counting, call tracing) have to see every resolve, so while
 * one is active nothing enters the cache and void_resolve always comes here. */
static __attribute__((noinline)) recomp_func_t resolve_uncached(uint32_t va)
{
    if (__builtin_expect(count_thunks != 0, 0)) {
        if (count_thunks < 0) {
            const char *env = getenv("VOID_COUNT_THUNKS");
            count_thunks = env && *env == '1';
            if (count_thunks) thunk_calls = (uint32_t *)calloc(MAX_THUNKS, sizeof *thunk_calls);
        }
        if (count_thunks && va >= GUEST_THUNK_BASE && va < GUEST_THUNK_BASE + 16u * thunk_count)
            ++thunk_calls[(va - GUEST_THUNK_BASE) >> 4];
        if (count_thunks) ++g_dispatch_gen;   /* every call has to come here to be counted */
    }
    if (__builtin_expect(trace_n > 0, 0)) ++g_dispatch_gen;   /* traced targets: see every call */
    uint32_t slot = resolve_slot(va);
    void_fn fn;
#ifdef VOID_HAS_CASTAWAY
    if (s2_is_castaway() && void_castaway_protected(va)) {
        /* Protected code and selected native loop continuations use CPS.
         * Native computed RETs must resolve those return PCs to CPS entries. */
        fn = void_castaway_resolve(va);
    } else
#endif
    {
        fn = void_dispatch_find(va);
#ifdef VOID_HAS_CASTAWAY
        if (!fn && s2_is_castaway()) fn = void_castaway_resolve(va);
#endif
    }
    if (__builtin_expect(fn != NULL, 1)) {
        if (__builtin_expect(trace_n != 0, 0)) fn = trace_wrap(va, fn);
        if (!count_thunks && trace_n <= 0) {
            resolve_cache[slot].fn = fn;
            resolve_cache[slot].va = va;
        }
        return (recomp_func_t)fn;
    }
    void_unresolved_target(va);
    return NULL;
}

/* Every computed return and jump of the protected Stories code comes here: a
 * leaf without a frame on a hit. An empty slot holds VA 0, which is no target. */
recomp_func_t void_resolve(uint32_t va)
{
    uint32_t slot = resolve_slot(va);
    if (__builtin_expect(resolve_cache[slot].va == va && va, 1)) return (recomp_func_t)resolve_cache[slot].fn;
    return resolve_uncached(va);
}

/* ---------------------------------------------------------------- traps */
static atomic_int dumping;

/* The host's native call stack as offsets into this binary: lifted functions
 * are ordinary C functions (sub_<VA>), so the stack of a guest failure reads
 * back as guest functions with
 *   llvm-symbolizer --obj=build/arm64/sims2-arm64 0x<offset> ...
 * (tools/s2.sh bt does it for the last log). */
typedef struct { uintptr_t pcs[48]; int count; } bt_state;

static _Unwind_Reason_Code bt_step(struct _Unwind_Context *context, void *arg)
{
    bt_state *s = (bt_state *)arg;
    uintptr_t pc = _Unwind_GetIP(context);
    if (pc && s->count < 48) s->pcs[s->count++] = pc;
    return s->count < 48 ? _URC_NO_REASON : _URC_END_OF_STACK;
}

void void_backtrace(const char *why)
{
    bt_state s;
    s.count = 0;
    _Unwind_Backtrace(bt_step, &s);
    Dl_info info;
    uintptr_t base = 0;
    if (dladdr((void *)void_backtrace, &info)) base = (uintptr_t)info.dli_fbase;
    char line[1024];
    size_t n = 0;
    for (int i = 0; i < s.count && n < sizeof line - 24; ++i)
        n += (size_t)snprintf(line + n, sizeof line - n, " 0x%lx", (unsigned long)(s.pcs[i] - base));
    void_log("[bt] %s:%s", why ? why : "", line);
}

void void_dump_state(const char *why)
{
    void_log("[void] ===== state dump: %s =====", why ? why : "");
    void_backtrace("native stack");
    void_log("[void] cur=%08X EAX=%08X ECX=%08X EDX=%08X EBX=%08X ESP=%08X EBP=%08X ESI=%08X EDI=%08X FS=%08X",
        g_cur_func, g_eax, g_ecx, g_edx, g_ebx, g_esp, g_ebp, g_esi, g_edi, g_fs_base);
    void_log("[void] x87 top=%d cw=%04X st0=%g st1=%g flags k=%u a=%08X b=%08X cf=%u",
        X87_DEPTH(g_stp), g_fpu_cw, g_st[0], g_st[1], g_flag_k, g_flag_a, g_flag_b, g_flag_cf);
    if (void_vm_readable(g_esp, 64)) {
        void_log("[void] stack %08X: %08X %08X %08X %08X %08X %08X %08X %08X", g_esp,
            MEM32(g_esp), MEM32(g_esp + 4), MEM32(g_esp + 8), MEM32(g_esp + 12),
            MEM32(g_esp + 16), MEM32(g_esp + 20), MEM32(g_esp + 24), MEM32(g_esp + 28));
    }
    char line[1024];
    size_t used = 0;
    uint32_t end = g_enter_idx, count = end < 48 ? end : 48;
    used += (size_t)snprintf(line + used, sizeof line - used, "[void] last entries:");
    for (uint32_t i = end - count; i != end; ++i) {
        used += (size_t)snprintf(line + used, sizeof line - used, " %08X", g_enter_trace[i & (VOID_ENTER_RING - 1)]);
        if (used > sizeof line - 16) { void_log("%s", line); used = 0; line[0] = 0; }
    }
    if (used) void_log("%s", line);
    end = g_icall_trace_idx; count = end < 24 ? end : 24;
    used = 0;
    used += (size_t)snprintf(line + used, sizeof line - used, "[void] last icalls (from->to):");
    for (uint32_t i = end - count; i != end; ++i) {
        uint32_t k = i & (ICALL_TRACE_SIZE - 1);
        const char *name = void_thunk_name(g_icall_trace[k]);
        used += (size_t)snprintf(line + used, sizeof line - used, " %08X->%08X%s%s",
            g_icall_from[k], g_icall_trace[k], name ? ":" : "", name ? name : "");
        if (used > sizeof line - 80) { void_log("%s", line); used = 0; line[0] = 0; }
    }
    if (used) void_log("%s", line);
    void_log_flush();
}

_Noreturn void void_fatal(const char *fmt, ...)
{
    va_list ap;
    char local[1024], *message = local;
    va_start(ap, fmt);
    int length = vsnprintf(local, sizeof local, fmt, ap);
    va_end(ap);
    if (!log_in_signal && length >= (int)sizeof local) {
        char *full = malloc((size_t)length + 1);
        if (full) {
            va_start(ap, fmt);
            vsnprintf(full, (size_t)length + 1, fmt, ap);
            va_end(ap);
            message = full;
        }
    }
    if (log_in_signal) void_log("[void] FATAL: %s", message);
    else s2_log_alert("FATAL:", message);
    void_log_flush();
    /* JNI is never entered from an asynchronous signal handler. */
#ifdef VOID_ANDROID_APP
    if (!log_in_signal) s2_android_game_alert("", message, 1);
#endif
    if (!atomic_exchange(&dumping, 1)) void_dump_state(message);
    void_log_flush();
    if (!log_in_signal && s2_is_isolated_stories()) {
        extern void void_android_game_exited(int code) __attribute__((weak));
        if (void_android_game_exited) void_android_game_exited(70);
    }
    _exit(70);
}

void void_lift_trap(uint32_t address, const char *instruction)
{
    /* Preserve optional QA path/I/O evidence on the fail-closed trap path. */
    extern void void_files_trace_flush(void);
    if (!log_in_signal && s2_is_isolated_stories()) void_files_trace_flush();
    const char *name = void_thunk_name(address);
    void_fatal("guest trap at %08X%s%s: %s (caller %08X)", address, name ? " " : "", name ? name : "",
        instruction, g_cur_func);
}

#include "../launcher/native/replacements/crash_marker.h"

static struct sigaction previous_actions[SIGSYS + 1];
/* The launcher's crash journal (PORT_CRASH_JOURNAL, set by Launch.attach): the signal number and the
   first presented frame, which the launcher reads at its next start. Android before 11 has no
   exit reasons, so this file is the only record of a native crash there. */
static int crash_marker = -1;

void void_crash_marker_present(void)
{
    static atomic_int marked;
    if (!atomic_exchange(&marked, 1)) port_crash_marker_present(crash_marker);
}

static void on_signal(int signo, siginfo_t *info, void *context)
{
    (void)context;
    port_crash_marker_signal(crash_marker, signo);   /* one pwrite, before anything that can fault again */
    __atomic_store_n(&log_in_signal, 1, __ATOMIC_RELAXED);
    uintptr_t fault = (uintptr_t)info->si_addr;
    char where[96] = "";
    uint32_t guest_va = 0;
    if (void_fault_guest(fault, &guest_va)) {
#if defined(RECOMP_DENSITY_RUNTIME) && defined(__aarch64__)
        /* Keep this handler's diagnostics in the wrapped guest address space. */
        fault = ADDR(guest_va);
        info->si_addr = (void *)fault;
#endif
        snprintf(where, sizeof where, " (guest VA %08X)", guest_va);
    }
    void_log("[void] host signal %d code %d at %p%s", signo, info->si_code, info->si_addr, where);
    if (!atomic_exchange(&dumping, 1)) void_dump_state("host signal");
    void_log_flush();
    const struct sigaction *previous = signo > 0 && signo <= SIGSYS ? &previous_actions[signo] : NULL;
    if (previous && previous->sa_handler != SIG_IGN &&
        !((previous->sa_flags & SA_SIGINFO) && previous->sa_sigaction == on_signal)) {
        sigaction(signo, previous, NULL);
        if (info->si_code <= 0) raise(signo);
        return;
    }
    signal(signo, SIG_DFL);
    raise(signo);
}

void void_install_fault_handlers(void)
{
    static char alt[256 * 1024];
    if (crash_marker < 0) crash_marker = port_crash_marker_open();
    stack_t ss = { .ss_sp = alt, .ss_size = sizeof alt, .ss_flags = 0 };
    sigaltstack(&ss, NULL);
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sa.sa_sigaction = on_signal;
    sa.sa_flags = SA_SIGINFO | SA_ONSTACK;
    sigemptyset(&sa.sa_mask);
    int signals[] = { SIGSEGV, SIGBUS, SIGILL, SIGFPE, SIGABRT };
    for (size_t i = 0; i < sizeof signals / sizeof signals[0]; ++i)
        sigaction(signals[i], &sa, &previous_actions[signals[i]]);
}

/* ---------------------------------------------------------------- CPUID */
/* The processor the guest sees: an Intel Core 2 class CPU with SSE, SSE2
 * and SSE3 only. The static VS2022 CRT picks its SSE2 paths
 * (__isa_available = SSE2, no ERMS/AVX/SSE4.2 memcpy or string routines),
 * no 3DNow! (an Intel vendor), and the lifter's instruction coverage
 * (tools/sse_ext.py) is a superset of what those paths use. Leaf 0 reports
 * a maximum basic leaf of 1, so leaf 7 (AVX2, ERMS) is never consulted. */
static const uint32_t cpuid_table[][5] = {
    {0x00000000u, 0x00000001u, 0x756E6547u, 0x6C65746Eu, 0x49656E69u},   /* "GenuineIntel" */
    {0x00000001u, 0x00010676u, 0x00020800u, 0x00000001u, 0xBFEBFBFFu},   /* SSE3 only in ECX */
    {0x80000000u, 0x80000004u, 0x00000000u, 0x00000000u, 0x00000000u},
    {0x80000001u, 0x00000000u, 0x00000000u, 0x00000001u, 0x20100000u},   /* LAHF, NX, LM; no 3DNow! */
    {0x80000002u, 0x65746E49u, 0x2952286Cu, 0x726F4320u, 0x4D542865u},   /* "Intel(R) Core(TM" */
    {0x80000003u, 0x44203229u, 0x43206F75u, 0x20205550u, 0x38344520u},   /* ")2 Duo CPU  E84" */
    {0x80000004u, 0x20203030u, 0x2E332040u, 0x48473030u, 0x0000007Au},   /* "00  @ 3.00GHz" */
};

void void_cpuid(uint32_t leaf, uint32_t subleaf)
{
    (void)subleaf;
    for (size_t i = 0; i < sizeof cpuid_table / sizeof cpuid_table[0]; ++i) {
        if (cpuid_table[i][0] == leaf) {
            g_eax = cpuid_table[i][1]; g_ebx = cpuid_table[i][2];
            g_ecx = cpuid_table[i][3]; g_edx = cpuid_table[i][4];
            return;
        }
    }
    g_eax = g_ebx = g_ecx = g_edx = 0;
}

/* A float result in ST0 from host code (a COM method returning float). */
void void_x87_push(double value) { fp_push(value); }

/* ----------------------------------------------------------- FPREM/FPREM1 */
/* The x86 host executed the real instruction on the two doubles; here the
 * same double-model operation is computed exactly: the IEEE remainder of two
 * doubles is exact, and so is the partial-remainder step for exponent gaps
 * below 64, which is every case the Windows host accepted. */
void void_fpu_remainder(uint32_t address, int nearest)
{
    int depth = X87_DEPTH(g_stp);
    if (depth < 2 || depth > 8 || (nearest != 0 && nearest != 1))
        void_lift_trap(address, "unsupported FPREM stack/control word");
    double x = g_st[0], y = g_st[1];
    uint16_t status = 0;
    if (isnan(y) || isnan(x)) {
        /* Quiet an SNaN, then keep the larger fraction. Equal fractions keep
         * the positive NaN. A single NaN operand is that value, quieted. */
        uint64_t xb, yb;
        memcpy(&xb, &x, sizeof xb);
        memcpy(&yb, &y, sizeof yb);
        int xn = (xb & 0x7ff0000000000000ull) == 0x7ff0000000000000ull && (xb & 0x000fffffffffffffull);
        int yn = (yb & 0x7ff0000000000000ull) == 0x7ff0000000000000ull && (yb & 0x000fffffffffffffull);
        uint64_t bits;
        if (xn && yn) {
            xb |= 0x0008000000000000ull;
            yb |= 0x0008000000000000ull;
            uint64_t fx = xb & 0x000fffffffffffffull, fy = yb & 0x000fffffffffffffull;
            if (fx != fy) bits = fx > fy ? xb : yb;
            else if ((xb ^ yb) & 0x8000000000000000ull) bits = (xb & 0x8000000000000000ull) ? yb : xb;
            else bits = xb;
        } else {
            bits = (xn ? xb : yb) | 0x0008000000000000ull;
        }
        memcpy(&g_st[0], &bits, sizeof bits);
        g_st_i64[0] = 0;
        void_fpu_cmp = (int)0x10000u;
        return;
    }
    if (isinf(x) || y == 0.0) {
        /* Masked invalid operation: the x87 "real indefinite" QNaN. */
        uint64_t indefinite = 0xFFF8000000000000ull;
        memcpy(&g_st[0], &indefinite, sizeof indefinite);
        g_st_i64[0] = 0;
        void_fpu_cmp = (int)0x10000u;
        return;
    }
    if (isinf(y) || x == 0.0) {
        g_st_i64[0] = 0;          /* x unchanged, quotient 0 */
        void_fpu_cmp = (int)0x10000u;
        return;
    }
    int ex, ey;
    frexp(x, &ex); frexp(y, &ey);
    if (ex - ey < 64) {
        /* fmod and remainder are exact in IEEE arithmetic. The quotient's
         * low three bits (C0 C3 C1 = Q2 Q1 Q0) come from the exact truncated
         * remainder modulo 8|y|: r8 - rt = q8 * y with q8 in 0..7, so the
         * rounded division is within an ulp of a small integer. */
        double rt = fmod(x, y);
        double r8 = fmod(x, 8.0 * y);
        if (isinf(8.0 * y)) r8 = x;   /* |y| near DBL_MAX: |q| < 8 already */
        uint32_t q = (uint32_t)nearbyint(fabs((r8 - rt) / y)) & 7u;
        double r = rt;
        if (nearest) {
            double rn = remainder(x, y);
            if (rn != rt) q = (q + 1u) & 7u;  /* quotient rounded away from zero */
            r = rn;
        }
        if (q & 1u) status |= 0x0200u;   /* C1 = Q0 */
        if (q & 2u) status |= 0x4000u;   /* C3 = Q1 */
        if (q & 4u) status |= 0x0100u;   /* C0 = Q2 */
        g_st[0] = r;
    } else {
        /* Partial reduction (C2 = 1): reduce by y * 2^(D - N), N in 32..63,
         * exactly; callers loop until C2 clears, and the remainder they reach
         * is the same exact fmod/remainder whichever N the hardware used. */
        int n = 32 + ((ex - ey) & 31);
        g_st[0] = fmod(x, ldexp(y, ex - ey - n));
        status |= 0x0400u;
    }
    g_st_i64[0] = 0;
    void_fpu_cmp = (int)(0x10000u | status);
}

/* Check the full environment image before any state or guest-memory write.
 * Reverse mapping also handles the ARM32 relocated image window. */
int void_lift32_span(uintptr_t memory, unsigned bytes, unsigned write, uint32_t pc)
{
    uint32_t guest;
    if (!void_fault_guest(memory, &guest) ||
        (uint64_t)guest+bytes > UINT64_C(0x100000000) ||
        (write ? !void_vm_writable(guest,bytes) : !void_vm_readable(guest,bytes)) ||
        ADDR(guest+bytes-1) != memory+bytes-1) {
        void_lift_trap(pc,"x87 environment requires a complete readable/writable image");
        return 0;
    }
    return 1;
}
