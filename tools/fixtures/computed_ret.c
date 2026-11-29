/* Freestanding Android runtime fixture, executed by check_computed_ret.py. */
#include "recomp_types.h"

recomp_machine_t g_m;
uint32_t g_icall_trace[ICALL_TRACE_SIZE], g_icall_from[ICALL_TRACE_SIZE];
uint32_t g_icall_trace_idx, g_icall_count;

void sub_00401000(void);

void void_lift_trap(uint32_t va, const char *why)
{
    (void)va;
    (void)why;
    __builtin_trap();
}

#ifdef FIXTURE_IMPORT_TAIL
static uint32_t import_return, import_calls;

/* Host implementation of the x86 HLE stand-ins. Return to C, not guest code. */
static void fake_import(void)
{
    if (++import_calls != 1 || MEM32(g_esp) != import_return ||
        g_icall_trace[ICALL_TRACE_SIZE - 1] != MEM32(0x00402000u))
        __builtin_trap();
    uint32_t flags = recomp_eflags(g_flag_k, g_flag_a, g_flag_b, g_flag_cf, 1);
    g_edx = (g_edx & 0xffff0000u) | (flags & 1u) | ((flags & 0x40u) << 2);
    g_eax = MEM32(g_esp + 4);
#ifndef FIXTURE_IMPORT_THUNK
    g_eax ^= MEM32(g_esp);
#endif
    g_flag_k = FK_CMP;
    g_flag_a = g_eax;
    g_flag_b = g_ecx;
    g_flag_cf = g_eax < g_ecx;
    g_esp += 8;
}
#endif

recomp_func_t void_resolve(uint32_t va)
{
#ifdef FIXTURE_IMPORT_TAIL
    /* Two runtime aliases of the same import, neither at the slot VA. */
    if (va == 0x70000000u || va == 0x70001000u)
        return fake_import;
#endif
    for (uint32_t i = 0; i < recomp_dispatch_count; ++i) {
        if (recomp_dispatch_table[i].address == va)
            return recomp_dispatch_table[i].func;
    }
    /* Also rejects accidental dispatch of the synthetic return marker. */
    __builtin_trap();
}

uint32_t run_fixture(uint32_t a, uint32_t c, uint32_t bp, uint32_t sp)
{
    g_eax = a;
    g_ecx = c;
    g_edx = g_ebx = g_esi = g_edi = 0xCAFEFFFFu;
    g_ebp = bp;
    g_esp = sp;
    g_flag_k = FK_NONE;
    g_dispatch_gen = 1;
    uint32_t last_dispatch = 0x00401080u;
#ifdef FIXTURE_IMPORT_TAIL
    import_return = last_dispatch;
    import_calls = 0;
#ifdef FIXTURE_IMPORT_THUNK
    if (MEM32(sp + 8)) {
        import_return = RECOMP_RETADDR;
        last_dispatch = MEM32(0x00402000u);
    }
#endif
#endif
    sub_00401000();
    /* Real return: dispatch CONT. Synthetic return: the import stays last. */
    if (g_icall_trace[ICALL_TRACE_SIZE - 1] != last_dispatch)
        __builtin_trap();
#ifdef FIXTURE_IMPORT_TAIL
    if (import_calls != 1)
        __builtin_trap();
#endif
    return recomp_eflags(g_flag_k, g_flag_a, g_flag_b, g_flag_cf, 1);
}
