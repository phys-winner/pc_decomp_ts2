/* Original rewards information with original placement notifications suppressed
 * only inside an explicit hold. Native witnesses: rewards-witnesses.json. */
#include "host.h"
#include "controls_binding.h"
#include "stories_rewards.h"
typedef struct {uint32_t thumbnail,catalog,prepare,select;uint16_t products,end,grid,adapter,owner;unsigned argc;} reward_binding;
static const reward_binding rewards[]={
    {0x11A6C00,0x11A6FC8,0x4DBE9A,0x4DC12B,0x160,0x164,0x158,0x180,0x54,3},
    {0x1130BF8,0x1130F60,0x4D18B7,0x4D1B48,0x160,0x164,0x158,0x180,0x54,3},
    {0x1086710,0x1086A70,0x4C4287,0x4C4529,0x154,0x158,0x14C,0x174,0xE4,2}
};
static const reward_binding *reward_current(void){unsigned ed=s2_edition()->id;return ed>=S2_EDITION_CS&&ed<=S2_EDITION_LS?rewards+ed-S2_EDITION_CS:0;}
static uint32_t reward_type(uint32_t p){return p&&void_vm_readable(p,4)?MEM32(p):0;}
static uint32_t reward_method(uint32_t p,unsigned slot){uint32_t vt=reward_type(p);return vt&&void_vm_readable(vt+slot,4)&&void_dispatch_find(MEM32(vt+slot))?MEM32(vt+slot):0;}
static uint32_t reward_proc(uint32_t window,uint32_t vt,unsigned member){
    if(!void_vm_readable(window,0xDC))return 0;
    uint32_t head=MEM32(window+0x98);if(!head||!void_vm_readable(head,8))return 0;
    uint32_t node=MEM32(head),prev=head,found=0;
    for(unsigned n=0;node!=head;++n){
        if(!node||n==64||!void_vm_readable(node,12)||MEM32(node+4)!=prev)return 0;
        uint32_t p=MEM32(node+8);if(reward_type(p)==vt&&void_vm_readable(p+member,4)&&MEM32(p+member)==window)found=p;
        prev=node;node=MEM32(node);
    }
    return MEM32(head+4)==prev?found:0;
}
static int reward_chain(uint32_t window,uint32_t manager,uint32_t root){
    for(unsigned n=0;window&&n<32;++n){
        if(!void_vm_readable(window,0xDC)||MEM32(window+4)!=manager||(MEM32(window+0xD8)&0x200003u)!=3)return 0;
        if(window==root)return 1;uint32_t parent=MEM32(window+0x58);if(parent==window)return 0;window=parent;
    }return 0;
}
int s2_rewards_target(uint32_t window,uint32_t manager,uint32_t root,s2_reward_scope *out){
    const reward_binding *b=reward_current();const s2_control_binding *c=s2_controls_binding();
    if(!b||!c||!out||!manager||!root||!void_vm_readable(manager,0x48)||MEM32(manager+c->manager_root)!=root||
       MEM32(manager+c->manager_capture)||MEM32(manager+c->manager_modal)||!reward_chain(window,manager,root))return 0;
    s2_reward_scope s={.manager=manager,.root=root};
    for(uint32_t w=window,n=0;w&&n<8;++n){s.thumbnail=reward_proc(w,b->thumbnail,0x0C);if(s.thumbnail){s.window=w;break;}if(w==root)break;w=MEM32(w+0x58);}
    if(!s.thumbnail||!void_vm_readable(s.thumbnail,0x28))return 0;
    for(uint32_t w=s.window,n=0;w&&n<16;++n){s.catalog=reward_proc(w,b->catalog,b->owner);if(s.catalog)break;if(w==root)break;w=MEM32(w+0x58);}
    if(!s.catalog||!void_vm_readable(s.catalog,b->adapter+4))return 0;
    s.owner=MEM32(s.catalog+b->owner);s.index=MEM32(s.thumbnail+0x20);s.cell=MEM32(s.thumbnail+0x24);
    uint32_t items=MEM32(s.catalog+0x10),count=MEM32(s.catalog+0x24),begin=MEM32(s.catalog+b->products),end=MEM32(s.catalog+b->end);
    if(count>512||s.cell>=count||!void_vm_readable(items,count*8)||MEM32(items+s.cell*8)!=s.window||MEM32(items+s.cell*8+4)!=s.thumbnail||
       end<begin||(end-begin)%4||end-begin>4000000||s.index>=(end-begin)/4||!void_vm_readable(begin+s.index*4,4))return 0;
    s.product=MEM32(begin+s.index*4);uint32_t vt=reward_type(s.product);if(!vt||!void_vm_readable(vt,0x54))return 0;
    if(!reward_chain(s.owner,manager,root))return 0;*out=s;return 1;
}
static _Thread_local int reward_preparing;
static _Thread_local uint32_t reward_grid,reward_manager,reward_target;
static void_fn reward_panel_original,reward_select_original;
static uint32_t reward_panel_address,reward_select_address;
static void reward_panel_hook(void){
    uint32_t message=void_vm_readable(g_esp,12)?MEM32(g_esp+8):0;
    if(reward_preparing&&g_ecx==reward_manager&&MEM32(g_esp+4)==reward_target&&void_vm_readable(message,8)&&MEM32(message)==3&&MEM32(message+4)==0x8DACDCAF){g_eax=1;g_esp+=12;return;}
    reward_panel_original();
}
static void reward_select_hook(void){if(reward_preparing&&g_ecx==reward_grid){g_eax=0;g_esp+=8;return;}reward_select_original();}
static int reward_live(const s2_reward_scope *s,s2_catalog_guard guard,void *context){
    if(guard&&!guard(context))return 0;s2_reward_scope now={0};
    return s2_rewards_target(s->window,s->manager,s->root,&now)&&!memcmp(s,&now,sizeof now)&&(!guard||guard(context));
}
int s2_rewards_info(const s2_reward_scope *s,s2_catalog_guard guard,void *context){
    const reward_binding *b=reward_current();const s2_catalog_binding *card=s2_catalog_binding_current();
    if(!b||!card||reward_preparing||s2_catalog_preparing()||!reward_live(s,guard,context)||!void_dispatch_find(b->prepare))return 0;
    uint32_t add=reward_method(s->catalog,4),release=reward_method(s->catalog,8),tadd=reward_method(s->thumbnail,4),trelease=reward_method(s->thumbnail,8);
    if(!add||!release||!tadd||!trelease)return 0;
    void_call_guest_this(add,s->catalog,0,0);void_call_guest_this(tadd,s->thumbnail,0,0);int ok=0;
    if(!reward_live(s,guard,context))goto done;
    uint32_t parent=reward_method(s->owner,0x2C);if(!parent)goto done;
    uint32_t target=void_call_guest_this(parent,s->owner,0,0),get=reward_method(target,0x18);if(!get)goto done;
    uint32_t manager=void_call_guest_this(get,target,0,0),panel=reward_method(manager,0x34);
    uint32_t grid=s->catalog+b->grid,select=reward_method(grid,0x18);
    if(!panel||select!=b->select)goto done;
    if(!reward_panel_original){
        reward_panel_original=void_dispatch_find(panel);reward_select_original=void_dispatch_find(select);
        if(!reward_panel_original||!reward_select_original){reward_panel_original=0;goto done;}
        reward_panel_address=panel;reward_select_address=select;
        void_dispatch_add(panel,reward_panel_hook);void_dispatch_add(select,reward_select_hook);
    }else if(panel!=reward_panel_address||select!=reward_select_address||void_dispatch_find(panel)!=reward_panel_hook||void_dispatch_find(select)!=reward_select_hook)goto done;
    if(!reward_live(s,guard,context))goto done;
    reward_grid=grid;reward_manager=manager;reward_target=target;reward_preparing=1;s2_catalog_prepare_scope(1);
    uint32_t args[]={s->index,s->cell,0};if(b->argc==2)args[1]=0;
    void_call_guest_this(b->prepare,s->catalog,b->argc,args);
    s2_catalog_prepare_scope(0);reward_preparing=0;
    uint32_t adapter=MEM32(s->catalog+b->adapter),object=adapter>=0x90?adapter-0x90:0;
    if(!object||!void_vm_readable(object,0x94)||reward_type(object)!=card->card_vt||reward_type(object+8)!=card->popup_vt||reward_type(adapter)!=card->adapter_vt)goto done;
    if(!reward_live(s,guard,context)||!s2_catalog_card_frame(MEM32(object+0x68))){
        if(void_dispatch_find(card->pause_timer))void_call_guest_this(card->pause_timer,object+0x38,0,0);goto done;
    }
    s2_catalog_show_explicit(card,object+8,s->manager);ok=1;
done:
    void_call_guest_this(trelease,s->thumbnail,0,0);void_call_guest_this(release,s->catalog,0,0);return ok;
}
