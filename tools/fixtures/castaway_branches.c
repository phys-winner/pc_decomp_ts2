/* Load the host CRT headers before selecting the ARM64 runtime model. */
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <math.h>

#define RECOMP_GENERATED_CODE
#define RECOMP_LOCAL_REGS
#define __aarch64__ 1
#include "recomp_types.h"
#undef __aarch64__

VOID_HIDDEN recomp_machine_t g_m;
#include "blocks.inc"

__declspec(dllexport) uint32_t run(unsigned index, uint32_t state[9])
{
    g_eax = state[0];
    g_ecx = state[1];
    g_edx = state[2];
    g_ebx = state[3];
    g_esp = state[4];
    g_ebp = state[5];
    g_esi = state[6];
    g_edi = state[7];
    g_flag_k = FK_EFLAGS;
    g_flag_a = state[8];
    recomp_restore_ac_id(state[8]);
    g_flag_b = 0;
    g_flag_cf = state[8] & 1u;
    int df = (state[8] & 0x400u) ? -1 : 1;

    uint32_t next = blocks[index](&df);

    state[0] = g_eax;
    state[1] = g_ecx;
    state[2] = g_edx;
    state[3] = g_ebx;
    state[4] = g_esp;
    state[5] = g_ebp;
    state[6] = g_esi;
    state[7] = g_edi;
    state[8] = recomp_eflags(g_flag_k, g_flag_a, g_flag_b, g_flag_cf, df);
    return next;
}
