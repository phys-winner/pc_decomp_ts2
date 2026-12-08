/* CS adapter for the shared Android area chooser. All guest work stays on
 * the original input owner; producers only enqueue immutable snapshots. */
#include "host.h"
#include "sims2_pie_timing.h"
#ifdef VOID_HAS_CASTAWAY
#include "input.h"
#include "sims2_settings.h"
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

/* Original LEFT click 004BFAB4, not the RMB entity-selection interface:
 * node+1E8(position) -> cTSObject; kind+180 and ID+B8.
 * The right-click object's +70 ID belongs to a different interface. */
static uint64_t cs_target_object(uint32_t node, uint32_t position)
{
    uint32_t method = cs_target_method(node, 0x1E8);
    uint32_t object = method ? void_call_guest_this(method, node, 1, &position) : 0;
    uint32_t kind = cs_target_method(object, 0x180), property = cs_target_method(object, 0x34);
    uint32_t id = cs_target_method(object, 0xB8);
    if (kind != 0x008A1630u || id != 0x008A0390u || !property) {
        if(target_logs++<16) void_log("[cs-targets] unresolved node=%08X object=%08X table=%08X kind=%08X property=%08X",
            node,object,object && void_vm_readable(object,4) ? MEM32(object) : 0,kind,property);
        return 0;
    }
    /* Base touch_world_object follows the primary at slot +1E0 after the
     * selectable test. A Sim body mesh can be its own cTSObject; the pie
     * belongs to that primary person. If the part fails property 59, try
     * the primary before giving up. */
    int person = void_call_guest_this(kind, object, 0, NULL) == 19;
    int selectable = !person || (uint16_t)void_call_guest_this(property, object, 1, (uint32_t[]){59}) == 167;
    uint32_t primary_method = cs_target_method(object, 0x1E0);
    uint32_t primary = primary_method ? void_call_guest_this(primary_method, object, 0, NULL) : 0;
    if (primary && primary != object && void_vm_readable(primary, 4) &&
        cs_target_method(primary, 0x180) == 0x008A1630u && cs_target_method(primary, 0xB8) == 0x008A0390u) {
        uint32_t pkind = cs_target_method(primary, 0x180);
        uint32_t pprop = cs_target_method(primary, 0x34);
        int p_person = pkind && void_call_guest_this(pkind, primary, 0, NULL) == 19;
        int p_ok = pprop && (!p_person || (uint16_t)void_call_guest_this(pprop, primary, 1, (uint32_t[]){59}) == 167);
        if (p_ok && (p_person || !selectable)) {
            object = primary;
            kind = pkind;
            id = cs_target_method(object, 0xB8);
            selectable = 1;
        }
    }
    if (!selectable) return 0;
    if (cs_target_method(object, 0x180) != kind || cs_target_method(object, 0xB8) != id) return 0;
    return (uint64_t)(uint16_t)void_call_guest_this(id, object, 0, NULL) << 32 | object;
}

/* Pointer plus original simulation ID is rechecked before every delayed
 * object use, not merely when the chooser finally sends a click. */
static int cs_target_key_valid(uint64_t key)
{
    uint32_t object=(uint32_t)key;
    return cs_target_method(object,0x180)==0x008A1630u && cs_target_method(object,0xB8)==0x008A0390u &&
        (uint32_t)(key>>32)==(uint16_t)void_call_guest_this(0x008A0390u,object,0,NULL);
}

/* cTSObject name slot+484 -> original +488, cGZString is vt plus
 * three pointers and refcount (20 bytes), not Legacy's inline string. */
