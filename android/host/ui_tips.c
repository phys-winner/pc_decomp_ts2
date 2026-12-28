/* Original button tooltips by touch. The game shows one after the mouse has rested on a button for 750 ms and hides it
 * at the next press. A finger always presses, so no tooltip was ever seen: the days left to the next life stage, which the
 * game only tells in the tooltip of an invisible button over the age bar, could not be read at all.
 * A tap asks for the tooltip of a button that has no picture of its own (such buttons exist only for their tooltip: age,
 * lot thermometer, aspiration and job bars). A hold asks for the tooltip of any button and shows it while it is held.
 * Both run the original ShowTooltip (cGZWinBtn) and then its timer callback, so the text and place are the game's own.
 * No pointer moves away afterwards, so the port also hides it: some seconds after a tap or the end of a hold, or at the
 * next touch. */
#include "host.h"
#include "input.h"
#include "edition_binding.h"
#include "sims2_settings.h"
#include "ui_tips.h"
typedef struct {
    uint32_t button,label;            /* window interface tables: cGZWinBtn and cTSWinTextLabel */
    uint32_t show,now,hide;           /* cGZWinBtn::ShowTooltip, the tooltip timer's callback, cGZWinBtn::HideTooltip */
    uint16_t pick,window,flags,image,text; /* root pick slot, window flags; the rest from the primary object (interface - 4) */
    uint32_t place,world;             /* transient label SetPosition; its caller that projects a point of the lot */
} tip_binding;
static const tip_binding tip_bindings[]={
    [S2_EDITION_BASE]={0xA0E53EECu,0xA0DE417Cu,0xA09370A2u,0xA07CE1C2u,0xA0936A6Cu,0xC0,0xE8,0xFC,0x184,0x19C,0xA09360ABu,0xA05BD3D2u},
    [S2_EDITION_CS]={0x011CB600u,0x011AAAC0u,0x006D37B1u,0x00625BCCu,0x006D2C87u,0xC0,0xD8,0xEC,0x168,0x170,0x00C90C30u,0x00592B88u},
    [S2_EDITION_PS]={0x01154CB8u,0x01134448u,0x006B81DBu,0x00610650u,0x006B76B1u,0xC0,0xD8,0xEC,0x168,0x170,0x00C262F0u,0x00582B4Bu},
    [S2_EDITION_LS]={0x010A46B8u,0x01089990u,0x00684667u,0x005E0585u,0x00683B3Du,0x9C,0xD8,0xEC,0x168,0x170,0x00BC1400u,0x00565EC6u},
};
enum { TIP_ON=0x100u, TIP_PRESSED=0x1000u };
static pthread_mutex_t tip_lock=PTHREAD_MUTEX_INITIALIZER;
static struct { unsigned state; int x,y,hold; uint64_t asked,due,expiry; } tip;
static _Atomic int tip_waiting;
static struct { uint32_t window; int x,y,held; uint64_t until; } shown; /* guest owner thread */

