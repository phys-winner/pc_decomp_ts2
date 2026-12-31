/* Original area sampling shared by CS/PS/LS. Guest work stays on its retained owner. */
#include "host.h"
#include "stories_targets.h"
#include "edition_binding.h"
static unsigned target_scan_logs;
static const s2_target_binding target_bindings[]={
 {0x1195000,0x137A000,0x8A1630,0x8A0390,0x8A0060,0x404CB7,0x4012F5,0x12B53A0,0x4BE30D,0x772BA8,0x5941C8,0x59292F,0x4BFAB4,0x4BEA18,0x5DC506,0x4CD1B7,0x11A2170,0x49DF84,0x1E8,0x484,0x1E0,0},
 {0x1120000,0x12F5294,0x87DD10,0x87CAE0,0x87C7B0,0x404DC2,0x4012AE,0x1238E70,0x4B5065,0x75744D,0x5840FE,0x5828F2,0x4B6482,0x4B4FEA,0x5CA0AB,0x4BE791,0x112C230,0x495AFD,0x1DC,0x47C,0,1},
 {0x1077000,0x12314F9,0x8397B0,0x8345D0,0x8385F0,0x404C90,0x4012B3,0x1183048,0x4A8BE3,0x721DE5,0x567458,0x565D6A,0x4A9FD8,0x4A8B68,0x5A3F59,0x4B1F88,0,0,0x1DC,0x47C,0,1}
};
const s2_target_binding *s2_targets_binding(void)
{
 enum s2_edition_id id=s2_edition()->id;
 return id==S2_EDITION_CS?target_bindings:id==S2_EDITION_PS?target_bindings+1:id==S2_EDITION_LS?target_bindings+2:0;
}
static uint32_t target_method(const s2_target_binding *b,uint32_t object, unsigned offset)
{
    if (!object || !void_vm_readable(object, 4)) return 0;
    uint32_t table = MEM32(object);
    if (table < b->code_end || table > b->image_end - offset - 4 || !void_vm_readable(table, offset + 4)) return 0;
    uint32_t method = MEM32(table + offset);
    return method >= 0x00401000u && method < b->code_end && void_dispatch_find(method) ? method : 0;
}

/* Original LEFT click 004BFAB4, not the RMB entity-selection interface:
 * node+1E8(position) -> cTSObject; kind+180 and ID+B8.
 * The right-click object's +70 ID belongs to a different interface. */
static uint64_t target_object(const s2_target_binding *b,uint32_t node, uint32_t position)
{
    uint32_t method = target_method(b,node, b->node_slot);
    uint32_t object = method ? void_call_guest_this(method, node, 1, &position) : 0;
    uint32_t kind = target_method(b,object, 0x180), property = target_method(b,object, 0x34);
    uint32_t id = target_method(b,object, 0xB8);
    if (kind != b->kind_get || id != b->id_get || !property) {
        if(target_scan_logs++<16) void_log("[cs-targets] unresolved node=%08X object=%08X table=%08X kind=%08X property=%08X",
            node,object,object && void_vm_readable(object,4) ? MEM32(object) : 0,kind,property);
        return 0;
    }
    /* Base touch_world_object follows the primary at slot +1E0 after the
     * selectable test. A Sim body mesh can be its own cTSObject; the pie
     * belongs to that primary person. If the part fails property 59, try
     * the primary before giving up. */
    int person = void_call_guest_this(kind, object, 0, NULL) == 19;
    int selectable = !person || (uint16_t)void_call_guest_this(property, object, 1, (uint32_t[]){59}) == 167;
    uint32_t primary_method = b->primary_slot ? target_method(b,object, b->primary_slot) : 0;
    uint32_t primary = primary_method ? void_call_guest_this(primary_method, object, 0, NULL) : 0;
    if (primary && primary != object && void_vm_readable(primary, 4) &&
        target_method(b,primary, 0x180) == b->kind_get && target_method(b,primary, 0xB8) == b->id_get) {
        uint32_t pkind = target_method(b,primary, 0x180);
        uint32_t pprop = target_method(b,primary, 0x34);
        int p_person = pkind && void_call_guest_this(pkind, primary, 0, NULL) == 19;
        int p_ok = pprop && (!p_person || (uint16_t)void_call_guest_this(pprop, primary, 1, (uint32_t[]){59}) == 167);
        if (p_ok && (p_person || !selectable)) {
            object = primary;
            kind = pkind;
            id = target_method(b,object, 0xB8);
            selectable = 1;
        }
    }
    if (!selectable) return 0;
    if (target_method(b,object, 0x180) != kind || target_method(b,object, 0xB8) != id) return 0;
    return (uint64_t)(uint16_t)void_call_guest_this(id, object, 0, NULL) << 32 | object;
}

