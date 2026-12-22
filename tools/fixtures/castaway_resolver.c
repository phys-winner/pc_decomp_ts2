/* Host-only regression harness; Python supplies the original PE and oracle. */
#include <assert.h>
#include <stdarg.h>
#include <setjmp.h>

static uintptr_t arena;
#define VOID_GUEST_BASE arena
#define VOID_HAS_CASTAWAY
#define RECOMP_GENERATED_CODE
#define RECOMP_LOCAL_REGS
#define __aarch64__ 1
#include "recomp_types.h"
#undef __aarch64__
/* The original fixture loop uses five blocks per native call. */
#define CASTAWAY_BLOCK_BUDGET 250010u
#include "../../android/host/castaway_resolver.c"

VOID_HIDDEN x87_window_t g_x87;
VOID_HIDDEN int g_fp_bias;
VOID_HIDDEN uint16_t g_fpu_sw, g_fpu_tw = 0xffff;
VOID_HIDDEN unsigned g_fpu_top_bias;
VOID_HIDDEN recomp_machine_t g_m = {
    .m_fpu_cw = 0x027F, .m_mxcsr = 0x1F80, .m_fpu_cmp = 1, .m_dispatch_gen = 1,
    .m_stp = g_x87.v + X87_CENTRE,
};
uint16_t g_seg_cs, g_seg_ds, g_seg_es, g_seg_fs, g_seg_gs, g_seg_ss;
uint64_t g_mm[8];
uint32_t g_gs_base, g_es_base;
VOID_HIDDEN void (*recomp_yield_hook)(void);
uint32_t g_icall_trace[ICALL_TRACE_SIZE], g_icall_from[ICALL_TRACE_SIZE];
const recomp_dispatch_entry_t recomp_dispatch_table[1];
const uint32_t recomp_dispatch_count = 0;
static uint32_t stopped;
static int budget_trap;
static jmp_buf trap;
static unsigned loop_calls;
static uintptr_t stack_min, stack_max;

void void_guest_jmp_reset(void) {}
#include "eh_state.inc"

/* Production warns once per PC when a run exceeds the block budget and then
 * continues (legal long runs must not be killed). The fixture records that
 * warning and ends the run at the warned PC: a bounded observation of an
 * otherwise endless self-loop, reported by run() as result 2. */
static unsigned budget_warnings;
static uint32_t budget_warn_pc;

void void_log(const char *fmt, ...)
{
    if (!strstr(fmt, "exceeded %u blocks")) return;
    va_list ap;
    va_start(ap, fmt);
    (void)va_arg(ap, unsigned);
    budget_warn_pc = va_arg(ap, uint32_t);
    va_end(ap);
    ++budget_warnings;
    stopped = budget_warn_pc;
    budget_trap = 1;
    /* Leave castaway_warn_budget's critical section before unwinding. */
    pthread_mutex_unlock(&castaway_budget_warning_lock);
    void_eh_reset_thread();
    longjmp(trap, 1);
}
_Noreturn void void_fatal(const char *fmt, ...) { (void)fmt; abort(); }
int void_vm_readable(uint32_t va, uint32_t size) { return va >= 0x2E0000u && va <= 0x300000u - size; }
void void_lift_trap(uint32_t va, const char *why)
{
    stopped = va;
    budget_trap = strstr(why, "block budget") != NULL;
    void_eh_reset_thread();
    longjmp(trap, 1);
}

#include "core_dispatch.inc"
#include "cpuid.inc"

#define ROUTER_RET 0x01D9DC14u
#define ROUTER_RET4 0x01DAF0F3u
#define LOOP_CONT 0x01DAFC54u
#define RESET_THUNK 0x00401251u
#define SUPPORT_VA 0x10001000u

static void constructor_stop(void) { stopped = 0x004586ADu; }

/* Same register sync and EH_LEAVE order as a lifted computed RET. */
static void native_ret4(recomp_ehframe_t *_frame)
{
    uint32_t _cf, _flag_k, _flag_a, _flag_b;
    RECOMP_REGS_LOCALS
    RECOMP_FLAGS_IN();
    uint32_t rt = MEM32(l_esp);
    l_esp += 8;
    if (rt != RECOMP_RETADDR) RECOMP_RET_JUMP(rt);
    if (_frame) recomp_eh_pop(_frame);
    RECOMP_REGS_OUT();
}

