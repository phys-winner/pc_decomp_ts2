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
/* 7, the kind of a lot held over the town, while the town's decoration tool holds a decoration that turns;
 * else 0: nothing held, or a bridge or road, which the game keeps at its angle. */
unsigned s2_decoration_tool_kind(uint32_t tool);
/* Game thread, once per pump: a placed decoration that was picked up turns from its own angle and, when it was only turned,
 * stays in its place when it is put down. */
void s2_decoration_hold(uint32_t tool);
/* Only the revision and the low two state bits reach the UI. */
enum { S2_DECO_HAND=1, S2_DECO_NEW, S2_DECO_PICKED };
typedef struct { uint32_t tool, object, record; unsigned state; } s2_decoration;
s2_decoration s2_decoration_read(uint32_t tool);
int s2_decoration_delete(s2_decoration expected,int x,int y);
void s2_decoration_publish(uint32_t tool);
unsigned s2_decoration_token(void);
unsigned s2_decoration_remove(unsigned token,int x,int y,uint64_t size,unsigned epoch,unsigned probe);
int s2_decoration_result(unsigned serial);
void s2_decoration_pump(const struct s2_control_binding *);     /* Castaway: finds the tool itself */
/* What the original Ctrl and Shift do with a build tool, for the labels of the port's two buttons (BuildButtons.java).
 * Ctrl removes with every tool but the last two groups. Shift: whole room, whole room, rectangle, deck on the upper
 * level, the opposite direction. */
enum { S2_BUILD_REMOVE, S2_BUILD_FLOOR, S2_BUILD_WALLPAPER, S2_BUILD_WALL, S2_BUILD_DECK, S2_BUILD_SCULPT, S2_BUILD_PLAIN };
unsigned s2_build_tool_mode(uint32_t);          /* Stories tools; Legacy names its own (touch_build_mode) */
void s2_build_mode_publish(unsigned mode);
void s2_build_tool_publish(unsigned mode,uint32_t tool,uint32_t vt);
/* Any thread. Low byte: mode; bits 8..16: left screen edge width in game pixels; bits 17..31: stable tool identity.
 * The width is the space that the game's own Lot
 * Information button takes in Build mode (UI script A99D8A11/ABBA7500, the same in all four games). */
unsigned s2_build_mode_shown(void);
int s2_tools_cost(const s2_tool_binding *,uint32_t);
const s2_tool_binding *s2_tools_binding(void);
#endif
