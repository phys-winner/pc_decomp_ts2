/* Shared native text/catalog scrolling. Bindings: parityport/widget-witnesses.json. */
#include "host.h"
#include "controls_binding.h"
#include "stories_widgets.h"

const s2_widget_binding *s2_widgets_binding(void)
{ const s2_control_binding *b=s2_controls_binding();return b?b->widgets:0; }
static uint32_t type(uint32_t object)
{ return object&&void_vm_readable(object,4)?MEM32(object):0; }
static int current(s2_widget_guard guard,void *scope)
{ return !guard||guard(scope); }
static int window(uint32_t object,uint32_t manager,int enabled)
{
    if(!object||!void_vm_readable(object,0xDC)||MEM32(object+4)!=manager)return 0;
    unsigned mask=enabled?0x200003u:1u,need=enabled?3u:1u;
    return (MEM32(object+0xD8)&mask)==need;
}
static int inside(uint32_t object,uint32_t manager,uint32_t root,uint32_t modal)
{
    int found=!modal;
    for(unsigned n=0;object&&n<32;++n){
        if(!window(object,manager,object!=root))return 0;
        if(object==modal)found=1;
        if(object==root)return found;
        uint32_t next=MEM32(object+0x58);if(next==object)return 0;object=next;
    }
    return 0;
}
static int rect(uint32_t object,int x,int y,int slop)
{
    if(!void_vm_readable(object,0x34))return 0;
    int64_t l=(int32_t)MEM32(object+0x24),t=(int32_t)MEM32(object+0x28);
    int64_t r=(int32_t)MEM32(object+0x2C),b=(int32_t)MEM32(object+0x30);
    return r>l&&b>t&&x>=l-slop&&x<r+slop&&y>=t-slop&&y<b+slop;
}
static uint32_t bar(const s2_widget_binding *b,uint32_t iface)
{
    if(iface<0x134||type(iface)!=b->bar_iface_vt)return 0;
    uint32_t owner=iface-0x134;
    return type(owner)==b->bar_window_vt&&type(owner+0xE8)==b->bar_inner_vt?owner+0xE8:0;
}
static uint32_t editor_bar(const s2_widget_binding *b,uint32_t editor)
{
    if(!void_vm_readable(editor+b->editor_bar,4))return 0;
    uint32_t inner=bar(b,MEM32(editor+b->editor_bar));
    if(!inner&&void_vm_readable(editor+b->editor_dialog_bar,4))inner=bar(b,MEM32(editor+b->editor_dialog_bar));
    return inner;
}
static uint32_t near_editor(const s2_widget_binding *b,uint32_t object,uint32_t manager,uint32_t root,uint32_t modal,
                            int x,int y,unsigned depth,unsigned *nodes)
{
    if(!object||depth>10||*nodes>=96||!window(object,manager,0))return 0;
    ++*nodes;
    if(type(object)==b->editor_vt&&void_vm_readable(object,0x13C)&&inside(object,manager,root,modal)){
        uint32_t inner=editor_bar(b,object);
        if(((MEM8(object+0x138)&8)||inner)&&(rect(object,x,y,0)||(inner&&rect(inner-0xE8,x,y,8))))return object;
    }
    uint32_t list=MEM32(object+0x54);
    if(!list||!void_vm_readable(list,4))return 0;
    uint32_t head=MEM32(list),node=head&&void_vm_readable(head,12)?MEM32(head):0;
    for(unsigned n=0;node&&node!=head&&n<48&&void_vm_readable(node,12);++n){
        uint32_t child=MEM32(node+8);node=MEM32(node);
        if(child==object||!void_vm_readable(child,0x5C)||MEM32(child+0x58)!=object)continue;
        uint32_t found=near_editor(b,child,manager,root,modal,x,y,depth+1,nodes);if(found)return found;
    }
    return 0;
}
static uint32_t catalog_under(const s2_widget_binding *b,uint32_t object,uint32_t manager,unsigned depth,unsigned *nodes)
{
    if(depth>8||*nodes>=192||!window(object,manager,0))return 0;
    ++*nodes;
    uint32_t vt=type(object),inner=object+0xE8;
    if((vt==b->bar_window_vt&&type(inner)==b->bar_inner_vt)||
       (vt==b->bar2_window_vt&&type(inner)==b->bar2_inner_vt))return inner;
    uint32_t list=MEM32(object+0x54);if(!list||!void_vm_readable(list,4))return 0;
    uint32_t head=MEM32(list),node=head&&void_vm_readable(head,12)?MEM32(head):0;
    for(unsigned n=0;node&&node!=head&&n<256&&void_vm_readable(node,12);++n){
        uint32_t child=MEM32(node+8);node=MEM32(node);
        if(!void_vm_readable(child,0x5C)||MEM32(child+0x58)!=object||child==object)continue;
        uint32_t found=catalog_under(b,child,manager,depth+1,nodes);if(found)return found;
    }
    return 0;
}
uint32_t s2_widgets_target(const s2_widget_binding *b,uint32_t hit,uint32_t manager,uint32_t root,uint32_t modal,int x,int y,int *kind)
{
    *kind=0;if(!b||!inside(hit,manager,root,modal))return 0;
    for(uint32_t object=hit,n=0;object&&object!=root&&n<32;++n){
        uint32_t vt=type(object);
        if(vt==b->editor_vt&&void_vm_readable(object,0x13C)&&((MEM8(object+0x138)&8)||editor_bar(b,object))){*kind=2;return object;}
        if(vt==b->paragraph_vt&&void_vm_readable(object,0x10C)&&MEM32(object+0x108)){*kind=1;return object;}
        if(vt==b->bar_window_vt&&type(object+0xE8)==b->bar_inner_vt){*kind=3;return object+0xE8;}
        if(vt==b->bar2_window_vt&&type(object+0xE8)==b->bar2_inner_vt){*kind=3;return object+0xE8;}
        object=MEM32(object+0x58);
    }
    if(!modal&&type(hit)==b->catalog_button_vt&&MEM32(hit+0x10)==3){
        int64_t root_height=(int64_t)(int32_t)MEM32(root+0x30)-(int32_t)MEM32(root+0x28);
        for(uint32_t object=MEM32(hit+0x58),n=0;object&&object!=root&&n<10;++n){
            if(!window(object,manager,0))break;
            int64_t height=(int64_t)(int32_t)MEM32(object+0x30)-(int32_t)MEM32(object+0x28);
            if(MEM32(object+0x10)==0x898F42CDu||(height>0&&height<=root_height/2)){
                unsigned nodes=0;uint32_t found=catalog_under(b,object,manager,0,&nodes);
                if(found){*kind=3;return found;}
            }
            object=MEM32(object+0x58);
        }
    }
    unsigned nodes=0;
    for(uint32_t object=hit,n=0;object&&object!=root&&n<8;++n){
        uint32_t found=near_editor(b,object,manager,root,modal,x,y,0,&nodes);
        if(found){*kind=2;return found;}object=MEM32(object+0x58);
    }
    return 0;
}
/* The hit is a slider, a scroll bar or a part of one: a finger drags it like the mouse (Legacy: touch_widget flag 4). */
int s2_widgets_bar(const s2_widget_binding *b,uint32_t hit,uint32_t manager,uint32_t root,uint32_t modal)
{
    if(!b||!inside(hit,manager,root,modal))return 0;
    for(uint32_t object=hit,n=0;object&&object!=root&&n<32;++n){
        uint32_t vt=type(object);
        if((vt==b->bar_window_vt&&type(object+0xE8)==b->bar_inner_vt)||
           (vt==b->bar2_window_vt&&type(object+0xE8)==b->bar2_inner_vt))return 1;
        object=MEM32(object+0x58);
    }
    return 0;
}
static int retain(uint32_t owner,uint32_t *release)
{
    uint32_t vt=type(owner);if(!vt||!void_vm_readable(vt,12))return 0;
    uint32_t add=MEM32(vt+4);*release=MEM32(vt+8);
    if(!void_dispatch_find(add)||!void_dispatch_find(*release))return 0;
    void_call_guest_this(add,owner,0,0);return 1;
}
int s2_widgets_hold(const s2_widget_binding *b,uint32_t target,int kind,uint32_t *owner,uint32_t *release)
{
    if(!b||!target)return 0;
    *owner=kind==3?(target>=0xE8?target-0xE8:0):target;
    uint32_t vt=type(*owner);
    if((kind==1&&vt!=b->paragraph_vt)||(kind==2&&vt!=b->editor_vt)||
       (kind==3&&vt!=b->bar_window_vt&&vt!=b->bar2_window_vt)||kind<1||kind>3)return 0;
    return retain(*owner,release);
}
void s2_widgets_drop(uint32_t owner,uint32_t release)
{ if(owner&&release)void_call_guest_this(release,owner,0,0); }
int s2_widgets_editor(const s2_widget_binding *b,uint32_t editor,int amount,s2_widget_guard guard,void *scope)
{
    if(!b||!amount||amount<-8||amount>8||type(editor)!=b->editor_vt||!current(guard,scope))return 0;
    uint32_t release=0;if(!retain(editor,&release))return 0;
    int changed=0;
    if(!current(guard,scope)||type(editor)!=b->editor_vt)goto done;
    uint32_t inner=editor_bar(b,editor);
    if(inner&&void_dispatch_find(b->position_get)&&void_dispatch_find(b->position_set)){
        if(!void_vm_readable(inner,0x14))goto done;
        int min=(int32_t)MEM32(inner+8),max=(int32_t)MEM32(inner+12);
        if(min<0||max<min||max>1000000)goto done;
        int before=(int)void_call_guest_this(b->position_get,inner,0,0);
        if(!current(guard,scope)||type(editor)!=b->editor_vt||editor_bar(b,editor)!=inner)goto done;
        int64_t next=(int64_t)before-amount;if(next<min)next=min;if(next>max)next=max;
        uint32_t arg=(uint32_t)next;int line=(int32_t)MEM32(editor+b->editor_line);
        if(next!=before)void_call_guest_this(b->position_set,inner,1,&arg);
        if(!current(guard,scope)||type(editor)!=b->editor_vt||editor_bar(b,editor)!=inner)goto done;
        int after=(int)void_call_guest_this(b->position_get,inner,0,0);
        if(!current(guard,scope)||type(editor)!=b->editor_vt)goto done;
        if((int32_t)MEM32(editor+b->editor_line)==line&&after!=line){
            uint32_t vt=type(editor),refresh=void_vm_readable(vt+b->refresh_slot,4)?MEM32(vt+b->refresh_slot):0;
            if(!void_dispatch_find(refresh))goto done;
            MEM32(editor+b->editor_line)=(uint32_t)after;void_call_guest_this(refresh,editor,0,0);
        }
        changed=current(guard,scope)&&type(editor)==b->editor_vt&&(after!=before||(int32_t)MEM32(editor+b->editor_line)!=line);
        void_log("[controls-scroll] editor=%08X position=%d->%d amount=%d",editor,before,after,amount);
    }else{
        if(!void_vm_readable(editor+b->editor_line_height,4)||!void_vm_readable(editor+b->editor_line,4))goto done;
        uint32_t begin=MEM32(editor+0x118),end=MEM32(editor+0x11C);
        if(end<begin||(end-begin)%4||end-begin>0x100000)goto done;
        int total=(int)((end-begin)/4),visible=(int32_t)MEM32(editor+b->editor_visible);
        if(visible<=0){int64_t height=(int64_t)(int32_t)MEM32(editor+0x30)-(int32_t)MEM32(editor+0x28);int line=(int32_t)MEM32(editor+b->editor_line_height);visible=line>0&&height>line?(int)(height/line):1;}
        int max=total>visible?total-visible:0,before=(int32_t)MEM32(editor+b->editor_line);
        int64_t next=(int64_t)before-amount;if(next<0)next=0;if(next>max)next=max;
        uint32_t vt=type(editor),refresh=void_vm_readable(vt+b->refresh_slot,4)?MEM32(vt+b->refresh_slot):0;
        if(next!=before&&void_dispatch_find(refresh)&&current(guard,scope)){
            MEM32(editor+b->editor_line)=(uint32_t)next;void_call_guest_this(refresh,editor,0,0);
            changed=current(guard,scope)&&type(editor)==b->editor_vt&&(int32_t)MEM32(editor+b->editor_line)!=before;
        }
    }
done:
    void_call_guest_this(release,editor,0,0);return changed;
}
int s2_widgets_catalog(const s2_widget_binding *b,uint32_t inner,int amount,s2_widget_guard guard,void *scope)
{
    if(!b||inner<0xE8||!amount||amount<-8||amount>8||!void_vm_readable(inner,0x14)||!current(guard,scope))return 0;
    int second=type(inner)==b->bar2_inner_vt;
    uint32_t owner=inner-0xE8,expected=second?b->bar2_window_vt:b->bar_window_vt;
    if((!second&&type(inner)!=b->bar_inner_vt)||type(owner)!=expected)return 0;
    uint32_t setter=second?b->catalog_set:b->position_set,release=0;
    if(!void_dispatch_find(setter)||!retain(owner,&release))return 0;
    int result=0;
    if(!current(guard,scope)||type(owner)!=expected)goto done;
    int min=(int32_t)MEM32(inner+8),max=(int32_t)MEM32(inner+12);
    if(second){int page=(int32_t)MEM32(inner+16);if(page<0||page>1000000)goto done;max-=page;}
    if(min<0||max<min||max>1000000)goto done;
    int before=(int32_t)MEM32(inner+4);int64_t next=(int64_t)before-amount;if(next<min)next=min;if(next>max)next=max;
    uint32_t args[]={(uint32_t)next,1};if(next!=before)void_call_guest_this(setter,inner,second?2:1,args);
    result=current(guard,scope)&&type(owner)==expected;
    if(result)void_log("[controls-scroll] catalog=%08X position=%d->%d amount=%d",owner,before,(int32_t)MEM32(inner+4),amount);
done:
    void_call_guest_this(release,owner,0,0);return result;
}
