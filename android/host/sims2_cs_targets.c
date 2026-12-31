/* CS adapter for the shared Android area chooser. All guest work stays on
 * the original input owner; producers only enqueue immutable snapshots. */
#include "host.h"
#include "sims2_pie_timing.h"
#ifdef VOID_HAS_CASTAWAY
#include "input.h"
#include "sims2_settings.h"
#include "stories_tools.h"
#include "stories_fill.h"
#include "stories_targets.h"
#include "stories_preview.h"
#include "sims2_cs_drag.h"
#include <stdatomic.h>
#include <stdlib.h>
#include <time.h>

enum { TARGET_COMMAND = 9 };
enum { TARGET_IDLE, TARGET_QUEUED, TARGET_STARTED, TARGET_DONE };
static pthread_mutex_t target_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t target_ready = PTHREAD_COND_INITIALIZER;
static struct {
    struct cs_packet_world world;
    unsigned serial, state, epoch;
    int x, y, radius, success;
    uint64_t key, expires;
    s2_world_targets result;
} target_request;
static atomic_int target_cancel;
static unsigned target_logs;
/* Query results still cross Java's original epoch/size/context checks. Keep
 * this owner fence available briefly so its already validated point marker
 * reaches the next message read, before an unrelated scene frame starts.
 * No guest action runs here, and timeout retains the original scheduling. */
static atomic_int pie_handoff_enabled = 1;
static unsigned pie_handoff_waiting, pie_handoff_ready, pie_handoff_epoch;
static unsigned pie_handoff_hits, pie_handoff_timeouts;
static uint64_t pie_handoff_wait_ns;

void s2_cs_pie_handoff_enable(int enabled)
{
    pthread_mutex_lock(&target_lock);
    atomic_store(&pie_handoff_enabled, enabled != 0);
    unsigned hits = pie_handoff_hits, timeouts = pie_handoff_timeouts;
    uint64_t ns = pie_handoff_wait_ns;
    pthread_mutex_unlock(&target_lock);
    void_log("[script] pie owner handoff %s hits=%u timeouts=%u wait_ns=%llu",
             enabled ? "on" : "off", hits, timeouts, (unsigned long long)ns);
}

void s2_cs_pie_handoff_point(unsigned epoch)
{
    S2_PIE_TIMING("point_queued", epoch);
    if (!atomic_load(&pie_handoff_enabled)) return;
    pthread_mutex_lock(&target_lock);
    if (pie_handoff_waiting && target_request.serial == pie_handoff_waiting &&
        epoch == pie_handoff_epoch) {
        pie_handoff_ready = pie_handoff_waiting;
        pthread_cond_broadcast(&target_ready);
    }
    pthread_mutex_unlock(&target_lock);
}
void s2_cs_targets_reset_cost(void) { target_logs = 0; }

static uint32_t cs_target_method(uint32_t object, unsigned offset)
{
    if (!object || !void_vm_readable(object, 4)) return 0;
    uint32_t table = MEM32(object);
    if (table < 0x01195000u || table > 0x0137A000u - offset - 4 || !void_vm_readable(table, offset + 4)) return 0;
    uint32_t method = MEM32(table + offset);
    return method >= 0x00401000u && method < 0x01195000u && void_dispatch_find(method) ? method : 0;
}

/* Per-game tool bindings. Hand selection follows original004C7E7B;
 * resource2C167860's constructor00497840 installs011A13D8 and initializes
 * state+58/object+60 to zero. State2/4 are not an empty Hand. */
static int cs_target_kind(const struct cs_packet_world *world, uint32_t tool)
{
    if(!tool || !void_vm_readable(tool,8)) return 0;
    uint32_t table=MEM32(tool);
    if(world->context==S2_TOUCH_LIVE) return table==0x011A47E8u ? 1 : 0;
    if(world->context!=S2_TOUCH_BUY && world->context!=S2_TOUCH_BUILD) return 0;
    if(table==0x011A2170u) return 3; /* native sledgehammer resource7117F903 */
    if(table==0x011A59F8u) {
        if(!void_vm_readable(tool,0xF1)) return 0;
        uint32_t selected=MEM32(tool+(MEM8(tool+0xF0) ? 0x58 : 0x54));
        /* A held catalog object stays an exact native click. */
        return selected && void_vm_readable(selected,0x64) && MEM32(selected)==0x011A13D8u &&
            !MEM32(selected+0x58) && !MEM32(selected+0x60) ? 2 : 0;
    }
    /* Other buy/build tools that expose the hand's pick and click slots. */
    return cs_target_method(tool,0x74)==0x005DC876u && cs_target_method(tool,0x78)==0x005DC88Cu &&
        cs_target_method(tool,0x20)==0x005DC506u && cs_target_method(tool,0x3C)==0x004CD1B7u ? 2 : 0;
}

