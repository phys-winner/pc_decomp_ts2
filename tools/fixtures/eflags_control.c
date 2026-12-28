/* Run the production ARM register model on a Windows x64 test host. */
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <math.h>

static uint8_t memory[4096] __attribute__((aligned(16)));
#define VOID_GUEST_BASE ((uintptr_t)memory - 0x20000u)
#define RECOMP_GENERATED_CODE
#define RECOMP_LOCAL_REGS
#define __aarch64__ 1
#include "recomp_types.h"
#undef __aarch64__
#include "host.h"
#include "guest_jmp.h"

VOID_HIDDEN recomp_machine_t g_m;
VOID_HIDDEN x87_window_t g_x87;
VOID_HIDDEN int g_fp_bias;
VOID_HIDDEN uint16_t g_fpu_sw, g_fpu_tw = 0xFFFF;
VOID_HIDDEN unsigned g_fpu_top_bias;
VOID_HIDDEN uint64_t g_mm[8];
VOID_HIDDEN recomp_ehframe_t *g_eh_frames;
VOID_HIDDEN uint32_t g_eh_obj, g_eh_info;
void void_log(const char *fmt, ...) { (void)fmt; }
void void_lift_trap(uint32_t pc, const char *why) { (void)pc; (void)why; abort(); }
_Noreturn void void_fatal(const char *fmt, ...) { (void)fmt; abort(); }
int void_vm_writable(uint32_t addr, uint32_t n) { return addr == 0x20100u && n == 0x40u; }

#include "host_boundary.inc"
#include "blocks.inc"

static int df;
static void callback(void)
{
    int callback_df = 1;
    if (CALLBACK_BLOCK(&callback_df) != RECOMP_RETADDR) abort();
}
recomp_func_t void_resolve(uint32_t va)
{
    if (va != CALLBACK_PC) abort();
    return callback;
}

#define EXPORT __declspec(dllexport)
static void_regs snapshots[2];
EXPORT void reset(void)
{
    memset(memory, 0, sizeof memory);
    memset(&g_m, 0, sizeof g_m);
    memset(&g_x87, 0, sizeof g_x87);
    g_stp = g_stbuf + X87_CENTRE;
    g_fp_bias = 0;
    g_esp = 0x20800;
    df = 1;
}
EXPORT uint32_t step(unsigned index, uint32_t state[9])
{
    uint32_t pc = blocks[index](&df);
    state[0] = g_eax; state[1] = g_ecx; state[2] = g_edx; state[3] = g_ebx;
    state[4] = g_esp; state[5] = g_ebp; state[6] = g_esi; state[7] = g_edi;
    state[8] = recomp_eflags(g_flag_k, g_flag_a, g_flag_b, g_flag_cf, df);
    return pc;
}
EXPORT void call_guest(unsigned save)
{
    void_regs saved;
    if (save) void_regs_save(&saved);
    void_call_guest(CALLBACK_PC, 0, NULL, 1);
    if (save) void_regs_load(&saved);
}
EXPORT void nonlocal_jump(void)
{
    /* Use a synthetic CRT buffer with no saved flags. The real bridge must
     * resume with live AC/ID, not the state at setjmp. */
    guest_jmp_frame frame;
    uint32_t env = 0x20100u;
    MEM32(env) = g_ebp; MEM32(env+4) = g_ebx;
    MEM32(env+8) = g_edi; MEM32(env+12) = g_esi;
    MEM32(env+0x10) = g_esp - 4;
    void_guest_jmp_enter(&frame, env, 0x10000u, g_esp);
    if (!setjmp(frame.host)) {
        void_call_guest(CALLBACK_PC, 0, NULL, 1);
        g_edx = env;
        void_guest_jmp_try_resume();
        abort();
    }
    void_guest_jmp_leave(&frame);
}
EXPORT void snapshot(unsigned slot, unsigned save)
{
    if (save) void_regs_save(&snapshots[slot]);
    else void_regs_load(&snapshots[slot]);
}
EXPORT void seed_arithmetic_word(void)
{
    /* Deliberately not an EFLAGS restore: tuple high bits aren't authoritative. */
    g_flag_k = FK_EFLAGS;
    g_flag_a = 0x240000u;
    g_flag_b = g_flag_cf = 0;
}
