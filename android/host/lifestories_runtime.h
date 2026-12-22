/* LS computed RETs may enter a Win32 thunk through PUSH [IAT]; RET.
 * Such a host thunk consumes its guest return frame but returns to C. Resume
 * that original guest continuation explicitly, just as JMP [IAT] lowering
 * does. Included only by the isolated LS module compiler. */
#ifndef LIFESTORIES_RUNTIME_H
#define LIFESTORIES_RUNTIME_H
#include "recomp_types.h"
#ifdef VOID_LIFESTORIES
void lifestories_ret_jump(uint32_t target);
void lifestories_raw_tail(uint32_t target);
/* Known IAT lowering already saves and resumes its guest return explicitly. */
#define LIFESTORIES_ITAIL_RAW(target) do { \
    uint32_t _ps_raw_target = (uint32_t)(target); \
    RECOMP_FLAGS_OUT(); RECOMP_REGS_OUT(); \
    lifestories_raw_tail(_ps_raw_target); RECOMP_REGS_IN(); \
} while (0)
#undef RECOMP_ITAIL
#define RECOMP_ITAIL(target) do { \
    uint32_t _ps_tail_target = (uint32_t)(target); \
    RECOMP_FLAGS_OUT(); RECOMP_REGS_OUT(); \
    lifestories_ret_jump(_ps_tail_target); RECOMP_REGS_IN(); \
} while (0)
#undef RECOMP_RET_JUMP
#define RECOMP_RET_JUMP(target) do { \
    uint32_t _ps_target = (uint32_t)(target); \
    RECOMP_FLAGS_OUT(); RECOMP_REGS_OUT(); \
    lifestories_ret_jump(_ps_target); RECOMP_REGS_IN(); \
} while (0)
#endif
#endif
