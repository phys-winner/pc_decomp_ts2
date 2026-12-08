/* QA-only input-to-present timestamps. No clock or logging work when off. */
#ifndef SIMS2_PIE_TIMING_H
#define SIMS2_PIE_TIMING_H
#include <stdatomic.h>
#include <stdint.h>
extern _Atomic int s2_pie_timing_enabled;
void s2_pie_timing_begin(void);
void s2_pie_timing_stage(const char *stage, uint32_t token);
#define S2_PIE_TIMING(stage, token) do { \
    if (atomic_load_explicit(&s2_pie_timing_enabled, memory_order_relaxed)) \
        s2_pie_timing_stage((stage), (token)); \
} while (0)
#endif
