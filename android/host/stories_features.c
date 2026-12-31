/* Shared Stories presentation hooks; no renderer-owned state or save edits. */
#if defined(VOID_PETSTORIES) || defined(VOID_LIFESTORIES)
#include "host.h"
#include "sims2_settings.h"
#include "stories_features.h"
#include "settings_xml.h"
#include "settings_policy.h"
#include "settings_commit.h"
#include "stories_scale.h"
#include "scene_start.h"
#include "ui_panels.h"
#include <math.h>
#include <stdatomic.h>
#include "input.h"
#include "stories_fill.h"
#include "stories_caf.h"
#include "caf_frame.h"

/* A stable layout for later touch/gamepad/cheat bindings. Addresses are guest
 * VAs; offsets describe the original class, never an Android pointer. */
typedef struct {
    const char *edition;
    struct { uint32_t movie_open, startup_tick, projection, root_paint, subtree_paint, bitmap_paint; } hooks;
    struct { uint32_t table; } action_icon;
    struct { unsigned width, height, area, flags; } window;
    struct { uint32_t table, canvas_offset, image_offset, color_slot; } bitmap;
    struct { uint32_t aspect_offset; } viewer;
    struct { uint32_t animation_table, parent_ids[2]; } loading;
    struct { uint32_t game_root_id, controls_id, controls_table; } hud;
    struct { unsigned loading_state, ready_state, movie_states; } startup;
} stories_bindings;
static const stories_bindings editions[] = {
    {"petstories", {0x0057E4EAu,0x0057E787u,0x00EACF50u,0x006AF125u,0x006AEAA6u,0x006BB733u}, {0x01144860u}, {0xC4,0xC8,0x100,0x14C}, {0x01155830u,0x7C,0xEC,0x238}, {0xF4}, {0x01122C50u,{0x4CA3DBBEu,0x6CB67BDBu}}, {0x480E8304u,0xF15C6B85u,0x01155548u}, {10,12,(1u<<3)|(1u<<7)|(1u<<9)}},
    {"lifestories", {0x005618F1u,0x00561B8Eu,0x00E3A250u,0x0067BAD5u,0x0067B456u,0x00687C34u}, {0x010960C8u}, {0xA0,0xA4,0xDC,0x118}, {0x010A52F8u,0x7C,0xEC,0x200}, {0xF4}, {0x01079BE0u,{0x4CA3DBBEu,0x6CB67BDBu}}, {0x480E8304u,0u,0x010A5048u}, {9,11,(1u<<2)|(1u<<6)|(1u<<8)}},
};
static const stories_bindings *binding(void)
{
#ifdef VOID_PETSTORIES
    return &editions[0];
#else
    return &editions[1];
#endif
}
void s2_stories_resolution(int *w,int *h){s2_stories_scale_resolution(w,h);}
static int property_int(const char *text,const char *name,int fallback)
{
    const char *key=text?strstr(text,name):NULL,*start=key?strchr(key,'>'):NULL;
    return start?atoi(start+1):fallback;
}
static _Atomic int picture_ready, loading_cover;
static uint32_t loading_window;
static uint32_t movie_window, movie_image;
static unsigned movie_opening;
static int movie_visible;
int s2_stories_movie_visible(void) { return movie_opening || movie_visible; }
int s2_stories_loading(void) { return atomic_load(&loading_cover); }
int s2_stories_picture_ready(void) { return atomic_load(&picture_ready) && !atomic_load(&loading_cover); }
static int option_true(const char *key)
{
    const char *s = getenv(key);
    return s && (!strcmp(s,"1") || !strcmp(s,"true"));
}

/* Update only the port-selected display property. Imported Config and game
 * data remain untouched, and all unrelated user properties retain their bytes. */
void s2_stories_display_init(const char *profile)
{
    char path[1400];
    snprintf(path,sizeof path,"%s/Documents/Electronic Arts/%s/Config/userProps.xml",profile,s2_profile_game_name());
    s2_policy_option_overrides();
    s2_setting_migrate_profile(path);
    char *text=s2_xml_read(path,NULL);
    s2_stories_scale_start(s2_policy_ui_scale(property_int(text,"s2UIScale",300)));
    extern void s2_stories_screen_start(void);s2_stories_screen_start();
    int w,h;s2_game_resolution(&w,&h);void_input_set_screen_size(w,h);
    static char command[1200];
    snprintf(command,sizeof command,"\"%s\" -w -r%dx%d",s2_game_image_path(),w,h);
    extern const char *void_command_line; void_command_line=command;
    if(text) {
        char mode[64];snprintf(mode,sizeof mode,"%dx%dx32x60",w,h);
        const s2_xml_change change={"activeDeviceDisplayMode","AnyString","0x0b8bea18",mode};
        if(!s2_xml_update(path,&change,1))void_log("[settings] preserving Stories startup XML update failed");
    }
    free(text);
    void_log("[settings] render scale %d%%, interface filter %d, FXAA %d, render upscaler %d",
        s2_policy_render_scale(),s2_policy_ui_filter(),s2_policy_aa(),s2_policy_upscaler());
    void_log("[stories-display] %s desktop=%dx%d UI=%d%% (render storage follows physical display)",binding()->edition,w,h,s2_stories_scale_value());
}

static uint32_t call(uint32_t object, unsigned slot, int n, const uint32_t *args)
{
    if(!object || !void_vm_readable(object,4)) return 0;
    uint32_t table=MEM32(object);
    if(!void_vm_readable(table+slot,4)) return 0;
    uint32_t target=MEM32(table+slot);
    return void_dispatch_find(target)?void_call_guest_this(target,object,n,args):0;
}
void s2r_fit(uint32_t,uint32_t,uint32_t,uint32_t,int32_t*,int32_t*,int32_t*,int32_t*);
static void movie_fit(uint32_t owner)
{
    uint32_t player=MEM32(owner+0x2C), parent=MEM32(owner+0x18), scratch=g_esp-16;
    if(!player || !parent || !void_vm_writable(scratch,16)) return;
    g_esp=scratch; MEM32(scratch)=MEM32(scratch+4)=MEM32(scratch+8)=0;
    uint32_t query[]={0x22BA0121u,scratch}; call(player,0,2,query);
    uint32_t window=MEM32(scratch);
    if(!window) return;
    movie_window=window;
    movie_image=void_vm_readable(window,0x10C) && MEM32(window)==binding()->bitmap.table ?
        MEM32(window+binding()->bitmap.image_offset):0;
    uint32_t dimensions[]={scratch+4,scratch+8}; call(player,0x30,2,dimensions);
    uint32_t sw=MEM32(scratch+4),sh=MEM32(scratch+8);
    uint32_t dw=call(parent,binding()->window.width,0,NULL),dh=call(parent,binding()->window.height,0,NULL);
    if(sw && sh && dw && dh && sw<=16384 && sh<=16384 && dw<=16384 && dh<=16384) {
        int32_t x,y,w,h; s2r_fit(sw,sh,dw,dh,&x,&y,&w,&h);
        uint32_t rect[]={(uint32_t)x,(uint32_t)y,(uint32_t)(x+w),(uint32_t)(y+h)};
        call(window,binding()->window.area,4,rect);
        void_log("[stories-movie] %s fit %ux%u in %ux%u at %d,%d %dx%d",binding()->edition,sw,sh,dw,dh,x,y,w,h);
    }
    call(window,8,0,NULL);
}

