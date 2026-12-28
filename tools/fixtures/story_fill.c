/* Actual binding/tools/fill modules, recording only original guest and OS boundaries. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
static unsigned char *memory;
#define GPTR(a) (memory+(uint32_t)(a))
#define MEM8(a) (*(uint8_t*)GPTR(a))
#define MEM32(a) (*(uint32_t*)GPTR(a))
static int void_vm_readable(uint32_t p,uint32_t n){return p&&p<0x2000000&&n<=0x2000000-p;}
static int void_vm_writable(uint32_t p,uint32_t n){return void_vm_readable(p,n);}
typedef void (*void_fn)(void);
static void dummy(void){}
static void_fn void_dispatch_find(uint32_t va){return va?dummy:0;}
typedef struct {uint32_t ax,cx,sp;} void_regs;
static uint32_t g_eax,g_ecx,g_esp=0x100000;
static void void_regs_save(void_regs *r){*r=(void_regs){g_eax,g_ecx,g_esp};}
static void void_regs_load(const void_regs *r){g_eax=r->ax;g_ecx=r->cx;g_esp=r->sp;}
static unsigned epoch=4;static uint64_t generation=5,now=1000,paused;
static int down_key,allocation_fail,marker_allowed=1;
static int void_files_neighborhood_active(int interaction){assert(interaction==1);return marker_allowed;}
static uint64_t void_input_generation(void){return generation;}
static uint64_t void_monotonic_ns(void){return now;}
static uint64_t void_audio_pause_state(void){return paused;}
static int16_t void_input_key_state(uint32_t vk){return vk==(uint32_t)down_key?(int16_t)0x8000:0;}
static void void_input_screen_size(int *w,int *h){*w=1280;*h=720;}
static void void_input_cursor(uint32_t *x,uint32_t *y){*x=*y=0;}
static void (*wake_hook)(void);
static void void_wait_broadcast(void){void (*next)(void)=wake_hook;wake_hook=0;if(next)next();}
static uint32_t void_galloc(uint32_t n){assert(n==8);return allocation_fail?0:0x110000;}
static void void_gfree(uint32_t p){assert(p==0x110000);}
static void void_log(const char *text,...){(void)text;}
static uint32_t void_call_guest_this(uint32_t,uint32_t,int,const uint32_t*);
static double ui_factor=1.0;
double s2_ui_factor(void){return ui_factor;}
/* HEADERS */
const s2_camera_layout s2_stories_camera_layout={0};
/* PRODUCTION */
enum{MANAGER=0x10000,ROOT=0x20000,SCENE=0x30000,OWNER=0x40000,MODE=0x50000,ROUTER=0x60000,SLOT=0x70000,TOOL=0x80000,PAINTER=0x90000,PVT=0xA0000,ADD=0x500100,RELEASE=0x500104,UNCAPTURE=0x500108};
static unsigned refs[4],downs,ups,setters,uncaptures,picks,hovers,fills,marks;static int hovered;
static int mutation,wrong_pick;
static unsigned epoch_now(void){return epoch;}
static uint32_t void_call_guest_this(uint32_t fn,uint32_t self,int argc,const uint32_t *args){
 const s2_control_binding *b=s2_controls_binding();const fill_binding *f=fill_current();unsigned kind=s2_fill_kind(TOOL);
 if(fn==ADD||fn==RELEASE){assert(!argc);unsigned i=self==MANAGER?0:self==ROOT?1:self==SCENE?2:3;assert(i<3||self==TOOL);if(fn==ADD)++refs[i];else{assert(refs[i]);--refs[i];}return 0;}
 if(fn==b->tools->router_get){assert(self==ROUTER-8&&argc==1&&args[0]==1);g_eax=SLOT;g_ecx=ROUTER-8;return SLOT;}
 if(fn==b->root_pick){assert(self==ROOT&&argc==2&&args[0]==(uint32_t)(int)(400/(float)ui_factor)&&args[1]==(uint32_t)(int)(300/(float)ui_factor));++picks;return wrong_pick?ROOT:SCENE;}
 if(fn==f->floor_set||fn==f->wall_set){assert(self==TOOL&&argc==1);++setters;uint32_t value=(args[0]&0xffff)-1;assert(value<=3);MEM32(TOOL+(kind==1?0x80:0x48))=value;if(kind==1)MEM32(TOOL+0x7C)=value;return 0;}
 if(fn==UNCAPTURE){assert(self==MANAGER&&argc==1&&args[0]==SCENE);++uncaptures;MEM32(MANAGER+b->manager_capture)=0;return 0;}
 assert(fn==f->event&&self==TOOL&&argc==4&&args[2]==0x110000&&!args[3]&&s2_fill_direct());assert(MEM32(0x110000)==400&&MEM32(0x110004)==300);
 assert(refs[0]==1&&refs[1]==1&&refs[2]==1&&refs[3]==1);
 uint32_t mode_now=MEM32(TOOL+(kind==1?0x80:0x48));
 if(args[1]==3){assert(!MEM8(TOOL+0x10)&&!MEM8(TOOL+0x1C)&&mode_now==1);++hovers;hovered=1;
  if(mutation==8)++generation;if(mutation==9)MEM32(SLOT)=TOOL+0x100;if(mutation==10)s2_fill_cancel();if(mutation==11)MEM32(TOOL+(kind==1?0x54:0x40))=0;
  g_eax=0xBAD;g_esp=0xBAD;return 1;}
 assert(args[0]==1&&mode_now==2);
 if(args[1]==4){++downs;if(hovered)++fills;else ++marks;MEM8(TOOL+0x1C)=1;MEM8(TOOL+0x10)=1;MEM32(MANAGER+b->manager_capture)=SCENE;
  if(mutation==1)++generation;if(mutation==2)MEM32(SLOT)=TOOL+0x100;
  if(mutation==3)MEM32(TOOL+4)=0;if(mutation==4)MEM32(SCENE+0xD8)=0;
  if(mutation==5)MEM32(TOOL+(kind==1?0x54:0x40))=PAINTER+0x100;
  if(mutation==6)++epoch;if(mutation==7)s2_fill_cancel();
 }else{assert(args[1]==5&&MEM8(TOOL+0x10));++ups;MEM8(TOOL+0x1C)=0;MEM8(TOOL+0x10)=0;MEM32(MANAGER+b->manager_capture)=0;}
 g_eax=0xBAD;g_esp=0xBAD;return 1;
}
static void setup(unsigned kind){
 const s2_control_binding *b=s2_controls_binding();const fill_binding *f=fill_current();
 mutation=wrong_pick=allocation_fail=down_key=0;paused=0;downs=ups=setters=uncaptures=picks=hovers=fills=marks=0;hovered=0;ui_factor=1.0;marker_allowed=1;
 MEM32(MANAGER)=b->manager_vt;MEM32(b->manager_vt+4)=ADD;MEM32(b->manager_vt+8)=RELEASE;MEM32(b->manager_vt+0x7C)=UNCAPTURE;
 MEM32(MANAGER+b->manager_root)=ROOT;MEM32(MANAGER+b->manager_capture)=MEM32(MANAGER+b->manager_modal)=MEM32(MANAGER+b->manager_depth)=0;
 MEM32(ROOT)=b->root_vt;MEM32(b->root_vt+4)=ADD;MEM32(b->root_vt+8)=RELEASE;MEM32(ROOT+4)=MANAGER;MEM32(ROOT+0xD8)=3;
 MEM32(SCENE)=b->scene_vt;MEM32(SCENE+4)=MANAGER;MEM32(SCENE+0x58)=ROOT;MEM32(SCENE+0xD8)=3;MEM32(b->scene_vt+4)=ADD;MEM32(b->scene_vt+8)=RELEASE;
 MEM32(b->owner_global)=OWNER;MEM32(OWNER)=b->owner_vt;MEM32(OWNER+b->owner_mode)=MEM32(OWNER+b->owner_requested)=4;MEM32(OWNER+b->owner_mode_object)=MODE;
 MEM32(MODE)=b->tools->mode_vt[4]?b->tools->mode_vt[4]:0x500200;MEM32(OWNER+b->owner_scene)=SCENE+b->scene_interface;MEM32(OWNER+b->tools->owner_router)=ROUTER;
 MEM32(ROUTER)=b->tools->router_vt;MEM32(SLOT)=TOOL;
 MEM32(TOOL)=kind==1?f->floor:f->wall;MEM32(MEM32(TOOL)+4)=ADD;MEM32(MEM32(TOOL)+8)=RELEASE;MEM32(MEM32(TOOL)+0x2C)=kind==1?f->floor_set:f->wall_set;MEM32(MEM32(TOOL)+0x20)=f->event;
 MEM32(TOOL+4)=SCENE+b->scene_interface;MEM8(TOOL+0x10)=MEM8(TOOL+0x1C)=0;MEM32(TOOL+0x20)=1;MEM32(TOOL+(kind==1?0x54:0x40))=PAINTER;MEM32(PAINTER)=PVT;MEM32(PAINTER+0x100)=PVT;
 MEM32(TOOL+(kind==1?0x80:0x48))=1;if(kind==1)MEM32(TOOL+0x7C)=1;
 s2_fill_publish(TOOL,((uint64_t)4<<32)|3);assert(s2_fill_visible()==kind);
}
static unsigned queue(void){uint64_t receipt=s2_fill_request(400,300,((uint64_t)4<<32)|3,S2_TOUCH_BUILD,((uint64_t)720<<32)|1280,epoch);assert((unsigned)receipt==S2_SLIDER_IN_PROGRESS);return (unsigned)(receipt>>32);}
static unsigned pump(unsigned serial){s2_fill_pump(s2_controls_binding(),MANAGER,ROOT,SCENE,S2_TOUCH_BUILD,((uint64_t)4<<32)|3,fill_request.epoch,epoch_now);assert(!refs[0]&&!refs[1]&&!refs[2]&&!refs[3]);return (unsigned)s2_fill_status(serial);}
static unsigned interleave_first,interleave_second;
static void interleave_after_unlock(void){
 interleave_first=fill_request.serial;assert(pump(interleave_first)==S2_SLIDER_CHANGED);
 interleave_second=queue();assert(interleave_second!=interleave_first);
}
int main(void){
 _putenv_s("PORT_DISTRIBUTION",TEST_ED==1?"castaway":TEST_ED==2?"petstories":"lifestories");memory=calloc(1,0x2000000);assert(memory);
 for(unsigned kind=1;kind<=2;++kind){
  setup(kind);unsigned serial=queue();assert(s2_fill_request(400,300,((uint64_t)4<<32)|3,S2_TOUCH_BUILD,((uint64_t)720<<32)|1280,epoch)==S2_SLIDER_BUSY);
  g_esp=0x100000;g_eax=0x1234;g_ecx=0x5678;assert(pump(serial)==S2_SLIDER_CHANGED&&g_esp==0x100000&&g_eax==0x1234&&g_ecx==0x5678&&downs==ups&&MEM32(TOOL+(kind==1?0x80:0x48))==1);
  assert(hovers==1&&fills==1&&!marks);
  setup(kind);ui_factor=2340/1024.0;serial=queue();assert(pump(serial)==S2_SLIDER_CHANGED&&fills==1&&picks==1);
  for(int m=8;m<=11;++m){setup(kind);mutation=m;serial=queue();unsigned result=pump(serial);assert(result==(m==10?S2_SLIDER_CANCELLED:S2_SLIDER_REJECTED)||(m==10&&result==S2_SLIDER_REJECTED));assert(hovers==1&&!downs&&!ups&&!setters);}
  for(int m=1;m<=7;++m){setup(kind);mutation=m;unsigned before=ups;serial=queue();unsigned result=pump(serial);if(result!=(m==5?S2_SLIDER_CHANGED:S2_SLIDER_UNKNOWN))fprintf(stderr,"kind=%u mutation=%d result=%u\n",kind,m,result);assert(result==(m==5?S2_SLIDER_CHANGED:S2_SLIDER_UNKNOWN));assert(ups==before+(m!=3));if(m==3)assert(uncaptures);}
  setup(kind);serial=queue();wrong_pick=1;unsigned before=downs;assert(pump(serial)==S2_SLIDER_REJECTED&&downs==before);
  setup(kind);serial=queue();down_key=0x10;assert(pump(serial)==S2_SLIDER_REJECTED&&downs==before);
  setup(kind);serial=queue();paused=1;assert(pump(serial)==S2_SLIDER_REJECTED&&downs==before);
  setup(kind);serial=queue();allocation_fail=1;assert(pump(serial)==S2_SLIDER_REJECTED&&downs==before);
  setup(kind);serial=queue();marker_allowed=0;assert(pump(serial)==S2_SLIDER_REJECTED&&downs==before);
  setup(kind);serial=queue();s2_fill_cancel();assert((unsigned)s2_fill_status(serial)==S2_SLIDER_CANCELLED&&pump(serial)==S2_SLIDER_CANCELLED&&downs==before);
  setup(kind);serial=queue();now+=UINT64_C(2000000001);assert((unsigned)s2_fill_status(serial)==S2_SLIDER_CANCELLED&&pump(serial)==S2_SLIDER_CANCELLED&&downs==before);
  setup(kind);wake_hook=interleave_after_unlock;serial=queue();
  assert(serial==interleave_first&&serial!=interleave_second);
  assert((unsigned)s2_fill_status(serial)==S2_SLIDER_CANCELLED&&(unsigned)s2_fill_status(interleave_second)==S2_SLIDER_IN_PROGRESS);
  assert(pump(interleave_second)==S2_SLIDER_CHANGED&&downs==2&&ups==2);
 }
 printf("PASS %s actual shared fill: floor/wall original modes, balanced native Down/Up, retained owners, mode restore, replaced painter, stale input/tool/epoch, hidden/detached cleanup, picker/Shift/pause/allocation/timeout rejection\n",s2_edition()->distribution);
 free(memory);return 0;
}
