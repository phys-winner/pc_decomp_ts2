/* Shared Stories input owner. Producers exchange values, never guest pointers.
 * Every guest call executes from the existing input pump under the machine lock. */
#include "host.h"
#include "lifecycle_policy.h"
#include "input.h"
#include "sims2_settings.h"
#include "stories_controls.h"
#include "stories_controls_ops.h"
#include "controls_binding.h"
#include "stories_rewards.h"
#include "stories_swipe.h"
#include "stories_fill.h"
#include "frame_stats.h"
#include "settings_policy.h"
#include "settings_commit.h"
#include "stories_targets.h"
#include "stories_preview.h"
#include "stories_caf.h"
#include "stories_scale.h"
#include "preview_budget.h"
#include "../render/s2r.h"
#include "stories_input.h"
#include "view_map.h"
#ifdef __ANDROID__
#include <android/native_window.h>
#endif
#include "pie_hit.h"
#include "cheat_registry.h"
#include "graphics_preset.h"
#include "ui_targets.h"
#include "ui_tips.h"
#include "family_name.h"
#include <math.h>
#include <stdatomic.h>
#include <time.h>

static pthread_mutex_t control_lock=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t control_ready=PTHREAD_COND_INITIALIZER;
static const s2_control_binding *binding;
static struct {
    _Atomic uint32_t manager,root,scene,thread,camera,view,entry,setter,caf;
    _Atomic unsigned epoch,context,modal_scope;
    _Atomic uint64_t size;
    uint32_t capture,modal,depth;
    float projection[3];
} observed;
static s2_catalog_scope chosen_tile; /* catalogue tile of the last press, for the cancel */
static struct request {
    unsigned id,operation,epoch,state;
    uint64_t expiry,generation;
    int64_t args[8],result;
    float point[3];
    char text[S2_TEXT_BYTES+1];unsigned text_length;
    char **rows;unsigned row_count;
    s2_world_targets *targets;
} request;
/* A drawing tap has exactly one target. Publish by value under control_lock,
 * independently of synchronous queries. The UI can revoke the ticket while
 * the owner is in pick(), without waiting for that call or its lock. */
static struct drawing_point {
    unsigned id,epoch,context;
    uint64_t expiry,generation,token,size;
    int x,y,moved;
} drawing;
static _Atomic unsigned drawing_ticket;
static void control_free_rows(char **rows,unsigned count)
{ for(unsigned i=0;i<count;++i)free(rows[i]);free(rows); }
static _Atomic int target_live_warmed;
static unsigned next_request;
static void target_offer_drop(void);
static void_fn original_init,original_shutdown,original_root,original_scene,original_modal;
static void_fn original_destroy[3];
static uint32_t destroy_va[3];
static unsigned destroy_count,admitted;
static unsigned disabled_logs[128];
static void_fn original_focus;
static void_fn original_camera_basis,original_caf_paint,original_caf_destroy,original_view_destroy;
typedef struct {enum s2_edition_id edition;uint32_t type,entry;uint16_t slot;} view_lifetime_binding;
static const view_lifetime_binding view_lifetimes[]={
    {S2_EDITION_PS,0x1222C58,0xFE5660,0xA4},
    {S2_EDITION_LS,0x116D028,0xF4ECB0,0xA4}
};
static uint32_t town_camera; /* Accessed only through the host atomic builtins. */
static _Atomic uint32_t caf_shown;
static _Atomic unsigned text_native_epoch,text_cancel_epoch;
static struct {
    uint32_t window,manager,root,primary,release;
    unsigned epoch,native_epoch,cancel_epoch,modal,depth;
    uint64_t size,expires;
    int x,y;
    uint32_t path[32][7];
    uint8_t value[S2_TEXT_BYTES+1];unsigned length;
} text_offer,text_session;
static _Atomic unsigned text_limit; /* of the field read last */
static void text_scope_drop(int session)
{
    uint32_t window=session?text_session.window:text_offer.window;
    uint32_t release=session?text_session.release:text_offer.release;
    if(session)memset(&text_session,0,sizeof text_session);else memset(&text_offer,0,sizeof text_offer);
    if(window&&release)void_call_guest_this(release,window,0,0);
}
/* The press on an offered text field makes the original manager capture that field until the matching Up.
 * This is the click that opens the Android editor: it ends neither family creation (context 0 for the length
 * of the press made Java cancel the click before its Up) nor the idle state. Any other capture still does. */
static uint32_t foreign_capture(void)
{
    uint32_t capture=MEM32(observed.manager+binding->manager_capture);
    return capture&&capture==text_offer.window?0:capture;
}
/* Counts assignments, as CS does at 00709194; the setter can also refuse the new window. */
static void focus_hook(void)
{
    uint32_t manager=g_ecx;int owned=manager&&manager==observed.manager&&void_vm_readable(manager+0x34,4);
    uint32_t old=owned?MEM32(manager+0x34):0;
    original_focus();
    if(owned&&void_vm_readable(manager+0x34,4)&&MEM32(manager+0x34)!=old)++text_native_epoch;
}
static _Atomic uint32_t scroll_target;
static uint32_t scroll_serial,scroll_owner,scroll_release;
static _Atomic int scroll_kind;
static _Atomic uint64_t scroll_token;
static s2_tool_scope shown_scope;
static unsigned tool_serial;
static _Atomic uint64_t shown_tool_token;
static _Atomic int shown_tool_cost=-1;
static void scroll_drop_owner(void)
{
    uint32_t owner=scroll_owner,release=scroll_release;
    scroll_owner=scroll_release=0;
    if(owner){void_regs saved;void_regs_save(&saved);s2_widgets_drop(owner,release);void_regs_load(&saved);}
}

static float real(int64_t bits) { uint32_t b=(uint32_t)bits;float f;memcpy(&f,&b,4);return f; }
static float scalar(uint32_t address) { float f;memcpy(&f,GPTR(address),4);return f; }
static uint32_t table(uint32_t object)
{ return object && void_vm_readable(object,4)?MEM32(object):0; }
static uint32_t method(uint32_t object,unsigned slot)
{
    uint32_t vt=table(object);
    if(!vt || vt>UINT32_MAX-slot-4 || !void_vm_readable(vt+slot,4))return 0;
    uint32_t target=MEM32(vt+slot);
    return target && void_dispatch_find(target)?target:0;
}
static void invalidate_locked(void)
{
    if(!++observed.epoch)++observed.epoch;
    observed.camera=observed.view=observed.context=0;
    scroll_target=0;scroll_kind=0;scroll_token=0;
    shown_tool_token=0;shown_tool_cost=-1;s2_fill_cancel();
    drawing_ticket=0;
    /* A completed preset is already durable even if the UI changes before
     * the worker wakes to collect its receipt. */
    if(request.state!=3||request.operation!=S2_OP_nativeSetMinimalGraphics)request.result=0;
    if(request.state==1)request.state=3;
    pthread_cond_broadcast(&control_ready);
}
void s2_controls_cancel(void)
{ s2_preview_reset();pthread_mutex_lock(&control_lock);invalidate_locked();pthread_mutex_unlock(&control_lock); }
void s2_controls_low_memory(void) { s2_controls_cancel();s2_lifecycle_low_memory(); }
static uint32_t manager_root(uint32_t manager)
{
    if(!binding || !void_vm_readable(manager,0x180) || table(manager)!=binding->manager_vt ||
       MEM32(manager+4)!=binding->manager_init_vt || !MEM8(manager+0x2C))return 0;
    uint32_t root=MEM32(manager+binding->manager_root),vt=table(root);
    return (vt==binding->root_vt || vt==binding->concrete_root_vt) &&
        void_vm_readable(root,0xE8) && MEM32(root+4)==manager && !MEM32(root+0x58)?root:0;
}
static int ancestry(uint32_t window,uint32_t root,uint32_t manager)
{
    for(unsigned depth=0;window && depth<32;++depth){
        if(!void_vm_readable(window,0xDC)||MEM32(window+4)!=manager)return 0;
        unsigned flags=MEM32(window+binding->window_flags);
        if(!(flags&1u))return 0;
        if(window==root)return 1;
        uint32_t next=MEM32(window+0x58);if(next==window)return 0;window=next;
    }
    return 0;
}
static void observe(uint32_t window,int scene)
{
    if(!binding || !window || !void_vm_readable(window,8))return;
    uint32_t manager=MEM32(window+4),root=manager_root(manager);
    if(!root || !ancestry(window,root,manager))return;
    pthread_mutex_lock(&control_lock);
    if(observed.manager!=manager || observed.root!=root || observed.thread!=void_thread_id()){
        invalidate_locked();observed.manager=manager;observed.root=root;observed.scene=0;observed.thread=void_thread_id();
    }
    if(scene && table(window)==binding->scene_vt && observed.scene!=window){
        invalidate_locked();observed.scene=window;
    }
    pthread_mutex_unlock(&control_lock);
}
static void init_hook(void)
{
    uint32_t manager=g_ecx>4?g_ecx-4:0;original_init();
    if((g_eax&255u) && manager_root(manager))observe(MEM32(manager+binding->manager_root),0);
}
static void shutdown_hook(void)
{
    target_offer_drop();scroll_drop_owner();
    pthread_mutex_lock(&control_lock);
    if(g_ecx==observed.manager+4){
        invalidate_locked();observed.manager=observed.root=observed.scene=observed.thread=observed.caf=0;
        __atomic_store_n(&town_camera,0,__ATOMIC_RELEASE);caf_shown=0;
    }
    pthread_mutex_unlock(&control_lock);original_shutdown();
}
static unsigned modal_panels; /* open flyouts that kept the layout: a dialog over them still gets the full one */
static void modal_hook(void)
{
    uint32_t window=void_vm_readable(g_esp,8)?MEM32(g_esp+4):0;
    unsigned panels=modal_panels;
    /* A pie keeps its world anchor and a HUD flyout its panel; any other dialog gets the full layout first. */
    if(observed.modal_scope==panels&&observed.thread==void_thread_id()&&g_ecx==observed.manager&&
        manager_root(observed.manager)==observed.root&&table(window)!=binding->pie_vt){
        if(s2_stories_modal_panel(observed.manager,observed.root,window))++modal_panels;
        else s2_stories_modal_fit(observed.manager,observed.root,window);
    }
    pthread_mutex_lock(&control_lock);++observed.modal_scope;invalidate_locked();pthread_mutex_unlock(&control_lock);
    original_modal();modal_panels=panels;
    pthread_mutex_lock(&control_lock);if(observed.modal_scope)--observed.modal_scope;invalidate_locked();pthread_mutex_unlock(&control_lock);
}
static void root_hook(void) { observe(g_ecx,0);original_root(); }
static void scene_hook(void) { observe(g_ecx,1);original_scene(); }
static void destroy(unsigned index)
{
    if(g_ecx==observed.scene||g_ecx==observed.root)target_offer_drop();
    pthread_mutex_lock(&control_lock);
    if(g_ecx==observed.scene || g_ecx==observed.root){
        invalidate_locked();observed.scene=observed.caf=0;
        __atomic_store_n(&town_camera,0,__ATOMIC_RELEASE);caf_shown=0;
        if(g_ecx==observed.root)observed.root=0;
    }
    pthread_mutex_unlock(&control_lock);
    original_destroy[index](); // Original scalar-deleting ABI and arguments are unchanged.
}
static void destroy0(void) { destroy(0); }
static void destroy1(void) { destroy(1); }
static void destroy2(void) { destroy(2); }
static int hook(uint32_t va,void_fn wrapper,void_fn *original)
{
    *original=void_dispatch_find(va);
    if(!*original)return 0;
    void_dispatch_add(va,wrapper);return 1;
}
/* Life Stories: Escape with nothing to cancel opens the hotkey help; Pet Stories opens the "..." drawer there.
 * The Escape of Back does the same here: F5 is the drawer's own key in the town and in a lot. A keyboard's
 * Escape keeps the help. No stack arguments, plain ret; the caller releases the help object. */
static uint64_t back_escape;static void_fn original_help;
static void help_hook(void)
{
    if(void_monotonic_ns()>=__atomic_exchange_n(&back_escape,0,__ATOMIC_ACQ_REL)){original_help();return;}
    void_input_key(0x74,1);void_input_key(0x74,0);g_eax=(g_eax&~255u)|1u;g_esp+=4;
}
static void camera_basis_hook(void)
{
    uint32_t camera=g_ecx,setter=0;
    if(binding&&camera&&s2_controls_camera_base(binding,camera+binding->town_camera.adjustment,1,&setter)==camera){
        uint32_t old=__atomic_exchange_n(&town_camera,camera,__ATOMIC_ACQ_REL);
        if(old!=camera)void_log("[controls-camera] observed original town basis camera=%08X setter=%08X",camera,setter);
    }
    original_camera_basis();
}
static uint32_t caf_current(void)
{
    if(!(admitted&S2_CONTROL_CAF)||observed.modal_scope||!s2_caf_ready(binding,observed.caf,observed.manager,observed.root))return 0;
    uint32_t capture=foreign_capture();
    return !capture||s2_caf_rotation(s2_caf_binding_for(binding->edition),capture,observed.caf,observed.manager)?observed.caf:0;
}
uint32_t s2_controls_caf_view(void)
{ uint32_t editor=caf_shown;return editor&&s2_caf_view(binding,editor)?editor:0; }
static void caf_paint_hook(void)
{
    uint32_t editor=g_ecx;original_caf_paint();
    if(!void_vm_readable(editor,8))return;
    if(caf_shown!=editor&&s2_caf_view(binding,editor))caf_shown=editor;
    observe(editor,0);
    if(s2_caf_ready(binding,editor,observed.manager,observed.root)){
        pthread_mutex_lock(&control_lock);
        if(observed.caf!=editor){invalidate_locked();observed.caf=editor;}
        pthread_mutex_unlock(&control_lock);
    }
}
static void caf_destroy_hook(void)
{
    if(caf_shown==g_ecx){caf_shown=0;s2_stories_caf_reframe(0);}
    pthread_mutex_lock(&control_lock);
    if(observed.caf==g_ecx){invalidate_locked();observed.caf=0;}
    pthread_mutex_unlock(&control_lock);original_caf_destroy();
}
/* This is the original deleting flag method, NOT CS's executor getter.
 * Fence the published view before original destruction/reuse can reenter input. */