/* Shown-tool kinds match Base (1 hand, 2 held object, 3 wall/floor, 4 terrain,
 * 5 sledge). These are not cs_target_kind's pick classes. */
static int cs_shown_kind(uint32_t tool, uint32_t *vt_out, uint32_t *object_out)
{
    *vt_out = 0; *object_out = 0;
    if (!tool || !void_vm_readable(tool, 4)) return 0;
    uint32_t vt = MEM32(tool);
    *vt_out = vt;
    if (vt == 0x011A47E8u) return 1;
    unsigned build=s2_build_tool_kind(tool);
    if(build)return (int)build;
    uint32_t selection=0;
    return s2_tools_selection(s2_tools_binding(),tool,&selection,object_out);
}

void cs_publish_tool(void)
{
    void_regs saved;
    void_regs_save(&saved);
    static uint32_t logged_vt;
    static int logged_kind = -1;
    uint32_t vt = 0, object = 0, active = 0;
    int kind = 0;
    if (void_vm_readable(0x014440ECu, 4)) {
        uint32_t lot = MEM32(0x014440ECu);
        uint32_t router = lot && void_vm_readable(lot, 0x74) && MEM32(lot) == 0x011ACC80u ? MEM32(lot + 0x70) : 0;
        if (router && void_vm_readable(router, 8) && MEM32(router) == 0x011BF478u) {
            uint32_t one = 1;
            uint32_t slot = void_call_guest_this(0x0060A25Cu, router - 8, 1, &one);
            uint32_t tool = slot && void_vm_readable(slot, 4) ? MEM32(slot) : 0;
            active = tool;
            kind = cs_shown_kind(tool, &vt, &object);
            int cost = -1;
            if (kind == 2 && vt == 0x011A59F8u && void_dispatch_find(0x004C91EDu)) {
                /* Original affordability path: active selection -> vt+34 total,
                 * including attached objects, just as Base's 0067AD3A. */
                cost = (int)void_call_guest_this(0x004C91EDu, tool, 0, NULL);
                uint32_t selected = MEM32(tool + (MEM8(tool + 0xF0) ? 0x58 : 0x54));
                if (!cost && selected && void_vm_readable(selected, 0x64) && void_vm_readable(object, 0x2D8) &&
                    (MEM32(selected + 0x58) == 1 || MEM32(selected + 0x58) == 3)) {
                    /* Base's zero-transaction fallback: current object value.
                     * CS cTSObject slots precede Legacy's by eight bytes. */
                    uint32_t value = cs_target_method(object, 0x1B0);
                    if (value == 0x0089CCE0u || value == 0x0089F470u)
                        cost = (uint16_t)void_call_guest_this(value, object, 0, NULL);
                }
                if (cost < 0 || cost > 1000000000) cost = -1;
            }
            static uint32_t last_object;
            static int last_cost = -1;
            if (object != last_object || cost != last_cost) {
                last_object = object; last_cost = cost;
                void_log("[cs-buy] selection tool=%08X object=%08X kind=%d cost=%d", tool, object, kind, cost);
            }
            uint32_t preview_hand=0,preview_object=0;
            s2_tools_selection(s2_tools_binding(),tool,&preview_hand,&preview_object);
            s2_preview_publish(tool,preview_hand,preview_object);
            s2_touch_publish_sample(tool, vt, object, kind, 0, cost, (int)s2_fill_kind(tool));
            s2_fill_publish(tool,s2_touch_tool_token());
            s2_build_tool_publish(s2_build_tool_mode(tool),tool,vt);
        }
    }
#ifdef VOID_ANDROID_APP
    s2_decoration_publish(s2_touch_cs_lot_context() == S2_TOUCH_TOWN ? active : 0);
#endif
    if (vt != logged_vt || kind != logged_kind) {
        logged_vt = vt; logged_kind = kind;
        void_log("[touch] cs tool vt=%08x kind=%d", vt, kind);
    }
    void_regs_load(&saved);
}