int s2_ui_tip_request(int x,int y,int hold)
{
    if(x<0||y<0)return 0;
    uint64_t now=void_monotonic_ns();
    pthread_mutex_lock(&tip_lock);
    tip.x=x;tip.y=y;tip.hold=hold!=0;tip.state=1;
    tip.asked=now;tip.due=0;tip.expiry=now+UINT64_C(1500000000);
    tip_waiting=1;
    pthread_mutex_unlock(&tip_lock);
    return 1;
}
static uint32_t tip_button(const tip_binding *b,uint32_t manager,uint32_t root,int x,int y,int any)
{
    if(!manager||!root||!void_vm_readable(root,0xEC)||!void_vm_readable(MEM32(root),b->pick+4u))return 0;
    double factor=s2_ui_factor();
    uint32_t point[]={(uint32_t)(int)(x/factor),(uint32_t)(int)(y/factor)};
    uint32_t window=void_call_guest_this(MEM32(MEM32(root)+b->pick),root,2,point);
    if(window<4||!void_vm_readable(window-4,0x1A8)||MEM32(window+4)!=manager||(MEM32(window+b->window)&3)!=3||
       (MEM32(window)!=b->button&&MEM32(window)!=b->label))return 0;
    uint32_t object=window-4,flags=MEM32(object+b->flags);
    int text=s2_edition()->id==S2_EDITION_BASE?MEM32(object+b->text)!=0:MEM32(object+b->text+4)!=MEM32(object+b->text);
    if(!(flags&TIP_ON)||!text||(!any&&(MEM32(object+b->image)||(flags&TIP_PRESSED))))return 0;
    return window;
}
static void tip_hide(const tip_binding *b,uint32_t manager,uint32_t root,uint64_t now)
{
    int pressed=(void_input_key_state(1)&0x8000)!=0;
    if(shown.held){if(pressed)return;shown.held=0;shown.until=now+UINT64_C(1500000000);}
    if(!pressed&&now<shown.until)return;
    uint32_t window=shown.window;shown.window=0;
    /* A window that is gone has taken its tooltip with it. */
    if(void_dispatch_find(b->hide)&&tip_button(b,manager,root,shown.x,shown.y,1)==window)
        void_call_guest_this(b->hide,window-4,0,NULL);
}
void s2_ui_tip_pump(uint32_t manager,uint32_t root)
{
    if(!tip_waiting&&!shown.window)return;
    const tip_binding *b=tip_bindings+s2_edition()->id;
    int x=0,y=0,hold=0,held=0,run=0;uint64_t now=void_monotonic_ns();
    void_regs saved;void_regs_save(&saved);
    if(shown.window)tip_hide(b,manager,root,now);
    pthread_mutex_lock(&tip_lock);
    if(tip.state==1){
        if(now>=tip.expiry)tip.state=0;
        /* The press hides a tooltip: wait until the game has had the whole tap, or the press of a hold. A hold that the
         * port turns into a right click (the Live mode panel) presses nothing for long: its tooltip comes after the click. */
        else {
            held=tip.hold&&(void_input_key_state(1)&0x8000)!=0;
            if(!held&&(void_input_active()||(tip.hold&&now-tip.asked<UINT64_C(200000000))))tip.due=0;
            else if(!tip.due)tip.due=now+UINT64_C(60000000);
            else if(now>=tip.due){tip.state=0;run=1;x=tip.x;y=tip.y;hold=tip.hold;}
        }
    }
    if(!tip.state)tip_waiting=0;
    pthread_mutex_unlock(&tip_lock);
    uint32_t window=run&&void_dispatch_find(b->show)&&void_dispatch_find(b->now)?tip_button(b,manager,root,x,y,hold):0;
    if(window){
        void_call_guest_this(b->show,window-4,0,NULL);
        void_call_guest_this(b->now,window-4,0,NULL);
        shown.window=window;shown.x=x;shown.y=y;shown.held=held;shown.until=now+UINT64_C(4000000000);
        void_log("[touch-tip] window=%08X id=%08X hold=%d",window,MEM32(window+0x10),hold);
    }
    void_regs_load(&saved);
}

/* Labels over the lot ("Location out of bounds", "Can't pick up"): the game projects them to display pixels, but their
 * windows use UI units. Every other caller of SetPosition supplies UI points already. */
static void_fn label_original;static uint32_t label_world;
static void label_point(void)
{
    double factor=s2_ui_factor();uint32_t point=void_vm_readable(g_esp,8)?MEM32(g_esp+4):0;
    if(g_cur_func!=label_world||factor<=1.0||factor>16.0||!void_vm_readable(point,8)){label_original();return;}
    int32_t x=(int32_t)MEM32(point),y=(int32_t)MEM32(point+4);
    MEM32(point)=(uint32_t)(int32_t)(x/factor);MEM32(point+4)=(uint32_t)(int32_t)(y/factor);
    static int diagnostics=-1;static unsigned notes;static int32_t trace_x,trace_y;static uint32_t trace_label;
    if(diagnostics<0)diagnostics=getenv("PORT_OPTION_TOUCH_DIAGNOSTICS")!=NULL;
    if(diagnostics&&(trace_label!=g_ecx||trace_x!=x||trace_y!=y)){
        trace_label=g_ecx;trace_x=x;trace_y=y;
        if(notes++<64)void_log("[world-hint] pixels=%d,%d ui=%d,%d factor=%.4f label=%08X",
            x,y,(int32_t)MEM32(point),(int32_t)MEM32(point+4),factor,g_ecx);
    }
    /* Original offset, measured size, clamp and invalidation still apply. SetPosition copies the point; restore the
     * caller's stack afterwards. */
    label_original();
    MEM32(point)=(uint32_t)x;MEM32(point+4)=(uint32_t)y;
}
/* The updater calls SetPosition virtually. Re-registering that entry also invalidates inline dispatch caches; no
 * generated source or vtable changes. */
void s2_world_label_install(void)
{
    if(label_original)return;
    const tip_binding *b=tip_bindings+s2_edition()->id;void_fn original=void_dispatch_find(b->place);
    if(!original||original==label_point)return;
    label_world=b->world;label_original=original;void_dispatch_add(b->place,label_point);
    if(getenv("PORT_OPTION_TOUCH_DIAGNOSTICS"))void_log("[world-hint] route=%08X updater=%08X",b->place,label_world);
}