static void cs_target_name(s2_world_target *target, uint32_t string)
{
    uint32_t object=(uint32_t)target->key, method=cs_target_method(object,0x484);
    if(!method || !void_dispatch_find(0x00404CB7u) || !void_dispatch_find(0x004012F5u)) return;
    void_call_guest_this(0x00404CB7u,string,0,NULL);
    void_call_guest_this(method,object,1,&string);
    uint32_t begin=MEM32(string+4),end=MEM32(string+8),capacity=MEM32(string+12);
    if(MEM32(string)==0x012B53A0u && begin && end>=begin && capacity>=end &&
        end-begin<sizeof target->name && void_vm_readable(begin,end-begin))
        memcpy(target->name,GPTR(begin),end-begin);
    void_call_guest_this(0x004012F5u,string,0,NULL);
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
    if (vt == 0x011A2170u) return 5;
    if (vt == 0x011A2588u) return 4;
    static const uint32_t wall[] = {
        0x011A1500u, 0x011A1AD0u, 0x011A22F8u, 0x011A28C8u,
        0x011A2CB8u, 0x011A2F08u, 0x011A30F8u
    };
    for (unsigned i = 0; i < sizeof wall / sizeof wall[0]; ++i) if (vt == wall[i]) return 3;
    if (vt != 0x011A59F8u || !void_vm_readable(tool, 0xF1)) return 0;
    uint32_t selected = MEM32(tool + (MEM8(tool + 0xF0) ? 0x58 : 0x54));
    if (!selected || !void_vm_readable(selected, 0x64) || MEM32(selected) != 0x011A13D8u) return 0;
    /* Same state contract as Base touch_object_kind and original 00497A05:
     * only state 1/3 owns a held object; 2/4 are transitional, never Hand. */
    uint32_t state = MEM32(selected + 0x58), object = MEM32(selected + 0x60);
    if (!state && !object) return 1;
    if ((state == 1 || state == 3) && object) {
        *object_out = object;
        return 2;
    }
    return 0;
}

void cs_publish_tool(void)
{
    void_regs saved;
    void_regs_save(&saved);
    static uint32_t logged_vt;
    static int logged_kind = -1;
    uint32_t vt = 0, object = 0;
    int kind = 0;
    if (void_vm_readable(0x014440ECu, 4)) {
        uint32_t lot = MEM32(0x014440ECu);
        uint32_t router = lot && void_vm_readable(lot, 0x74) && MEM32(lot) == 0x011ACC80u ? MEM32(lot + 0x70) : 0;
        if (router && void_vm_readable(router, 8) && MEM32(router) == 0x011BF478u) {
            uint32_t one = 1;
            uint32_t slot = void_call_guest_this(0x0060A25Cu, router - 8, 1, &one);
            uint32_t tool = slot && void_vm_readable(slot, 4) ? MEM32(slot) : 0;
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
            s2_touch_publish_sample(tool, vt, object, kind, 0, cost, 0);
        }
    }
    if (vt != logged_vt || kind != logged_kind) {
        logged_vt = vt; logged_kind = kind;
        void_log("[touch] cs tool vt=%08x kind=%d", vt, kind);
    }
    void_regs_load(&saved);
}

/* Positive guest pixel g occupies device pixels [lo, hi] that truncate-divide back to g. */
static int cs_guest_bin(int guest, double factor, int *lo, int *hi)
{
    if (guest < 0 || !(factor >= 1.0)) return 0;
    double start = guest * factor, end = (guest + 1) * factor;
    int a = (int)start;
    if ((double)a + 1e-9 < start) ++a;
    int b = (int)end;
    if ((double)b + 1e-9 < end) ++b;
    --b;
    if (b < a) return 0;
    *lo = a;
    *hi = b;
    return 1;
}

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