/* Pointer plus original simulation ID is rechecked before every delayed
 * object use, not merely when the chooser finally sends a click. */
static int target_key_valid(const s2_target_binding *b,uint64_t key)
{
    uint32_t object=(uint32_t)key;
    return target_method(b,object,0x180)==b->kind_get && target_method(b,object,0xB8)==b->id_get &&
        (uint32_t)(key>>32)==(uint16_t)void_call_guest_this(b->id_get,object,0,NULL);
}

/* cTSObject name slot+484 -> original +488, cGZString is vt plus
 * three pointers and refcount (20 bytes), not Legacy's inline string. */
static void target_name(const s2_target_binding *b,s2_world_target *target, uint32_t string)
{
    uint32_t object=(uint32_t)target->key, method=target_method(b,object,b->name_slot);
    if(method!=b->name_get || !void_dispatch_find(b->string_ctor) || !void_dispatch_find(b->string_dtor)) return;
    void_call_guest_this(b->string_ctor,string,0,NULL);
    void_call_guest_this(method,object,1,&string);
    uint32_t begin=MEM32(string+4),end=MEM32(string+8),capacity=MEM32(string+12);
    if(MEM32(string)==b->string_vt && begin && end>=begin && capacity>=end &&
        end-begin<sizeof target->name && void_vm_readable(begin,end-begin))
        memcpy(target->name,GPTR(begin),end-begin);
    void_call_guest_this(b->string_dtor,string,0,NULL);
}

static int target_kind(const s2_target_access *a)
{
    const s2_target_binding *b=a->binding;uint32_t tool=a->tool;
    if(!tool||!void_vm_readable(tool,8))return 0;
    uint32_t vt=MEM32(tool);
    if(a->context==S2_TOUCH_LIVE)return vt==a->tools->live_vt?1:0;
    if(a->context!=S2_TOUCH_BUY&&a->context!=S2_TOUCH_BUILD)return 0;
    if(b->sledge_vt&&vt==b->sledge_vt)return 3;
    if(vt==a->tools->object_vt){uint32_t hand=0,object=0;return s2_tools_selection(a->tools,tool,&hand,&object)==1?2:0;}
    return target_method(b,tool,0x20)==b->hand_click&&target_method(b,tool,0x3C)==b->hand_id?2:0;
}
static int target_same(const s2_target_access *a,int kind)
{
    const s2_target_binding *b=a->binding;
    uint32_t id=kind==1?b->live_id:kind==2?b->hand_id:b->sledge_id;
    return a->current(a->scope)&&target_kind(a)==kind&&void_vm_readable(a->slot,4)&&MEM32(a->slot)==a->tool&&
        void_vm_readable(a->tool,8)&&MEM32(a->tool+4)==a->scene+0xE8&&
        target_method(b,a->tool,0x20)==(kind==1?b->live_click:b->hand_click)&&
        target_method(b,a->tool,0x3C)==id&&target_method(b,a->tool,0x74)&&target_method(b,a->tool,0x78);
}
static int target_eligible(const s2_target_access *a,uint64_t key)
{
    const s2_target_binding *b=a->binding;if(!a->current(a->scope)||!target_key_valid(b,key))return 0;
    uint32_t actor=void_call_guest(b->actor_get,0,0,0),app=void_call_guest(b->app_get,0,0,0);
    uint32_t get=target_method(b,app,0x3C),service=get?void_call_guest_this(get,app,0,0):0;
    uint32_t test=target_method(b,service,0x48),args[]={actor,(uint32_t)key};
    return actor&&test&&a->current(a->scope)&&(void_call_guest_this(test,service,2,args)&255)&&
        a->current(a->scope)&&target_key_valid(b,key);
}
static int target_guest_bin(int guest, double factor, int *lo, int *hi)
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

