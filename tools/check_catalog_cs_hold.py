"""CS catalog holds use direct owner-thread info without selection or click."""
import ctypes
from pathlib import Path
import re
import struct
import subprocess
import tempfile

import pefile
from unicorn import Uc, UC_ARCH_X86, UC_MODE_32, UC_HOOK_CODE
from unicorn import x86_const as X

from build_android import CLANG, ROOT
from check_virtual_query import function


def run_c(code):
    with tempfile.TemporaryDirectory(prefix='sims2-cs-hold-') as folder:
        path = Path(folder)
        c, obj, dll = path / 'check.c', path / 'check.obj', path / 'check.dll'
        c.write_text(code, encoding='utf-8')
        subprocess.run([str(CLANG), '--target=x86_64-pc-windows-msvc', '-O2', '-fno-builtin',
                        '-fno-stack-protector', '-Wno-pointer-bool-conversion', '-c', str(c), '-o', str(obj)], check=True)
        subprocess.run([str(CLANG.with_name('ld.lld.exe')), '-flavor', 'link', '/dll', '/noentry',
                        '/out:' + str(dll), str(obj)], check=True)
        lib = ctypes.CDLL(str(dll))
        try:
            result = lib.check_all()
            assert result == 0, result
        finally:
            ctypes.windll.kernel32.FreeLibrary.argtypes = [ctypes.c_void_p]
            ctypes.windll.kernel32.FreeLibrary(lib._handle)


