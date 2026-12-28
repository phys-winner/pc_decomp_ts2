#ifndef S2_STORIES_SWIPE_H
#define S2_STORIES_SWIPE_H
#include <stdint.h>
/* Swipes over the game clock and the vertical tab strips. Points are UI units. */
unsigned s2_swipe_kind(uint32_t hit,uint32_t manager,uint32_t root,int x,int y);
/* The tab of a strip (not of the clock) whose rectangle holds the point, also under an overlay of the same panel. */
uint32_t s2_swipe_tab(uint32_t hit,uint32_t manager,uint32_t root,int x,int y);
/* 0: no strip here, 1: click *tx,*ty, 2: already at the last button of that direction. */
int s2_swipe_step(uint32_t hit,uint32_t manager,uint32_t root,int x,int y,int amount,unsigned context,int *tx,int *ty);
void s2_swipe_pump(unsigned context);
int64_t s2_swipe_feedback(void);
#endif