static void test_native(void)
{
    uint32_t sp = g_esp;
    uint32_t ret_pc = MEM32(sp);
    assert(ret_pc == ROUTER_RET4);
    /* Same PC as the real continuation, but a genuine, lower-ESP callback. */
    g_esp -= 16;
    PUSH32(g_esp, 0x01234567u);
    PUSH32(g_esp, RECOMP_RETADDR);
    void_resolve(ret_pc)();
    assert(g_esp == sp - 16);
    g_esp = sp;
    g_ecx = ret_pc;
    native_ret4(NULL);
}

static void test_native_continuation(void)
{
    g_ecx = MEM32(g_esp);
    native_ret4(NULL);
}

static void loop_native_body(int interior)
{
    recomp_ehframe_t _ehf;
    assert(g_eh_frames == NULL); /* previous RET must already have done EH_LEAVE */
    _ehf.entry_esp = g_esp;
    recomp_eh_push(&_ehf);
    uintptr_t here = (uintptr_t)&_ehf;
    if (here < stack_min) stack_min = here;
    if (here > stack_max) stack_max = here;
    assert(stack_max - stack_min <= 4096); /* fail before host stack exhaustion */
    ++loop_calls;
    assert(MEM32(g_esp) == LOOP_CONT && MEM32(g_esp + 4) == g_edi);
    if (interior) {
        uint32_t caller_sp = g_esp;
        /* The assembler callee returns first to a real CPS RET4 epilogue.
         * That epilogue must finish this C frame before resuming LOOP_CONT. */
        PUSH32(g_esp, ROUTER_RET4);
        g_esp += 4;
        void_castaway_enter_static(ROUTER_RET4);
        assert(g_esp == caller_sp + 8);
        recomp_eh_pop(&_ehf);
    } else native_ret4(&_ehf);
}

static void loop_native(void) { loop_native_body(0); }
static void loop_native_interior(void) { loop_native_body(1); }

static void reset_inner(void)
{
    void_eh_reset_thread();
    native_ret4(NULL);
}

static void reset_outer(void)
{
    uint32_t sp = g_esp;
    PUSH32(g_esp, 0x12345678u);
    PUSH32(g_esp, RECOMP_RETADDR);
    PUSH32(g_esp, 0x23456789u);
    PUSH32(g_esp, ROUTER_RET4);
    void_resolve(RESET_THUNK)();
    assert(g_esp == sp && !active_call);
    native_ret4(NULL);
}

static void native_other_return(void)
{
    /* The original pending PC must not run unless the wrapper saw it. */
    g_esp += 8;
    void_resolve(ROUTER_RET)();
}

static void native_trap(void) { void_unresolved_target(0x0BAD0000u); }

static void test_hle(void)
{
    g_eax = MEM32(g_esp + 4);
    if (!g_eax) return;  /* fixture's deliberately broken stack cleanup */
    /* A nested callback gets its own router invocation and consumes its marker. */
    uint32_t sp = g_esp;
    uint32_t ret_pc = MEM32(sp);
    if (ret_pc == ROUTER_RET4) PUSH32(g_esp, 0x12345678u);
    PUSH32(g_esp, RECOMP_RETADDR);
    /* The callback may legitimately share the outer PC at a lower ESP. It
     * must run there, then run again for the separate outer HLE return. */
    void_resolve(ret_pc == ROUTER_RET4 ? ret_pc : ROUTER_RET)();
    assert(g_esp == sp && MEM32(sp) == ret_pc);
    g_esp += 8;   /* stdcall, one argument */
}

static void test_support(void)
{
    g_eax = MEM32(g_esp + 4);
    if (g_eax) g_esp += 8;
}

/* Model the C-return contract at the actual native SND override addresses.
 * Driver behavior and its exact argument counts have separate audio tests. */
#define DEFINE_AUDIO_C_RETURN(va) void sub_##va(void) { test_support(); }
CASTAWAY_C_RETURN_OVERRIDES(DEFINE_AUDIO_C_RETURN)
#undef DEFINE_AUDIO_C_RETURN