static void view_destroy_hook(void)
{
    uint32_t view=g_ecx;unsigned before=0,after=0;
    pthread_mutex_lock(&control_lock);
    if(observed.view==view){before=observed.epoch;invalidate_locked();after=observed.epoch;}
    pthread_mutex_unlock(&control_lock);
    if(before)void_log("[controls-camera] original virtual view-delete view=%08X epoch=%u->%u return=%08X flags=%08X",view,before,after,
        void_vm_readable(g_esp,8)?MEM32(g_esp):0,void_vm_readable(g_esp,8)?MEM32(g_esp+4):0);
    original_view_destroy();
}
void s2_controls_init(void)
{
    static int initialized;
    if(initialized || !s2_is_isolated_stories())return;
    initialized=1;binding=s2_controls_binding();
    s2_setting_hooks_init();s2_preview_hooks_init();s2_preview_budget_hooks_init();
    if(!binding)return;
    admitted=binding->enabled;
    unsigned hooks=hook(binding->manager_init,init_hook,&original_init);
    hooks+=hook(binding->manager_shutdown,shutdown_hook,&original_shutdown);
    hooks+=hook(binding->root_paint,root_hook,&original_root);
    hooks+=hook(binding->scene_paint,scene_hook,&original_scene);
    hooks+=hook(binding->manager_run_modal,modal_hook,&original_modal);
    if(hooks!=5)admitted=0;
    if(binding->edition==S2_EDITION_LS&&!hook(0x005D4CB8u,help_hook,&original_help))void_log("[controls] hotkey help hook missing");
    const s2_caf_binding *caf=s2_caf_binding_for(binding->edition);
    if(caf&&(admitted&S2_CONTROL_CAF)){
        uint32_t destroy=void_vm_readable(caf->editor+binding->window_destroy_slot,4)?MEM32(caf->editor+binding->window_destroy_slot):0;
        if(!hook(caf->paint,caf_paint_hook,&original_caf_paint)||!hook(destroy,caf_destroy_hook,&original_caf_destroy))admitted&=~S2_CONTROL_CAF;
    }
    int view_hook=0;
    for(unsigned i=0;i<sizeof view_lifetimes/sizeof *view_lifetimes;i++){
        const view_lifetime_binding *v=view_lifetimes+i;if(v->edition!=binding->edition)continue;
        if(binding->view_vt==v->type&&void_vm_readable(v->type+v->slot,4)&&MEM32(v->type+v->slot)==v->entry)
            view_hook=hook(v->entry,view_destroy_hook,&original_view_destroy);
    }
    if(!view_hook)admitted&=~S2_CONTROL_CAMERA;
    /* PS FE5420 / LS F4EA70 have one direct caller each: the deleting
     * method fenced above. Active views are resolved through the game getter,
     * rather than admitted from a constructor that may never render. */
    void_log("[controls-camera] original view-delete fence=%d; active-view getter admission",view_hook);
    int town_hook=hook(binding->camera_basis,camera_basis_hook,&original_camera_basis);
    void_log("[controls-camera] town original-basis observer=%d",town_hook);
    if(!binding->text||!hook(binding->text->focus,focus_hook,&original_focus))admitted&=~S2_CONTROL_TEXT;
    if((admitted&S2_CONTROL_CATALOG)&&!s2_catalog_install(binding->catalog))admitted&=~S2_CONTROL_CATALOG;
    void_fn wrappers[]={destroy0,destroy1,destroy2};
    uint32_t types[]={binding->scene_vt,binding->root_vt,binding->concrete_root_vt};
    for(unsigned i=0;i<3;++i){
        uint32_t slot=types[i]+binding->window_destroy_slot;
        if(!void_vm_readable(slot,4)){admitted=0;break;}
        uint32_t va=MEM32(slot);unsigned k=0;while(k<destroy_count && destroy_va[k]!=va)++k;
        if(k<destroy_count)continue;
        if(!hook(va,wrappers[destroy_count],&original_destroy[destroy_count])){admitted=0;break;}
        destroy_va[destroy_count++]=va;
    }
    void_log("[controls] %s runtime binding enabled=%02X hooks=%u/5 lifetime-hooks=%u",s2_edition()->distribution,admitted,hooks,destroy_count);
    s2_stories_adaptive_init();s2_world_label_install();
    void_log("[controls] disabled: cinematic executor override; area primary-follow and unproved editing-tool adapters");
}
static void unavailable(unsigned operation)
{
    if(operation<128 && !__atomic_exchange_n(&disabled_logs[operation],1,__ATOMIC_RELAXED))
        void_log("[controls] operation=%u disabled: binding/capability not proven for %s",operation,s2_edition()->distribution);
}
/* May a black first frame of the 3D window stay off the screen (d3d9_device.c)? Not under a dialog. */
int s2_controls_scene_hold(void)
{
    pthread_mutex_lock(&control_lock);
    int allowed=!observed.modal_scope&&!(observed.context&(S2_TOUCH_MODAL|S2_TOUCH_OPTIONS|S2_TOUCH_CAS|S2_TOUCH_CHOOSER|S2_TOUCH_FOCUSED_TEXT));
    pthread_mutex_unlock(&control_lock);return allowed;
}
int s2_controls_context(void)
{ pthread_mutex_lock(&control_lock);int c=observed.context;pthread_mutex_unlock(&control_lock);return c; }
unsigned s2_controls_epoch(void)
{ pthread_mutex_lock(&control_lock);unsigned e=observed.epoch;pthread_mutex_unlock(&control_lock);return e; }
int s2_controls_camera_projection(float projection[3])
{
    pthread_mutex_lock(&control_lock);int ok=observed.camera!=0;
    if(ok)memcpy(projection,observed.projection,sizeof observed.projection);
    pthread_mutex_unlock(&control_lock);return ok;
}
static int raw_ui_allowed(void)
{ return (!(admitted&S2_CONTROL_UI)||!observed.root) && !(void_audio_pause_state()&1u); }
static int raw_ui_hit(float x,float y)
{
    return raw_ui_allowed()&&isfinite(x)&&isfinite(y)&&x>=0&&x<=1&&y>=0&&y<=1?1|4:0;
}
static int ready(unsigned epoch,int idle)
{
    if(!binding || epoch!=observed.epoch || observed.thread!=void_thread_id() || !observed.root ||
       manager_root(observed.manager)!=observed.root || (void_audio_pause_state()&1u))return 0;
    uint32_t manager=observed.manager;
    if(idle && (observed.modal_scope || foreign_capture()||MEM32(manager+binding->manager_depth)||MEM32(manager+binding->manager_modal)))return 0;
    return 1;
}
static uint32_t pick_logical(unsigned epoch,int x,int y)
{
    if(!ready(epoch,0) || !(admitted&S2_CONTROL_UI))return 0;
    uint32_t picker=method(observed.root,binding->root_pick_slot);
    if(picker!=binding->root_pick)return 0;
    uint32_t args[]={(uint32_t)x,(uint32_t)y};
    uint32_t hit=void_call_guest_this(picker,observed.root,2,args);
    return ready(epoch,0) && ancestry(hit,observed.root,observed.manager)?hit:0;
}
/* Desktop pixels to the UI root, which the adaptive interface lays out smaller. */
static uint32_t pick(unsigned epoch,int x,int y)
{double factor=s2_ui_factor();return pick_logical(epoch,(int)(x/factor),(int)(y/factor));}
/* The "..." HUD button opens the original Options panel; its three ids and the panel id are the same
 * in every edition (see touch_widget in sims2_touch.c and s2_cs_controls_context). */
static int more_id(uint32_t id){return id==0x2BF08BECu||id==0xCCB70002u||id==0x67D97B2Fu;} /* town, other HUD, lot */
static int more_button(uint32_t hit)
{
    if(!hit||!void_vm_readable(hit,0xDC))return 0;
    uint32_t type=table(hit),id=MEM32(hit+0x10);
    return (type==binding->button_vt||type==binding->menu_button_vt)&&more_id(id);
}
static unsigned hit_kind(uint32_t hit)
{
    if(!hit)return 0;
    uint32_t caf=caf_current();
    if(caf&&(s2_caf_rotation(s2_caf_binding_for(binding->edition),hit,caf,observed.manager)||
        (hit==observed.scene&&table(hit)==binding->scene_vt&&ancestry(hit,observed.root,observed.manager))))return 2;
    if(hit==observed.scene && (observed.context&(S2_TOUCH_LIVE|S2_TOUCH_BUY|S2_TOUCH_BUILD|S2_TOUCH_TOWN)) && ready(observed.epoch,1))return 2;
    // Unknown widgets retain their original LMB drag; specialized tools stay disabled.
    if(hit==observed.root&&observed.context==S2_TOUCH_TOWN&&observed.camera)return 2;
    unsigned result=hit==observed.root?1:1|4,more=more_button(hit)?128:0;
    for(unsigned depth=0;hit && depth<32;++depth){
        uint32_t vt=table(hit);
        /* Pie containers are not item hits; the native child-only test runs below. */
        if(vt==binding->button_vt||vt==binding->menu_button_vt)result=(result&~4u)|65536;
        if(hit==observed.root)break;
        hit=MEM32(hit+0x58);
    }
    return result|more;
}
/* Only visible subtrees are walked: a cached hidden panel does not qualify. */
/* The drawer's icons, its panel, the root of the lot's drawer. An open page hides the icons A240, not the panel A200 (UI scripts
 * A99D8A11/49001028, the town and Create-a-Sim, and 49060001, the lot). */
static int options_panel(uint32_t id){return id==0xA240u||id==0xA200u||id==0x37D986AAu;}
static int live_button(uint32_t id){return id==0x37D97B25u;}
static int buy_button(uint32_t id){return id==0x67D97B2Au;}
static int build_button(uint32_t id){return id==0x77D97B28u;}
/* Create-a-Sim: its "..." is a tab, and only another tab closes the drawer (see touch_drawer_exit in sims2_touch.c). */
static int household_tab(uint32_t id){return id==0xCCB70000u||id==0xCCB70003u;}
static int any_id(uint32_t id){(void)id;return 1;}
/* "Go Up a Floor" and "Go Down a Floor" of the main panel (UI script A99D8A11/4905F85B, the same ids in PS and LS). */
static _Atomic int floor_button_used;
static _Atomic int floor_button_touched; /* the last touch began on one; its click counts as the use */
static __attribute__((unused)) void floor_click(int button,int down){if(!button&&down&&floor_button_touched)floor_button_used=1;}
static int floor_button(uint32_t hit)
{
    if(!void_vm_readable(hit,0x5C)||(MEM32(hit+0x10)!=0x2000u&&MEM32(hit+0x10)!=0x2001u))return 0;
    uint32_t panel=MEM32(hit+0x58);if(!void_vm_readable(panel,0x5C))return 0;
    if(MEM32(panel+0x10)==0xF15C6B85u)return 1;
    /* LS UI A99D8A11/4905F85B omits the panel id. Its direct parent is the
     * main HUD (51906A/51926A); portraits reuse 2000 under a different panel. */
    uint32_t hud=MEM32(panel+0x58);
    return binding->edition==S2_EDITION_LS&&!MEM32(panel+0x10)&&void_vm_readable(hud,0x14)&&
        MEM32(hud+0x10)==0x480E8304u;
}
/* usable: may refuse a window with a wanted id; the search then goes on, as several of them can be visible. */
static uint32_t visible_window(uint32_t parent,unsigned depth,unsigned *budget,int (*wanted)(uint32_t id),
    int (*usable)(uint32_t window,void *scope),void *scope)
{
    uint32_t list=MEM32(parent+0x54);if(!list||!void_vm_readable(list,4))return 0;
    uint32_t head=MEM32(list),node=head&&void_vm_readable(head,12)?MEM32(head):0;
    while(node&&node!=head&&*budget&&void_vm_readable(node,12)){
        --*budget;uint32_t child=MEM32(node+8);node=MEM32(node);
        if(!void_vm_readable(child,0xDC)||MEM32(child+4)!=observed.manager||MEM32(child+0x58)!=parent||
           !(MEM32(child+binding->window_flags)&1))continue;
        if(wanted(MEM32(child+0x10))&&(!usable||usable(child,scope)))return child;
        uint32_t found=depth<8?visible_window(child,depth+1,budget,wanted,usable,scope):0;if(found)return found;
    }
    return 0;
}
/* A200 is also a button of the build catalogue (Foundations, Surfaces, Stone): only the panel has the icons as a child. */
static int options_shown(uint32_t window,void *scope)
{
    (void)scope;if(MEM32(window+0x10)!=0xA200u)return 1;
    uint32_t list=MEM32(window+0x54);if(!list||!void_vm_readable(list,4))return 0;
    uint32_t head=MEM32(list),node=head&&void_vm_readable(head,12)?MEM32(head):0;
    for(unsigned n=0;node&&node!=head&&n<64&&void_vm_readable(node,12);++n){
        uint32_t child=MEM32(node+8);node=MEM32(node);
        if(void_vm_readable(child,0xDC)&&MEM32(child+0x58)==window&&MEM32(child+0x10)==0xA240u)return 1;
    }
    return 0;
}
/* Opening Options can disable the scene, so the last world mode is kept for the settings that depend on
 * it. It grants no world input: those operations compare the whole context.
 * Options is a mode of the owner itself (6). Over the rewards panel (11) the kept mode is Live: that is where the
 * panel belongs (its Live button is lit), and Back must not end in Buy. */
