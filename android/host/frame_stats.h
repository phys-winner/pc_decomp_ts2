#ifndef S2_FRAME_STATS_H
#define S2_FRAME_STATS_H
#include <stdint.h>
#define S2_FRAME_TIMES 304u
void s2_frame_stats_present(void);
uint64_t s2_frame_stats_read(uint32_t *values,unsigned count);
void s2_frame_stats_gpu_set(const char *renderer,const char *version);
void s2_frame_stats_gpu_get(char text[300]);
#endif
