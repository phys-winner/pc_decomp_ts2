/* Ordinary Win32 ABI continuation handling; no guest-address overrides. */
#ifdef VOID_PETSTORIES
#include "host.h"
void petstories_raw_tail(uint32_t target)
{
    if(target==RECOMP_RETADDR) return;
    RECOMP_ICALL_RECORD(target);
    g_icall_trace[ICALL_TRACE_SIZE-1]=target;
    g_icall_from[ICALL_TRACE_SIZE-1]=g_cur_func;
    void_resolve(target)();
}
void petstories_ret_jump(uint32_t target);
static __attribute__((noinline)) void petstories_host_jump(uint32_t target)
{
    int host = void_thunk_name(target) != NULL;
    uint32_t continuation = host ? MEM32(g_esp) : RECOMP_RETADDR;
    void_resolve(target)();
    if (host && continuation != RECOMP_RETADDR)
        petstories_ret_jump(continuation);
}
void petstories_ret_jump(uint32_t target)
{
    if (target == RECOMP_RETADDR) return;
    RECOMP_ICALL_RECORD(target);
    /* PS chunks use the non-TRACE last slot, while the host records a ring. */
    g_icall_trace[ICALL_TRACE_SIZE-1]=target;
    g_icall_from[ICALL_TRACE_SIZE-1]=g_cur_func;
    /* Lifted code follows its own return address, so this is a plain jump that
     * leaves no host frame behind. Only a host thunk returns to C. */
    if (__builtin_expect(target >= GUEST_THUNK_BASE, 0)) petstories_host_jump(target);
    else void_resolve(target)();
}
#endif
