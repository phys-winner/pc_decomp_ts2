/* Included by threads.c after the TLS exports. These CS CRT fast paths cache
 * only import identities. Thread data, slot indexes and locale fields are
 * read afresh on every call; cold/unrecognized paths retain the original. */
#include "edition_va.h"
#if defined(VOID_HAS_CASTAWAY) || defined(STORIES_KERNELS)
static int pie_ptd_enabled = 1, pie_fold_enabled = 1;
static unsigned pie_ptd_hits, pie_ptd_fallbacks, pie_fold_hits, pie_fold_fallbacks;

void s2_pie_ptd_enable(int enabled)
{
    pie_ptd_enabled = enabled != 0;
    void_log("[script] pie CRT thread data %s hits=%u fallbacks=%u",
             pie_ptd_enabled ? "on" : "off", pie_ptd_hits, pie_ptd_fallbacks);
}
void s2_pie_fold_enable(int enabled)
{
    pie_fold_enabled = enabled != 0;
    void_log("[script] pie CRT ASCII folding %s hits=%u fallbacks=%u",
             pie_fold_enabled ? "on" : "off", pie_fold_hits, pie_fold_fallbacks);
}

static void pie_crt_enter(uint32_t pc)
{
    g_cur_func = pc;
#ifdef S2_CRT_LIFT_TRACE
    g_enter_trace[g_enter_idx++ & (RECOMP_ENTER_SIZE - 1)] = pc;
#endif
}

static void pie_crt_icall(uint32_t pc)
{
#ifdef S2_CRT_LIFT_TRACE
    RECOMP_ICALL_RECORD(pc);
#else
    g_icall_trace[ICALL_TRACE_SIZE - 1] = pc;
    g_icall_from[ICALL_TRACE_SIZE - 1] = g_cur_func;
#endif
}

static int pie_crt_diagnostics(void)
{
    /* These environment options are fixed before the engine starts. Keep
     * the original dispatcher when its per-call instrumentation is wanted. */
    static int enabled = -1;
    if (enabled < 0) {
        const char *count = getenv("VOID_COUNT_THUNKS");
        enabled = (count && *count == '1') || getenv("VOID_TRACE_CALLS") != NULL;
    }
    return enabled || void_heaptrack_enabled;
}

void sub_00D069A6_lifted(void);
void sub_00D069A6(void)
{
    static struct { uint32_t get_error, get_tls, set_error, generation; int valid; } imports;
    uint32_t sp = g_esp;
    if (!pie_ptd_enabled || pie_crt_diagnostics() || sp < 16 ||
        !void_vm_writable(sp - 16, 20) || MEM32(sp) != RECOMP_RETADDR) goto original;
    uint32_t get_error = MEM32(EDITION_VA(0x011951A8u)), get_tls = MEM32(EDITION_VA(0x01458940u));
    uint32_t set_error = MEM32(EDITION_VA(0x011952DCu));
    if (get_error != imports.get_error || get_tls != imports.get_tls ||
        set_error != imports.set_error || g_dispatch_gen != imports.generation) {
        imports.get_error = get_error; imports.get_tls = get_tls; imports.set_error = set_error;
        imports.generation = g_dispatch_gen;
        imports.valid = recomp_lookup_import(get_error) == GetLastError_entry &&
                        recomp_lookup_import(get_tls) == TlsGetValue_entry &&
                        recomp_lookup_import(set_error) == SetLastError_entry;
    }
    if (!imports.valid) goto original;
    uint32_t index = MEM32(EDITION_VA(0x013FE020u));
    void_thread *thread = t_self;
    if (!thread || sp - 16 < thread->stack_lo || sp > thread->stack_hi - 4 ||
        index >= TLS_SLOTS || !thread->tls[index]) goto original;
    uint32_t result = thread->tls[index], error = thread->last_error;
    /* Original hot path: push EBX/ESI, GetLastError, TlsGetValue, TEST ESI,
     * SetLastError, pop ESI/EBX, RET. HLE exports preserve ECX/EDX/flags.
     * Reproduce even the popped argument/return words and both trace rings. */
    pie_crt_enter(EDITION_VA(0x00D069A6u));
    pie_crt_icall(get_error); pie_crt_icall(get_tls); pie_crt_icall(set_error);
    MEM32(sp - 4) = g_ebx; MEM32(sp - 8) = g_esi;
    MEM32(sp - 12) = error; MEM32(sp - 16) = RECOMP_RETADDR;
    MEM32(thread->tib + 0x34) = error;
    g_flag_k = FK_TEST; g_flag_a = result; g_flag_b = result; g_flag_cf = 0;
    g_eax = result; g_esp = sp + 4;
    ++pie_ptd_hits;
    return;
original:
    ++pie_ptd_fallbacks;
    sub_00D069A6_lifted();
}

void sub_00D00BFA_lifted(void);
void sub_00D00BFA(void)
{
    uint32_t sp = g_esp;
    if (!pie_fold_enabled || pie_crt_diagnostics() || sp < 20 ||
        !void_vm_writable(sp - 20, 32) || MEM32(sp) != RECOMP_RETADDR) goto original;
    uint32_t locale = MEM32(sp + 4), c = MEM32(sp + 8);
    if (!void_vm_readable(locale, 40) ||
        ((uint64_t)locale < (uint64_t)sp + 12 && (uint64_t)locale + 40 > sp - 20)) goto original;
    if (MEM32(locale + 0x14) && !(MEM32(locale + 0x24) && c <= 127)) goto original;
    /* The original ASCII branch uses signed CMP, including EOF/negative
     * inputs, and returns with that final CMP's flags and all scratch bytes. */
    pie_crt_enter(EDITION_VA(0x00D00BFAu));
    MEM32(sp - 4) = g_ebp; MEM32(sp - 8) = g_ecx; MEM32(sp - 12) = g_ebx;
    MEM32(sp - 16) = g_esi; MEM32(sp - 20) = g_edi;
    uint32_t bound = (int32_t)c < 65 ? 65 : 90;
    g_eax = (int32_t)c >= 65 && (int32_t)c <= 90 ? c + 32 : c;
    g_flag_k = FK_CMP; g_flag_a = c; g_flag_b = bound; g_flag_cf = c < bound;
    g_esp = sp + 4;
    ++pie_fold_hits;
    return;
original:
    ++pie_fold_fallbacks;
    sub_00D00BFA_lifted();
}
#endif
