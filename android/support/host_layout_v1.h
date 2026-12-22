/* ABI constants verified against recomp_machine_t by the root's static asserts. */
#ifndef S2_HOST_LAYOUT_V1_H
#define S2_HOST_LAYOUT_V1_H
#include <stdint.h>
#if UINTPTR_MAX == UINT64_MAX
#define S2_HOST_MACHINE_BYTES 240u
#define S2_HOST_STP_OFFSET 80u
#define S2_HOST_XMM_OFFSET 96u
#define S2_HOST_AC_ID_OFFSET 224u
#elif UINTPTR_MAX == UINT32_MAX
#define S2_HOST_MACHINE_BYTES 224u
#define S2_HOST_STP_OFFSET 76u
#define S2_HOST_XMM_OFFSET 80u
#define S2_HOST_AC_ID_OFFSET 208u
#else
#error Unsupported host pointer width
#endif
#define S2_HOST_X87_BYTES 1024u
#define S2_HOST_MACHINE_FIELDS 23u
#define S2_HOST_LAYOUT_ID (UINT64_C(0x5332484f53540001) ^ ((uint64_t)S2_HOST_MACHINE_BYTES << 16) ^ ((uint64_t)sizeof(void *) << 8))
#define S2_HOST_MACHINE_LAYOUT(X) \
 X(m_eax,0) X(m_ecx,4) X(m_edx,8) X(m_esp,12) \
 X(m_ebx,16) X(m_esi,20) X(m_edi,24) X(m_ebp,28) \
 X(m_flag_k,32) X(m_flag_a,36) X(m_flag_b,40) X(m_flag_cf,44) \
 X(m_cur_func,48) X(m_backedges,52) X(m_dispatch_gen,56) X(m_fs_base,60) \
 X(m_fpu_cmp,64) X(m_mxcsr,68) X(m_fpu_cw,72) X(m_pad16,74) \
 X(m_stp,S2_HOST_STP_OFFSET) X(m_xmm,S2_HOST_XMM_OFFSET) X(m_flag_ac_id,S2_HOST_AC_ID_OFFSET)
#endif