def check_c():
    tooltip = (ROOT / 'android/host/sims2_tooltip.c').read_text(encoding='utf-8')
    touch = (ROOT / 'android/host/sims2_touch.c').read_text(encoding='utf-8')
    # The hold runs the catalogue code shared by Castaway, Pet and Life Stories with Castaway's own binding.
    shared = (ROOT / 'android/host/stories_catalog.c').read_text(encoding='utf-8')
    header = (ROOT / 'android/host/stories_catalog.h').read_text(encoding='utf-8').replace('#include <stdint.h>', '')
    bindings = (ROOT / 'android/host/controls_binding.c').read_text(encoding='utf-8')
    binding = next(line for line in bindings.splitlines() if line.startswith('static const s2_catalog_binding cs_catalog='))
    source = shared[shared.index('static const s2_catalog_binding *catalog_hook_binding;'):]
    source += function(touch, 'int s2_touch_cs_card_scope(')
    source += function(tooltip, 'static int popup_window(')
    source += tooltip[tooltip.index('#define CS_CARD_VT'):tooltip.index('void sub_005AF7F1_lifted')]
    source += function(tooltip, 'void sub_005AF7F1(void)')
    source += function(tooltip, 'static uint32_t reward_proc(uint32_t window, uint32_t vt, unsigned member)\n{')
    prelude = r'''
typedef unsigned char uint8_t;
typedef unsigned short uint16_t;
typedef unsigned int uint32_t;
typedef int int32_t;
typedef unsigned long long uint64_t;
typedef int pthread_mutex_t;
typedef void (*void_fn)(void);
#define UINT32_MAX 0xFFFFFFFFu
enum {S2_TOUCH_BUY=256,S2_TOUCH_BUILD=512};
/* CATALOG HEADER */
#define PTHREAD_MUTEX_INITIALIZER 0
#define _Atomic
#define UINT64_C(x) x##ULL
#define atomic_store(p,v) (*(p)=(v))
#define atomic_load(p) (*(p))
#define NULL ((void *)0)
/* Guest data below 40000, the vtables at their addresses in the image. */
static uint8_t memory[0x1300000];
#define MEM32(a) (*(uint32_t *)(memory+(a)))
#define MEM8(a) memory[(a)]
static uint32_t g_esp,g_ecx,g_eax,manager=0x15000,epoch=3,calls,placements,infos,bookkeeping,holds,cell_refs,moved;
static uint64_t now=1000000000;
static int width=2424,height=1080,modal,mode=1;
static void_fn registered;
static uint32_t explicit_catalog_popup,shows,pending;
static int preparing_catalog_popup,mutate;
static int s2_is_castaway(void){return 1;}
static char *getenv(const char *s){(void)s;return NULL;}
static void sub_005AF7F1_lifted(void){++shows;pending=0;g_esp+=4;}
static void popup_fit_preserved(uint32_t popup){(void)popup;}
static void pthread_mutex_lock(pthread_mutex_t *p){++*p;}
static void pthread_mutex_unlock(pthread_mutex_t *p){--*p;}
static int void_vm_readable(uint32_t a,uint32_t n){
 return (a>=0x10000&&(uint64_t)a+n<=0x40000)||(a>=0x1100000&&(uint64_t)a+n<0x1300000);
}
static int void_vm_writable(uint32_t a,uint32_t n){return void_vm_readable(a,n)&&a<0x1100000;}
static int memcmp(const void *a,const void *b,uint64_t n){
 const uint8_t *x=a,*y=b;while(n--)if(*x++!=*y++)return 1;return 0;
}
/* Original methods the shared code asks for; anything else is not in the dispatch table. */
enum {ADD=0x100001,RELEASE,QUERY,INDEX,CURSOR,KEEP,CELL_RELEASE};
static uint32_t lost_method;
static void_fn void_dispatch_find(uint32_t a){
 return a!=lost_method&&((a>=ADD&&a<=CELL_RELEASE)||a==0x60344E||a==0x5AF7F1||a==0xE427A6)?(void_fn)1:0;
}
static void void_dispatch_add(uint32_t a,void_fn f){(void)a;(void)f;}
/* CASTAWAY BINDING */
typedef struct {const s2_catalog_binding *catalog;} s2_control_binding;
static const s2_control_binding *s2_controls_binding(void){static const s2_control_binding b={&cs_catalog};return &b;}
static uint64_t void_monotonic_ns(void){return now;}
static int s2_cs_catalog_mode(void){return mode;}
static struct {uint32_t manager,root,thread,modal;} cs_touch;
static uint32_t void_thread_id(void){return 9;}
static uint32_t cs_manager_root(uint32_t m){return void_vm_readable(m,0x180)?MEM32(m+0x40):0;}
static int s2_touch_cs_modal_active(void){return modal;}
static unsigned s2_touch_layout_epoch(void){return epoch;}
static void void_input_screen_size(int *w,int *h){*w=width;*h=height;}
typedef struct {uint32_t eax,ecx,esp;} void_regs;
static void void_regs_save(void_regs *r){r->eax=g_eax;r->ecx=g_ecx;r->esp=g_esp;}
static void void_regs_load(const void_regs *r){g_eax=r->eax;g_ecx=r->ecx;g_esp=r->esp;}
static void sub_005AF7F1(void);
int s2_cs_catalog_info(uint32_t button);
void s2_cs_card_track(uint32_t,uint32_t,uint32_t,unsigned);
static uint32_t void_call_guest_this(uint32_t a,uint32_t self,int n,const uint32_t *args){
 if(a==0x60344E && self==0x18000 && n==1 && args[0]==1){
  ++infos;pending=1;MEM32(self+0x18C)=0x1D090;
  MEM32(0x1D290)=0x1C000;
  if(mutate==1)++epoch;
  if(mutate==2)MEM32(0x1B004)=0x1C004;
  if(mutate==3)MEM32(0x1D000)=0;
  if(mutate==4)MEM32(0x1D008)=0;
  if(mutate==5)MEM32(0x1D090)=0;
  if(mutate==6)MEM32(0x1A048)=2;
  if(mutate==7)MEM32(0x1D060)=0;
  if(mutate==8)MEM32(0x1D068)=0;
  if(mutate==9)s2_cs_catalog_info(0x11000);
  if(mutate==10)s2_cs_card_track(0,manager,0x14000,epoch);
  if(mutate==11){mode=0;g_ecx=0x1D008;g_esp=0x2F000;sub_005AF7F1();}
 }else if(a==0xE427A6 && self==0x1D038 && n==0){pending=0;
 }else if(a==0x5AF7F1 && self==0x1D008 && n==0){
  g_ecx=self;g_esp-=4;sub_005AF7F1();
 }else if(a==ADD && self==0x18000 && n==0){++holds;
 }else if(a==RELEASE && self==0x18000 && n==0){--holds;
 }else if(a==QUERY && self==0x1A000 && n==2 && args[0]==0x0BD78A90){ /* the cell's index interface */
  if(MEM32(0x1A008)==0x12000){MEM32(args[1])=0x1A020;++cell_refs;}
  return MEM32(args[1])!=0;
 }else if(a==INDEX && self==0x1A020 && n==0){return MEM32(0x1A048);
 }else if(a==CELL_RELEASE && self==0x1A020 && n==0){--cell_refs;
 }else if(a==CURSOR && self==manager && n==2){MEM32(args[0])=600;MEM32(args[1])=500;
 }else if(a==KEEP && self==0x1D008 && n==1){
  for(unsigned i=0;i<4;++i)MEM32(self+0x74+i*4)=MEM32(args[0]+i*4);
  ++moved;
 }else ++placements;
 return 0;
}
static void void_log(const char *s,...){(void)s;}
'''
    check = r'''
static void setup(void){
 for(unsigned i=0;i<0x40000;i++)memory[i]=0;
 manager=0x15000;epoch=3;now=1000000000;width=2424;height=1080;modal=0;mode=1;
 cs_touch.manager=manager;cs_touch.root=0x14000;cs_touch.thread=9;cs_touch.modal=0;
 calls=placements=infos=bookkeeping=shows=holds=cell_refs=moved=lost_method=0;catalog_preparing=0;catalog_explicit_popup=0;
 MEM32(0x11BEB68+4)=ADD;MEM32(0x11BEB68+8)=RELEASE;MEM32(0x11C2F88)=QUERY;
 MEM32(0x1100000+8)=CELL_RELEASE;MEM32(0x1100000+0x64)=INDEX;MEM32(0x1100200+0x88)=CURSOR;MEM32(0x11B9448+0x28)=KEEP;
 g_esp=0x2F000;g_ecx=0x18000;g_eax=0;
 uint32_t windows[]={0x11000,0x12000,0x13000,0x14000};
 for(unsigned i=0;i<4;i++){
  uint32_t w=windows[i];MEM32(w)=i?0x11CC088:0x11CB600;
  MEM32(w+4)=manager;MEM32(w+0xD8)=3;MEM32(w+0x58)=i<3?windows[i+1]:0;
 }
 MEM32(0x11010)=3;MEM32(manager+0x40)=0x14000;
 MEM32(0x18000)=0x11BEB68;MEM32(0x18054)=0x13000;
 MEM32(manager)=0x1100200;MEM32(0x18010)=0x19000;MEM32(0x18014)=0x19008;MEM32(0x19000)=0x12000;MEM32(0x19004)=0x1A000;
 MEM32(0x18164)=0x1B000;MEM32(0x18168)=0x1B008;MEM32(0x1B004)=0x1C000;
 MEM32(0x1A000)=0x11C2F88;MEM32(0x1A020)=0x1100000;MEM32(0x1A008)=0x12000;MEM32(0x1A048)=1;MEM32(0x1A014)=0x1C000;
 MEM32(0x2F004)=0x13000;MEM32(0x2F008)=0x28000;MEM32(0x28004)=1;
 MEM32(0x1D000)=0x11B94A8;MEM32(0x1D008)=0x11B9448;
 MEM32(0x1311C)=0x18000;MEM32(0x1D090)=0x11B9524;
 MEM32(0x1D060)=0x13000;MEM32(0x1D068)=0x12000;
 MEM32(0x18098)=37;MEM32(0x180A4)=9;MEM8(0x1A032)=0;
 mutate=pending=0;preparing_catalog_popup=0;explicit_catalog_popup=0;
 s2_cs_card_track(0x11000,manager,0x14000,epoch);
}
__declspec(dllexport) unsigned check_all(void){
 for(unsigned selected=0;selected<2;++selected){
  setup();MEM8(0x1A032)=selected;
  if(!s2_cs_catalog_info(0x11000)||infos!=1||shows!=1||placements||explicit_catalog_popup)return 1;
  if(holds||cell_refs||moved!=1||catalog_preparing||g_esp!=0x2F000)return 4;
  if(MEM32(0x1D07C)!=600||MEM32(0x1D080)!=500)return 5; /* the card stays under a cursor left elsewhere */
  if(MEM8(0x1A032)!=selected||MEM32(0x18098)!=37||MEM32(0x180A4)!=9)return 2;
  /* Delayed native Show is blocked after return, dismissal and another pick. */
  for(unsigned i=0;i<3;i++){
   if(i==2)s2_cs_card_track(0,manager,0x14000,epoch);
   g_ecx=0x1D008;g_esp=0x2F000;sub_005AF7F1();
   if(shows!=1||g_esp!=0x2F004||g_eax)return 3;
  }
 }
 for(unsigned bad=0;bad<34;bad++){
  setup();
  if(bad==0)s2_cs_card_track(0,manager,0x14000,epoch);
  if(bad==1)cs_touch.manager=0;
  if(bad==2)modal=1;
  if(bad==3)++epoch;
  if(bad==4)MEM32(0x15040)=0;
  if(bad==5)MEM32(0x15038)=1;
  if(bad==6)++width;
  if(bad==7)++height;
  if(bad==8)MEM32(0x11058)=0;
  if(bad==9)MEM32(0x110D8)=1;
  if(bad==10)MEM32(0x12004)=0;
  if(bad==11)MEM32(0x12058)=0x14000;
  if(bad==12)MEM32(0x18000)=0x11BE9B0;
  if(bad==13)MEM32(0x18014)=0x19000+513*8;
  if(bad==14)MEM32(0x18168)=0x1B005;
  if(bad==15)MEM32(0x18168)=0;
  if(bad==16)MEM32(0x19000)=0;
  if(bad==17)MEM32(0x1A000)=0;
  if(bad==18)MEM32(0x1A008)=0;
  if(bad==19)MEM32(0x1A048)=0;
  if(bad==20)MEM32(0x1A048)=2,MEM32(0x1B008)=0x1C000;
  if(bad==21)MEM32(0x1B004)=0;
  if(bad==22)mode=0;
  if(bad==23)preparing_catalog_popup=1;
  if(bad==24)MEM32(manager+0x30)=0x11004;
  if(bad==25)++cs_touch.thread;
  if(bad==26)cs_touch.root=0x14004;
  if(bad==27)cs_touch.modal=1;
  if(bad==28)MEM32(manager+0x17C)=1;
  if(bad==29)MEM32(0x140D8)=0;
  if(bad==30)catalog_preparing=1;
  if(bad==31)lost_method=INDEX;
  if(bad==32)lost_method=0x60344E;
  if(bad==33)MEM32(0x18014)=0x19004;
  if(s2_cs_catalog_info(0x11000)||infos||placements||shows||holds||cell_refs)return 20+bad;
 }
 for(unsigned i=1;i<=10;++i){
  setup();mutate=i;unsigned ok=s2_cs_catalog_info(0x11000);
  if(infos!=1||placements||shows!=(i==9)||ok!=(i==9)||holds||cell_refs||catalog_preparing)return 60+i;
  if((i==1||i==2||i==6||i==7||i==8||i==10)&&pending)return 90+i;
 }
 setup();MEM32(0x120D8)=0x200001;MEM32(0x140D8)=1;
 /* The shared chain takes only enabled windows below the root canvas. */
 if(s2_cs_catalog_info(0x11000)||infos||shows)return 80;
 setup();MEM32(0x140D8)=1;
 if(!s2_cs_catalog_info(0x11000)||shows!=1)return 81;
 /* The game's own container of the tiles (id 1002) is a plain window of the class 11CC370, visible and enabled. */
 setup();MEM32(0x13000)=0x11CC370;MEM32(0x130D8)=3;
 if(!s2_cs_catalog_info(0x11000)||shows!=1)return 84;
 setup();mutate=11;
 if(s2_cs_catalog_info(0x11000)||infos!=1||shows)return 82;
 /* A failed preparation can leave a delayed Show after leaving catalog mode. */
 if(pending){g_ecx=0x1D008;g_esp=0x2F000;sub_005AF7F1();}
 if(shows||pending)return 83;
 return 0;
}
'''
    prelude = prelude.replace('/* CATALOG HEADER */', header).replace('/* CASTAWAY BINDING */', binding)
    run_c(prelude + source + check)
    assert 's2_cs_card_arm' not in tooltip + touch
    assert 'cs_catalog_choose' not in tooltip
    direct = function(tooltip, 'int s2_cs_catalog_info(')
    assert 's2_catalog_info_shared(binding,&target,cs_shared_card_guard,&request)' in direct
    fields = binding.split('={', 1)[1].split(',')
    assert [int(x, 0) for x in fields[4:7]] == [0x0060344E, 0x005AF7F1, 0x00E427A6]  # prepare, show, pause_timer
    assert all(x not in (direct + shared + binding).lower() for x in ('603858', '6038e3', '5a43fc'))
    producer = function(touch, 'int s2_touch_catalog_info(')
    assert 'CS_CATALOG_INFO_COMMAND' in producer and 'void_input_touch_barrier' in producer
    owner = function(touch, 'static int cs_text_barrier(')
    assert 'hit == reward.thumbnail' in owner and 'cs_catalog_context == atomic_load(&cs_lot_context)' in owner
    assert 's2_cs_catalog_info(hit)' in owner and 'cs_text_command_expire()' in owner
    print('PASS CS production direct info/explicit Show, unselected+selected invariance, 34 stale guards, 10 preparation/reentry/new-pick guards, delayed Show/dismiss/new-pick suppression, aborted-preparation mode-exit timer cancellation, FIFO/exact-cell/context/size fence')


