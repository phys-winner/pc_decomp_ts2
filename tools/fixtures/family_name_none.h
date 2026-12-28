#ifndef FAMILY_NAME_NONE_H
#define FAMILY_NAME_NONE_H
#include "../../android/host/family_name.h"
/* The household rename (family_name.c) is outside this check: no name under any point. */
int s2_family_name_hit(uint32_t m,uint32_t r,int x,int y){(void)m;(void)r;(void)x;(void)y;return 0;}
int s2_family_name_read(uint32_t m,uint32_t r,int x,int y,uint8_t *v,unsigned *n){(void)m;(void)r;(void)x;(void)y;(void)v;(void)n;return 0;}
int s2_family_name_active(void){return 0;}
unsigned s2_family_name_write(uint32_t m,uint32_t r,const uint8_t *v,unsigned n){(void)m;(void)r;(void)v;(void)n;return 0;}
#endif