/* Token pasting needs one expansion step after the edition aliases. */
#define ORIGINAL_(name) name##_lifted
#define ORIGINAL(name) ORIGINAL_(name)
void ORIGINAL(sub_0058E1C0)(void);
void sub_0058E1C0(void)
{
    if(option_true("PORT_SKIP_INTRO")) {
        void_log("[stories-movie] %s skipped startup movie",binding()->edition);
        g_eax=0; g_esp+=12; /* Original false/missing-file branch; ret 8. */
        return;
    }
    uint32_t owner=g_ecx;
    ++movie_opening;ORIGINAL(sub_0058E1C0)();--movie_opening;
    if((g_eax&255) && void_vm_readable(owner,0xC0)) {
        void_regs saved; void_regs_save(&saved); movie_fit(owner); void_regs_load(&saved);
        movie_visible=1;atomic_store(&picture_ready,1);
    }
}
void ORIGINAL(sub_0058E485)(void);
void sub_0058E485(void)
{
    uint32_t owner=g_ecx;
    const stories_bindings *b=binding();
    unsigned state=void_vm_readable(owner,0xC0)?MEM32(owner+0xBC):0;
    if(state<b->startup.ready_state && !(state<32 && (b->startup.movie_states&(1u<<state))))
        atomic_store(&picture_ready,0);
    ORIGINAL(sub_0058E485)();
    if(void_vm_readable(owner,0xC0)) {
        state=MEM32(owner+0xBC);
        movie_visible=state<32 && (b->startup.movie_states&(1u<<state));
        int ready=(state>=b->startup.ready_state && state<b->startup.ready_state+3) ||
            (state<32 && (b->startup.movie_states&(1u<<state)) && MEM32(owner+0x2C));
        static unsigned last_state=~0u;
        if(last_state!=state) {
            last_state=state;
            void_log("[stories-startup] %s state=%u picture-ready=%d",b->edition,state,ready);
        }
        if(atomic_exchange(&picture_ready,ready)!=ready && ready && state>=b->startup.ready_state && state<b->startup.ready_state+3)
            void_log("[stories-startup] %s logo/UI setup complete state=%u",b->edition,state);
    }
}

static float read_float(uint32_t at) { uint32_t u=MEM32(at);float f;memcpy(&f,&u,4);return f; }
static void write_float(uint32_t at,float f) { uint32_t u;memcpy(&u,&f,4);MEM32(at)=u; }
/* The last on-screen perspective slot: a cached projection is rebuilt once when
 * the Create-A-Family editor appears or leaves (CS s2_cas_center_enable rule). */
static struct { uint32_t viewer,table,slot; } caf_slot;
void s2_stories_caf_reframe(uint32_t editor)
{
    static uint32_t framed;
    if(editor==framed)return;
    framed=editor;
    unsigned off=binding()->viewer.aspect_offset;
    uint32_t viewer=caf_slot.viewer,slot=caf_slot.slot;
    int rebuild=viewer && void_vm_readable(viewer,off+12) && MEM32(viewer)==caf_slot.table &&
        MEM32(viewer+off-12)==slot && void_vm_writable(slot,0xCC) && !MEM32(slot);
    if(rebuild)MEM8(slot+0xC8)=1; /* The original accessor rebuilds the matrix on its next use. */
    const s2_caf_binding *caf=s2_caf_binding_for(s2_edition()->id);
    uint32_t pane=editor && caf?MEM32(editor+caf->resource):0;
    if(!pane || !void_vm_readable(pane,0x34))pane=0;
    void_log("[caf-frame] %s editor=%08X pane=%d,%d,%d,%d rebuild=%d",binding()->edition,editor,
        pane?(int32_t)MEM32(pane+0x24):0,pane?(int32_t)MEM32(pane+0x28):0,
        pane?(int32_t)MEM32(pane+0x2C):0,pane?(int32_t)MEM32(pane+0x30):0,rebuild);
}
void ORIGINAL(sub_00F1A4D0)(void);
void sub_00F1A4D0(void)
{
    uint32_t viewer=g_ecx, slot=MEM32(g_esp+4), original=0; int apply=0; float k=0;
    s2_caf_mirror_init(s2_edition()->id,s2_controls_caf_view);
    unsigned off=binding()->viewer.aspect_offset;
    if(viewer && slot && void_vm_readable(viewer+off,4) && void_vm_readable(slot,0x40)) {
        static unsigned counts[3];unsigned kind=MEM32(slot);
        if(kind<3 && counts[kind]++<2) void_log("[stories-projection] %s type=%u slot=%08X size=%.3fx%.3f pixel=%.3f screen=%.3f fov=%.3f",binding()->edition,kind,slot,read_float(slot+0x10),read_float(slot+0x14),read_float(slot+0x30),read_float(viewer+off),read_float(slot+0x3C));
    }
    if(viewer && slot && void_vm_readable(viewer+off,4) && void_vm_writable(slot,0x40) && !MEM32(slot)) {
        float width=read_float(slot+0x10),height=read_float(slot+0x14),pixel=read_float(slot+0x30);
        static unsigned probes;
        if(probes++<4) void_log("[stories-projection] %s viewer=%08X slot=%08X width=%.3f height=%.3f pixel=%.3f screen=%.3f fov=%.3f",binding()->edition,viewer,slot,width,height,pixel,read_float(viewer+off),read_float(slot+0x3C));
        float aspect=width/(pixel*height);
        if(!MEM8(slot+4)) aspect*=read_float(viewer+off);
        float fov=read_float(slot+0x3C);
        if(width>0 && height>0 && pixel>0 && aspect>1.347f && aspect<8 && fov>.04f && fov<2.8f) {
            float widened=(float)(2*atan(tan(fov*.5)*(aspect/(4.0/3.0))));
            if(widened>fov && widened<3) {
                original=MEM32(slot+0x3C);write_float(slot+0x3C,widened);apply=1;k=(float)((4.0/3.0)/aspect);
                static unsigned notes;
                if(notes++<4) void_log("[aspect] hor+ %s aspect=%.3f fov=%.3f -> %.3f",binding()->edition,aspect,fov,widened);
            }
        }
    }
    ORIGINAL(sub_00F1A4D0)();
    if(apply && void_vm_writable(slot+0x3C,4)) MEM32(slot+0x3C)=original;
    if(apply && void_vm_readable(viewer,off+12) && MEM32(viewer+off-12)==slot) {
        int pw,ph;s2_physical_size(&pw,&ph);uint32_t vh=MEM32(viewer+off+8);
        if(ph>0 && vh<=16384 && vh*3u>=(uint32_t)ph){caf_slot.viewer=viewer;caf_slot.table=MEM32(viewer);caf_slot.slot=slot;}
    }
    if(apply && s2_controls_caf_view()) s2_caf_frame_shift(binding()->edition,viewer,slot,off,k);
}

