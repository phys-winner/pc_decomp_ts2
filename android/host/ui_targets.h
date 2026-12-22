#ifndef S2_UI_TARGETS_H
#define S2_UI_TARGETS_H
#include <stdint.h>
typedef struct {
    uint32_t manager,root,start;
    unsigned flags;
    double factor;
    int width,height;
    void *scope;
    int (*current)(void *);
    int (*eligible)(uint32_t,void *);
    uint32_t (*pick)(int,int,void *);
    int (*equivalent)(uint32_t,uint32_t,int,int,void *);
} s2_ui_target_access;
uint32_t s2_ui_target_find(const s2_ui_target_access *,int *x,int *y,int side,int exact);
#endif