static int cs_target_scan(const struct cs_packet_world *world, unsigned epoch, int x, int y,
    int radius, uint64_t expected, uint64_t expires, s2_world_targets *out)
{
    out->count = 0;
    if (atomic_load(&target_cancel) || void_monotonic_ns() >= expires ||
        !s2_cs_drag_same(world, epoch, 0, 0) || !world->router || s2_cs_drag_busy()) return 0;
    uint32_t one = 1;
    uint32_t slot = void_call_guest_this(0x0060A25Cu, world->router - 8, 1, &one);
    uint32_t tool = slot && void_vm_readable(slot, 4) ? MEM32(slot) : 0;
    /* Unsupported editing tools retain exact native clicks; no scan may
     * reinterpret a held object or a terrain/placement tool as Live action. */
    int kind=cs_target_kind(world,tool);
    if (!kind) {
        if (expected) return 0;
        if(target_logs++<16) void_log("[cs-targets] exact fallback mode=%u tool=%08X table=%08X",world->mode,tool,
            tool && void_vm_readable(tool,4) ? MEM32(tool) : 0);
        out->items[out->count++] = (s2_world_target){.x=x,.y=y,.anchor_x=x,.anchor_y=y};
        return s2_cs_drag_same(world, epoch, 0, 0);
    }
    if (!cs_target_same(world, epoch, slot, tool, expires)) return 0;
    uint32_t scratch = void_galloc(64);
    if (!scratch) return 0;
    uint64_t began = void_monotonic_ns();
    unsigned rays = 0;
    int coarse = !expected && kind == 1;
#if defined(__GNUC__) || defined(__clang__)
    extern int s2_touch_target_scan_mode(void) __attribute__((weak));
    coarse = coarse && (!s2_touch_target_scan_mode || s2_touch_target_scan_mode());
#endif
    int width, height; void_input_screen_size(&width, &height);
    int distances[S2_WORLD_TARGET_LIMIT], ground_distance = radius * radius + 1, success = 0;
    s2_world_target ground = {0};
    struct {uint32_t node; uint64_t key;} cache[32]; unsigned cached = 0;
    double factor = s2_ui_factor();
    if (!(factor >= 1 && factor <= 8)) goto done;
    /* radius is the Base device/backbuffer disk. Guest samples are the bins
     * that intersect it, one each, so the physical radius stays `radius`. */
    int device_radius = expected ? 0 : radius;
    int guest_radius = 0;
    if (device_radius > 0) {
        guest_radius = (int)(device_radius / factor);
        if ((double)guest_radius * factor < (double)device_radius - 1e-6) ++guest_radius;
    }
    int sparse_stride = 1, outer = guest_radius;
    while (sparse_stride < (guest_radius + 2) / 3) sparse_stride *= 2;
    while (outer > 0) {
        int ring = outer * outer;
        int step = ring > 32 * 32 ? 8 : ring > 16 * 16 ? 4 : ring > 8 ? 2 : 1;
        if (!(outer % step)) break;
        --outer;
    }
    int cx = (int)(x / factor), cy = (int)(y / factor);
    if (cx < 0) cx = 0;
    if (cy < 0) cy = 0;
    if (!expected) void_log("[cs-targets] scan mode=%u radius=%d guest_radius=%d scale=%.3f",
        world->mode, device_radius, guest_radius, factor);
    /* Exact point first; retain nearby alternatives even on an exact hit.
     * The grid is in guest bins, so duplicate physical pixels never cast
     * duplicate rays. Editing tools retain their existing dense sampling. */
    for (int pass = coarse ? 0 : 1; pass < (coarse ? 3 : 2); ++pass) {
      if (pass == 2 && out->count < 2) break;
      int extent = pass ? guest_radius : 0;
      for (int dy = -extent; dy <= extent; ++dy) for (int dx = -extent; dx <= extent; ++dx) {
        if (coarse && pass && !dx && !dy) continue;
        int gx = cx + dx, gy = cy + dy, x0, x1, y0, y1;
        if (gx < 0 || gy < 0 || !cs_guest_bin(gx, factor, &x0, &x1) || !cs_guest_bin(gy, factor, &y0, &y1)) continue;
        int sx = x < x0 ? x0 : x > x1 ? x1 : x;
        int sy = y < y0 ? y0 : y > y1 ? y1 : y;
        int ddx = sx - x, ddy = sy - y, distance = ddx * ddx + ddy * ddy;
        if (distance > device_radius * device_radius || sx<0 || sy<0 || sx>=width || sy>=height) continue;
        /* Dense centre plus coarse alternatives. A delayed confirmation is
         * still one exact ray with all original owner/identity checks. */
        int ring = dx * dx + dy * dy;
        int step = ring > 32 * 32 ? 8 : ring > 16 * 16 ? 4 : ring > 8 ? 2 : 1;
        if (dx % step || dy % step) continue;
        int sparse_point = ring <= 2 || !(dx % sparse_stride || dy % sparse_stride) ||
            (!dx && (dy == outer || dy == -outer)) || (!dy && (dx == outer || dx == -outer));
        /* Subset of the original sampler: ambiguity restores its full
         * density without adding rays or changing the physical disk. */
        if (coarse && ((pass == 1 && !sparse_point) || (pass == 2 && sparse_point))) continue;
        if ((int)(sx / factor) != gx || (int)(sy / factor) != gy) continue;
        if (!cs_target_same(world, epoch, slot, tool, expires)) goto done;
        /* UI hit testing is logical. The original scene ray consumes pixels;
         * delegate directly as 005DC876/88C do after the checked tool+4 bind.
         * This also preserves the exact pixel inside a logical UI-scale bin. */
        uint32_t xy[]={(uint32_t)gx,(uint32_t)gy};
        if (void_call_guest_this(0x006CB8D4u, world->root, 2, xy) != world->scene) continue;
        if (!cs_target_same(world, epoch, slot, tool, expires)) goto done;
        uint32_t args[]={(uint32_t)sx,(uint32_t)sy,0,scratch,0};
        ++rays;
        uint32_t node=void_call_guest_this(0x005941C8u,world->scene+0xE8,5,args);
        uint64_t key=0;
        if (node) {
            unsigned i=0; while(i<cached && cache[i].node!=node) ++i;
            if (i<cached) key=cache[i].key;
            else {
                key=cs_target_object(node,scratch);
                if(cached<32){cache[cached].node=node;cache[cached++].key=key;}
            }
        }
        if (!dx && !dy && target_logs++<48) void_log("[cs-pick] screen=%d,%d logical=%d,%d factor=%.3f kind=%d node=%08X key=%llX",
            sx,sy,(int)xy[0],(int)xy[1],factor,kind,node,(unsigned long long)key);
        if (!key && distance<ground_distance &&
            (void_call_guest_this(0x0059292Fu,world->scene+0xE8,3,(uint32_t[]){(uint32_t)sx,(uint32_t)sy,scratch})&255)) {
            ground=(s2_world_target){.key=UINT64_MAX,.x=sx,.y=sy,.anchor_x=sx,.anchor_y=sy};ground_distance=distance;
        }
        if (expected) {success=(key ? key==expected : ground.key==expected);goto done;}
        if(!key) continue;
        unsigned i=0; while(i<out->count && out->items[i].key!=key) ++i;
        if(i==out->count){if(out->count>=S2_WORLD_TARGET_LIMIT-1) goto done; ++out->count;distances[i]=radius*radius+1;}
        if(distance<distances[i]){out->items[i]=(s2_world_target){.key=key,.x=sx,.y=sy,.anchor_x=sx,.anchor_y=sy};distances[i]=distance;}
    }
    }
    /* The original action service tests the current selected Sim against
     * each cTSObject. Keep unavailable objects out of the chooser. */
    unsigned objects=out->count;
    if(kind==1 && out->count){
        uint32_t actor=void_call_guest(0x004BE30Du,0,NULL,0);
        uint32_t simulator=void_call_guest(0x00772BA8u,0,NULL,0);
        uint32_t getter=cs_target_method(simulator,0x3C);
        uint32_t service=getter ? void_call_guest_this(getter,simulator,0,NULL) : 0;
        uint32_t test=cs_target_method(service,0x48);
        if(!actor || !test) {
            if(target_logs++<16) void_log("[cs-targets] action service actor=%08X service=%08X test=%08X",actor,service,test);
            goto done;
        }
        unsigned count=0;
        for(unsigned i=0;i<out->count;++i){
            if(!cs_target_same(world,epoch,slot,tool,expires) || !cs_target_key_valid(out->items[i].key)) goto done;
            uint32_t args[]={actor,(uint32_t)out->items[i].key};
            if(void_call_guest_this(test,service,2,args)&255){out->items[count]=out->items[i];distances[count++]=distances[i];}
        }
        out->count=count;
    }
    for(unsigned i=1;i<out->count;++i){
        s2_world_target item=out->items[i];int distance=distances[i];unsigned j=i;
        while(j && distance<distances[j-1]){out->items[j]=out->items[j-1];distances[j]=distances[j-1];--j;}
        out->items[j]=item;distances[j]=distance;
    }
    if(!out->count || (out->count>1 && ground.key)) out->items[out->count++]=ground.key ? ground :
        (s2_world_target){.x=x,.y=y,.anchor_x=x,.anchor_y=y};
    if(out->count>1) for(unsigned i=0;i<out->count;++i){
        if(out->items[i].key && out->items[i].key!=UINT64_MAX) {
            if(!cs_target_key_valid(out->items[i].key)) goto done;
            cs_target_name(&out->items[i],scratch+16);
            if(!cs_target_key_valid(out->items[i].key)) goto done;
        }
        if(!cs_target_same(world,epoch,slot,tool,expires)) goto done;
    }
    if(target_logs++<16) void_log("[cs-targets] kept mode=%u radius=%d objects=%u kept=%u scale=%.3f",world->mode,device_radius,objects,out->count,factor);
    success=1;
done:
    if (target_logs++ < 48) void_log("[cs-targets] cost rays=%u elapsed=%.3f ms confirm=%d sparse=%d",
        rays, (void_monotonic_ns() - began) / 1000000.0, expected != 0, coarse);
    success=success && cs_target_same(world,epoch,slot,tool,expires);
    void_gfree(scratch);
    if(!success) out->count=0;
    return success;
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
    uint64_t budget_ns=cold?UINT64_C(2000000000):UINT64_C(450000000);
    long wait_ns=cold?2000000000L:500000000L;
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