static unsigned options_context(unsigned world,int rewards)
{
    static uint32_t panel;static unsigned last_world,tick;
    world&=S2_TOUCH_TOWN|S2_TOUCH_LIVE|S2_TOUCH_BUY|S2_TOUCH_BUILD;
    uint32_t root=observed.root;
    if(!root||manager_root(observed.manager)!=root){panel=0;return 0;}
    int open=panel&&ancestry(panel,root,observed.manager)&&options_panel(MEM32(panel+0x10))&&options_shown(panel,NULL);
    if(!open&&!(++tick&7)){
        unsigned budget=2048;uint32_t found=visible_window(root,0,&budget,options_panel,options_shown,NULL);
        if(found&&found!=panel)void_log("[controls] Options panel=%08X world=%X",found,world?world:last_world);
        panel=found;open=found!=0;
    }
    if(open)return S2_TOUCH_OPTIONS|(world?world:last_world);
    if(world)last_world=rewards?S2_TOUCH_LIVE:world;
    return 0;
}
static int camera_window_ready(uint32_t scene)
{
    if(!ancestry(scene,observed.root,observed.manager))return 0;
    for(uint32_t node=scene,depth=0;node&&depth<32;++depth){
        if((MEM32(node+binding->window_flags)&0x200003u)!=3)return 0;
        if(node==observed.root)return 1;node=MEM32(node+0x58);
    }
    return 0;
}
static int camera_owner_scene(uint32_t owner,uint32_t mode,uint32_t scene)
{
    if(MEM32(owner+binding->owner_scene)==scene+binding->scene_interface)return 1;
    if((mode!=8&&mode!=9)||!void_vm_readable(owner,0xD8))return 0;
    uint32_t current=MEM32(owner+0xCC),selected=MEM32(owner+(mode==8?0xD0:0xD4));
    return current==scene||current==scene+binding->scene_interface||selected==scene||selected==scene+binding->scene_interface;
}
struct camera_scope { uint32_t scene,view,entry,camera,setter,owner,mode_object,mode;unsigned epoch,check_input;uint64_t expiry,generation; };
static int camera_snapshot(void *scope);
static int camera_resolve(struct camera_scope *out,unsigned epoch)
{
    if(!ready(epoch,1) || !(admitted&S2_CONTROL_CAMERA))return 0;
    uint32_t scene=observed.scene;
    if(table(scene)!=binding->scene_vt || !camera_window_ready(scene)||
       !void_vm_readable(scene,0xF8))return 0;
    if(!void_vm_readable(binding->owner_global,4))return 0;
    uint32_t owner=MEM32(binding->owner_global);
    if(table(owner)!=binding->owner_vt||!void_vm_readable(owner,0x74))return 0;
    uint32_t mode=MEM32(owner+binding->owner_mode);
    if((mode!=2&&mode!=3&&mode!=4&&mode!=8&&mode!=9&&mode!=11)||MEM32(owner+binding->owner_requested)!=mode||
       !camera_owner_scene(owner,mode,scene))return 0;
    uint32_t mode_object=MEM32(owner+binding->owner_mode_object);
    uint32_t mode_vt=mode==2?binding->live_mode_vt:binding->tools?binding->tools->mode_vt[mode]:0;
    if(!mode_object||!void_vm_readable(mode_object,4)||(mode_vt&&table(mode_object)!=mode_vt))return 0;
    if(mode==8||mode==9){
        uint32_t camera=__atomic_load_n(&town_camera,__ATOMIC_ACQUIRE),setter=0;
        uint32_t entry=camera+binding->town_camera.adjustment;
        if(!camera||s2_controls_camera_base(binding,entry,1,&setter)!=camera||
           method(camera,binding->camera_basis_slot)!=binding->camera_basis)return 0;
        *out=(struct camera_scope){.scene=scene,.entry=entry,.camera=camera,.setter=setter,.owner=owner,
            .mode_object=mode_object,.mode=mode,.epoch=epoch};return camera_snapshot(out);
    }
    uint32_t game=MEM32(scene+binding->scene_game),getter=method(game,binding->game_camera);
    if(!getter)return 0;
    uint32_t view=void_call_guest_this(getter,game,0,NULL);
    if(!ready(epoch,1)||table(view)!=binding->view_vt||!void_vm_readable(view,0x24)||MEM32(view+0xC))return 0;
    uint32_t begin=MEM32(view+0x10),end=MEM32(view+0x14),index=MEM32(view+0x1C);
    if(!begin||end<=begin||(begin|end)&3u||index>=(end-begin)/4||!void_vm_readable(begin+index*4,4))return 0;
    uint32_t entry=MEM32(begin+index*4);
    uint32_t setter=0,camera=s2_controls_camera_base(binding,entry,0,&setter);
    if(!camera||method(camera,binding->camera_basis_slot)!=binding->camera_basis)return 0;
    *out=(struct camera_scope){.scene=scene,.view=view,.entry=entry,.camera=camera,.setter=setter,.owner=owner,.mode_object=mode_object,.mode=mode,.epoch=epoch};return camera_snapshot(out);
}
static int camera_snapshot(void *scope)
{
    struct camera_scope *s=scope;
    if(s->expiry && void_monotonic_ns()>=s->expiry)return 0;
    if(s->check_input && void_input_generation()!=s->generation)return 0;
    uint32_t setter=0;
    int town=s->mode==8||s->mode==9;
    if(!ready(s->epoch,1)||observed.scene!=s->scene||!camera_window_ready(s->scene)||
       (!town&&(table(s->view)!=binding->view_vt||!void_vm_readable(s->view,0x24)||MEM32(s->view+0xC)))||
       s2_controls_camera_base(binding,s->entry,town,&setter)!=s->camera||setter!=s->setter)return 0;
    if(!void_vm_readable(binding->owner_global,4)||MEM32(binding->owner_global)!=s->owner||
       table(s->owner)!=binding->owner_vt||!void_vm_readable(s->owner,0x74)||
       MEM32(s->owner+binding->owner_mode)!=s->mode||MEM32(s->owner+binding->owner_requested)!=s->mode||
       MEM32(s->owner+binding->owner_mode_object)!=s->mode_object||!void_vm_readable(s->mode_object,4)||
       !camera_owner_scene(s->owner,s->mode,s->scene))return 0;
    uint32_t mode_vt=s->mode==2?binding->live_mode_vt:binding->tools?binding->tools->mode_vt[s->mode]:0;
    if(mode_vt&&table(s->mode_object)!=mode_vt)return 0;
    if(town)return __atomic_load_n(&town_camera,__ATOMIC_ACQUIRE)==s->camera;
    uint32_t begin=MEM32(s->view+0x10),end=MEM32(s->view+0x14),index=MEM32(s->view+0x1C);
    return begin && end>begin && index<(end-begin)/4 && void_vm_readable(begin+4*index,4) && MEM32(begin+4*index)==s->entry;
}
static int camera_refresh(void *scope)
{
    struct camera_scope current,*s=scope;
    return camera_resolve(&current,s->epoch)&&current.scene==s->scene&&current.view==s->view&&
        current.entry==s->entry&&current.camera==s->camera&&camera_snapshot(s);
}
static int camera_basis(void *scope,float distance,float matrix[9])
{
    struct camera_scope *s=scope;
    uint32_t sp=g_esp,scratch=sp-32,bits;memcpy(&bits,&distance,4);
    if(sp<32||!void_vm_writable(scratch,32)||!camera_refresh(s))return 0;
    uint32_t args[]={scratch,scratch+16,bits,1};g_esp=scratch;
    void_call_guest_this(binding->camera_basis,s->camera,4,args);
    for(unsigned col=0;col<3;++col){
        float axis[3]={col==0,col==1,col==2};memcpy(GPTR(scratch),axis,sizeof axis);
        void_call_guest(binding->rotate_vector,2,args,0);
        for(unsigned row=0;row<3;++row)matrix[row*3+col]=scalar(scratch+4*row);
    }
    g_esp=sp;return camera_refresh(s);
}
static int request_scope_current(void *scope)
{
    struct request *r=scope;
    return ready(r->epoch,0)&&void_input_generation()==r->generation&&
           !MEM32(observed.manager+binding->manager_capture);
}
static int widget_request_current(void *scope)
{
    struct request *r=scope;
    return void_monotonic_ns()<r->expiry&&request_scope_current(r);
}
static int text_lineage(uint32_t window,uint32_t path[32][7])
{
    uint32_t modal=MEM32(observed.manager+binding->manager_modal);
    memset(path,0,32*7*sizeof(uint32_t));
    for(unsigned n=0;window&&n<32;++n){
        if(!void_vm_readable(window,0xDC)||MEM32(window+4)!=observed.manager||!(MEM32(window+0xD8)&1))return 0;
        if(window==modal)modal=0;
        path[n][0]=window;path[n][1]=MEM32(window+0x58);path[n][2]=MEM32(window+0xD8)&0x208003u; /* only the bits that decide editing, as CS */
        memcpy(path[n]+3,GPTR(window+0x24),16);
        if(window==observed.root)return !modal;
        if(path[n][1]==window)return 0;window=path[n][1];
    }
    return 0;
}
/* Pressing the offered editor makes the original manager capture that same window until the matching Up.
 * That capture (and its release) is the click that opens the Android editor, so it must neither bump
 * the controls epoch (context 0 for a pump, which made Java cancel the click before its Up) nor
 * invalidate the offer. Any other capture still does. Device round 2026-12-21: LS name field. */
static int text_offer_capture(uint32_t before,uint32_t now)
{
    return text_offer.window&&(now==text_offer.window||(!now&&before==text_offer.window));
}
static int text_scope_current(int session)
{
    __typeof__(text_session) *s=session?&text_session:&text_offer;
    uint32_t capture=s->window?MEM32(s->manager+binding->manager_capture):0;
    if(!s->window||s->epoch!=observed.epoch||s->manager!=observed.manager||s->root!=observed.root||
       s->size!=observed.size||s->cancel_epoch!=text_cancel_epoch||!ready(s->epoch,0)||
       !s2_text_editable(binding->text,s->window)||MEM32(s->window)!=s->primary||
       (capture&&capture!=s->window)||s->modal!=MEM32(s->manager+binding->manager_modal)||
       s->depth!=MEM32(s->manager+binding->manager_depth))return 0;
    if(session&&(s->native_epoch!=text_native_epoch||MEM32(s->manager+0x34)!=s->window))return 0;
    uint32_t path[32][7];return text_lineage(s->window,path)&&!memcmp(path,s->path,sizeof path);
}
static void text_offer_at(uint32_t window,int x,int y)
{
    if(!(admitted&S2_CONTROL_TEXT)||!s2_text_editable(binding->text,window))return;
    if(text_offer.window==window&&text_offer.x==x&&text_offer.y==y&&text_scope_current(0))return;
    text_scope_drop(0);
    uint32_t vt=table(window);if(!void_vm_readable(vt,12))return;
    uint32_t add=MEM32(vt+4),release=MEM32(vt+8);
    if(!void_dispatch_find(add)||!void_dispatch_find(release))return;
    void_call_guest_this(add,window,0,0);
    text_offer=(__typeof__(text_offer)){.window=window,.manager=observed.manager,.root=observed.root,.primary=vt,.release=release,
        .epoch=observed.epoch,.native_epoch=text_native_epoch,.cancel_epoch=text_cancel_epoch,.size=observed.size,
        .expires=void_monotonic_ns()+UINT64_C(2000000000),.x=x,.y=y,
        .modal=MEM32(observed.manager+binding->manager_modal),.depth=MEM32(observed.manager+binding->manager_depth)};
    if(!text_lineage(window,text_offer.path)||!text_scope_current(0))text_scope_drop(0);
}
/* Java asks right after it queued the Up, and this pump runs ahead of that message: the field keeps the capture
 * until the game has dispatched it. CS orders the same read behind the click (cs_text_offer stage 4); here the
 * request stays queued for the pumps in between. A label that cannot take focus is answered at once. */
