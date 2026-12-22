VOID_HIDDEN x87_window_t g_x87;
VOID_HIDDEN int g_fp_bias;
uint16_t g_fpu_sw, g_fpu_tw=0xffff;
unsigned g_fpu_top_bias;
VOID_HIDDEN recomp_machine_t g_m = {
    .m_fpu_cw = 0x027F, .m_mxcsr = 0x1F80, .m_fpu_cmp = 1, .m_dispatch_gen = 1, .m_stp = g_x87.v + X87_CENTRE,
};
VOID_HIDDEN uint16_t g_seg_cs, g_seg_ds, g_seg_es, g_seg_fs, g_seg_gs, g_seg_ss;
VOID_HIDDEN uint64_t g_mm[8];
VOID_HIDDEN uint32_t g_gs_base, g_es_base;
VOID_HIDDEN ptrdiff_t g_mem_base = (ptrdiff_t)VOID_GUEST_BASE;
VOID_HIDDEN uint32_t g_icall_trace[ICALL_TRACE_SIZE], g_icall_from[ICALL_TRACE_SIZE];
VOID_HIDDEN uint32_t g_icall_trace_idx, g_icall_count;
VOID_HIDDEN void (*recomp_yield_hook)(void);
#define VOID_ENTER_RING 1024
VOID_HIDDEN uint32_t g_enter_trace[VOID_ENTER_RING];
VOID_HIDDEN uint32_t g_enter_idx;

