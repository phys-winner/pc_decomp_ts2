#ifndef S2_PIE_HIT_H
#define S2_PIE_HIT_H
#include <stdint.h>
int s2_pie_direct(uint32_t pie,uint32_t id,int logical_x,int logical_y);
int s2_pie_hits(uint32_t pie,double factor,int x,int y);
uint32_t s2_pie_label(uint32_t row,unsigned flags);
void s2_pie_center(uint32_t window,double factor,int *x,int *y);
int s2_pie_pick(uint32_t pie,uint32_t manager,double factor,int *x,int *y,int side);
uint32_t s2_pie_open(uint32_t,uint32_t,uint32_t,uint32_t,uint32_t,unsigned);
int s2_pie_outside(uint32_t,uint32_t,double,int,int,int *,int *,int (*)(uint32_t,uint32_t,int,int,void *),void *);
#endif