static unsigned drawing_depth;
/* Action icons float directly under the desktop. They do not inherit the
 * original controls panel's visibility when the game hides its HUD for a
 * story film. Read that existing UI policy at paint time; do not alter any
 * queued action, window flags, camera object or simulation state. */
static uint32_t direct_child(uint32_t parent,uint32_t id,uint32_t table)
{
    if(!parent || !void_vm_readable(parent,0x5C)) return 0;
    uint32_t list=MEM32(parent+0x54);
    if(!list || !void_vm_readable(list,4)) return 0;
    uint32_t head=MEM32(list);
    if(!head || !void_vm_readable(head,4)) return 0;
    uint32_t node=MEM32(head);
    for(unsigned n=0;node && node!=head && n<256;++n) {
        if(!void_vm_readable(node,12)) break;
        uint32_t child=MEM32(node+8),next=MEM32(node);
        if(child && void_vm_readable(child,0x5C) && MEM32(child+0x58)==parent && MEM32(child+0x10)==id && (!table || MEM32(child)==table)) return child;
        if(next==node) break;
        node=next;
    }
    return 0;
}
/* Reads the original HUD flag below WINDOW's desktop: 1 visible, 0 hidden,
 * -1 outside the live-game HUD. Every flip of the flag is logged exactly once
 * (plain void_log, no limiter, no counter) whoever samples it: the action icon
 * paint below and, once per outermost UI paint, sub_006CA77E. The second
 * sampler matters because a cinematic can start and end while no action icon
 * is queued, so the icon path alone misses the flip (render round 8, P7).
 * Device QA greps this line for `HUD visible=0` / `HUD visible=1`. */
static int hud_last=-1;
static int hud_sample(uint32_t window)
{
    uint32_t desktop=window;
    for(unsigned n=0;n<8;++n) {
        if(!void_vm_readable(desktop,0x5C)) return -1;
        uint32_t parent=MEM32(desktop+0x58);
        if(!parent) break;
        desktop=parent;
    }
    const stories_bindings *b=binding();
    uint32_t game=direct_child(desktop,b->hud.game_root_id,0);
    if(!game || !void_vm_readable(game,0xDC)) return -1; /* A different desktop is outside the live-game HUD. */
    uint32_t controls=direct_child(game,b->hud.controls_id,b->hud.controls_table);
    int visible=controls && void_vm_readable(controls,0xDC) &&
        (MEM32(controls+0xD8)&1) && (MEM32(game+0xD8)&1);
    if(hud_last!=visible) {
        hud_last=visible;
        void_log("[stories-cutscene] %s original HUD visible=%d game=%08X controls=%08X id=%08X",b->edition,visible,game,controls,b->hud.controls_id);
    }
    return visible;
}
static int hud_visible(uint32_t icon)
{
    int visible=hud_sample(icon);
    return visible<0 ? 1 : visible;
}
static int is_loading_parent(uint32_t parent)
{
    const stories_bindings *b=binding();
    if(!parent || !void_vm_readable(parent,0x14)) return 0;
    uint32_t id=MEM32(parent+0x10);
    return id==b->loading.parent_ids[0] || id==b->loading.parent_ids[1];
}
static int loading_visible(void)
{
    const stories_bindings *b=binding();uint32_t w=loading_window;
    if(!w || !void_vm_readable(w,0xDC) || MEM32(w)!=b->loading.animation_table || !(MEM32(w+0xD8)&1)) return 0;
    uint32_t parent=MEM32(w+0x58);
    if(!is_loading_parent(parent)) return 0;
    for(unsigned n=0;parent && n<8;++n) {
        if(!void_vm_readable(parent,0xDC) || !(MEM32(parent+0xD8)&1)) return 0;
        parent=MEM32(parent+0x58);
    }
    return parent==0;
}
void ORIGINAL(sub_006CA77E)(void);
void sub_006CA77E(void)
{
    uint32_t window=g_ecx;
    ++drawing_depth;ORIGINAL(sub_006CA77E)();--drawing_depth;
    if(!drawing_depth) {
        hud_sample(window); /* Logs a HUD flip even when no action icon paints. */
        int loading=loading_visible();
        if(atomic_exchange(&loading_cover,loading)!=loading)
            void_log("[stories-loading] %s full-display port cover=%d (original loading animation retains its proportions)",binding()->edition,loading);
    }
}
/* Fullscreen resources from ui.package: chooser aerial 0DA36C7D and
 * loading backdrop AD374993. Other unnamed loading images qualify only
 * beneath a parent already spanning the entire desktop; modal photographs,
 * portraits, movie windows and ordinary BMP controls keep their layout. */
