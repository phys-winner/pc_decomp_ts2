#ifndef S2_STORIES_PREVIEW_H
#define S2_STORIES_PREVIEW_H
#include <stdint.h>
void s2_preview_hooks_init(void);
void s2_preview_publish(uint32_t tool,uint32_t hand,uint32_t object);
void s2_preview_approve(uint32_t object);
void s2_preview_reset(void);
int s2_preview_frozen_state(unsigned state,uint32_t object,uint32_t approved);
#endif
