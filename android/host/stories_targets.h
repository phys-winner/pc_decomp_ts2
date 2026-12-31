#ifndef S2_STORIES_TARGETS_H
#define S2_STORIES_TARGETS_H
#include <stdint.h>
#include "sims2_settings.h"
#include "stories_tools.h"
typedef struct {
    uint32_t code_end,image_end,kind_get,id_get,name_get,string_ctor,string_dtor,string_vt;
    uint32_t actor_get,app_get,ray,ground,live_click,live_id,hand_click,hand_id,sledge_vt,sledge_id;
    uint16_t node_slot,name_slot,primary_slot;
    unsigned tool_ray;
} s2_target_binding;
typedef struct {
    const s2_target_binding *binding;
    const s2_tool_binding *tools;
    uint32_t root,scene,tool,slot;
    unsigned context;
    double factor;
    int width,height,coarse;
    void *scope;
    int (*current)(void *);
    uint32_t (*pick)(void *,int,int);
    uint64_t scan_until; /* soft ray deadline; current() remains the hard owner/expiry fence */
} s2_target_access;
const s2_target_binding *s2_targets_binding(void);
int s2_targets_scan(const s2_target_access *,int,int,int,uint64_t,s2_world_targets *);
#endif