static int backdrop_candidate(uint32_t window)
{
    const stories_bindings *b=binding();
    if(movie_opening || !window || !void_vm_readable(window,0x10C) || MEM32(window)!=b->bitmap.table ||
       !MEM32(window+b->bitmap.image_offset)) return 0;
    if(window==movie_window && (movie_visible || MEM32(window+b->bitmap.image_offset)==movie_image)) return 0;
    uint32_t id=MEM32(window+0x10);
    if(id==0x0DA36C7Du || id==0xAD374993u) return 1;
    if(id) return 0;
    uint32_t parent=MEM32(window+0x58);
    if(!parent || !void_vm_readable(parent,0x34)) return 0;
    int w,h;s2_game_resolution(&w,&h);
    int pw=(int32_t)(MEM32(parent+0x2C)-MEM32(parent+0x24));
    int ph=(int32_t)(MEM32(parent+0x30)-MEM32(parent+0x28));
    int left=(int32_t)MEM32(window+0x24),top=(int32_t)MEM32(window+0x28);
    int right=(int32_t)MEM32(window+0x2C),bottom=(int32_t)MEM32(window+0x30);
    return pw>=w-2 && ph>=h-2 && top<=2 && bottom>=h-2 &&
        right-left>=h && right-left<=w+256;
}
static unsigned backdrop_layout_depth;
static void backdrop_layout(uint32_t window)
{
    if(backdrop_layout_depth || !backdrop_candidate(window)) return;
    int w,h;s2_game_resolution(&w,&h);
    uint32_t parent=MEM32(window+0x58);
    if(!parent || !void_vm_readable(parent,0x34)) return;
    int sized=MEM32(window+0x24)==0 && MEM32(window+0x28)==0 &&
        MEM32(window+0x2C)==(uint32_t)w && MEM32(window+0x30)==(uint32_t)h;
    if(sized && !(MEM32(window+0xD8)&0x20)) return;
    void_regs saved;void_regs_save(&saved);++backdrop_layout_depth;
    /* Select the desktop canvas before subtree painting binds a pbuffer. */
    if(MEM32(window+0xD8)&0x20) {
        uint32_t flag[]={0x20,0};call(window,binding()->window.flags,2,flag);
    }
    uint32_t x=0u-MEM32(parent+0x24),y=0u-MEM32(parent+0x28);
    uint32_t rect[]={x,y,x+(uint32_t)w,y+(uint32_t)h};
    if(!sized) call(window,binding()->window.area,4,rect);
    --backdrop_layout_depth;void_regs_load(&saved);
}
void ORIGINAL(sub_006D6DCB)(void);
void sub_006D6DCB(void)
{
    uint32_t window=g_ecx;
    static uint32_t noted[16];static unsigned note_count;
    if(void_vm_readable(window,0x10C)) {
        int dw,dh;s2_game_resolution(&dw,&dh);
        int width=(int32_t)(MEM32(window+0x2C)-MEM32(window+0x24));
        int height=(int32_t)(MEM32(window+0x30)-MEM32(window+0x28));
        if(width>=dh-2 && height>=dh-2 && note_count<16) {
            unsigned n;for(n=0;n<note_count && noted[n]!=window;++n) {}
            if(n==note_count) {
                noted[note_count++]=window;uint32_t parent=MEM32(window+0x58);if(!void_vm_readable(parent,0x34)) parent=0;
                void_log("[stories-backdrop] %s bitmap=%08X id=%08X rect=%d,%d %dx%d parent=%08X parent-rect=%d,%d %dx%d",binding()->edition,window,MEM32(window+0x10),(int32_t)MEM32(window+0x24),(int32_t)MEM32(window+0x28),width,height,parent,parent?(int32_t)MEM32(parent+0x24):0,parent?(int32_t)MEM32(parent+0x28):0,parent?(int32_t)(MEM32(parent+0x2C)-MEM32(parent+0x24)):0,parent?(int32_t)(MEM32(parent+0x30)-MEM32(parent+0x28)):0);
            }
        }
    }
    if(!backdrop_candidate(window)) { ORIGINAL(sub_006D6DCB)();return; }
    const stories_bindings *b=binding();
    uint32_t canvas=MEM32(window+b->bitmap.canvas_offset),image=MEM32(window+b->bitmap.image_offset);
    if(!canvas || !image || !void_vm_writable(g_esp-48,48)) { ORIGINAL(sub_006D6DCB)();return; }
    void_regs saved;void_regs_save(&saved);
    uint32_t source=call(image,0x30,0,NULL);
    if(!void_vm_readable(source,16)) { void_regs_load(&saved);ORIGINAL(sub_006D6DCB)();return; }
    int l=(int32_t)MEM32(source),t=(int32_t)MEM32(source+4);
    int r=(int32_t)MEM32(source+8),bottom=(int32_t)MEM32(source+12);
    int w,h;s2_game_resolution(&w,&h);
    if(r<=l || bottom<=t || w<=0 || h<=0) { void_regs_load(&saved);ORIGINAL(sub_006D6DCB)();return; }
    if(r-l==1044 && bottom-t==788) { l+=10;t+=10;r-=10;bottom-=10; }
    int sw=r-l,sh=bottom-t;
    if((int64_t)sw*h>(int64_t)sh*w) { int span=(int)((int64_t)sh*w/h);l+=(sw-span)/2;r=l+span; }
    else { int span=(int)((int64_t)sw*h/w);t+=(sh-span)/2;bottom=t+span; }
    uint32_t scratch=g_esp-48;g_esp=scratch;
    uint32_t rects[]={(uint32_t)l,(uint32_t)t,(uint32_t)r,(uint32_t)bottom,0,0,(uint32_t)w,(uint32_t)h};
    for(unsigned n=0;n<8;++n) MEM32(scratch+4*n)=rects[n];
    uint32_t clip=scratch+16;call(canvas,0x90,1,&clip);
    if(!(MEM8(window+0x108)&2)) { uint32_t color=call(window,b->bitmap.color_slot,0,NULL);call(canvas,0x54,1,&color); }
    uint32_t args[]={image,scratch,scratch+16};call(canvas,0x9C,3,args);
    static unsigned notes;
    if(notes++<8) void_log("[stories-backdrop] %s id=%08X cover %dx%d in %dx%d",b->edition,MEM32(window+0x10),sw,sh,w,h);
    void_regs_load(&saved);g_eax=(g_eax&0xFFFFFF00u)|1u;g_esp+=4;
}
void ORIGINAL(sub_006CA0FB)(void);
void sub_006CA0FB(void)
{
    if(drawing_depth && void_vm_readable(g_ecx,0x5C) && MEM32(g_ecx)==binding()->action_icon.table && !hud_visible(g_ecx)) {
        static unsigned notes;
        if(notes++<4) void_log("[stories-cutscene] %s action icon omitted from cinematic paint",binding()->edition);
        g_eax=(g_eax&0xFFFFFF00u)|1u;g_esp+=8;return;
    }
    if(void_vm_readable(g_ecx,0xDC) && MEM32(g_ecx)==binding()->loading.animation_table) {
        uint32_t parent=MEM32(g_ecx+0x58);
        if(is_loading_parent(parent))
            loading_window=g_ecx;
    }
    static uint32_t large[32];static unsigned large_count;
    if(void_vm_readable(g_ecx,0x10C) && large_count<32) {
        int dw,dh;s2_game_resolution(&dw,&dh);
        int width=(int32_t)(MEM32(g_ecx+0x2C)-MEM32(g_ecx+0x24));
        int height=(int32_t)(MEM32(g_ecx+0x30)-MEM32(g_ecx+0x28));
        if(height>=dh-2 && width>=dh-2) {
            unsigned n;for(n=0;n<large_count && large[n]!=g_ecx;++n) {}
            if(n==large_count) {
                large[large_count++]=g_ecx;
                void_log("[stories-layout] %s window=%08X table=%08X id=%08X rect=%d,%d %dx%d parent=%08X flags=%08X",binding()->edition,g_ecx,MEM32(g_ecx),MEM32(g_ecx+0x10),(int32_t)MEM32(g_ecx+0x24),(int32_t)MEM32(g_ecx+0x28),width,height,MEM32(g_ecx+0x58),MEM32(g_ecx+0xD8));
            }
        }
    }
    backdrop_layout(g_ecx);
    ORIGINAL(sub_006CA0FB)();
}

