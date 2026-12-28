/* Original catalog information, with typed interfaces and no placement click.
 * Native witnesses: build/gen114/parityport/catalog-witnesses.json. */
#include "host.h"
#include "sims2_settings.h"
#include "controls_binding.h"
#include "stories_catalog.h"

static const s2_catalog_binding *catalog_hook_binding;
static void_fn catalog_original_show;
static unsigned catalog_context;
static uint32_t catalog_explicit_popup;
static int catalog_preparing;
static uint32_t catalog_type(uint32_t object)
{ return object&&void_vm_readable(object,4)?MEM32(object):0; }
static uint32_t catalog_method(uint32_t object,unsigned slot)
{
    uint32_t vt=catalog_type(object);
    if(!vt||!void_vm_readable(vt+slot,4))return 0;
    uint32_t fn=MEM32(vt+slot);return void_dispatch_find(fn)?fn:0;
}
const s2_catalog_binding *s2_catalog_binding_current(void)
{ const s2_control_binding *b=s2_controls_binding();return b?b->catalog:0; }
int s2_catalog_explicit(uint32_t popup) { return popup&&catalog_explicit_popup==popup; }
int s2_catalog_preparing(void) { return catalog_preparing; }
void s2_catalog_prepare_scope(int enter){if(enter)++catalog_preparing;else if(catalog_preparing)--catalog_preparing;}
/* The original attach hides the card's frame (PS 59E3A9, CS 5AF71F, LS 5790B0) and only Show makes it visible:
 * the frame of a prepared card must exist, but it is not visible yet. */
int s2_catalog_card_frame(uint32_t window)
{ return void_vm_readable(window,0xEC)&&void_vm_readable(catalog_type(window),0x15C); }
/* The popup tick (PS 59E16B, CS 5AF4D6, LS 578E72) hides a card when the cursor is outside its rectangle (popup+74).
 * A hold leaves the cursor on the last tap. As the original LS preparation does (5C2E78-5C2ECF), such a cursor's
 * point becomes the rectangle: the card stays until the cursor moves. */
static void catalog_keep(uint32_t popup,uint32_t manager)
{
    uint32_t cursor=catalog_method(manager,0x88),set=catalog_method(popup,0x28),sp=g_esp;
    if(!cursor||!set||!void_vm_readable(popup+0x74,16)||sp<64||!void_vm_writable(sp-64,64))return;
    g_esp-=64;uint32_t point=g_esp+32,args[]={point,point+4};MEM32(point)=0;MEM32(point+4)=0;
    void_call_guest_this(cursor,manager,2,args);
    int32_t x=(int32_t)MEM32(point),y=(int32_t)MEM32(point+4);
    if(x<(int32_t)MEM32(popup+0x74)||y<(int32_t)MEM32(popup+0x78)||x>(int32_t)MEM32(popup+0x7C)||y>(int32_t)MEM32(popup+0x80)){
        MEM32(point+8)=(uint32_t)x;MEM32(point+12)=(uint32_t)y;void_call_guest_this(set,popup,1,&point);
    }
    g_esp=sp;
}
void s2_catalog_show_explicit(const s2_catalog_binding *b,uint32_t popup,uint32_t manager)
{
    catalog_keep(popup,manager);
    uint32_t previous=catalog_explicit_popup;catalog_explicit_popup=popup;
    void_call_guest_this(b->show,popup,0,0);catalog_explicit_popup=previous;
}
void s2_catalog_context(unsigned context) { catalog_context=context; }
static int catalog_window(uint32_t window,uint32_t manager)
{ return void_vm_readable(window,0xDC)&&MEM32(window+4)==manager&&(MEM32(window+0xD8)&1); }
static int catalog_chain(uint32_t window,uint32_t manager,uint32_t root)
{
    for(unsigned n=0;window&&n<32;++n){
        if(!catalog_window(window,manager))return 0;
        if(window==root)return 1;
        if((MEM32(window+0xD8)&0x200003u)!=3)return 0;
        uint32_t parent=MEM32(window+0x58);if(parent==window)return 0;window=parent;
    }
    return 0;
}
static uint32_t catalog_proc(uint32_t window,uint32_t vt,unsigned owner)
{
    unsigned offsets[]={0x11C,0xEC};
    for(unsigned n=0;n<2;++n){
        uint32_t proc=void_vm_readable(window+offsets[n],4)?MEM32(window+offsets[n]):0;
        if(void_vm_readable(proc,owner+4)&&catalog_type(proc)==vt&&MEM32(proc+owner)==window)return proc;
    }
    uint32_t head=MEM32(window+0x98),node=void_vm_readable(head,4)?MEM32(head):0;
    for(unsigned n=0;node&&node!=head&&n<64&&void_vm_readable(node,12);++n){
        uint32_t proc=MEM32(node+8);node=MEM32(node);
        if(void_vm_readable(proc,owner+4)&&catalog_type(proc)==vt&&MEM32(proc+owner)==window)return proc;
    }
    return 0;
}
/* Ask the original cell interface for its index. Never infer a member from a
 * duplicate leaf getter class or copy the CS thumbnail's private layout. */