static int text_read_waits(const struct request *r)
{
    if((r->operation!=S2_OP_nativeReadText&&r->operation!=S2_OP_nativeTouchReadText)||!text_offer.window||
       void_monotonic_ns()+UINT64_C(60000000)>=r->expiry||!ready(r->epoch,0))return 0;
    if(void_input_active()||MEM32(observed.manager+binding->manager_capture)==text_offer.window)return 1;
    return (MEM32(text_offer.window+0xD8)&0x8000u)&&MEM32(observed.manager+0x34)!=text_offer.window;
}
static int text_begin_shared(struct request *r,int x,int y)
{
    text_scope_drop(1);
    if(!widget_request_current(r))return 0;
    if(!text_scope_current(0)||void_monotonic_ns()>=text_offer.expires)return 0;
    if(text_offer.x!=x||text_offer.y!=y)return 0;
    /* The press may move the focus more than once (the old field commits first). As in CS, what counts is the
     * focus after the Up; the session below takes the focus epoch of this moment. */
    if(MEM32(observed.manager+0x34)!=text_offer.window)return 0;
    uint32_t top=pick(r->epoch,x,y);
    if(top!=text_offer.window)return 0;
    const s2_editor_api *api=s2_text_editor_api(binding->text,text_offer.primary);if(!api)return 0;
    uint32_t sp=g_esp;if(sp<64||!void_vm_writable(sp-64,64))return 0;
    g_esp-=64;uint32_t slot=g_esp+32;MEM32(slot)=0;
    uint32_t args[]={api->iid,slot};unsigned queried=void_call_guest_this(api->qi,text_offer.window,2,args)&255;
    uint32_t iface=MEM32(slot);g_esp=sp;
    if(!queried)return 0;
    if(iface!=text_offer.window+0xE8||!text_scope_current(0)||!widget_request_current(r)||
       !s2_text_interface(binding->text,iface,api)){
        void_call_guest_this(text_offer.release,text_offer.window,0,0);return 0;
    }
    text_session=text_offer;text_session.native_epoch=text_native_epoch;
    text_scope_drop(0); /* QI owns the separate reference now held by the session. */
    if(!text_scope_current(1)||!s2_text_get_shared(binding->text,iface,text_session.primary,text_session.value,&text_session.length)||
       !text_scope_current(1)||!widget_request_current(r)){text_scope_drop(1);return 0;}
    text_limit=s2_text_limit_shared(binding->text,iface,text_session.primary);
    memcpy(r->text,text_session.value,text_session.length+1);r->text_length=text_session.length;return 1;
}
/* The household name on a family card (family_name.c): not an editor of the game, so it has a session of its own. */
static unsigned name_cancel_epoch;
static int name_begin_shared(struct request *r,int x,int y)
{
    if(!widget_request_current(r)||!s2_family_name_read(observed.manager,observed.root,x,y,(uint8_t *)r->text,&r->text_length))return 0;
    text_scope_drop(0);text_scope_drop(1);
    name_cancel_epoch=text_cancel_epoch;text_limit=S2_FAMILY_NAME_LIMIT;return 1;
}
static int text_replace_shared(struct request *r)
{
    if(s2_family_name_active()){
        int current=(admitted&S2_CONTROL_TEXT)&&widget_request_current(r)&&name_cancel_epoch==text_cancel_epoch;
        return s2_family_name_write(observed.manager,current?observed.root:0,(const uint8_t *)r->text,(unsigned)strlen(r->text));
    }
    if(!(admitted&S2_CONTROL_TEXT)||!widget_request_current(r)||!text_scope_current(1))return S2_SLIDER_REJECTED;
    unsigned length=(unsigned)strlen(r->text);uint8_t old[S2_TEXT_BYTES+1];unsigned old_length;
    if(!s2_text_valid_utf8((const uint8_t *)r->text,length)||
       !s2_text_get_shared(binding->text,text_session.window+0xE8,text_session.primary,old,&old_length)||
       !text_scope_current(1)||!widget_request_current(r)||old_length!=text_session.length||memcmp(old,text_session.value,old_length))return S2_SLIDER_REJECTED;
    uint32_t bytes=void_galloc(length+1);if(!bytes)return S2_SLIDER_FAILED;
    memcpy(GPTR(bytes),r->text,length+1);
    int changed=0;
    if(text_scope_current(1)&&widget_request_current(r))
        changed=s2_text_set_shared(binding->text,text_session.window,text_session.window+0xE8,bytes,length);
    void_gfree(bytes);
    changed=changed&&text_scope_current(1)&&widget_request_current(r)&&
        s2_text_get_shared(binding->text,text_session.window+0xE8,text_session.primary,old,&old_length)&&
        text_scope_current(1)&&old_length==length&&!memcmp(old,r->text,length);
    text_scope_drop(1);return changed?S2_SLIDER_CHANGED:S2_SLIDER_FAILED;
}
static int pie_request_current(struct request *r)
{
    return ready(r->epoch,0)&&void_monotonic_ns()<r->expiry&&void_input_generation()==r->generation;
}
static int near_button(uint32_t window,void *scope)
{
    (void)scope;uint32_t type=table(window);
    return (type==binding->button_vt||type==binding->menu_button_vt)&&
        void_vm_readable(window,0xDC)&&(MEM32(window+binding->window_flags)&0x200003u)==3;
}
static uint32_t near_pick(int x,int y,void *scope)
{return pick(((struct request*)scope)->epoch,x,y);}
/* The page of the Wants panel overlaps the tabs beside it. The pick then returns the page, but the original passes the
 * click on to the tab; without this the mood meter took every tap on a tab. */
static int near_tab(uint32_t window,uint32_t picked,int x,int y,void *scope)
{
    double factor=s2_ui_factor();(void)scope;
    return picked&&s2_swipe_tab(picked,observed.manager,observed.root,(int)(x/factor),(int)(y/factor))==window;
}
/* The tools menu clicks the buttons of the original Buy (UI script 49060004) and Build (49060003) panels. The ids are
 * Legacy's (touch_catalog_apply); none of these games has a 45 degree button, and Life Stories has no sledgehammer. */
struct tool_menu_scope {struct request *request;uint32_t panel,id;};
static int tool_menu_wanted(uint32_t window,void *scope)
{
    struct tool_menu_scope *s=scope;
    return MEM32(window+0x10)==s->id&&(!s->panel||(MEM32(window+0x58)==s->panel&&near_button(window,s->request)));
}
static int tool_menu(struct request *r)
{
    static const uint32_t ids[2][9]={
        {0xCC607031u,0xCC607032u,0xCC607030u,0xAEu,0xCC607035u,0,0xCC607036u,0xCC607033u,0xCC607034u},
        {0xA5u,0xA4u,0xABu,0xAEu,0xAAu,0,0xA3u,0xA1u,0xA2u}
    };
    unsigned context=(unsigned)r->args[1],build=context==S2_TOUCH_BUILD;
    if((context!=S2_TOUCH_BUY&&!build)||r->args[0]<0||r->args[0]>8||!ids[build][r->args[0]]||
       !(admitted&S2_CONTROL_UI)||observed.context!=context||(uint64_t)r->args[2]!=observed.size||
       (unsigned)r->args[3]!=r->epoch||!ready(r->epoch,1)||!widget_request_current(r))return 0;
    struct tool_menu_scope s={r,0,build?0x17D986A3u:0x37D986A2u};unsigned budget=2048;
    s.panel=visible_window(observed.root,0,&budget,any_id,tool_menu_wanted,&s);if(!s.panel)return 0;
    s.id=ids[build][r->args[0]];
    uint32_t button=visible_window(s.panel,0,&budget,any_id,tool_menu_wanted,&s);if(!button)return 0;
    int x,y;s2_pie_center(button,s2_ui_factor(),&x,&y);
    if(near_pick(x,y,r)!=button)return 0;
    pthread_mutex_lock(&control_lock);
    int sent=ready(r->epoch,1)&&widget_request_current(r)&&void_input_point_if_generation(x,y,0,r->generation);
    pthread_mutex_unlock(&control_lock);
    void_log("[controls] tools menu action=%d id=%08X at %d,%d sent=%d",(int)r->args[0],s.id,x,y,sent);
    return sent;
}
/* The drawer's button for Back: enabled, on the screen and not covered. */
static int back_button(uint32_t window,void *scope)
{
    int w,h,x,y;void_input_screen_size(&w,&h);
    if(!near_button(window,scope))return 0;
    s2_pie_center(window,s2_ui_factor(),&x,&y);
    return x>=0&&y>=0&&x<w&&y<h&&near_pick(x,y,scope)==window;
}
static int pie_release_scene(uint32_t pie,uint32_t root,int x,int y,void *scope)
{
    struct request *r=scope;
    if(!pie_request_current(r)||root!=observed.root||!void_vm_readable(pie,0x5C)||MEM32(pie+0x58)!=root)return 0;
    uint32_t list=MEM32(root+0x54);if(!list||!void_vm_readable(list,4))return 0;
    uint32_t head=MEM32(list),node=head&&void_vm_readable(head,12)?MEM32(head):0;
    for(unsigned n=0;node&&node!=head&&n<4096&&void_vm_readable(node,12);++n){
        uint32_t child=MEM32(node+8);node=MEM32(node);
        if(child==pie||!void_vm_readable(child,0xDC)||MEM32(child+4)!=observed.manager||MEM32(child+0x58)!=root||
           !(MEM32(child+binding->window_flags)&1)||(MEM32(child+binding->window_flags)&0x200000))continue;
        uint32_t picker=method(child,binding->root_pick_slot);if(!picker)continue;
        uint32_t point[]={(uint32_t)x,(uint32_t)y};uint32_t hit=void_call_guest_this(picker,child,2,point);
        if(!pie_request_current(r))return 0;
        if(hit)return hit==observed.scene&&table(hit)==binding->scene_vt&&ancestry(hit,root,observed.manager);
    }
    return 0;
}
static unsigned pie_query(struct request *r,uint32_t pie,int width,int height,int *x,int *y)
{
    int item=0;
    if(!pie_request_current(r)||table(pie)!=binding->pie_vt||!ancestry(pie,observed.root,observed.manager))return 0;
    uint32_t add=method(pie,4),release=method(pie,8);if(!add||!release)return 0;
    void_call_guest_this(add,pie,0,0);
    float diameter=real(r->args[2])*width;
    if(r->operation==S2_OP_nativeTouchUiPick&&(admitted&S2_CONTROL_PIE_NEAR)&&isfinite(diameter)&&diameter>=1&&diameter<=512)
        item=s2_pie_pick(pie,observed.manager,s2_ui_factor(),x,y,(int)lroundf(diameter));
    else item=s2_pie_hits(pie,1.0,*x,*y);
    unsigned result=0;
    if(pie_request_current(r)&&table(pie)==binding->pie_vt&&(MEM32(pie+binding->window_flags)&3)==3){
        if(item)result=1|32768;
        else if((admitted&S2_CONTROL_PIE_CANCEL)&&s2_pie_outside(pie,observed.root,1.0,width,height,x,y,pie_release_scene,r)&&
                pie_request_current(r)&&table(pie)==binding->pie_vt&&ancestry(pie,observed.root,observed.manager)&&
                (MEM32(pie+binding->window_flags)&3)==3)result=1|16384;
    }
    void_call_guest_this(release,pie,0,0);return result;
}
static struct {s2_tool_scope scope;uint32_t release;unsigned epoch,count;uint64_t size,generation,expiry;
    struct {uint64_t key;int x,y;} points[S2_WORLD_TARGET_LIMIT];} target_offer;
static void target_offer_drop(void)
{
    uint32_t tool=target_offer.scope.tool,release=target_offer.release;
    memset(&target_offer,0,sizeof target_offer);
    if(tool&&release)void_call_guest_this(release,tool,0,0);
}
struct target_scope {struct request *request;s2_tool_scope tools;};
static int targets_current(void *scope)
{
    struct target_scope *s=scope;struct request *r=s->request;
    return widget_request_current(r)&&ready(r->epoch,1)&&s2_tools_same(binding,&s->tools)&&
        s->tools.scene==observed.scene&&s->tools.context==observed.context;
}
static uint32_t targets_pick(void *scope,int x,int y)
{struct target_scope *s=scope;return targets_current(scope)?pick_logical(s->request->epoch,x,y):0;}
static void target_process(struct request *r,int x,int y,int width,int height,int confirm)
{
    const s2_target_binding *b=s2_targets_binding();
    if(!(admitted&S2_CONTROL_TARGETS)||!b||!ready(r->epoch,1))return;
    struct target_scope scope={.request=r};
    if(!s2_tools_snapshot(binding,observed.scene,&scope.tools)||!targets_current(&scope))return;
    uint64_t expected=confirm?(uint64_t)r->args[2]:0;
    if(confirm){
        if(!expected)return; /* Exact fallback has no object; normal point routing handles it. */
        if(target_offer.epoch!=r->epoch||target_offer.size!=observed.size||target_offer.generation!=r->generation||
            void_monotonic_ns()>=target_offer.expiry||!s2_tools_same(binding,&target_offer.scope)||
            memcmp(&scope.tools,&target_offer.scope,sizeof scope.tools))return;
        unsigned i=0;while(i<target_offer.count&&(target_offer.points[i].key!=expected||target_offer.points[i].x!=x||target_offer.points[i].y!=y))++i;
        if(i==target_offer.count)return;
    }else target_offer_drop();
    uint32_t add=method(scope.tools.tool,4),release=method(scope.tools.tool,8);
    if(!add||!release)return;
    void_call_guest_this(add,scope.tools.tool,0,0);
    s2_world_targets *out=calloc(1,sizeof *out);
    s2_target_access access={b,binding->tools,observed.root,observed.scene,scope.tools.tool,scope.tools.slot,observed.context,
        s2_ui_factor(),width,height,1,&scope,targets_current,targets_pick,0};
    /* Eligibility/names now run as candidates are discovered. Retain the
     * last 100 ms for a final in-flight guest call and guarded publication;
     * neither a partial scan nor a cold service can extend the hard expiry. */
    if(!confirm&&scope.tools.context==S2_TOUCH_LIVE)
        access.scan_until=r->expiry>UINT64_C(100000000)?r->expiry-UINT64_C(100000000):0;
    int ok=out&&targets_current(&scope)&&s2_targets_scan(&access,x,y,confirm?0:(int)r->args[2],expected,out);
    if(!confirm&&scope.tools.context==S2_TOUCH_LIVE)target_live_warmed=1;
    if(confirm){r->result=ok;target_offer_drop();}
    else if(ok&&targets_current(&scope)){
        target_offer.scope=scope.tools;target_offer.release=release;release=0;
        target_offer.epoch=r->epoch;target_offer.size=observed.size;target_offer.generation=r->generation;
        target_offer.expiry=void_monotonic_ns()+UINT64_C(30000000000);target_offer.count=out->count;
        for(unsigned i=0;i<out->count;++i){target_offer.points[i].key=out->items[i].key;target_offer.points[i].x=out->items[i].x;target_offer.points[i].y=out->items[i].y;}
        r->targets=out;out=0;r->result=1;
        void_log("[targets] published count=%u remaining=%.3f ms",target_offer.count,
            (r->expiry-void_monotonic_ns())/1000000.0);
    }
    if(release)void_call_guest_this(release,scope.tools.tool,0,0);
    free(out);
}
/* Java normalizes Android coordinates by width/height, including a target
 * point previously confirmed as an exact guest pixel. Multiplying by w-1
 * moved the right/bottom half one pixel toward the origin, after validation.
 * Match Legacy/CS view_to_game and keep the original edge clamping. */