/* -------------------------------------------------------- adaptive interface
 * Port of Castaway's s2_fit_tick, s2_touch_cs_ui_layout, cs_fit_window and of
 * its hooks 00708CC1, 00592668, 005DC506, 005D1482, 00593C11 and 00F402B0.
 * During lot play the UI root is laid out on a lower canvas and only the
 * finished screen UI is magnified. The logical desktop and the D3D device
 * stay, so a change costs one SetArea and no device reset. With the option off
 * the factor is 1.0 and only the material rule of a live scale change remains.
 * Every entry is a unique masked match of the CS function in the original
 * SimsPS.exe / SimsLS.exe (build/gen114/adaptps/homolog.py); all of them are
 * reached through vtables only, so the dispatch hook sees every call. */
typedef struct {
    uint32_t mouse, game_mouse, tool_point, town_point, scene_draw, area[2];
    uint32_t reset_event, reset_base, reset_init, reset_table;
    uint16_t area_slot;
    uint32_t vertices_kept, indices_kept, lot_event, lot_record;
} adaptive_sites;
static const adaptive_sites adaptive_editions[]={
    {0x006ED90Du,0x0058262Bu,0x005CA0ABu,0x005BFB9Au,0x00583B47u,{0x006AF3A2u,0x006B9E16u},0x00ED39C0u,0x00ED31B0u,0x00ED2510u,0x01211618u,0x100,0x00645FE0u,0x00646200u,0x00E35490u,0x00E34A10u},
    {0x006B9D18u,0x00565AA3u,0x005A3F59u,0x0059ADADu,0x00566EA1u,{0x0067BD52u,0x006862ACu},0x00E60AE0u,0x00E60330u,0x00E5F600u,0x0115CB20u,0xDC,0x00612F50u,0x00613090u,0x00DC3990u,0x00DC2F10u},
};
#if defined(VOID_PETSTORIES)
#define ADAPTIVE (&adaptive_editions[0])
#else
#define ADAPTIVE (&adaptive_editions[1])
#endif
typedef void (*adaptive_fn)(void);
int s2_font_drawing(void);
static adaptive_fn adaptive_mouse,adaptive_game,adaptive_tool,adaptive_town,adaptive_scene,adaptive_reset;
/* lot_retain: 0 kept, otherwise why the original full rebuild has to run. */
enum { LOT_KEPT, LOT_FAILED, LOT_NO_BUFFER, LOT_PARTS, LOT_RECORD, LOT_REASONS };
static adaptive_fn lot_vertices,lot_indices,lot_event;static unsigned lot_kept,lot_refused[LOT_REASONS];
static int adaptive_on;
static double adaptive_factor=1.0;
static _Thread_local unsigned adaptive_scene_depth;
static _Thread_local uint32_t adaptive_scene_window;
double s2_stories_ui_factor(void){return adaptive_factor;}
/* A window of the interface paints now, and not the 3D window inside its tree. Without the proof of
 * where the 3D window paints (scene_start.c) nothing counts as interface: the picture stays whole. */
int s2_stories_ui_drawing(void)
{return s2_scene_paint_known()&&!s2_scene_painting()&&!adaptive_scene_depth&&(drawing_depth||s2_font_drawing());}
int s2_stories_ui_scaled_draw(void)
{return adaptive_factor>1.0&&!adaptive_scene_depth&&(drawing_depth||s2_font_drawing());}

struct adaptive_scope { uint32_t event;struct adaptive_scope *previous;int scaled;int32_t x,y,lx,ly;int world; };
static _Thread_local struct adaptive_scope *adaptive_active;
static struct {int32_t lx,ly,x,y;} adaptive_points[16];
static unsigned adaptive_next;
int s2_stories_recent_pixel(int32_t lx,int32_t ly,int32_t *x,int32_t *y)
{
    if(adaptive_factor<=1.0)return 0;
    for(unsigned n=0;n<16u&&n<adaptive_next;++n){
        unsigned i=(adaptive_next-1u-n)%16u;
        if(adaptive_points[i].lx==lx&&adaptive_points[i].ly==ly){*x=adaptive_points[i].x;*y=adaptive_points[i].y;return 1;}
    }
    return 0;
}
/* The manager's inverse mouse transform (CS 00708CC1): x/y at event+4/+8, type
 * 20 has none. One transform per record, also across nested dispatch. */
static void adaptive_mouse_hook(void)
{
    uint32_t event=void_vm_readable(g_esp,8)?MEM32(g_esp+4):0;int repeated=0;
    for(struct adaptive_scope *s=adaptive_active;s;s=s->previous)if(s->event==event){repeated=1;break;}
    int scaled=!repeated&&adaptive_factor>1.0&&event&&void_vm_readable(event,12)&&MEM32(event)!=20;
    uint32_t ox=0,oy=0;int32_t x=0,y=0,lx=0,ly=0;
    if(scaled){
        ox=MEM32(event+4);oy=MEM32(event+8);x=(int32_t)ox;y=(int32_t)oy;
        /* The manager posts its stored, already logical point again as a move. */
        int32_t rx,ry;if(MEM32(event)==13&&s2_stories_recent_pixel(x,y,&rx,&ry)){x=rx;y=ry;}
        lx=(int32_t)(x/adaptive_factor);ly=(int32_t)(y/adaptive_factor);
        MEM32(event+4)=(uint32_t)lx;MEM32(event+8)=(uint32_t)ly;
        unsigned i=adaptive_next++%16u;
        adaptive_points[i].lx=lx;adaptive_points[i].ly=ly;adaptive_points[i].x=x;adaptive_points[i].y=y;
    }
    struct adaptive_scope current={event,adaptive_active,scaled,x,y,lx,ly,0};
    adaptive_active=&current;
    adaptive_mouse();
    adaptive_active=current.previous;
    if(scaled){MEM32(event+4)=ox;MEM32(event+8)=oy;}
}
/* The game window (CS 00592668) consumes desktop pixels, not logical UI points. */
static void adaptive_game_hook(void)
{
    uint32_t event=void_vm_readable(g_esp,8)?MEM32(g_esp+4):0;
    uint32_t type=event&&void_vm_readable(event,4)?MEM32(event):0;
    struct adaptive_scope *s=adaptive_active;
    while(s&&s->event!=event)s=s->previous;
    int conv=(type==7||type==10||type==13)&&s&&s->scaled&&void_vm_writable(event,12)&&
        (int32_t)MEM32(event+4)==s->lx&&(int32_t)MEM32(event+8)==s->ly;
    if(conv){MEM32(event+4)=(uint32_t)s->x;MEM32(event+8)=(uint32_t)s->y;++s->world;}
    adaptive_game();
    if(conv){--s->world;if(void_vm_writable(event,12)){MEM32(event+4)=(uint32_t)s->lx;MEM32(event+8)=(uint32_t)s->ly;}}
}
/* World tools project desktop pixels. A point that is already one stays; a
 * logical one gets its exact finger pixel back (CS cs_tool_logical_point and
 * cs_world_screen_point). */