static int catalog_index(const s2_catalog_binding *b,uint32_t thumbnail,uint32_t *index)
{
    if(!b->thumbnail_iid||!b->thumbnail_index_slot)return 0;
    uint32_t qi=catalog_method(thumbnail,0);if(!qi)return 0;
    uint32_t sp=g_esp;if(sp<64||!void_vm_writable(sp-64,64))return 0;
    g_esp-=64;uint32_t slot=g_esp+32;MEM32(slot)=0;
    uint32_t args[]={b->thumbnail_iid,slot};void_call_guest_this(qi,thumbnail,2,args);
    uint32_t iface=MEM32(slot),get=catalog_method(iface,b->thumbnail_index_slot),release=catalog_method(iface,8);
    int ok=get&&release;
    if(ok)*index=void_call_guest_this(get,iface,0,0);
    if(release)void_call_guest_this(release,iface,0,0);
    g_esp=sp;return ok;
}
int s2_catalog_target(const s2_catalog_binding *b,uint32_t button,uint32_t manager,uint32_t root,s2_catalog_scope *out)
{
    if(!b||catalog_type(button)!=b->button_vt||!catalog_chain(button,manager,root)||
       MEM32(button+0x10)!=3||!void_vm_readable(manager,0x48)||MEM32(manager+0x40)!=root||
       MEM32(manager+0x30)||MEM32(manager+0x38))return 0;
    s2_catalog_scope s={.button=button,.window=MEM32(button+0x58),.manager=manager,.root=root};
    for(uint32_t w=s.window,n=0;w&&n<32&&catalog_window(w,manager);++n){
        s.catalog=catalog_proc(w,b->catalog_vt,b->owner);if(s.catalog||w==root)break;w=MEM32(w+0x58);
    }
    if(!s.catalog||!void_vm_readable(s.catalog,b->adapter_field+4))return 0;
    uint32_t items=MEM32(s.catalog+0x10),items_end=MEM32(s.catalog+0x14);
    if(items_end<items||(items_end-items)%8)return 0;
    uint32_t count=(items_end-items)/8;
    if(!count||count>512||!void_vm_readable(items,count*8))return 0;
    for(unsigned n=0;n<count;++n)if(MEM32(items+n*8)==s.window){s.thumbnail=MEM32(items+n*8+4);break;}
    if(!s.thumbnail||!catalog_index(b,s.thumbnail,&s.index))return 0;
    uint32_t begin=MEM32(s.catalog+b->products),end=MEM32(s.catalog+b->products_end);
    if(end<begin||(end-begin)%4||end-begin>4000000||s.index>=(end-begin)/4||
       !void_vm_readable(begin+s.index*4,4))return 0;
    s.product=MEM32(begin+s.index*4);if(!s.product)return 0;
    *out=s;return 1;
}
static uint32_t catalog_card(const s2_catalog_binding *b,uint32_t catalog)
{
    if(catalog_type(catalog)!=b->catalog_vt||!void_vm_readable(catalog+b->adapter_field,4))return 0;
    uint32_t adapter=MEM32(catalog+b->adapter_field),object=adapter>=0x90?adapter-0x90:0;
    return void_vm_readable(object,0x94)&&catalog_type(object)==b->card_vt&&catalog_type(object+8)==b->popup_vt&&
        catalog_type(adapter)==b->adapter_vt?object:0;
}
static int catalog_live(const s2_catalog_binding *b,const s2_catalog_scope *s,s2_catalog_guard guard,void *scope)
{
    if(guard&&!guard(scope))return 0;
    s2_catalog_scope now={0};return s2_catalog_target(b,s->button,s->manager,s->root,&now)&&
        !memcmp(s,&now,sizeof now)&&(!guard||guard(scope));
}
/* The highlight of a cancelled tile. The tile may be off the shown page: then there is nothing to clear. */
int s2_catalog_clear_shared(const s2_catalog_binding *b,const s2_catalog_scope *s)
{
    s2_catalog_scope now={0};
    if(!b||catalog_preparing||!s2_catalog_target(b,s->button,s->manager,s->root,&now)||now.catalog!=s->catalog||
       !void_dispatch_find(b->clear))return 0;
    if(!b->restore_selection){void_call_guest_this(b->clear,now.catalog,0,0);return 1;}
    uint32_t page=MEM32(now.catalog+0x24),start=catalog_method(now.catalog,0x64),none[]={UINT32_MAX,0,0};
    if(!start)return 0;
    void_call_guest_this(b->clear,now.catalog,3,none);void_call_guest_this(start,now.catalog,1,&page);
    return 1;
}
int s2_catalog_info_shared(const s2_catalog_binding *b,const s2_catalog_scope *s,s2_catalog_guard guard,void *scope)
{
    if(!b||catalog_preparing||!catalog_live(b,s,guard,scope)||!void_dispatch_find(b->prepare)||!void_dispatch_find(b->show))return 0;
    uint32_t add=catalog_method(s->catalog,4),release=catalog_method(s->catalog,8);if(!add||!release)return 0;
    void_call_guest_this(add,s->catalog,0,0);int ok=0;const char *step="scope";static unsigned notes;
    if(!catalog_live(b,s,guard,scope))goto done;
    uint32_t old_index=0,old_page=0,start=0;
    if(b->restore_selection){old_index=MEM32(s->catalog+b->selection);old_page=MEM32(s->catalog+0x24);
        start=catalog_method(s->catalog,0x64);if(!start)goto done;}
    catalog_preparing=1;
    uint32_t args[]={s->index,0,1};void_call_guest_this(b->prepare,s->catalog,b->prepare_argc,args);
    if(b->restore_selection&&catalog_type(s->catalog)==b->catalog_vt){
        uint32_t restore[]={old_index,0,0};void_call_guest_this(b->prepare,s->catalog,3,restore);
        void_call_guest_this(start,s->catalog,1,&old_page);
    }
    catalog_preparing=0;
    uint32_t object=catalog_card(b,s->catalog);
    step="card";if(!object)goto done;
    step="request";int live=catalog_live(b,s,guard,scope);
    if(live)step=!s2_catalog_card_frame(MEM32(object+0x68))?"frame":"anchor";
    if(!live||!s2_catalog_card_frame(MEM32(object+0x68))||MEM32(object+0x60)!=MEM32(s->catalog+b->owner)){
        if(void_dispatch_find(b->pause_timer))void_call_guest_this(b->pause_timer,object+0x38,0,0);goto done;
    }
    s2_catalog_show_explicit(b,object+8,s->manager);ok=1;step="shown";
done:
    if(notes++<24)void_log("[catalog-card] index=%u product=%08X result=%s",s->index,s->product,step);
    void_call_guest_this(release,s->catalog,0,0);return ok;
}
static void catalog_show_hook(void)
{
    const s2_catalog_binding *b=catalog_hook_binding;uint32_t popup=g_ecx;
    if(b&&popup>=8&&catalog_type(popup-8)==b->card_vt&&catalog_type(popup)==b->popup_vt&&
       (catalog_preparing||catalog_context==S2_TOUCH_BUY||catalog_context==S2_TOUCH_BUILD)&&!s2_catalog_explicit(popup)){
        g_eax=0;g_esp+=4;return;
    }
    catalog_original_show();
}
int s2_catalog_install(const s2_catalog_binding *b)
{
    if(!b)return 0;
    catalog_original_show=void_dispatch_find(b->show);if(!catalog_original_show)return 0;
    catalog_hook_binding=b;void_dispatch_add(b->show,catalog_show_hook);return 1;
}