def check_fifo():
    touch = (ROOT / 'android/host/sims2_touch.c').read_text(encoding='utf-8')
    source = function(touch, 'static int cs_text_command_expire(')
    source += function(touch, 'int s2_touch_catalog_info(')
    source += function(touch, 'static int cs_text_barrier(')
    prelude = r"""
typedef unsigned char uint8_t;
typedef unsigned int uint32_t;
typedef unsigned long long uint64_t;
typedef int pthread_mutex_t;
#define VOID_HAS_CASTAWAY
#define CLOCK_MONOTONIC 1
#define atomic_load(p) (*(p))
struct timespec {long long tv_sec; long tv_nsec;};
static uint8_t memory[0x40000];
#define MEM32(a) (*(uint32_t *)(memory+(a)))
static struct timespec now;
static pthread_mutex_t pick_lock;
static unsigned pick_serial, cs_lot_context, cs_catalog_context, epoch=3, marker, calls, picks, rewards;
static int cs_text_running, accept=1, ready=1, width=2424, height=1080, mutation;
static uint32_t thread=9, hit=0x11000;
static struct {unsigned marker,kind,request;struct timespec expiry;}cs_text_command;
static struct {uint32_t manager,root,thread;int modal,running,waiting;}cs_touch;
static struct cs_reward_snapshot {uint32_t thumbnail,manager,root,product,cell;unsigned epoch;uint64_t size;int x,y;}cs_reward_offer,cs_catalog_offer;
static struct {int x,y,amount;unsigned epoch;uint64_t owner;}cs_menu_scroll;
static struct {unsigned epoch;} cs_tools_request;
static int cs_tool_menu_apply(uint32_t m,uint32_t r){calls=999;return 0;}
enum {CS_TOOL_MENU=0x544D,CS_MENU_SCROLL=0x4353,CS_CHEAT_COMMAND=7,CS_SCALE_COMMAND=1,CS_TARGET_COMMAND=9,CS_REWARD_INFO_COMMAND=0x5249,CS_CATALOG_INFO_COMMAND=0x4349};
static void pthread_mutex_lock(pthread_mutex_t *p){++*p;}
static void pthread_mutex_unlock(pthread_mutex_t *p){--*p;}
static int clock_gettime(int id,struct timespec *v){*v=now;return 0;}
static unsigned s2_touch_layout_epoch(void){return epoch;}
static uint32_t void_thread_id(void){return thread;}
static int s2_is_castaway(void){return 1;}
static int void_input_touch_barrier(unsigned serial){marker=serial;return accept;}
static int touch_catalog_queue(int x,int y,int a,unsigned c,uint64_t s,unsigned e,int i,int o){return -1;}
static int cs_pick_ready(uint32_t m,uint32_t r){return ready;}
static void void_input_screen_size(int *w,int *h){*w=width;*h=height;}
static int s2_cs_catalog_info(uint32_t b){if(b!=hit||pick_lock||!cs_text_running)calls=999;else ++calls;return 1;}
static int s2_reward_info(uint32_t b,uint32_t m){++rewards;return 1;}
static uint32_t s2_reward_thumbnail(uint32_t h,uint32_t m){return h;}
static int void_vm_readable(uint32_t a,uint32_t n){return a>=0x10000&&(uint64_t)a+n<=sizeof memory;}
static uint32_t touch_guest_pick(uint32_t r,int x,int y,unsigned slot,int top){
 ++picks;if(mutation==1)++epoch;if(mutation==2)cs_touch.modal=1;
 if(mutation==3)ready=0;if(mutation==4)cs_lot_context=512;
 return hit;
}
static int s2_cs_menu_scroll(uint32_t m,uint32_t r,int x,int y,int n){return 0;}
static void s2_cs_menu_fling(uint32_t m,uint32_t r,int n,uint64_t o){}
static int s2_ui_scale_apply(int s){return 0;}
static void s2_cs_targets_owner(unsigned s,uint32_t m){}
static void s2_cheats_owner(unsigned s,uint32_t m){}
static void s2_touch_text_owner(unsigned k,unsigned r,uint32_t m){}
static void void_log(const char *s,...){}
typedef struct {int value;}void_regs;
static void void_regs_save(void_regs *r){r->value=1;}
static void void_regs_load(void_regs *r){}
"""
    check = r"""
static void setup(void){
 now.tv_sec=10;now.tv_nsec=0;cs_text_command.marker=0;cs_text_running=0;
 pick_serial=1;calls=picks=rewards=marker=mutation=pick_lock=0;
 epoch=3;cs_lot_context=cs_catalog_context=256;width=2424;height=1080;
 accept=ready=1;thread=9;hit=0x11000;
 cs_touch.manager=0x15000;cs_touch.root=0x14000;cs_touch.thread=9;
 cs_touch.modal=cs_touch.running=cs_touch.waiting=0;
 cs_reward_offer.thumbnail=0;
 cs_catalog_offer=(struct cs_reward_snapshot){0x11000,0x15000,0x14000,0,0,3,((uint64_t)1080<<32)|2424,600,500};
}
static int queue(void){return s2_touch_catalog_info(600,500,256,((uint64_t)1080<<32)|2424,3);}
__declspec(dllexport) unsigned check_all(void){
 setup();if(!queue()||calls||!marker||cs_text_command.kind!=CS_CATALOG_INFO_COMMAND)return 1;
 if(!cs_text_barrier(marker)||calls!=1||cs_catalog_offer.thumbnail||cs_text_running||pick_lock)return 2;
 cs_text_barrier(marker);if(calls!=1)return 3;
 for(unsigned bad=0;bad<10;++bad){setup();
  if(bad==0)cs_text_running=1;if(bad==1)cs_touch.waiting=1;
  if(bad==2)cs_touch.running=1;if(bad==3)accept=0;
  if(bad==4)++cs_catalog_offer.x;if(bad==5)++cs_catalog_offer.y;
  if(bad==6)++cs_catalog_offer.epoch;if(bad==7)++cs_catalog_offer.size;
  if(bad==8)cs_catalog_context=512;if(bad==9)cs_catalog_offer.thumbnail=0;
  if(queue())return 10+bad;
 }
 for(unsigned bad=0;bad<18;++bad){setup();queue();unsigned serial=marker;
  if(bad==0)thread=8;if(bad==1)cs_text_running=1;if(bad==2)cs_touch.running=1;
  if(bad==3)cs_touch.waiting=1;if(bad==4)now.tv_sec+=2;
  if(bad==5)cs_touch.modal=1;if(bad==6)ready=0;if(bad==7)cs_touch.manager=0;
  if(bad==8)cs_touch.root=0;if(bad==9)++epoch;if(bad==10)++width;
  if(bad==11)++height;if(bad==12)hit=0x11004;if(bad==13)cs_lot_context=512;
  if(bad>=14)mutation=bad-13;
  cs_text_barrier(serial);if(calls||rewards||cs_text_command.marker||pick_lock)return 30+bad;
 }
 setup();cs_reward_offer=cs_catalog_offer;cs_catalog_offer.thumbnail=0;
 MEM32(0x11020)=7;MEM32(0x11024)=2;cs_reward_offer.product=7;cs_reward_offer.cell=2;
 if(!queue()||cs_text_command.kind!=CS_REWARD_INFO_COMMAND)return 60;
 cs_text_barrier(marker);if(rewards!=1||calls)return 61;
 return 0;
}
"""
    run_c(prelude + source + check)
    print('PASS CS production FIFO queues without guest calls, executes once on owner, 10 producer and 18 owner/re-pick stale guards; explicit reward route retained')