static void adaptive_pixel(int32_t *x,int32_t *y)
{
    for(struct adaptive_scope *s=adaptive_active;s;s=s->previous){
        if(!s->scaled)continue;
        if(s->world&&s->x==*x&&s->y==*y)return;
        if(s->lx==*x&&s->ly==*y){*x=s->x;*y=s->y;return;}
    }
    for(unsigned n=0;n<16u&&n<adaptive_next;++n){
        unsigned i=(adaptive_next-1u-n)%16u;
        if(adaptive_points[i].lx==*x&&adaptive_points[i].ly==*y){*x=adaptive_points[i].x;*y=adaptive_points[i].y;return;}
        if(adaptive_points[i].x==*x&&adaptive_points[i].y==*y)return;
    }
    *x=(int32_t)(*x*adaptive_factor);*y=(int32_t)(*y*adaptive_factor);
}
static void adaptive_tool_hook(void)
{
    uint32_t point=void_vm_readable(g_esp,16)?MEM32(g_esp+12):0,tool=g_ecx;
    uint32_t vt=tool&&void_vm_readable(tool,4)?MEM32(tool):0;int32_t x=0,y=0;
    int rewrite=adaptive_factor>1.0&&!s2_fill_direct()&&vt&&void_vm_readable(vt,0x24)&&
        MEM32(vt+0x20)==ADAPTIVE->tool_point&&point&&void_vm_writable(point,8);
    if(rewrite){
        x=(int32_t)MEM32(point);y=(int32_t)MEM32(point+4);adaptive_pixel(&x,&y);
        MEM32(point)=(uint32_t)x;MEM32(point+4)=(uint32_t)y;
    }
    adaptive_tool();
    /* The router samples the published copy as its next cursor point. */
    if(rewrite&&void_vm_readable(tool,0x1C)&&MEM32(tool)==vt){MEM32(tool+0x14)=(uint32_t)x;MEM32(tool+0x18)=(uint32_t)y;}
}
static void adaptive_scene_hook(void)
{
    uint32_t previous=adaptive_scene_window;
    adaptive_scene_window=g_ecx;++adaptive_scene_depth;
    adaptive_scene();
    --adaptive_scene_depth;adaptive_scene_window=previous;
}
/* The scene window's whole-window clear passes its logical rectangle to the
 * scene renderer (CS s2_ui_scene_clear_rect). */
int s2_ui_scene_clear_rect(uint32_t rect[4])
{
    uint32_t window=adaptive_scene_window;
    if(adaptive_factor<=1.0||!window||!void_vm_readable(window,0x34)||MEM32(window+0x24)||MEM32(window+0x28))return 0;
    for(unsigned i=0;i<4;++i)if(rect[i]!=MEM32(window+0x24+4*i))return 0;
    int w,h;s2_game_resolution(&w,&h);
    if(rect[2]>(uint32_t)w||rect[3]>(uint32_t)h)return 0;
    rect[2]=(uint32_t)w;rect[3]=(uint32_t)h;return 1;
}
/* Reset listener (CS 00F40C10 -> 00F402B0): base handler, rebuild of the device
 * buffers, then a parse of every material. Only the tagged dimensions-only UI
 * reset keeps the definitions; the later scene rebind still runs. */
static void adaptive_reset_hook(void)
{
    uint32_t self=g_ecx,sp=g_esp,id=void_vm_readable(sp,20)?MEM32(sp+4):0,event=id?MEM32(sp+12):0;
    if(id!=0xCA7CCBBCu||!void_vm_readable(self,0x111)||MEM32(self)!=ADAPTIVE->reset_table||!event||
        !void_vm_readable(event,8)||MEM32(event+4)!=1||!s2_ui_take_material_resize()){adaptive_reset();return;}
    uint32_t args[4]={id,MEM32(sp+8),event,MEM32(sp+16)};
    void_call_guest_this(ADAPTIVE->reset_base,self,4,args);
    g_eax=void_call_guest_this(ADAPTIVE->reset_init,self,0,NULL);
    void_log("[settings] %s UI resize: retained material definitions",binding()->edition);
    g_esp=sp+20;
}
/* Lot geometry on a UI scale change (PS 00663080 Reset): the game destroys every D3DPOOL_DEFAULT resource first, and each
 * floor, wall and roof object then makes its buffers again from the lot data: 2-3 s on a phone. The port's Reset keeps the
 * buffers and their contents, so before it they answer "I survive", as managed ones do. State blocks do not survive (the
 * wrapper always says no), and they hold the buffers of a part: the original builder records them again. */
