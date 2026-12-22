/* Original floor/wall room fill: one owner mailbox and original mode/Down/Up
 * transaction in CS/PS/LS. Native witnesses: parityport/fill-witnesses.json. */
#include "host.h"
#include "input.h"
#include "controls_binding.h"
#include "sims2_settings.h"
#include "stories_fill.h"
#include <stdatomic.h>
typedef struct {uint32_t floor,wall,floor_set,wall_set,event;} fill_binding;
static const fill_binding fill_bindings[]={
 {0x11A4F68,0x11A3D08,0x4C47A0,0x4BA42A,0x5DC506},
 {0x112F178,0x112DD88,0x4BB984,0x4B0847,0x5CA0AB},
 {0x1084E60,0x1083AB0,0x4AF38E,0x4A4793,0x5A3F59}
};
static const fill_binding *fill_current(void){unsigned ed=s2_edition()->id;return ed>=S2_EDITION_CS&&ed<=S2_EDITION_LS?fill_bindings+ed-S2_EDITION_CS:0;}
static uint32_t fill_type(uint32_t object){return object&&void_vm_readable(object,4)?MEM32(object):0;}
static uint32_t fill_method(uint32_t object,unsigned slot){uint32_t vt=fill_type(object);return vt&&void_vm_readable(vt+slot,4)&&void_dispatch_find(MEM32(vt+slot))?MEM32(vt+slot):0;}
unsigned s2_fill_kind(uint32_t tool){const fill_binding *b=fill_current();if(!b)return 0;uint32_t vt=fill_type(tool);return vt==b->floor?1:vt==b->wall?2:0;}
static uint32_t fill_painter(uint32_t tool,unsigned kind){unsigned offset=kind==1?0x54:0x40;uint32_t p=void_vm_readable(tool+offset,4)?MEM32(tool+offset):0;uint32_t vt=fill_type(p);return vt&&void_vm_readable(vt,0x64)?p:0;}
static _Atomic int fill_direct;
int s2_fill_direct(void){return fill_direct;}
static _Atomic unsigned fill_shown;
static _Atomic uint64_t fill_token;
void s2_fill_publish(uint32_t tool,uint64_t token){fill_shown=token?s2_fill_kind(tool):0;fill_token=fill_shown?token:0;}
unsigned s2_fill_visible(void){return fill_shown;}
static pthread_mutex_t fill_lock=PTHREAD_MUTEX_INITIALIZER;
static unsigned fill_serial;
static _Atomic unsigned fill_cancelled;
static struct fill_request {unsigned serial,state,context,epoch,result;int x,y;uint64_t token,size,generation,expiry;} fill_request;
void s2_fill_cancel(void){pthread_mutex_lock(&fill_lock);fill_cancelled=fill_request.serial;if(fill_request.state==1){fill_request.state=3;fill_request.result=S2_SLIDER_CANCELLED;}pthread_mutex_unlock(&fill_lock);s2_fill_publish(0,0);}
static uint64_t fill_receipt(unsigned serial,unsigned status){return (uint64_t)serial<<32|status;}
static void fill_expire(void){if(fill_request.state==1&&void_monotonic_ns()>=fill_request.expiry){fill_request.state=3;fill_request.result=S2_SLIDER_CANCELLED;}}
uint64_t s2_fill_request(int x,int y,uint64_t token,unsigned context,uint64_t size,unsigned epoch){
 if(!fill_current()||context!=S2_TOUCH_BUILD||!token||(uint32_t)token!=3||token!=fill_token||!fill_shown||x<0||y<0)return S2_SLIDER_REJECTED;
 pthread_mutex_lock(&fill_lock);fill_expire();
 if(fill_request.state==1||fill_request.state==2){pthread_mutex_unlock(&fill_lock);return S2_SLIDER_BUSY;}
 if(!++fill_serial)++fill_serial;unsigned serial=fill_serial;fill_cancelled=0;
 fill_request=(struct fill_request){.serial=fill_serial,.state=1,.context=context,.epoch=epoch,.x=x,.y=y,.token=token,.size=size,
  .generation=void_input_generation(),.expiry=void_monotonic_ns()+UINT64_C(2000000000),.result=S2_SLIDER_IN_PROGRESS};
 pthread_mutex_unlock(&fill_lock);void_wait_broadcast();return fill_receipt(serial,S2_SLIDER_IN_PROGRESS);
}
uint64_t s2_fill_status(unsigned serial){pthread_mutex_lock(&fill_lock);fill_expire();uint64_t result=serial==fill_request.serial?fill_receipt(serial,fill_request.result):fill_receipt(serial,S2_SLIDER_CANCELLED);pthread_mutex_unlock(&fill_lock);return result;}
struct fill_access {const s2_control_binding *b;s2_tool_scope scope;struct fill_request r;uint32_t manager,root,scene;unsigned (*epoch_now)(void);};
static int fill_idle(void){static const uint32_t keys[]={1,2,4,0x10,0x11,0x12};for(unsigned n=0;n<sizeof keys/sizeof *keys;++n)if((void_input_key_state(keys[n])&0x8000))return 0;return 1;}
static int fill_owner(const struct fill_access *a){return fill_type(a->scene)==a->b->scene_vt&&void_vm_readable(a->scope.tool,0x90)&&MEM32(a->scope.tool+4)==a->scene+a->b->scene_interface;}
static int fill_attached(const struct fill_access *a){
 if(!fill_owner(a))return 0;
 for(uint32_t w=a->scene,n=0;w&&n<32;++n){
  if(!void_vm_readable(w,0xDC)||MEM32(w+4)!=a->manager)return 0;
  if(w==a->root)return (MEM32(w+0xD8)&1)!=0;
  if((MEM32(w+0xD8)&0x200003u)!=3)return 0;uint32_t parent=MEM32(w+0x58);if(parent==w)return 0;w=parent;
 }return 0;
}
static int fill_live(const struct fill_access *a,int captured){
 int w,h;void_input_screen_size(&w,&h);const s2_control_binding *b=a->b;
 if(fill_cancelled==a->r.serial||!a->epoch_now||a->epoch_now()!=a->r.epoch||void_input_generation()!=a->r.generation||void_monotonic_ns()>=a->r.expiry||
  ((uint64_t)(uint32_t)h<<32|(uint32_t)w)!=a->r.size||(void_audio_pause_state()&1u)||!fill_attached(a)||!s2_tools_same(b,&a->scope)||
  fill_type(a->manager)!=b->manager_vt||!void_vm_readable(a->manager,0x180)||MEM32(a->manager+b->manager_root)!=a->root||
  MEM32(a->manager+b->manager_modal)||MEM32(a->manager+b->manager_depth)||(!captured&&MEM8(a->scope.tool+0x1C)))return 0;
 uint32_t capture=MEM32(a->manager+b->manager_capture);return !capture||(captured&&capture==a->scene);
}
static int fill_apply(struct fill_access *a){
 const fill_binding *b=fill_current();uint32_t tool=a->scope.tool;unsigned kind=s2_fill_kind(tool);
 if(!b||!kind||a->scope.context!=S2_TOUCH_BUILD||a->scope.kind!=3||!fill_live(a,0)||!fill_idle()||MEM8(tool+0x10)||!(MEM32(tool+0x20)&1)||!fill_painter(tool,kind))return S2_SLIDER_REJECTED;
 unsigned mode_at=kind==1?0x80:0x48,effective_at=kind==1?0x7C:0x48;uint32_t mode=MEM32(tool+mode_at);
 uint32_t setter=kind==1?b->floor_set:b->wall_set;
 if(mode>3||MEM32(tool+effective_at)!=mode||fill_method(tool,0x2C)!=setter||fill_method(tool,0x20)!=b->event)return S2_SLIDER_REJECTED;
 uint32_t objects[]={a->manager,a->root,a->scene,tool},add[4],release[4];
 for(unsigned n=0;n<4;++n){add[n]=fill_method(objects[n],4);release[n]=fill_method(objects[n],8);if(!add[n]||!release[n])return S2_SLIDER_REJECTED;}
 void_regs saved;void_regs_save(&saved);for(unsigned n=0;n<4;++n)void_call_guest_this(add[n],objects[n],0,0);
 int result=S2_SLIDER_REJECTED,armed=0;uint32_t point=0;
 if(!fill_live(a,0)||!fill_idle())goto done;
 uint32_t xy[]={(uint32_t)a->r.x,(uint32_t)a->r.y};float factor=(float)s2_ui_factor();
 /* Windows are picked in UI units (as s2_ui_pick); the tool projects screen pixels. */
 uint32_t ui[]={(uint32_t)(int)((float)a->r.x/factor),(uint32_t)(int)((float)a->r.y/factor)};
 if(void_call_guest_this(a->b->root_pick,a->root,2,ui)!=a->scene||!fill_live(a,0))goto done;
 point=void_galloc(8);if(!point)goto done;MEM32(point)=xy[0];MEM32(point+4)=xy[1];
 /* The original gets a Move before every Down. Without it a newly chosen tile has no hovered place and Down marks one tile. */
 uint32_t hover[]={0,3,point,0};fill_direct=1;void_call_guest_this(b->event,tool,4,hover);fill_direct=0;
 if(!fill_live(a,0)||!fill_idle()||MEM8(tool+0x10)||!fill_painter(tool,kind)||MEM32(tool+mode_at)!=mode||MEM32(tool+effective_at)!=mode)goto done;
 uint32_t tag=0x10003;armed=1;void_call_guest_this(setter,tool,1,&tag);
 if(!fill_live(a,0)||!fill_idle()||!fill_painter(tool,kind)||MEM32(tool+mode_at)!=2||MEM32(tool+effective_at)!=2)goto done;
 if(!void_files_neighborhood_active(1))goto done;
 uint32_t args[]={1,4,point,0};fill_direct=1;int down=void_call_guest_this(b->event,tool,4,args)&255;
 int stable=fill_live(a,1);args[1]=5;int up=0;
 if(fill_owner(a)&&s2_fill_kind(tool)==kind)up=void_call_guest_this(b->event,tool,4,args)&255;
 else if(fill_type(a->manager)==a->b->manager_vt){uint32_t uncapture=fill_method(a->manager,0x7C);if(uncapture)void_call_guest_this(uncapture,a->manager,1,&a->scene);}
 fill_direct=0;
 result=down&&up&&stable&&fill_live(a,0)&&!MEM8(tool+0x10)&&!MEM8(tool+0x1C)?S2_SLIDER_CHANGED:S2_SLIDER_UNKNOWN;
done:
 if(armed&&s2_tools_same(a->b,&a->scope)&&fill_owner(a)&&s2_fill_kind(tool)==kind&&fill_painter(tool,kind)&&!MEM8(tool+0x1C)){
  uint32_t restore=0x10000|(mode+1);void_call_guest_this(setter,tool,1,&restore);
  if(MEM32(tool+mode_at)!=mode||MEM32(tool+effective_at)!=mode)result=S2_SLIDER_UNKNOWN;
 }else if(armed&&result==S2_SLIDER_CHANGED)result=S2_SLIDER_UNKNOWN;
 if(point)void_gfree(point);for(unsigned n=4;n;--n)void_call_guest_this(release[n-1],objects[n-1],0,0);
 void_regs_load(&saved);return result;
}
void s2_fill_pump(const s2_control_binding *b,uint32_t manager,uint32_t root,uint32_t scene,unsigned context,uint64_t token,unsigned epoch,unsigned (*epoch_now)(void)){
 pthread_mutex_lock(&fill_lock);fill_expire();if(fill_request.state!=1){pthread_mutex_unlock(&fill_lock);return;}
 struct fill_request r=fill_request;fill_request.state=2;pthread_mutex_unlock(&fill_lock);
 void_regs entry;void_regs_save(&entry);
 struct fill_access a={.b=b,.r=r,.manager=manager,.root=root,.scene=scene,.epoch_now=epoch_now};int result=S2_SLIDER_REJECTED;
 if(b&&context==S2_TOUCH_BUILD&&r.context==context&&r.token==token&&r.epoch==epoch&&root&&manager&&scene&&s2_tools_snapshot(b,scene,&a.scope)&&a.scope.kind==3)result=fill_apply(&a);
 pthread_mutex_lock(&fill_lock);if(fill_request.serial==r.serial){fill_request.result=result;fill_request.state=3;}pthread_mutex_unlock(&fill_lock);
 if(getenv("PORT_OPTION_TOUCH_DIAGNOSTICS"))void_log("[room-fill] %s serial=%u tool=%08X kind=%u result=%d",s2_edition()->distribution,r.serial,a.scope.tool,s2_fill_kind(a.scope.tool),result);
 void_regs_load(&entry);
}