static int point_pixel(float normalized,int extent)
{ return (int)lroundf(fmaxf(0,fminf((float)(extent-1),normalized*extent))); }
static void process(struct request *r)
{
    int w,h;void_input_screen_size(&w,&h);
    if(w<2||h<2||!ready(r->epoch,0)||void_monotonic_ns()>=r->expiry||void_input_generation()!=r->generation)return;
    if(r->operation==S2_OP_nativeTouchSetUiScale||r->operation==S2_OP_nativeSetUiScale){
        int wanted=(int)r->args[0];
        if(!s2_setting_batch_open()&&ready(r->epoch,1)&&widget_request_current(r)&&!void_input_active()&&wanted>=100&&wanted<=300&&
            s2_setting_read("s2UIScale",-1)==wanted){
            r->result=s2_stories_scale_apply(wanted);
            if(r->result)s2_controls_cancel();
        }
        return;
    }
    if(r->operation==S2_OP_nativeSetMinimalGraphics){
        /* Expiry controls admission only. A cold material rebuild can outlast
         * it. Keep the owner, epoch, capture and input checks through Apply. */
        if((r->args[0]==0||r->args[0]==1)&&widget_request_current(r)){
            uint64_t start=void_monotonic_ns();
            r->result=s2_graphics_preset_user_apply((int)r->args[0],request_scope_current,r);
            void_log("[settings] minimal request %u accepted=%d elapsed=%u ms",r->id,(int)r->result,
                (unsigned)((void_monotonic_ns()-start)/1000000));
        }
        return;
    }
    if(r->operation==S2_OP_nativeTouchReplaceText||r->operation==S2_OP_nativeReplaceText){
        r->result=text_replace_shared(r);return;
    }
    if(r->operation==S2_OP_nativeCheatExecute||r->operation==S2_OP_nativeCheatRows){
        /* As in the other editions, the Options panel may be open over any of the four modes. */
        unsigned world=observed.context&~S2_TOUCH_OPTIONS;
        if(!ready(r->epoch,1)||!widget_request_current(r)||
           (observed.context!=S2_TOUCH_OPTIONS&&world!=S2_TOUCH_LIVE&&world!=S2_TOUCH_BUY&&
            world!=S2_TOUCH_BUILD&&world!=S2_TOUCH_TOWN))return;
        if(r->operation==S2_OP_nativeCheatExecute&&!r->text[0])return;
        r->result=s2_cheat_registry_run(s2_cheat_registry_binding(),r->text,&r->rows,&r->row_count,widget_request_current,r);
        if(r->operation==S2_OP_nativeCheatRows&&!widget_request_current(r))r->result=S2_SLIDER_CANCELLED;
        return;
    }
    if(r->operation==S2_OP_nativeTouchClearCatalog){
        r->result=(admitted&S2_CONTROL_CATALOG)&&ready(r->epoch,0)&&widget_request_current(r)&&
            s2_catalog_clear_shared(binding->catalog,&chosen_tile);
        void_log("[controls] catalogue choice cleared=%lld",(long long)r->result);
        return;
    }
    if(r->operation==S2_OP_nativeTouchObjectPreview){
        r->result=(admitted&S2_CONTROL_PREVIEW)&&ready(r->epoch,1)&&
            (observed.context==S2_TOUCH_BUY||observed.context==S2_TOUCH_BUILD)&&shown_scope.kind==2&&
            (uint64_t)r->args[0]==shown_tool_token&&s2_tools_same(binding,&shown_scope);
        if(r->result)s2_preview_approve(shown_scope.object);
        if(r->result)void_log("[controls-preview] tool=%08X hand=%08X object=%08X mode=%u token=%llu",shown_scope.tool,
            shown_scope.selection,shown_scope.object,shown_scope.mode,(unsigned long long)shown_tool_token);
        return;
    }
    if(r->operation==S2_OP_nativeTouchToolMenu){r->result=tool_menu(r);return;}
    int x=0,y=0;
    if(r->operation==S2_OP_nativeTouchConfirmTarget){
        x=(int)r->args[0];y=(int)r->args[1];
        if(x>=0&&y>=0&&x<w&&y<h)target_process(r,x,y,w,h,1);
        return;
    }
    int pan_in_bar=0;
    if(r->operation!=S2_OP_nativeTouchCamera){
        float nx=real(r->args[0]),ny=real(r->args[1]);
        if(!isfinite(nx)||!isfinite(ny))return;
        if(nx<0||nx>1||ny<0||ny>1){
            if(r->operation!=S2_OP_nativeTouchPan)return;
            pan_in_bar=1; /* view_args lets only a finger beside the picture come here: its pan goes on */
        }
        x=point_pixel(nx,w);y=point_pixel(ny,h);
    }
    if(r->operation==S2_OP_nativeTouchReadText||r->operation==S2_OP_nativeReadText){
        r->result=(admitted&S2_CONTROL_TEXT)&&(name_begin_shared(r,x,y)||text_begin_shared(r,x,y))?S2_SLIDER_CHANGED:S2_SLIDER_REJECTED;return;
    }
    if((admitted&S2_CONTROL_PIE)&&(r->operation==S2_OP_nativeTouchUiPick||r->operation==S2_OP_nativeTouchHitKind)){
        uint32_t pie=s2_pie_open(observed.manager,observed.root,MEM32(observed.manager+binding->manager_modal),
            MEM32(observed.manager+binding->manager_capture),binding->pie_vt,binding->window_flags);
        if(pie){
            r->result=pie_query(r,pie,w,h,&x,&y);r->point[0]=(float)r->result;
            r->point[1]=(float)x/w;r->point[2]=(float)y/h;return;
        }
    }
    /* Back with the "..." drawer open (TouchLayer.back sends a one-pixel pick). In a lot no key closes the
     * drawer, only the button of the current mode does; in the LS town Escape opens the hotkey help over it,
     * and "..." closes it. A window above the button fails the pick: Java then sends its key.
     * The rewards panel (owner mode 11, context Buy) has no key either: Escape opens the drawer over it. */
    int rewards=(observed.context&~(unsigned)S2_TOUCH_OPTIONS)==S2_TOUCH_BUY&&shown_scope.owner&&shown_scope.mode==11;
    if(r->operation==S2_OP_nativeTouchUiPick&&((observed.context&S2_TOUCH_OPTIONS)||rewards||(observed.context&~(unsigned)S2_TOUCH_FOCUSED_TEXT)==S2_TOUCH_CAS)&&real(r->args[2])*w<2){
        unsigned budget=2048,world=observed.context&(S2_TOUCH_TOWN|S2_TOUCH_LIVE|S2_TOUCH_BUY|S2_TOUCH_BUILD|S2_TOUCH_CAS);
        if(world==S2_TOUCH_CAS&&!visible_window(observed.root,0,&budget,options_panel,options_shown,NULL))world=0; /* its context does not report the drawer */
        budget=2048;
        uint32_t button=world&&(admitted&S2_CONTROL_UI)?visible_window(observed.root,0,&budget,
            world==S2_TOUCH_CAS?household_tab:world==S2_TOUCH_TOWN?more_id:rewards?live_button:world==S2_TOUCH_BUY?buy_button:world==S2_TOUCH_BUILD?build_button:live_button,back_button,r):0;
        if(button&&widget_request_current(r)){
            int bx,by;s2_pie_center(button,s2_ui_factor(),&bx,&by);
            r->result=1|131072;r->point[0]=(float)r->result;
            r->point[1]=(float)bx/w;r->point[2]=(float)by/h;return;
        }
    }
    if(r->operation==S2_OP_nativeTouchCatalogInfo){
        if(!(admitted&S2_CONTROL_CATALOG)||!ready(r->epoch,1)||
           (unsigned)r->args[2]!=observed.context||(uint64_t)r->args[3]!=observed.size||
           (unsigned)r->args[4]!=r->epoch||
           (observed.context!=S2_TOUCH_BUY&&observed.context!=S2_TOUCH_BUILD))return;
        uint32_t hit=pick(r->epoch,x,y);s2_catalog_scope target={0};
        s2_reward_scope reward={0};
        if(s2_rewards_target(hit,observed.manager,observed.root,&reward)&&widget_request_current(r))
            r->result=s2_rewards_info(&reward,widget_request_current,r);
        else if(s2_catalog_target(binding->catalog,hit,observed.manager,observed.root,&target)&&widget_request_current(r))
            r->result=s2_catalog_info_shared(binding->catalog,&target,widget_request_current,r);
        return;
    }
    if(r->operation==S2_OP_nativeTouchHitKind||r->operation==S2_OP_nativeTouchUiPick||r->operation==S2_OP_nativeTouchTargets||
       r->operation==S2_OP_nativeCsPoint||r->operation==S2_OP_nativeTouchScroll||r->operation==S2_OP_nativeTouchFling){
        if(x<0||y<0||x>=w||y>=h)return;
        uint32_t hit=pick(r->epoch,x,y);unsigned kind=hit_kind(hit);
        int widget_kind=0;uint32_t widget=0;
        int name_x=x,name_y=y,family_name=(r->operation==S2_OP_nativeTouchUiPick||r->operation==S2_OP_nativeTouchHitKind)&&
            s2_family_name_hit(observed.manager,observed.root,x,y);
        if((admitted&S2_CONTROL_WIDGETS)&&kind!=2)
            widget=s2_widgets_target(binding->widgets,hit,observed.manager,observed.root,
                MEM32(observed.manager+binding->manager_modal),x,y,&widget_kind);
        if(widget){
            kind=1|8|(widget_kind==3?32:0)|(s2_widgets_bar(binding->widgets,hit,observed.manager,observed.root,
                MEM32(observed.manager+binding->manager_modal))?4:0);
            if(scroll_target!=widget||scroll_kind!=widget_kind||!scroll_token){
                scroll_drop_owner();
                if(!s2_widgets_hold(binding->widgets,widget,widget_kind,&scroll_owner,&scroll_release)||!widget_request_current(r)){
                    scroll_drop_owner();widget=0;kind=0;
                }
            }
            pthread_mutex_lock(&control_lock);
            if(widget&&(scroll_target!=widget||scroll_kind!=widget_kind||!scroll_token)){
                if(!++scroll_serial)++scroll_serial;
                scroll_target=widget;scroll_kind=widget_kind;scroll_token=((uint64_t)r->epoch<<32)|scroll_serial;
            }
            pthread_mutex_unlock(&control_lock);
        }else if(r->operation!=S2_OP_nativeTouchFling){
            pthread_mutex_lock(&control_lock);scroll_target=0;scroll_kind=0;scroll_token=0;pthread_mutex_unlock(&control_lock);
            scroll_drop_owner();
        }
        if(r->operation==S2_OP_nativeTouchUiPick&&!widget&&!(kind&65536)&&widget_request_current(r)&&
           !s2_text_editable(binding->text,hit)&&!s2_pie_open(observed.manager,observed.root,
               MEM32(observed.manager+binding->manager_modal),0,binding->pie_vt,binding->window_flags)){
            float radius=real(r->args[2])*w;uint32_t modal=MEM32(observed.manager+binding->manager_modal);
            const s2_ui_target_access access={observed.manager,observed.root,modal?modal:observed.root,binding->window_flags,
                s2_ui_factor(),w,h,r,widget_request_current,near_button,near_pick,near_tab};
            if(isfinite(radius)&&radius>=1&&radius<=512){
                uint32_t snapped=s2_ui_target_find(&access,&x,&y,(int)lroundf(radius),0);
                if(snapped&&widget_request_current(r)){hit=snapped;kind=hit_kind(hit);}
            }
        }
        if(r->operation==S2_OP_nativeTouchUiPick)floor_button_touched=(kind&65536)&&near_button(hit,r)&&floor_button(hit);
        if((admitted&S2_CONTROL_CATALOG)&&widget_request_current(r)&&
           (observed.context==S2_TOUCH_BUY||observed.context==S2_TOUCH_BUILD)){
            s2_catalog_scope target={0};
            if(s2_catalog_target(binding->catalog,hit,observed.manager,observed.root,&target)&&widget_request_current(r)){
                kind|=1|32|64;chosen_tile=target;
            }
            s2_reward_scope reward={0};if(s2_rewards_target(hit,observed.manager,observed.root,&reward)&&widget_request_current(r))kind|=1|32|64;
        }
        if((admitted&S2_CONTROL_TEXT)&&widget_request_current(r)&&s2_text_editable(binding->text,hit)){
            text_offer_at(hit,x,y);if(text_offer.window==hit&&widget_request_current(r))kind=1|16;
        }
        if((admitted&S2_CONTROL_TEXT)&&family_name&&widget_request_current(r)){kind=S2_FAMILY_NAME_KIND;x=name_x;y=name_y;}
        if((admitted&S2_CONTROL_UI)&&!widget&&hit&&kind!=2&&!(kind&16)&&ready(r->epoch,1)&&widget_request_current(r))
            /* The finger's own point, not the enlarged target: the scroll request of the same gesture sends that point. */
            kind|=s2_swipe_kind(hit,observed.manager,observed.root,(int)(name_x/s2_ui_factor()),(int)(name_y/s2_ui_factor()));
        for(uint32_t parent=hit,depth=0;parent&&depth<32;++depth){
            if(table(parent)==binding->pie_vt){
                kind=(admitted&S2_CONTROL_PIE)?pie_query(r,parent,w,h,&x,&y):0;
                break;
            }
            if(parent==observed.root)break;parent=MEM32(parent+0x58);
        }
        r->point[0]=(float)kind;r->point[1]=(float)x/w;r->point[2]=(float)y/h;
        r->result=kind;
        if(r->operation==S2_OP_nativeCsPoint){
            r->result=0;
            if((unsigned)r->args[3]!=r->epoch||kind!=2||(observed.context&S2_TOUCH_CAS))return;
            if(shown_scope.owner&&!s2_tools_same(binding,&shown_scope))return;
            pthread_mutex_lock(&control_lock);
            /* Drawing tools can only use the ordered ticket path. */
            unsigned tool=(unsigned)shown_tool_token;
            if(ready(r->epoch,1)&&void_monotonic_ns()<r->expiry&&
               (r->args[2]||((tool!=3&&tool!=4)&&
                (!(observed.context&(S2_TOUCH_BUILD|S2_TOUCH_BUY))||(uint64_t)r->args[4]==shown_tool_token))))
                r->result=void_input_point_if_generation(x,y,(int)r->args[2],r->generation);
            pthread_mutex_unlock(&control_lock);
        }else if(r->operation==S2_OP_nativeTouchScroll||r->operation==S2_OP_nativeTouchFling){
            r->result=0;
            if(!kind || (unsigned)r->args[5]!=r->epoch ||
               (uint64_t)r->args[4]!=observed.size || (unsigned)r->args[3]!=observed.context)return;
            int amount=(int)r->args[2];if(!amount||amount<-8||amount>8)return;
            if(r->operation==S2_OP_nativeTouchFling&&(!widget||!scroll_token||(uint64_t)r->args[6]!=scroll_token))return;
            if(widget&&widget_request_current(r)){
                if(widget_kind==2){r->result=s2_widgets_editor(binding->widgets,widget,amount,widget_request_current,r);return;}
                if(widget_kind==3){r->result=s2_widgets_catalog(binding->widgets,widget,amount,widget_request_current,r);return;}
            }
            if(kind&(256|512)){
                double factor=s2_ui_factor();int tx,ty,step=s2_swipe_step(hit,observed.manager,observed.root,
                    (int)(x/factor),(int)(y/factor),amount,observed.context,&tx,&ty);
                pthread_mutex_lock(&control_lock);
                if(step==1&&ready(r->epoch,1)&&widget_request_current(r))
                    r->result=void_input_point_if_generation((int)(tx*factor),(int)(ty*factor),0,r->generation);
                else r->result=step==2;
                pthread_mutex_unlock(&control_lock);
                return;
            }
            pthread_mutex_lock(&control_lock);
            if(ready(r->epoch,0)&&void_monotonic_ns()<r->expiry)r->result=void_input_point_if_generation(x,y,amount,r->generation);
            pthread_mutex_unlock(&control_lock);
        }else if(r->operation==S2_OP_nativeTouchTargets){r->result=0;if(kind==2)target_process(r,x,y,w,h,0);}
        return;
    }
    if(r->operation==S2_OP_nativeTouchCamera||r->operation==S2_OP_nativeTouchPan){
        struct camera_scope scope;
        if(!camera_resolve(&scope,r->epoch))return;scope.expiry=r->expiry;scope.generation=r->generation;scope.check_input=1;
        s2_camera_motion motion={.size=((uint64_t)(uint32_t)h<<32)|(uint32_t)w};
        if(r->operation==S2_OP_nativeTouchPan){
            if(!pan_in_bar&&hit_kind(pick(r->epoch,x,y))!=2)return;
            motion.dx=real(r->args[2])-real(r->args[0]);motion.dy=real(r->args[3])-real(r->args[1]);
        }else {motion.dx=real(r->args[0]);motion.dy=real(r->args[1]);motion.yaw=real(r->args[2]);motion.zoom=real(r->args[3]);motion.pitch=real(r->args[4]);}
        if(!isfinite(motion.dx)||!isfinite(motion.dy)||!isfinite(motion.yaw)||!isfinite(motion.zoom)||!isfinite(motion.pitch)||
           fabsf(motion.dx)>1||fabsf(motion.dy)>1||fabsf(motion.yaw)>3.141593f||fabsf(motion.zoom)>1||fabsf(motion.pitch)>1.570797f)return;
        const s2_camera_access access={scope.camera,scope.setter,binding->camera_layout,&control_lock,&scope,
            camera_refresh,camera_snapshot,camera_basis};
        r->result=s2_camera_motion_apply(&access,&motion);return;
    }
    unavailable(r->operation);
}
void s2_controls_drawing_drop(unsigned serial)
{
    atomic_compare_exchange_strong(&drawing_ticket,&serial,0);
}
static void drawing_expire_locked(uint64_t now)
{
    if(drawing_ticket&&now>=drawing.expiry){
        void_log("[touch-drop] Stories drawing point %u expired after 15000 ms",drawing.id);
        s2_controls_drawing_drop(drawing.id);
    }
}
static int drawing_submit(const int64_t *args,uint64_t token)
{
    float nx=real(args[0]),ny=real(args[1]);
    if(!(nx>=0&&nx<=1&&ny>=0&&ny<=1))return 0;
    pthread_mutex_lock(&control_lock);
    uint64_t now=void_monotonic_ns();
    drawing_expire_locked(now);
    int w=(int)observed.size,h=(int)(observed.size>>32);
    int ok=!request.state&&!drawing_ticket&&w>1&&h>1&&
        (observed.context==S2_TOUCH_BUILD||observed.context==S2_TOUCH_BUY)&&
        ((unsigned)token==3||(unsigned)token==4)&&token==shown_tool_token&&
        (uint64_t)args[3]==observed.epoch;
    if(ok){
        if(!++next_request)++next_request;
        drawing=(struct drawing_point){.id=next_request,.epoch=observed.epoch,.context=observed.context,
            .size=observed.size,.token=token,.expiry=now+UINT64_C(15000000000),
            .x=point_pixel(nx,w),.y=point_pixel(ny,h)};
        /* Another pump can reject a full destination as soon as the
         * input lock opens. Never resurrect a ticket that it dropped. */
        drawing_ticket=drawing.id;
        ok=void_input_drawing_barrier(drawing.id,&drawing.generation);
        if(!ok){
            s2_controls_drawing_drop(drawing.id);
            void_log("[touch-drop] Stories drawing marker refused");
        }
    }
    pthread_mutex_unlock(&control_lock);
    if(ok)void_wait_broadcast();
    return ok;
}
/* The original guest processes earlier keys and posted messages before
 * this group. Check the owner at Move and again at Down, with the single
 * scene pick immediately before the irrevocable button claim. */