static void lot_survives(adaptive_fn original)
{
    original();
    if(s2_ui_reset_ahead())g_eax=1;
}
static void lot_vertices_hook(void){lot_survives(lot_vertices);}
static void lot_indices_hook(void){lot_survives(lot_indices);}
/* Resource wrappers: +14 is the D3D object, cleared when the game destroys it. */
static int lot_alive(uint32_t resource){return resource&&void_vm_readable(resource,0x18)&&MEM32(resource+0x14)!=0;}
static int lot_retain(uint32_t self)
{
    /* +BC indices, +C0 and optional +C4/+C8 vertices, +7C..+80 parts of 7C bytes. +12C: the build failed. +12D: it was finished
     * for drawing (PS 00E35650, LS 00DC3B50 end with +12D = !+12C); an object without it is finished by its first drawing. */
    if(!void_vm_writable(self,0x130)||MEM8(self+0x12C))return LOT_FAILED;
    if(!lot_alive(MEM32(self+0xBC))||!lot_alive(MEM32(self+0xC0))||(MEM32(self+0xC4)&&!lot_alive(MEM32(self+0xC4)))||
        (MEM32(self+0xC8)&&!lot_alive(MEM32(self+0xC8))))return LOT_NO_BUFFER;
    uint32_t part=MEM32(self+0x7C),end=MEM32(self+0x80);int blocks=0;
    if(end<part||(end-part)%0x7Cu||(end>part&&!void_vm_writable(part,end-part)))return LOT_PARTS;
    for(;part!=end;part+=0x7Cu)for(unsigned slot=0x64;slot<=0x68;slot+=4){
        uint32_t block=MEM32(part+slot);
        if(!block)continue;
        MEM32(part+slot)=0;blocks=1;
        void_call_guest_this(MEM32(MEM32(block)+8),block,0,NULL);
    }
    uint32_t args[2]={1,1};
    return !blocks||(void_call_guest_this(ADAPTIVE->lot_record,self,2,args)&255u)?LOT_KEPT:LOT_RECORD;
}
static void lot_event_hook(void)
{
    uint32_t self=g_ecx,sp=g_esp,event=void_vm_readable(sp,20)&&MEM32(sp+4)==0xCA7CCBBCu?MEM32(sp+12):0;
    if(!event||!void_vm_readable(event,8)||MEM32(event+4)!=1||!s2_ui_dimensions_reset()){lot_event();return;}
    void_regs saved;void_regs_save(&saved);
    int refused=lot_retain(self);
    void_regs_load(&saved);
    if(refused){++lot_refused[refused];lot_event();return;}
    ++lot_kept;g_eax=1;g_esp=sp+20;
}
static uint32_t adaptive_setter(uint32_t window)
{
    uint32_t vt=window&&void_vm_readable(window,0x5C)?MEM32(window):0;
    uint32_t set=vt&&void_vm_readable(vt+ADAPTIVE->area_slot,4)?MEM32(vt+ADAPTIVE->area_slot):0;
    return set==ADAPTIVE->area[0]||set==ADAPTIVE->area[1]?set:0;
}
static int adaptive_apply(uint32_t root,double factor,int w,int h)
{
    uint32_t set=adaptive_setter(root);
    if(!set||MEM32(root+0x24)||MEM32(root+0x28))return 0;
    int resize=MEM32(root+0x2C)!=(uint32_t)w||MEM32(root+0x30)!=(uint32_t)h;
    if(!resize&&factor==adaptive_factor)return 0;
    uint64_t start=void_monotonic_ns();
    if(resize){uint32_t bounds[4]={0,0,(uint32_t)w,(uint32_t)h};void_call_guest_this(set,root,4,bounds);}
    if(MEM32(root+0x2C)!=(uint32_t)w||MEM32(root+0x30)!=(uint32_t)h){
        static unsigned rejected;if(rejected++<8)void_log("[ui-layout] %s root kept %ux%u, wanted %dx%d",binding()->edition,MEM32(root+0x2C),MEM32(root+0x30),w,h);
        return 0;
    }
    adaptive_factor=factor;adaptive_next=0;
    void_log("[ui-layout] %s scale %.4f root %dx%d in %.3f ms (no device reset)",binding()->edition,factor,w,h,(double)(void_monotonic_ns()-start)/1e6);
    return 1;
}
/* CS ui_bounded_factor with its lot floors 1024 x 360, relative to the desktop
 * that s2_stories_scale_resolution keeps for menus and dialogs (600 high). */
double s2_stories_compact(int w,int h,int pw,int ph,int scale,int *lw,int *lh)
{
    *lw=w;*lh=h;if(w<1024||h<360||pw<=0||ph<=0)return 1.0;
    double f=scale/100.0;
    if(f*1024>pw)f=(double)pw/1024;
    if(f*360>ph)f=(double)ph/360;
    if(f<1)f=1;
    f*=(double)w/pw;
    if(f<1.02)return 1.0;
    *lw=(int)ceil(w/f-1e-6)&~1;*lh=(int)ceil(h/f-1e-6)&~1;
    if(*lw<1024)*lw=1024;
    if(*lh<360)*lh=360;
    return f;
}
/* Modeless windows (lesson cards, notices) keep the place that the game computed for the full desktop. One that rests
 * inside the desktop but past the edge of the compact root is moved back. Two equal passes 250 ms apart keep a sliding
 * window alone; a panel parked exactly at an edge stays there. */
static void adaptive_keep_children(uint32_t root,int fullw,int fullh)
{
    static struct{uint32_t window;int l,t;}seen[16];static uint64_t next;static unsigned logged;
    uint64_t now=void_monotonic_ns();if(now<next)return;
    next=now+UINT64_C(250000000);
    if(!void_vm_readable(root,0x5C))return;
    int w=(int)MEM32(root+0x2C),h=(int)MEM32(root+0x30);unsigned count=0;
    struct{uint32_t window;int l,t;}found[16];
    uint32_t list=MEM32(root+0x54),head=list&&void_vm_readable(list,4)?MEM32(list):0;
    uint32_t node=head&&void_vm_readable(head,12)?MEM32(head):0;
    for(unsigned n=0;node&&node!=head&&n<256&&count<16&&void_vm_readable(node,12);++n){
        uint32_t child=MEM32(node+8);node=MEM32(node);
        if(!child||!void_vm_readable(child,0x5C)||MEM32(child+0x58)!=root||!adaptive_setter(child))continue;
        int l=(int32_t)MEM32(child+0x24),t=(int32_t)MEM32(child+0x28),r=(int32_t)MEM32(child+0x2C),b=(int32_t)MEM32(child+0x30);
        if(l<0||t<0||r<=l||b<=t||r>fullw||b>fullh||r-l>w||b-t>h||l==w||t==h||(r<=w&&b<=h))continue;
        found[count].window=child;found[count].l=l;found[count++].t=t;
    }
    for(unsigned i=0;i<count;++i)for(unsigned k=0;k<16;++k)
        if(seen[k].window==found[i].window&&seen[k].l==found[i].l&&seen[k].t==found[i].t){
            uint32_t child=found[i].window,set=void_vm_readable(child,0x5C)&&MEM32(child+0x58)==root?adaptive_setter(child):0;
            if(!set)break;
            int cw=(int)(MEM32(child+0x2C)-MEM32(child+0x24)),ch=(int)(MEM32(child+0x30)-MEM32(child+0x28));
            int x=found[i].l+cw>w?w-cw:found[i].l,y=found[i].t+ch>h?h-ch:found[i].t;
            uint32_t bounds[4]={(uint32_t)x,(uint32_t)y,(uint32_t)(x+cw),(uint32_t)(y+ch)};
            void_call_guest_this(set,child,4,bounds);
            if(logged++<16)void_log("[fit] %s window %dx%d moved from %d,%d to %d,%d in %dx%d",binding()->edition,cw,ch,found[i].l,found[i].t,x,y,w,h);
            break;
        }
    memset(seen,0,sizeof seen);
    for(unsigned i=0;i<count;++i){seen[i].window=found[i].window;seen[i].l=found[i].l;seen[i].t=found[i].t;}
}
#if defined(VOID_PETSTORIES)
static const s2_panel_sites panels={0x00596D80u,0x84,0x54,0xA0};
#else
static const s2_panel_sites panels={0x00576BD1u,0x7C,0xE4,0x56};
#endif
static adaptive_fn panel_width;
static void panel_width_hook(void){s2_panel_note(&panels,g_ecx);panel_width();}
/* Owner thread, idle manager. play = committed Live/Buy/Build lot mode. */
int s2_stories_fit_tick(uint32_t root,int play)
{
    static int shown=-1;static uint64_t since;
    if(!adaptive_on)return 0;
    int w,h,sw,sh,pw,ph,lw,lh;s2_game_resolution(&w,&h);void_input_screen_size(&sw,&sh);s2_physical_size(&pw,&ph);
    if(sw!=w||sh!=h)return 0; /* a canvas resize is still queued */
    play=play&&hud_last==1; /* a cinematic keeps the full layout */
    if(play!=shown){shown=play;since=void_monotonic_ns();}
    if(adaptive_factor>1.0?!play:play)if(void_monotonic_ns()-since<UINT64_C(200000000))return 0;
    double factor=s2_stories_compact(w,h,pw,ph,s2_stories_scale_value(),&lw,&lh);
    if(!play){factor=1.0;lw=w;lh=h;if(adaptive_factor==1.0)return 0;}
    else if(factor==1.0&&adaptive_factor==1.0)return 0;
    int moved=adaptive_apply(root,factor,lw,lh);
    if(!moved&&adaptive_factor>1.0)adaptive_keep_children(root,w,h);
    if(adaptive_factor>1.0)for(unsigned n=0,i;n<16&&(i=s2_panel_over(&panels,MEM32(root+4),root))!=0;++n){
        s2_panel_layout(&panels,i,root,binding()->edition);moved=1;
    }
    return moved;
}
/* A HUD flyout keeps the layout (rule: s2_ui_flyout). */
int s2_stories_modal_panel(uint32_t manager,uint32_t root,uint32_t window)
{
    if(adaptive_factor<=1.0||!s2_ui_flyout(manager,root,window))return 0;
    int l=(int32_t)MEM32(window+0x24),t=(int32_t)MEM32(window+0x28),r=(int32_t)MEM32(window+0x2C),b=(int32_t)MEM32(window+0x30);
    int w=(int32_t)MEM32(root+0x2C),h=(int32_t)MEM32(root+0x30);
    void_log("[fit] %s panel %X %dx%d at %d,%d stays in %dx%d",binding()->edition,MEM32(window+0x10),r-l,b-t,l,t,w,h);
    return 1;
}
/* Before RunModal: a dialog needs the full layout; keep a centred window
 * centred and clamp any other one (CS cs_fit_window). */
