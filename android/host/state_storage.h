#ifndef S2_ROOT_STATE_STORAGE_H
#define S2_ROOT_STATE_STORAGE_H
#include <stdint.h>
#define VOID_ENTER_RING 1024
#ifdef __cplusplus
extern "C" {
#endif
/* Core diagnostics reads these even when RECOMP_TRACE is disabled. */
extern __attribute__((visibility("hidden"))) uint32_t g_enter_trace[VOID_ENTER_RING];
extern __attribute__((visibility("hidden"))) uint32_t g_enter_idx;
__attribute__((visibility("hidden"))) void void_host_support_bind(void);
__attribute__((visibility("hidden"))) void *void_thread_current_opaque(void);
#ifdef __cplusplus
}
#endif
#endif