int s2_controls_drawing_take(unsigned serial,int press,uint32_t *point,uint32_t *keys)
{
    pthread_mutex_lock(&control_lock);
    drawing_expire_locked(void_monotonic_ns());
    struct drawing_point tap=drawing;
    int ok=serial&&serial==drawing_ticket&&tap.id==serial&&tap.moved==press&&
        tap.token==shown_tool_token&&tap.context==observed.context&&ready(tap.epoch,1);
    pthread_mutex_unlock(&control_lock);
    if(!ok)return 0;

    void_regs saved;void_regs_save(&saved);
    if(press)ok=hit_kind(pick(tap.epoch,tap.x,tap.y))==2;
    if(ok)ok=s2_tools_same(binding,&shown_scope);
    if(ok&&press)ok=void_files_neighborhood_active(1);
    void_regs_load(&saved);
    pthread_mutex_lock(&control_lock);
    drawing_expire_locked(void_monotonic_ns());
    ok=ok&&drawing_ticket==serial&&tap.token==shown_tool_token&&tap.context==observed.context&&
        tap.size==observed.size&&ready(tap.epoch,1)&&
        (!press||atomic_compare_exchange_strong(&drawing_ticket,&serial,0))&&
        void_input_drawing_edge(tap.x,tap.y,press,&drawing.generation,keys);
    if(ok){
        drawing.moved=1;
        *point=(uint32_t)(uint16_t)tap.y<<16|(uint16_t)tap.x;
    }
    pthread_mutex_unlock(&control_lock);
    return ok;
}
void s2_controls_pump(void)
{
    if(!binding || observed.thread!=void_thread_id())return;
    s2_stories_caf_reframe(s2_controls_caf_view());
    void_regs saved;void_regs_save(&saved);
    if(scroll_owner&&!scroll_token)scroll_drop_owner();
    if(text_offer.window&&(void_monotonic_ns()>=text_offer.expires||!text_scope_current(0)))text_scope_drop(0);
    if(text_session.window&&!text_scope_current(1))text_scope_drop(1);
    if(target_offer.release&&(target_offer.epoch!=observed.epoch||target_offer.size!=observed.size||
        target_offer.generation!=void_input_generation()||void_monotonic_ns()>=target_offer.expiry||
        !ready(target_offer.epoch,1)||!s2_tools_same(binding,&target_offer.scope)))target_offer_drop();
    int w,h;void_input_screen_size(&w,&h);
    uint64_t size=((uint64_t)(uint32_t)h<<32)|(uint32_t)w;
    pthread_mutex_lock(&control_lock);
    uint32_t manager=manager_root(observed.manager)?observed.manager:0;
    uint32_t capture=manager?MEM32(manager+binding->manager_capture):0;
    uint32_t modal=manager?MEM32(manager+binding->manager_modal):0;
    uint32_t depth=manager?MEM32(manager+binding->manager_depth):0;
    uint32_t caf_before=caf_current();
    int caf_capture=caf_before&&(!capture||s2_caf_rotation(s2_caf_binding_for(binding->edition),capture,caf_before,observed.manager));
    if(observed.size!=size||(!caf_capture&&!text_offer_capture(observed.capture,capture)&&observed.capture!=capture)||observed.modal!=modal||observed.depth!=depth){
        invalidate_locked();observed.size=size;observed.capture=capture;observed.modal=modal;observed.depth=depth;
    }
    observed.capture=capture;
    unsigned epoch=observed.epoch;pthread_mutex_unlock(&control_lock);
    if(ready(epoch,0))s2_graphics_choices_tick();
    static uint64_t preset_retry;
    if(s2_graphics_preset_pending()&&void_monotonic_ns()>=preset_retry&&ready(epoch,0)){
        struct request startup={.epoch=epoch,.generation=void_input_generation()};
        preset_retry=void_monotonic_ns()+UINT64_C(1000000000);
        s2_graphics_preset_apply(s2_graphics_preset_desired(),0,request_scope_current,&startup);
    }
    s2_tool_scope tools={0};int tools_ok=(admitted&S2_CONTROL_PREVIEW)&&ready(epoch,1)&&
        camera_window_ready(observed.scene)&&s2_tools_snapshot(binding,observed.scene,&tools);
    if(tools_ok&&shown_scope.owner&&(shown_scope.owner!=tools.owner||shown_scope.mode!=tools.mode||
       shown_scope.mode_object!=tools.mode_object||shown_scope.scene!=tools.scene)){
        pthread_mutex_lock(&control_lock);invalidate_locked();epoch=observed.epoch;pthread_mutex_unlock(&control_lock);
    }
    int cost=tools_ok&&tools.kind==2?s2_tools_cost(binding->tools,tools.tool):-1;
    if(tools_ok&&(!ready(epoch,1)||!s2_tools_same(binding,&tools)))tools_ok=0;
    struct camera_scope camera;int camera_ok=camera_resolve(&camera,epoch);
    if(tools_ok&&tools.context!=S2_TOUCH_TOWN&&!camera_ok)tools_ok=0;
    pthread_mutex_lock(&control_lock);
    if(observed.camera && (!camera_ok||observed.camera!=camera.camera||observed.view!=camera.view||observed.entry!=camera.entry||observed.setter!=camera.setter))invalidate_locked();
    uint32_t caf=caf_current();
    if((observed.context&S2_TOUCH_CAS)&&!caf)invalidate_locked();
    observed.context=caf?S2_TOUCH_CAS:tools_ok?tools.context:0;observed.camera=observed.view=observed.entry=observed.setter=0;
    if(camera_ok){observed.camera=camera.camera;observed.view=camera.view;observed.entry=camera.entry;observed.setter=camera.setter;if(!observed.context)observed.context=camera.mode==8||camera.mode==9?S2_TOUCH_TOWN:camera.mode==2?S2_TOUCH_LIVE:camera.mode==4?S2_TOUCH_BUILD:S2_TOUCH_BUY;
        observed.projection[0]=scalar(camera.camera+binding->camera_layout->fov);
        observed.projection[1]=(float)w/h;observed.projection[2]=scalar(camera.camera+binding->camera_layout->distance);}
    unsigned kind=tools_ok?tools.kind:camera_ok?1:0;
    if(!caf)observed.context|=options_context(observed.context,(tools_ok?tools.mode:camera_ok?camera.mode:0)==11);
    /* A valid original tool still needs an identity nonce when its operation
     * kind is unsupported. Zero kind grants no extra operation, while Java
     * can reject a chooser after the original router replaces that tool. */
    if((kind||tools_ok)&&(!shown_tool_token||memcmp(&shown_scope,&tools,sizeof tools))){
        if(!++tool_serial)++tool_serial;shown_tool_token=((uint64_t)tool_serial<<32)|kind;
    }else if(!kind&&!tools_ok)shown_tool_token=0;
    shown_scope=tools_ok?tools:(s2_tool_scope){0};shown_tool_cost=tools_ok?cost:-1;
    s2_preview_publish(shown_scope.tool,shown_scope.selection,shown_scope.object);
    if(observed.modal_scope || (observed.manager && manager_root(observed.manager) && (MEM32(observed.manager+binding->manager_depth)||MEM32(observed.manager+binding->manager_modal))))observed.context|=S2_TOUCH_MODAL;
    if(caf&&s2_text_editable(binding->text,MEM32(observed.manager+0x34)))observed.context|=S2_TOUCH_FOCUSED_TEXT;
    /* While the manager holds the mouse (the port's own press) neither tool nor camera resolves and the context is
     * empty, but the mode has not changed: LS shows the catalogue card from that very click (5C2EDF). */
    if(observed.context||!foreign_capture())s2_catalog_context(observed.context);

    /* Same fence as CS: idle manager, no finger, no open text field. */
    int lot=camera_ok&&(camera.mode==2||camera.mode==3||camera.mode==4)&&!caf;epoch=observed.epoch;
    if(!text_offer.window&&!text_session.window&&!scroll_owner&&!void_input_active()&&ready(epoch,1)){
        pthread_mutex_unlock(&control_lock);int moved=s2_stories_fit_tick(observed.root,lot);
        pthread_mutex_lock(&control_lock);if(moved)invalidate_locked();
    }
    struct request local=request;int work=request.state==1&&!text_read_waits(&request);
    drawing_expire_locked(void_monotonic_ns());
    if(work)request.state=2;
    pthread_mutex_unlock(&control_lock);
    s2_fill_publish(observed.context==S2_TOUCH_BUILD?shown_scope.tool:0,shown_tool_token);
    if(shown_scope.tool)s2_build_tool_publish(s2_build_tool_mode(shown_scope.tool),shown_scope.tool,table(shown_scope.tool));
    s2_ui_tip_pump(manager,manager?observed.root:0);
    s2_swipe_pump(observed.context);
    s2_fill_pump(binding,observed.manager,observed.root,observed.scene,observed.context,shown_tool_token,observed.epoch,s2_controls_epoch);
    if(work){process(&local);pthread_mutex_lock(&control_lock);
        if(request.id==local.id&&request.state==2){local.state=3;request=local;local.rows=0;local.targets=0;pthread_cond_broadcast(&control_ready);}
        control_free_rows(local.rows,local.rows?local.row_count:0);free(local.targets);
        pthread_mutex_unlock(&control_lock);}
    void_regs_load(&saved);
}
static int64_t exchange_payload(unsigned operation,const int64_t *args,unsigned count,float point[3],const char *text,char ***rows,unsigned *row_count,char output[S2_TEXT_BYTES+1],unsigned *output_length,s2_world_targets **targets)
{
    if(count>8)return 0;
    /* A loading screen takes no taps, and its guest may not pump for seconds: never hold the UI thread for one. */
    if((operation==S2_OP_nativeTouchUiPick||operation==S2_OP_nativeTouchHitKind||operation==S2_OP_nativeTouchTargets)&&s2_stories_loading())return 0;
    pthread_mutex_lock(&control_lock);
    if(!binding || !observed.root || request.state){pthread_mutex_unlock(&control_lock);return 0;}
    uint64_t budget=operation==S2_OP_nativeTouchTargets&&!target_live_warmed?UINT64_C(2000000000):UINT64_C(500000000);
    struct timespec until;clock_gettime(CLOCK_REALTIME,&until);until.tv_sec+=(time_t)(budget/1000000000);until.tv_nsec+=(long)(budget%1000000000);
    if(until.tv_nsec>=1000000000){++until.tv_sec;until.tv_nsec-=1000000000;}
    if(!++next_request)++next_request;
    request=(struct request){.id=next_request,.operation=operation,.epoch=observed.epoch,.state=1,
        .expiry=void_monotonic_ns()+budget,.generation=void_input_generation()};
    if(text){size_t bytes=strlen(text);if(bytes>S2_TEXT_BYTES){request.state=0;pthread_mutex_unlock(&control_lock);return 0;}memcpy(request.text,text,bytes+1);}
    memcpy(request.args,args,count*sizeof *args);void_wait_broadcast();
    while(request.state==1||request.state==2)if(pthread_cond_timedwait(&control_ready,&control_lock,&until))break;
    /* Only the stories-graphics worker calls SetMinimalGraphics. If the owner
     * has claimed it, release the mutex and collect its actual completion.
     * process() still rejects a claim that reaches admission too late. */
    while(operation==S2_OP_nativeSetMinimalGraphics&&request.state==2)
        pthread_cond_wait(&control_ready,&control_lock);
    int64_t result=request.state==3?request.result:0;
    if(point && request.state==3)memcpy(point,request.point,sizeof request.point);
    if(request.state!=3)invalidate_locked(); /* A timed-out owner may still be inside a guest call. */
    if(output&&output_length&&request.state==3){*output_length=request.text_length;memcpy(output,request.text,request.text_length+1);}
    if(rows&&row_count&&request.state==3){*rows=request.rows;*row_count=request.row_count;request.rows=0;}
    if(targets&&request.state==3){*targets=request.targets;request.targets=0;}
    control_free_rows(request.rows,request.rows?request.row_count:0);request.rows=0;
    free(request.targets);request.targets=0;
    request.state=0;pthread_mutex_unlock(&control_lock);return result;
}