def check_original():
    image = pefile.PE(str(ROOT / 'original/SimsCS.exe'))
    mapped = image.get_memory_mapped_image()
    base = image.OPTIONAL_HEADER.ImageBase
    # The concrete object catalog owns both the thumbnail factory and callback.
    assert struct.unpack_from('<I', mapped, 0x011BEB68 + 0x70 - base)[0] == 0x00603055
    assert struct.unpack_from('<I', mapped, 0x011BEB68 + 0xA0 - base)[0] == 0x006038E3
    assert image.get_data(0x00604014 - base, 6) == bytes.fromhex('c70668eb1b01')
    for info_only in [0, 1]:
        cpu = Uc(UC_ARCH_X86, UC_MODE_32)
        cpu.mem_map(image.OPTIONAL_HEADER.ImageBase, (len(mapped) + 4095) & ~4095)
        cpu.mem_write(image.OPTIONAL_HEADER.ImageBase, mapped)
        cpu.mem_map(0x10000, 0x30000)
        cpu.mem_map(0x80000, 0x2000)
        stack, event, catalog, stop = 0x2F000, 0x28000, 0x18000, 0x81000
        put = lambda a, *v: cpu.mem_write(a, struct.pack('<' + 'I' * len(v), *v))
        put(stack, stop, 0x13000, event)
        put(event, 0, 1, 0, info_only)
        seen = []

        def boundary(machine, address, size, data):
            if address not in [0x005A43FC, 0x00603858]:
                return
            sp = machine.reg_read(X.UC_X86_REG_ESP)
            assert machine.reg_read(X.UC_X86_REG_ECX) == catalog
            count = 2 if address == 0x005A43FC else 3
            args = struct.unpack('<' + 'I' * count, machine.mem_read(sp + 4, count * 4))
            assert args == ((0x13000, event) if count == 2 else (1, 1 - info_only, 1)), args
            seen.append(address)
            ret = struct.unpack('<I', machine.mem_read(sp, 4))[0]
            machine.reg_write(X.UC_X86_REG_ESP, sp + 4 + count * 4)
            machine.reg_write(X.UC_X86_REG_EIP, ret)

        cpu.hook_add(UC_HOOK_CODE, boundary)
        cpu.reg_write(X.UC_X86_REG_ESP, stack)
        cpu.reg_write(X.UC_X86_REG_ECX, catalog)
        saved = [(X.UC_X86_REG_EBX, 0x1234), (X.UC_X86_REG_ESI, 0x2345),
                 (X.UC_X86_REG_EDI, 0x3456), (X.UC_X86_REG_EBP, 0x4567)]
        for reg, value in saved:
            cpu.reg_write(reg, value)
        cpu.emu_start(0x006038E3, stop, count=200)
        assert seen == [0x005A43FC, 0x00603858]
        assert cpu.reg_read(X.UC_X86_REG_ESP) == stack + 12
        for reg, value in saved:
            assert cpu.reg_read(reg) == value
    print('PASS original CS x86 callback: exact bookkeeping and Select(index,notify,show) arguments/stack/callee-saved ABI')