int s2_targets_scan(const s2_target_access *a,int x,int y,int radius,uint64_t expected,s2_world_targets *out)
{
    const s2_target_binding *b=a?a->binding:0;
    if(!out)return 0;out->count=0;
    if(!b||!a->tools||!a->current||!a->pick||radius<0||radius>S2_WORLD_PICK_RADIUS||!a->current(a->scope))return 0;
    uint32_t tool=a->tool;
    int kind=target_kind(a);
    if(!kind){
        if(expected)return 0;
        out->items[out->count++]=(s2_world_target){.x=x,.y=y,.anchor_x=x,.anchor_y=y};
        return a->current(a->scope);
    }
    uint32_t scratch = void_galloc(64);
    if (!scratch) return 0;
    uint64_t began = void_monotonic_ns();
    unsigned rays = 0;int partial=0;
    int coarse = !expected && kind == 1 && a->coarse;
#if defined(__GNUC__) || defined(__clang__)
    extern int s2_touch_target_scan_mode(void) __attribute__((weak));
    coarse = coarse && (!s2_touch_target_scan_mode || s2_touch_target_scan_mode());
#endif
    int width=a->width,height=a->height;
    int distances[S2_WORLD_TARGET_LIMIT], ground_distance = radius * radius + 1, success = 0;
    s2_world_target ground = {0};
    /* A partial query must already own publishable, original-service checked
     * candidates. Deferring that work until after the soft ray deadline lets
     * one expensive availability check consume the entire publication reserve.
     * Cache rejected identities too: the next mesh ray must not repeat it. */
    uint64_t rejected[S2_WORLD_TARGET_LIMIT];unsigned rejected_count=0;
    uint64_t eligibility_ns=0,names_ns=0;
    double factor = a->factor;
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
    if (!expected) void_log("[targets] scan mode=%u radius=%d guest_radius=%d scale=%.3f",
        a->context, device_radius, guest_radius, factor);
    /* Exact point first; retain nearby alternatives even on an exact hit.
     * The grid is in guest bins, so duplicate physical pixels never cast
     * duplicate rays. Editing tools retain their existing dense sampling. */
    for (int pass = coarse ? 0 : 1; pass < (coarse ? 3 : 2); ++pass) {
      if (pass == 2 && out->count + rejected_count < 2) break;
      int extent = pass ? guest_radius : 0;
      /* Centre first, then outward rings: a time-limited query keeps the
       * nearest evidence instead of only the top-left portion of the disk. */
      for (int shell = 0; shell <= extent; ++shell)
      for (int dy = -shell; dy <= shell; ++dy)
      for (int dx = -shell; dx <= shell; dx += (dy==-shell||dy==shell)?1:2*shell) {
        if (coarse && pass && !dx && !dy) continue;
        int gx = cx + dx, gy = cy + dy, x0, x1, y0, y1;
        if (gx < 0 || gy < 0 || !target_guest_bin(gx, factor, &x0, &x1) || !target_guest_bin(gy, factor, &y0, &y1)) continue;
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
        if (!target_same(a,kind)) goto done;
        if(!expected&&kind==1&&a->scan_until&&void_monotonic_ns()>=a->scan_until){
            if(!rays)goto done;
            partial=1;goto sampled;
        }
        /* UI hit testing is logical. The original scene ray consumes pixels;
         * delegate directly as 005DC876/88C do after the checked tool+4 bind.
         * This also preserves the exact pixel inside a logical UI-scale bin. */
        uint32_t xy[]={(uint32_t)gx,(uint32_t)gy};
        if (a->pick(a->scope,(int)xy[0],(int)xy[1]) != a->scene) continue;
        if (!target_same(a,kind)) goto done;
        uint32_t args[]={(uint32_t)sx,(uint32_t)sy,0,scratch,0};
        ++rays;
        uint32_t node=void_call_guest_this(b->tool_ray ? target_method(b,tool,0x74) : b->ray,b->tool_ray ? tool : a->scene+0xE8,5,args);
        uint64_t key=0;
        /* node+slot takes the hit position; a single drawable can resolve
         * different simulation objects at distinct points. Do not cache by node. */
        if(node)key=target_object(b,node,scratch);
        if (!dx && !dy && target_scan_logs++<48) void_log("[target-pick] screen=%d,%d logical=%d,%d factor=%.3f kind=%d node=%08X key=%llX",
            sx,sy,(int)xy[0],(int)xy[1],factor,kind,node,(unsigned long long)key);
        if (!key && distance<ground_distance &&
            (void_call_guest_this(b->ground,a->scene+0xE8,3,(uint32_t[]){(uint32_t)sx,(uint32_t)sy,scratch})&255)) {
            ground=(s2_world_target){.key=UINT64_MAX,.x=sx,.y=sy,.anchor_x=sx,.anchor_y=sy};ground_distance=distance;
        }
        if (expected) {
            success=key ? key==expected && target_key_valid(b,key) : ground.key==expected;
            if(success&&key&&kind==1)success=target_eligible(a,key);
            goto done;
        }
        if(!key) continue;
        unsigned i=0; while(i<out->count && out->items[i].key!=key) ++i;
        if(i==out->count){
            if(out->count>=S2_WORLD_TARGET_LIMIT-1) goto sampled;
            if(kind==1){
                unsigned denied=0;while(denied<rejected_count&&rejected[denied]!=key)++denied;
                if(denied<rejected_count)continue;
                uint64_t check_began=void_monotonic_ns();int eligible=target_eligible(a,key);
                eligibility_ns+=void_monotonic_ns()-check_began;
                if(!target_same(a,kind))goto done;
                if(!eligible){
                    if(rejected_count>=S2_WORLD_TARGET_LIMIT)goto sampled;
                    rejected[rejected_count++]=key;continue;
                }
            }
            out->items[i]=(s2_world_target){.key=key,.x=sx,.y=sy,.anchor_x=sx,.anchor_y=sy};
            /* Name once, while there is still scan budget. Keep it when a
             * later ray supplies a nearer pixel for this same identity. */
            uint64_t name_began=void_monotonic_ns();target_name(b,&out->items[i],scratch+16);
            names_ns+=void_monotonic_ns()-name_began;
            if(!target_same(a,kind)||!target_key_valid(b,key))goto done;
            ++out->count;distances[i]=distance;
        }else if(distance<distances[i]){
            out->items[i].x=out->items[i].anchor_x=sx;
            out->items[i].y=out->items[i].anchor_y=sy;distances[i]=distance;
        }
    }
    }
sampled:;
    /* Eligibility and names were collected with each distinct identity, so
     * reaching the soft deadline leaves only cheap identity/owner fences. */
    unsigned objects=out->count;
    for(unsigned i=1;i<out->count;++i){
        s2_world_target item=out->items[i];int distance=distances[i];unsigned j=i;
        while(j && distance<distances[j-1]){out->items[j]=out->items[j-1];distances[j]=distances[j-1];--j;}
        out->items[j]=item;distances[j]=distance;
    }
    if(!out->count || (ground.key && (out->count>1 || (kind==1 && ground_distance==0)))) out->items[out->count++]=ground.key ? ground :
        (s2_world_target){.x=x,.y=y,.anchor_x=x,.anchor_y=y};
    if(out->count>1) for(unsigned i=0;i<out->count;++i){
        if(out->items[i].key && out->items[i].key!=UINT64_MAX) {
            if(!target_key_valid(b,out->items[i].key)) goto done;
        }
        if(!target_same(a,kind)) goto done;
    }
    if(target_scan_logs++<16) void_log("[targets] kept mode=%u radius=%d objects=%u kept=%u scale=%.3f",a->context,device_radius,objects,out->count,factor);
    success=1;
done:
    if (target_scan_logs++ < 48) void_log("[targets] cost rays=%u elapsed=%.3f ms confirm=%d sparse=%d partial=%d eligible=%.3f names=%.3f rejected=%u",
        rays, (void_monotonic_ns() - began) / 1000000.0, expected != 0, coarse, partial,
        eligibility_ns/1000000.0,names_ns/1000000.0,rejected_count);
    success=success && target_same(a,kind);
    void_gfree(scratch);
    if(!success) out->count=0;
    return success;
}