static int64_t exchange(unsigned op,const int64_t *args,unsigned count,float point[3])
{ return exchange_payload(op,args,count,point,0,0,0,0,0,0); }

#ifdef __ANDROID__
extern void *void_android_window_acquire(uint32_t *serial);
static void view_open(struct view_map *v)
{
    int w,h;uint32_t serial;memset(v,0,sizeof *v);
    ANativeWindow *window=void_android_window_acquire(&serial);if(!window)return;
    int width=ANativeWindow_getWidth(window),height=ANativeWindow_getHeight(window);ANativeWindow_release(window);
    if(!s2_stories_input_extent(&w,&h))void_input_screen_size(&w,&h);
    view_fit(v,w,h,width,height);
}
static int64_t wire(float f){uint32_t b;memcpy(&b,&f,4);return b;}
/* The positions, distances and sizes of one operation, from the window to the picture. The mouse has pointer_input. */
static int view_args(struct view_map *v,int op,int64_t *args)
{
    float x=real(args[0]),y=real(args[1]);memset(v,0,sizeof *v);
    switch(op){
    case S2_OP_nativeTouchHitKind:case S2_OP_nativeCsPoint:case S2_OP_nativeTouchUiPick:case S2_OP_nativeTouchTargets:
    case S2_OP_nativeTouchFillRoom:case S2_OP_nativeTouchPan:case S2_OP_nativeTouchScroll:case S2_OP_nativeTouchFling:
    case S2_OP_nativeTouchCatalogInfo:case S2_OP_nativeTouchReadText:case S2_OP_nativeReadText:case S2_OP_nativeTouchTooltip:
        break;
    case S2_OP_nativeTouchCamera:
        view_open(v);
        if(v->bars){args[0]=wire(x*v->width/v->w);args[1]=wire(y*v->height/v->h);}
        return 1;
    default:return 1;
    }
    /* A pan may go on beside the picture (process), but not outside the window. */
    if(op==S2_OP_nativeTouchPan&&!(x>=0&&x<=1&&y>=0&&y<=1))return 0;
    view_open(v);
    int inside=view_in(v,&x,&y);
    if(op==S2_OP_nativeTouchPan){
        float to_x=real(args[2]),to_y=real(args[3]);view_in(v,&to_x,&to_y);
        args[2]=wire(to_x);args[3]=wire(to_y);
    }
    if(op==S2_OP_nativeTouchUiPick){
        float diameter=real(args[2]);
        /* Back asks with one pixel in the corner of the window (TouchLayer.back). The corner can lie in a bar, and one
         * pixel of a small window can be several of the game: keep the question, at the nearest corner of the picture. */
        int back=isfinite(diameter)&&diameter>0&&diameter*v->width<2;
        if(v->bars)diameter=diameter*v->width/v->w;
        if(back&&v->width){
            int w,h;void_input_screen_size(&w,&h);
            if(!inside){x=fmaxf(0,fminf(1,x));y=fmaxf(0,fminf(1,y));}
            if(w>0&&diameter*w>=2)diameter=1.5f/w;
        }
        args[2]=wire(diameter);
    }
    args[0]=wire(x);args[1]=wire(y);return 1;
}
/* nativeMouseMove / nativeMouseWarp (normalized x,y; args[2] != 0: relative). An absolute point is clamped to the game
 * rect, so the DirectInput delta equals the cursor delta and the guest never sees a position outside the window
 * (-0.1,1.2 -> 0,h-1). A relative move is limited to one screen; the host clamps the cursor itself. */
static void pointer_input(int op,const int64_t *args)
{
    int w,h;void_input_screen_size(&w,&h);
    float x=real(args[0]),y=real(args[1]);if(!isfinite(x)||!isfinite(y)||w<=0||h<=0)return;
    if(op==S2_OP_nativeMouseMove&&args[2])pointer_in_bar=0;
    else {struct view_map view;view_open(&view);pointer_in_bar=!view_in(&view,&x,&y);}
    if(op==S2_OP_nativeMouseMove&&args[2])void_input_mouse_move((int)lroundf(fmaxf(-1,fminf(1,x))*w),(int)lroundf(fmaxf(-1,fminf(1,y))*h));
    else {
        int px=point_pixel(x,w),py=point_pixel(y,h);
        if(op==S2_OP_nativeMouseMove){uint32_t cx,cy;void_input_cursor(&cx,&cy);void_input_mouse_move(px-(int)cx,py-(int)cy);}
        else void_input_mouse_warp(px,py);
    }
}

JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeNeighborhoodActive(JNIEnv *,jclass,jboolean);
JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeNeighborhoodBackground(JNIEnv *,jclass);
static jlong JNICALL input_call(JNIEnv *env,jclass cls,jint op,jlongArray values,jbyteArray text)
{
    (void)cls;
    int64_t args[8]={0};jsize n=values?(*env)->GetArrayLength(env,values):0;
    if(n>8||!s2_controls_args_valid((unsigned)op,(unsigned)n))return 0;if(n)(*env)->GetLongArrayRegion(env,values,0,n,(jlong *)args);
    if(op==S2_OP_nativeCsCancelPoint){drawing_ticket=0;return 0;}
    /* Withdrawal must not wait behind the guest it is trying to stop. */
    if(op==S2_OP_nativeKey&&args[0]==VOID_KEY_DRAW_PAIR&&!args[1]){
        void_input_key(VOID_KEY_DRAW_PAIR,0);return 0;
    }
    int drawing_request=op==S2_OP_nativeCsPoint&&!args[2]&&((unsigned)args[4]==3||(unsigned)args[4]==4);
    switch(op){
    case S2_OP_nativeKey:case S2_OP_nativeMouseButton:case S2_OP_nativeMouseMove:case S2_OP_nativeMouseWarp:case S2_OP_nativeMouseWheel:
    case S2_OP_nativeCsPoint:case S2_OP_nativeTouchPan:case S2_OP_nativeTouchCamera:
    case S2_OP_nativeTouchObjectPreview:case S2_OP_nativeTouchScroll:case S2_OP_nativeTouchFling:case S2_OP_nativeTouchToolMenu:
    case S2_OP_nativeTouchReplaceText:case S2_OP_nativeReplaceText:case S2_OP_nativeCheatExecute:
        s2_preview_budget_input();
        /* A drawing ticket rearms on the guest before its claim. The UI
         * must still be able to revoke it while that thread is stalled. */
        if(!drawing_request&&!void_files_neighborhood_active(1))return op==S2_OP_nativeCheatExecute||op==S2_OP_nativeTouchReplaceText||op==S2_OP_nativeReplaceText?S2_SLIDER_REJECTED:0;
        break;
    default:break;
    }
    int w,h;void_input_screen_size(&w,&h);
    struct view_map view;if(!view_args(&view,op,args))return 0;
    switch(op){
    case S2_OP_nativeTouchCancelText:case S2_OP_nativeCancelText:++text_cancel_epoch;return 0;
    case S2_OP_nativeTouchReplaceText:case S2_OP_nativeReplaceText:
    case S2_OP_nativeCheatExecute:{
        jsize size=text?(*env)->GetArrayLength(env,text):0;if(!text||size>(op==S2_OP_nativeCheatExecute?512:S2_TEXT_BYTES)||(op==S2_OP_nativeCheatExecute&&size<1))return S2_SLIDER_REJECTED;
        char command[S2_TEXT_BYTES+1];(*env)->GetByteArrayRegion(env,text,0,size,(jbyte *)command);command[size]=0;
        if(memchr(command,0,size))return S2_SLIDER_REJECTED;
        return exchange_payload((unsigned)op,args,(unsigned)n,0,command,0,0,0,0,0);
    }
    case S2_OP_nativeCheatCancel:s2_controls_cancel();return 0;
    case S2_OP_nativeMinimalGraphics:return s2_graphics_preset_active();
    case S2_OP_nativeSetMinimalGraphics:return exchange((unsigned)op,args,(unsigned)n,NULL);
    case S2_OP_nativeNeighborhoodActive:return Java_org_sims2_port_GameActivity_nativeNeighborhoodActive(env,cls,args[0]!=0);
    case S2_OP_nativeNeighborhoodBackground:return Java_org_sims2_port_GameActivity_nativeNeighborhoodBackground(env,cls);
    case S2_OP_nativeKey:
        if(args[0]==0x11B)__atomic_store_n(&back_escape,void_monotonic_ns()+UINT64_C(3000000000),__ATOMIC_RELEASE); /* GameInput.backEscape */
        if((args[0]>=0&&args[0]<256)|| args[0] == VOID_KEY_DRAW_PAIR || args[0] == VOID_KEY_CANCEL_TOOL)void_input_key((uint32_t)args[0],args[1]!=0);return 0;
    case S2_OP_nativeMouseButton:
        if(!pointer_button((int)args[0],args[1]!=0))return 0;
        floor_click((int)args[0],args[1]!=0);
        void_input_mouse_button((int)args[0],args[1]!=0);return 0;
    case S2_OP_nativeMouseMove: case S2_OP_nativeMouseWarp:pointer_input(op,args);return 0;
    case S2_OP_nativeMouseWheel:void_input_mouse_wheel((int)args[0]);return 0;
    case S2_OP_nativeLowMemory:s2_controls_low_memory();return 0;
    case S2_OP_nativeFpsLimit:return s2_policy_fps_limit();
    case S2_OP_nativeRenderer:return s2r_selected_backend();
    case S2_OP_nativeTouchContext:return s2_controls_context();
    case S2_OP_nativeTestingCheats:return s2_cheat_testing_enabled();
    case S2_OP_nativeTouchLayoutEpoch:return s2_controls_epoch();
    case S2_OP_nativeTouchGameSize:return ((uint64_t)(uint32_t)h<<32)|(uint32_t)w;
    case S2_OP_nativeTouchToolToken:return (int64_t)shown_tool_token;
    case S2_OP_nativeTouchCursor:{uint32_t x,y;void_input_cursor(&x,&y);return ((uint64_t)y<<32)|x;}
    case S2_OP_nativeTouchScrollOwner:return (int64_t)scroll_token;
    case S2_OP_nativeTouchStopFling:scroll_token=0;return 0;
    case S2_OP_nativeTouchCameraContact:return 0;
    case S2_OP_nativeTouchSwipeFeedback:return s2_swipe_feedback();
    case S2_OP_nativeTouchObjectCost:return shown_tool_cost;
    case S2_OP_nativeTouchFillKind:return s2_fill_visible();
    case S2_OP_nativeBuildToolMode:return s2_build_mode_shown();
    case S2_OP_nativeTextLimit:return text_limit;
    case S2_OP_nativeTouchTooltip:{float x=real(args[0]),y=real(args[1]);if(!isfinite(x)||!isfinite(y)||x<0||x>1||y<0||y>1)return 0;
        int asked=s2_ui_tip_request(point_pixel(x,w),point_pixel(y,h),args[2]!=0);if(asked)void_wait_broadcast();return asked;}
    case S2_OP_nativeTouchFillRoom:{float x=real(args[0]),y=real(args[1]);if(!isfinite(x)||!isfinite(y)||x<0||x>1||y<0||y>1)return S2_SLIDER_REJECTED;
        return s2_fill_request(point_pixel(x,w),point_pixel(y,h),(uint64_t)args[2],(unsigned)args[3],(uint64_t)args[4],(unsigned)args[5]);}
    case S2_OP_nativeTouchFillRoomStatus:return s2_fill_status((unsigned)args[0]);
    case S2_OP_nativeTouchRotateObject:
        unavailable((unsigned)op);return S2_SLIDER_REJECTED;
    /* These games cannot raise an object: their object tool handles the commands 2FE3C0CE, 7075D7EB, 8CA297E2, ACB3A629
     * and ECB3FB43 (PS 4C2869, LS 4B5E6A), without Legacy's 751087E9/751087F5 (A067C3AA), and nothing in them reads the
     * movable-height flag (object field 52, bit 9). */
    case S2_OP_nativeTouchObjectHeightCapable:return 0;
    case S2_OP_nativeTouchHeightObject:return S2_SLIDER_REJECTED;
    /* Legacy moves the 800x600 family editor on a canvas lower than 600. This canvas never is (s2_stories_scale_resolution)
     * and only a lot uses the smaller layout (s2_stories_fit_tick), so the whole editor is always on the screen. */
    case S2_OP_nativeTouchPanCas:return 0;
    case S2_OP_nativeTouchFloorButtonUsed:return floor_button_used;
    /* The rewards panel is the mode 11 of the original owner; its context is Buy. */
    case S2_OP_nativeTouchRewards:{pthread_mutex_lock(&control_lock);int shown=shown_scope.owner&&shown_scope.mode==11;pthread_mutex_unlock(&control_lock);return shown;}
    /* Text is replaced within the request itself: there is no later receipt. */
    case S2_OP_nativeTouchReplaceTextStatus:case S2_OP_nativeReplaceTextStatus:return S2_SLIDER_REJECTED;
    case S2_OP_nativeTouchRotateObjectStatus:return S2_SLIDER_REJECTED;
    case S2_OP_nativeTouchUiScale:case S2_OP_nativeUiScale:return s2_stories_scale_value();
    case S2_OP_nativeTouchSetUiScale:case S2_OP_nativeSetUiScale:return exchange((unsigned)op,args,(unsigned)n,NULL);
    case S2_OP_nativeTouchHitKind:
        if(raw_ui_allowed())return raw_ui_hit(real(args[0]),real(args[1]));
        return exchange((unsigned)op,args,(unsigned)n,NULL);
    case S2_OP_nativeCsPoint:{
        if(drawing_request)return drawing_submit(args,(uint64_t)args[4]);
        if(!args[2]&&(s2_controls_context()&(S2_TOUCH_BUY|S2_TOUCH_BUILD))&&
           (uint64_t)args[4]!=shown_tool_token)return 0;
        return exchange((unsigned)op,args,(unsigned)n,NULL);}
    case S2_OP_nativeTouchPan:case S2_OP_nativeTouchCamera:
    case S2_OP_nativeTouchConfirmTarget:case S2_OP_nativeTouchObjectPreview:case S2_OP_nativeTouchCatalogInfo:
    case S2_OP_nativeTouchClearCatalog:case S2_OP_nativeTouchToolMenu:case S2_OP_nativeTouchScroll:case S2_OP_nativeTouchFling:return exchange((unsigned)op,args,(unsigned)n,NULL);
    default:unavailable((unsigned)op);return 0;
    }
}
/* Isolated engines register StoriesInput explicitly; parent-loader native
 * method lookup cannot discover their file cursor registry. */
extern jintArray s2_cursor_sample_jni(JNIEnv *env,jint previous);
static jobject JNICALL input_query(JNIEnv *env,jclass cls,jint op,jlongArray values)
{
    (void)cls;int64_t args[8]={0};jsize n=values?(*env)->GetArrayLength(env,values):0;
    if(n>8||!s2_controls_args_valid((unsigned)op,(unsigned)n))return NULL;if(n)(*env)->GetLongArrayRegion(env,values,0,n,(jlong *)args);
    if(op==S2_OP_nativeCursorFrame)return (jobject)s2_cursor_sample_jni(env,(jint)args[0]);
    struct view_map view;if(!view_args(&view,op,args))return NULL;
    if(op==S2_OP_nativeTouchReadText||op==S2_OP_nativeReadText){
        char value[S2_TEXT_BYTES+1]={0};unsigned count=0;
        int64_t result=exchange_payload((unsigned)op,args,(unsigned)n,0,0,0,0,value,&count,0);
        if(result!=S2_SLIDER_CHANGED)return 0;
        jbyteArray out=(*env)->NewByteArray(env,count);if(out&&count)(*env)->SetByteArrayRegion(env,out,0,count,(const jbyte *)value);return out;
    }
    if(op==S2_OP_nativeTouchTargets){
        s2_world_targets *targets=0;
        int64_t accepted=exchange_payload((unsigned)op,args,(unsigned)n,0,0,0,0,0,0,&targets);
        jobjectArray out=0;
        jclass type=accepted&&targets?(*env)->FindClass(env,"org/sims2/port/GameActivity$WorldTarget"):0;
        jmethodID ctor=type?(*env)->GetMethodID(env,type,"<init>","(IIIIJ[B)V"):0;
        if(ctor)out=(*env)->NewObjectArray(env,(jsize)targets->count,type,0);
        for(unsigned i=0;out&&i<targets->count&&!(*env)->ExceptionCheck(env);++i){
            s2_world_target *item=&targets->items[i];jsize length=(jsize)strlen(item->name);
            jbyteArray name=(*env)->NewByteArray(env,length);if(!name)break;
            (*env)->SetByteArrayRegion(env,name,0,length,(const jbyte *)item->name);
            jobject target=(*env)->NewObject(env,type,ctor,item->x,item->y,item->anchor_x,item->anchor_y,(jlong)item->key,name);
            (*env)->DeleteLocalRef(env,name);if(!target)break;
            (*env)->SetObjectArrayElement(env,out,(jsize)i,target);(*env)->DeleteLocalRef(env,target);
        }
        free(targets);return out;
    }
    if(op==S2_OP_nativeCheatRows){
        char **rows=0;unsigned count=0;
        int64_t status=exchange_payload((unsigned)op,args,(unsigned)n,0,0,&rows,&count,0,0,0);
        jobjectArray out=0;jclass type=(*env)->FindClass(env,"java/lang/String");
        if(status==S2_SLIDER_CHANGED&&type)out=(*env)->NewObjectArray(env,(jsize)count,type,0);
        for(unsigned i=0;out&&i<count&&!(*env)->ExceptionCheck(env);++i){
            jstring row=(*env)->NewStringUTF(env,rows[i]);if(!row)break;
            (*env)->SetObjectArrayElement(env,out,(jsize)i,row);(*env)->DeleteLocalRef(env,row);
        }
        if(type)(*env)->DeleteLocalRef(env,type);control_free_rows(rows,count);return out;
    }
    if(op==S2_OP_nativeFrameTimes){
        unsigned count=args[0]<0?0:args[0]>S2_FRAME_TIMES?S2_FRAME_TIMES:(unsigned)args[0];
        uint32_t intervals[S2_FRAME_TIMES];jlong data[S2_FRAME_TIMES+1];
        data[0]=(jlong)s2_frame_stats_read(intervals,count);
        for(unsigned i=0;i<count;++i)data[i+1]=intervals[i];
        jlongArray out=(*env)->NewLongArray(env,count+1);
        if(out)(*env)->SetLongArrayRegion(env,out,0,count+1,data);return out;
    }
    if(op==S2_OP_nativeGpuStrings){char text[300];s2_frame_stats_gpu_get(text);return (*env)->NewStringUTF(env,text);}
    if(op==S2_OP_nativeCapabilities)return (*env)->NewStringUTF(env,
        "save-session-v1; Shared touch controls, area selection, preview/drop, room fill, catalog/reward information, scrolling, text input, cheats, graphics presets and CAF model controls. Height adjustment and persistent preview caches remain unavailable.");
    if(op==S2_OP_nativeTouchUiPick){
        float point[3]={0,real(args[0]),real(args[1])};int64_t accepted=0;
        /* A following DOWN must not block dispatch of POINTER_DOWN. */
        if(drawing_ticket&&!pthread_mutex_trylock(&control_lock)){
            drawing_expire_locked(void_monotonic_ns());
            pthread_mutex_unlock(&control_lock);
        }
        if(drawing_ticket)point[0]=-1;
        else if(op==S2_OP_nativeTouchUiPick && raw_ui_allowed())point[0]=(float)raw_ui_hit(point[1],point[2]);
        else accepted=exchange((unsigned)op,args,(unsigned)n,point);
        view_out(&view,&point[1],&point[2]);
        jfloatArray out=(*env)->NewFloatArray(env,3);if(out)(*env)->SetFloatArrayRegion(env,out,0,3,point);return out;}
    unavailable((unsigned)op);return NULL;
}
int s2_controls_register(JavaVM *vm,jobject activity)
{
    JNIEnv *env=NULL;int attached=0;
    if((*vm)->GetEnv(vm,(void **)&env,JNI_VERSION_1_6)==JNI_EDETACHED){
        if((*vm)->AttachCurrentThread(vm,&env,NULL)!=JNI_OK)return 0;attached=1;}
    if(!env)return 0;
    jclass owner=(*env)->GetObjectClass(env,activity);
    jmethodID getter=(*env)->GetMethodID(env,owner,"getClassLoader","()Ljava/lang/ClassLoader;");
    jobject loader=getter?(*env)->CallObjectMethod(env,activity,getter):NULL;
    jclass loader_class=loader?(*env)->GetObjectClass(env,loader):NULL;
    jmethodID load=loader_class?(*env)->GetMethodID(env,loader_class,"loadClass","(Ljava/lang/String;)Ljava/lang/Class;"):NULL;
    jstring name=(*env)->NewStringUTF(env,"org.sims2.port.StoriesInput");
    jclass target=load?(*env)->CallObjectMethod(env,loader,load,name):NULL;
    JNINativeMethod methods[]={
        {"call","(I[J[B)J",(void *)input_call},{"query","(I[J)Ljava/lang/Object;",(void *)input_query}};
    int ok=target&&!(*env)->ExceptionCheck(env)&&(*env)->RegisterNatives(env,target,methods,2)==JNI_OK;
    if(ok)ok=s2_setting_java_bind(env,activity);
    if((*env)->ExceptionCheck(env)){(*env)->ExceptionDescribe(env);(*env)->ExceptionClear(env);}
    if(target)(*env)->DeleteLocalRef(env,target);if(name)(*env)->DeleteLocalRef(env,name);
    if(loader_class)(*env)->DeleteLocalRef(env,loader_class);if(loader)(*env)->DeleteLocalRef(env,loader);
    if(owner)(*env)->DeleteLocalRef(env,owner);if(attached)(*vm)->DetachCurrentThread(vm);
    return ok;
}
#endif