def check_native_timer():
    image = pefile.PE(str(ROOT / 'original/SimsCS.exe'))
    mapped = image.get_memory_mapped_image()
    for entry in (0x005AF7F1, 0x005AF79A, 0x00E427A6):
        cpu = Uc(UC_ARCH_X86, UC_MODE_32)
        cpu.mem_map(image.OPTIONAL_HEADER.ImageBase, (len(mapped) + 4095) & ~4095)
        cpu.mem_write(image.OPTIONAL_HEADER.ImageBase, mapped)
        cpu.mem_map(0x10000, 0x30000)
        cpu.mem_map(0x80000, 0x3000)
        put = lambda a, *v: cpu.mem_write(a, struct.pack('<' + 'I' * len(v), *v))
        get = lambda a: struct.unpack('<I', cpu.mem_read(a, 4))[0]
        popup, stack, stop = 0x1D008, 0x2F000, 0x81000
        put(stack, stop)
        put(popup - 8, 0x21000)
        put(0x21068, 0x82000, 0x82000)
        put(popup + 0x38, 10, 0)
        put(0x011952F0, 0x82010)
        put(0x01467500, 0, 0)
        def boundary(machine, address, size, data):
            if address not in (0x82000, 0x82010):
                return
            sp = machine.reg_read(X.UC_X86_REG_ESP)
            n = 0
            if address == 0x82010:
                put(get(sp + 4), 100, 0)
                n = 4
            machine.reg_write(X.UC_X86_REG_EIP, get(sp))
            machine.reg_write(X.UC_X86_REG_ESP, sp + 4 + n)
        cpu.hook_add(UC_HOOK_CODE, boundary)
        cpu.reg_write(X.UC_X86_REG_ESP, stack)
        cpu.reg_write(X.UC_X86_REG_ECX, popup + 0x30 if entry == 0x00E427A6 else popup)
        saved = [(X.UC_X86_REG_EBX, 0x1234), (X.UC_X86_REG_ESI, 0x2345),
                 (X.UC_X86_REG_EDI, 0x3456), (X.UC_X86_REG_EBP, 0x4567)]
        for reg, value in saved:
            cpu.reg_write(reg, value)
        cpu.emu_start(entry, stop, count=500)
        assert cpu.reg_read(X.UC_X86_REG_EIP) == stop
        assert cpu.reg_read(X.UC_X86_REG_ESP) == stack + 4
        assert get(popup + 0x38) == get(popup + 0x3C) == 0
        for reg, value in saved:
            assert cpu.reg_read(reg) == value
    print('PASS original CS x86 Show/Hide/direct pause cancel an armed popup timer, thiscall stack and callee-saved registers')


if __name__ == '__main__':
    check_c()
    check_fifo()
    check_original()
    check_native_timer()