/* Positive guest pixel g occupies device pixels [lo, hi] that truncate-divide back to g. */
static int cs_target_same(const struct cs_packet_world *world, unsigned epoch, uint32_t slot, uint32_t tool, uint64_t expires)
{
    int kind=cs_target_kind(world,tool);
    uint32_t id=kind==1 ? 0x004BEA18u : kind==2 ? 0x004CD1B7u : 0x0049DF84u;
    return kind && cs_target_method(tool,0x74)==0x005DC876u && cs_target_method(tool,0x78)==0x005DC88Cu &&
        cs_target_method(tool,0x20)==(kind==1 ? 0x004BFAB4u : 0x005DC506u) && cs_target_method(tool,0x3C)==id &&
        !atomic_load(&target_cancel) && void_monotonic_ns() < expires &&
        !s2_cs_drag_busy() && s2_cs_drag_same(world, epoch, 0, 0) &&
        void_vm_readable(slot, 4) && MEM32(slot) == tool &&
        void_vm_readable(tool, 8) && MEM32(tool + 4) == world->scene + 0xE8;
}

struct cs_target_scope {const struct cs_packet_world *world;unsigned epoch;uint32_t slot,tool;uint64_t expires;};
static int cs_target_current(void *scope)
{struct cs_target_scope *s=scope;return cs_target_same(s->world,s->epoch,s->slot,s->tool,s->expires);}
static uint32_t cs_target_pick(void *scope,int x,int y)
{struct cs_target_scope *s=scope;uint32_t xy[]={(uint32_t)x,(uint32_t)y};return void_call_guest_this(0x6CB8D4,s->world->root,2,xy);}
static int cs_target_scan(const struct cs_packet_world *world,unsigned epoch,int x,int y,int radius,uint64_t expected,uint64_t expires,s2_world_targets *out)
{
    out->count=0;
    if(atomic_load(&target_cancel)||void_monotonic_ns()>=expires||!s2_cs_drag_same(world,epoch,0,0)||!world->router||s2_cs_drag_busy())return 0;
    uint32_t one=1,slot=void_call_guest_this(0x60A25C,world->router-8,1,&one),tool=slot&&void_vm_readable(slot,4)?MEM32(slot):0;
    if(!cs_target_kind(world,tool)){
        if(expected)return 0;out->items[out->count++]=(s2_world_target){.x=x,.y=y,.anchor_x=x,.anchor_y=y};return s2_cs_drag_same(world,epoch,0,0);
    }
    struct cs_target_scope scope={world,epoch,slot,tool,expires};int width,height;void_input_screen_size(&width,&height);
    s2_target_access access={s2_targets_binding(),s2_tools_binding(),world->root,world->scene,tool,slot,world->context,s2_ui_factor(),width,height,1,&scope,cs_target_current,cs_target_pick,0};
    return s2_targets_scan(&access,x,y,radius,expected,out);
}

void s2_cs_targets_owner(unsigned serial, uint32_t manager)
{
    pthread_mutex_lock(&target_lock);
    if(target_request.state!=TARGET_QUEUED || target_request.serial!=serial){pthread_mutex_unlock(&target_lock);return;}
    struct cs_packet_world world=target_request.world;
    unsigned epoch=target_request.epoch;
    int x=target_request.x,y=target_request.y,radius=target_request.radius;
    uint64_t key=target_request.key,expires=target_request.expires;
    target_request.state=TARGET_STARTED;
    pthread_mutex_unlock(&target_lock);
    S2_PIE_TIMING("scan_in", serial);
    int success=manager==world.manager && cs_target_scan(&world,epoch,x,y,radius,key,expires,&target_request.result);
    S2_PIE_TIMING("scan_out", serial);
    unsigned count=target_request.result.count;
    pthread_mutex_lock(&target_lock);
    success=success && !atomic_load(&target_cancel);
    target_request.success=success;
    target_request.state=TARGET_DONE;
    struct timespec handoff_until;
    int handoff = atomic_load(&pie_handoff_enabled) && success && !key &&
        world.mode == 2 && count == 1 && !clock_gettime(CLOCK_REALTIME, &handoff_until);
    if (handoff) {
        handoff_until.tv_nsec += 3000000;
        if (handoff_until.tv_nsec >= 1000000000) { ++handoff_until.tv_sec; handoff_until.tv_nsec -= 1000000000; }
        pie_handoff_waiting = serial; pie_handoff_ready = 0; pie_handoff_epoch = epoch;
    }
    pthread_cond_broadcast(&target_ready);
    if (handoff) {
        uint64_t began = void_monotonic_ns();
        S2_PIE_TIMING("handoff_in", serial);
        while (pie_handoff_ready != serial && target_request.serial == serial)
            if (pthread_cond_timedwait(&target_ready, &target_lock, &handoff_until)) break;
        pie_handoff_wait_ns += void_monotonic_ns() - began;
        if (pie_handoff_ready == serial) ++pie_handoff_hits; else ++pie_handoff_timeouts;
        if (pie_handoff_waiting == serial) pie_handoff_waiting = 0;
    }
    pthread_mutex_unlock(&target_lock);
    if (handoff) S2_PIE_TIMING("handoff_out", serial);
    void_log("[cs-targets] serial=%u radius=%d confirm=%d success=%d count=%u",serial,radius,key!=0,success,count);
}