int s2_stories_modal_fit(uint32_t manager,uint32_t root,uint32_t window)
{
    if(adaptive_factor<=1.0||!root)return 0;
    void_regs saved;void_regs_save(&saved);
    int ow=(int)MEM32(root+0x2C),oh=(int)MEM32(root+0x30),w,h;s2_game_resolution(&w,&h);
    int changed=adaptive_apply(root,1.0,w,h);uint32_t set=adaptive_setter(window);
    if(changed&&set&&window!=root&&MEM32(window+4)==manager&&(!MEM32(window+0x58)||MEM32(window+0x58)==root)){
        int l=(int32_t)MEM32(window+0x24),t=(int32_t)MEM32(window+0x28);
        /* Original unsigned centring underflows on a low root; the span stays valid. */
        uint32_t cw=MEM32(window+0x2C)-(uint32_t)l,ch=MEM32(window+0x30)-(uint32_t)t;
        if(cw&&ch&&cw<=(uint32_t)w&&ch<=(uint32_t)h){
            int64_t cx=(int32_t)(2u*(uint32_t)l+cw-(uint32_t)ow),cy=(int32_t)(2u*(uint32_t)t+ch-(uint32_t)oh);
            int mx=w-(int)cw,my=h-(int)ch;
            int x=cx>=-2&&cx<=2?mx/2:l<0?0:l>mx?mx:l,y=cy>=-2&&cy<=2?my/2:t<0?0:t>my?my:t;
            uint32_t bounds[4]={(uint32_t)x,(uint32_t)y,(uint32_t)x+cw,(uint32_t)y+ch};
            if(x!=l||y!=t)void_call_guest_this(set,window,4,bounds);
            void_log("[fit] %s dialog %ux%u in %dx%d at %d,%d",binding()->edition,cw,ch,w,h,x,y);
        }
    }
    void_regs_load(&saved);
    return changed;
}
/* The game laid its root out for a new canvas. */
void s2_ui_resized(void)
{
    adaptive_factor=1.0;adaptive_next=0;
    const unsigned *no=lot_refused,again=no[LOT_FAILED]+no[LOT_NO_BUFFER]+no[LOT_PARTS]+no[LOT_RECORD];
    if(lot_kept||again)void_log("[resize] %s lot geometry: %u objects kept, %u built again (%u failed before, %u without a buffer, %u parts, %u not recorded)",
        binding()->edition,lot_kept,again,no[LOT_FAILED],no[LOT_NO_BUFFER],no[LOT_PARTS],no[LOT_RECORD]);
    lot_kept=0;memset(lot_refused,0,sizeof lot_refused);
}
static int adaptive_hook(uint32_t va,adaptive_fn wrapper,adaptive_fn *original)
{
    *original=void_dispatch_find(va);
    if(!*original)return 0;
    void_dispatch_add(va,wrapper);return 1;
}
void s2_stories_adaptive_init(void)
{
    const adaptive_sites *a=ADAPTIVE;const char *value=getenv("PORT_OPTION_ADAPTIVE_UI");
    int retained=void_dispatch_find(a->reset_base)&&void_dispatch_find(a->reset_init)&&void_vm_readable(a->reset_table+0xC,4)&&
        MEM32(a->reset_table+0xC)==a->reset_event&&adaptive_hook(a->reset_event,adaptive_reset_hook,&adaptive_reset);
    /* All or nothing: a kept object needs kept buffers. */
    int lot=void_dispatch_find(a->lot_record)&&void_dispatch_find(a->vertices_kept)&&
        void_dispatch_find(a->indices_kept)&&void_dispatch_find(a->lot_event)&&
        adaptive_hook(a->vertices_kept,lot_vertices_hook,&lot_vertices)&&adaptive_hook(a->indices_kept,lot_indices_hook,&lot_indices)&&
        adaptive_hook(a->lot_event,lot_event_hook,&lot_event);
    int wanted=value&&!strcmp(value,"1"),hooks=0;
    if(wanted){
        hooks=adaptive_hook(a->mouse,adaptive_mouse_hook,&adaptive_mouse)+adaptive_hook(a->game_mouse,adaptive_game_hook,&adaptive_game)+
            adaptive_hook(a->tool_point,adaptive_tool_hook,&adaptive_tool)+adaptive_hook(a->scene_draw,adaptive_scene_hook,&adaptive_scene);
        adaptive_on=hooks==4&&void_dispatch_find(a->area[0])&&void_dispatch_find(a->area[1]);
        if(adaptive_on&&!adaptive_hook(panels.width,panel_width_hook,&panel_width))void_log("[fit] %s panel width: no such function",binding()->edition);
    }
    void_log("[settings] %s adaptive UI %s (hooks %d/4, material retain %d, lot retain %d)",binding()->edition,adaptive_on?"on":wanted?"unavailable":"off",hooks,retained,lot);
}
#endif
