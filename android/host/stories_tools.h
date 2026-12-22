#ifndef S2_STORIES_TOOLS_H
#define S2_STORIES_TOOLS_H
#include <stdint.h>
struct s2_control_binding;
typedef struct {
    uint32_t router_vt,router_get,hand_vt,object_vt,live_vt,can_pick,held_get,cost_get;
    uint32_t mode_vt[12];
    uint16_t selector_flag,owner_router,hand_state,hand_object,selection_primary,selection_alternate;
} s2_tool_binding;
typedef struct {
    uint32_t owner,mode_object,mode,scene,router,slot,tool,selection,object;
    unsigned context,kind;
} s2_tool_scope;
int s2_tools_selection(const s2_tool_binding *,uint32_t,uint32_t *,uint32_t *);
int s2_tools_snapshot(const struct s2_control_binding *,uint32_t,s2_tool_scope *);
int s2_tools_same(const struct s2_control_binding *,const s2_tool_scope *);
unsigned s2_build_tool_kind(uint32_t);
int s2_tools_cost(const s2_tool_binding *,uint32_t);
const s2_tool_binding *s2_tools_binding(void);
#endif