/* R-cold: the first live (mode 2, unconfirmed) scan after load runs on cold read caches and took
   ~1.5 s on the Redmi; 450/500 ms dropped it and the first tap after unpausing lost its pie.
   Only that first scan gets a 2 s budget; later scans keep 450 ms validity / 500 ms wait. */
static int live_scan_warmed;

int s2_cs_targets_query(int x, int y, int radius, uint64_t key, s2_world_targets *out)
{
    struct cs_packet_world world;
    unsigned epoch=s2_touch_layout_epoch();
    if(!s2_is_castaway() || radius<1 || radius>S2_WORLD_PICK_RADIUS ||
        !s2_cs_drag_world(&world,epoch)) return 0;
    int width,height;void_input_screen_size(&width,&height);
    if(x<0 || y<0 || x>=width || y>=height) return 0;
    int live=world.mode==2 && !key;
    pthread_mutex_lock(&target_lock);
    int cold=live && !live_scan_warmed;
    pthread_mutex_unlock(&target_lock);
    /* After a new floor or wall the game rebuilds the lot once, a frame of about 0.5 s: the next quick tap in Build
     * or Buy mode must outlive it. */
    int build=(world.context&(S2_TOUCH_BUY|S2_TOUCH_BUILD))!=0;
    uint64_t budget_ns=cold?UINT64_C(2000000000):build?UINT64_C(1000000000):UINT64_C(450000000);
    long wait_ns=cold?2000000000L:build?1050000000L:500000000L;
    struct timespec until;
    if(clock_gettime(CLOCK_REALTIME,&until)) return 0;
    until.tv_sec+=wait_ns/1000000000L;
    until.tv_nsec+=wait_ns%1000000000L;
    if(until.tv_nsec>=1000000000){++until.tv_sec;until.tv_nsec-=1000000000;}
    pthread_mutex_lock(&target_lock);
    if(target_request.state==TARGET_QUEUED || target_request.state==TARGET_STARTED){pthread_mutex_unlock(&target_lock);return 0;}
    unsigned serial=++target_request.serial; if(!serial) serial=++target_request.serial;
    target_request.world=world;target_request.epoch=epoch;
    target_request.x=x;target_request.y=y;target_request.radius=radius;target_request.key=key;
    target_request.success=0;target_request.result.count=0;target_request.expires=void_monotonic_ns()+budget_ns;
    target_request.state=TARGET_QUEUED;atomic_store(&target_cancel,0);
    int queued=s2_touch_ui_command(TARGET_COMMAND,serial);
    while(queued && target_request.state!=TARGET_DONE)
        if(pthread_cond_timedwait(&target_ready,&target_lock,&until)) break;
    int success=queued && target_request.state==TARGET_DONE && target_request.success;
    if(success && out) memcpy(out,&target_request.result,sizeof *out);
    if(live && target_request.state==TARGET_DONE) live_scan_warmed=1;
    if(cold) void_log("[cs-targets] cold live scan serial=%u budget_ms=2000 success=%d",serial,success);
    if(target_request.state==TARGET_STARTED) atomic_store(&target_cancel,1);
    else target_request.state=TARGET_IDLE;
    pthread_mutex_unlock(&target_lock);
    return success;
}
#endif