__declspec(dllexport) uint32_t init(void)
{
    void_dispatch_image(CASTAWAY_IMAGE_LO, CASTAWAY_IMAGE_HI);
    void_dispatch_add(0x004586ADu, constructor_stop);
    void_dispatch_add(0x00401000u, test_native);
    void_dispatch_add(0x00401010u, loop_native);
    void_dispatch_add(0x00401020u, reset_outer);
    void_dispatch_add(0x00401030u, reset_inner);
    void_dispatch_add(0x00401040u, native_other_return);
    void_dispatch_add(0x00401050u, native_trap);
    void_dispatch_add(0x00401060u, test_native_continuation);
    void_dispatch_add(0x00401070u, loop_native_interior);
    void_dispatch_add(0x01D4E001u, test_native); /* must NOT be used on a router miss */
    void_dispatch_image(SUPPORT_VA, SUPPORT_VA + 0x1000u);
    void_dispatch_add(SUPPORT_VA, test_support);
#define REGISTER_AUDIO_C_RETURN(va) void_dispatch_add(0x##va##u, sub_##va);
    CASTAWAY_C_RETURN_OVERRIDES(REGISTER_AUDIO_C_RETURN)
#undef REGISTER_AUDIO_C_RETURN
    return void_thunk(test_hle, "test_hle");
}

__declspec(dllexport) void shadow_protection(void)
{
    /* A generated speculative body cannot take priority over verified CPS. */
    void_dispatch_add(ROUTER_RET, native_trap);
    void_dispatch_add(ROUTER_RET4, native_trap);
}

__declspec(dllexport) unsigned loop_stats(uint32_t *span)
{
    *span = loop_calls ? (uint32_t)(stack_max - stack_min) : 0;
    return loop_calls;
}

__declspec(dllexport) unsigned budget_stats(uint32_t *pc)
{
    *pc = budget_warn_pc;
    return budget_warnings;
}

__declspec(dllexport) int entry_cache_test(void)
{
    /* Check every function pointer, not just representative entries. */
    size_t count = sizeof entries / sizeof entries[0];
    for (size_t i = 0; i < count; ++i) {
        recomp_func_t fn = void_castaway_resolve(entries[i].pc);
        if (fn != entries[i].entry) return 0;
        for (size_t j = 0; j < i; ++j)
            if (fn == entries[j].entry) return 0;
    }
    recomp_func_t saved[2];
    const uint32_t targets[] = {0x01D9DC14u, 0x01DAF0F3u}; /* RET / RET 4 */
    uint32_t initial_sp = g_esp;
    for (size_t i = 0; i < 3; ++i) {
        uint32_t va = targets[i & 1];
        RECOMP_RESOLVE_CACHED(va, saved[i & 1]);
    }
    saved[0]();
    if (g_esp != initial_sp + 4) return 0;
    saved[1]();
    return g_esp == initial_sp + 12;
}

__declspec(dllexport) void setup(void *mem, const uint32_t *r, uint32_t flags)
{
    arena = (uintptr_t)mem;
    g_eax = r[0]; g_ecx = r[1]; g_edx = r[2]; g_ebx = r[3];
    g_esp = r[4]; g_ebp = r[5]; g_esi = r[6]; g_edi = r[7];
    g_flag_k = FK_EFLAGS; g_flag_a = flags; g_flag_b = 0; g_flag_cf = flags & 1u;
#ifdef recomp_restore_ac_id
    recomp_restore_ac_id(flags);
#endif
}

__declspec(dllexport) void snapshot(uint32_t *r)
{
    r[0] = g_eax; r[1] = g_ecx; r[2] = g_edx; r[3] = g_ebx;
    r[4] = g_esp; r[5] = g_ebp; r[6] = g_esi; r[7] = g_edi;
    r[8] = recomp_eflags(g_flag_k, g_flag_a, g_flag_b, g_flag_cf, 1);
}

__declspec(dllexport) uint32_t run(uint32_t pc, int castaway, int *result)
{
    if (_putenv(castaway ? "PORT_DISTRIBUTION=castaway" : "PORT_DISTRIBUTION=legacy")) abort();
    stopped = 0; budget_trap = 0;
    loop_calls = 0; stack_min = UINTPTR_MAX; stack_max = 0;
    if (!setjmp(trap)) {
        void_resolve(pc)();
        *result = 0;
    } else {
        *result = budget_trap ? 2 : 1;
    }
    assert(!active_call && !g_eh_frames);
    return stopped;
}
