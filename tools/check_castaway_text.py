"""Real Windows threads; production CS fence/policy and full text C.
The native queue, window, and guest execution boundaries are strict fixtures.
"""
import ctypes as C
import threading
import time
import subprocess
from pathlib import Path
import build_android as B
from check_virtual_query import function
ROOT = B.ROOT
OUT = ROOT / "build/test/castaway-text"

def run(args):
    subprocess.run([str(a) for a in args], cwd=ROOT, check=True, timeout=100)
from check_native_text_threads import PRELUDE

STUBS = r'''
#define VOID_HAS_CASTAWAY 1
#include "sims2_settings.h"
#include "../../tools/fixtures/family_name_none.h"
static uint32_t current_thread, current_hwnd, context, awake, miss_dispatch, mwidth, mheight, drag, hit, held;
static _Atomic unsigned marker, nset, refs, frees, bad, block, blocked, unblock, cs_lot_context;
static unsigned callback_mode, value_len, arena;
static uint8_t value[513];
/* Tool and reward commands are outside this text fixture: reject any accidental route. */
static int cs_tool_menu_apply(uint32_t manager,uint32_t root){(void)manager;(void)root;atomic_store(&bad,87);return 0;}
static uint32_t touch_guest_pick(uint32_t root,int x,int y,unsigned slot,int logical){(void)root;(void)x;(void)y;(void)slot;(void)logical;atomic_store(&bad,84);return 0;}
static uint32_t s2_reward_thumbnail(uint32_t hit,uint32_t manager){(void)hit;(void)manager;atomic_store(&bad,85);return 0;}
static void s2_reward_info(uint32_t thumb,uint32_t manager){(void)thumb;(void)manager;atomic_store(&bad,86);}
static int s2_is_castaway(void){return 1;}
static uint32_t void_window_main(void){return current_hwnd;}
static void void_cs_post_input(uint32_t hwnd,uint32_t msg,uint32_t wp,uint32_t lp){(void)hwnd;(void)msg;(void)wp;(void)lp;atomic_store(&bad,83);}
static unsigned void_thread_id(void){return current_thread;}
static int s2_cs_drag_busy(void){return drag;}
static uint64_t void_audio_pause_state(void){return awake?0:1;}
static unsigned layout;
unsigned s2_touch_layout_epoch(void){return layout;}
unsigned s2_touch_context(void){return context;}
int s2_ui_scale(void){return 100;}
double s2_ui_factor(void){return 1.0;}
int _fltused; /* freestanding Windows fixture, no CRT */
uint32_t s2_touch_owner_manager(void){atomic_store(&bad,80);return 0;}
uint32_t s2_ui_mouse_pick(uint32_t r,int x,int y){(void)r;(void)x;(void)y;atomic_store(&bad,81);return 0;}
static int16_t void_input_key_state(uint32_t i){return i==1&&held?0x8000:0;}
static void void_input_screen_size(int *w,int *h){*w=mwidth;*h=mheight;}
static unsigned long long void_monotonic_ns(void){return fixture_clock(1);}
static void (*void_dispatch_find(uint32_t va))(void){return va && va != miss_dispatch ? (void (*)(void))(uintptr_t)1 : NULL;}
uint32_t void_cs_text_window(uint32_t *ud,int idle){(void)idle;*ud=0x21234;return current_hwnd;}
static uint32_t void_galloc(uint32_t n){(void)n;++arena;return 0x25000;}
static void void_gfree(uint32_t a){if(a!=0x25000)atomic_store(&bad,82);atomic_fetch_add(&frees,1);}
static uint32_t void_call_guest_this(uint32_t, uint32_t, int, const uint32_t *);
static pthread_mutex_t pick_lock;
static unsigned pick_serial;
static struct {unsigned serial;} cs_packet;
static int void_input_touch_barrier(unsigned serial){atomic_store(&marker,serial);return 1;}
'''

GUEST = r'''
static const uint32_t M=0x11000,R=0x12000,W=0x13000,MOD=0x14000,FONT=0x24000;
static unsigned type;
static struct cs_modal_scope modal;
static uint32_t void_call_guest_this(uint32_t va,uint32_t self,int n,const uint32_t *args){
 const s2_editor_api *a=&cs_editors[type];
 if(atomic_load(&pick_lock))atomic_store(&bad,1);
 g_ecx=self;g_eax=0xA1;
 if(va==CS_MOUSE_PICK){if(self!=R||n!=2||args[0]!=700||args[1]!=500)atomic_store(&bad,2);return hit;}
 if(va==a->qi){if(self!=W||n!=2||args[0]!=a->iid)atomic_store(&bad,3);
   MEM32(args[1])=W+0xE8;atomic_fetch_add(&refs,1);if(callback_mode==6)MEM32(W+0xE8)=0;return 1;}
 if(va==CS_TEXT_RELEASE){if(self!=W||n||atomic_load(&refs)!=2)atomic_store(&bad,4);atomic_fetch_add(&refs,(unsigned)-1);return 1;}
 if(va==a->get || va==a->length){
   if(self!=W+0xE8+(type?0x18:0)||n)atomic_store(&bad,5);
   if(va==a->length)return value_len;
   memcpy(GPTR(0x22000),value,value_len);return value_len?0x22000:0;
 }
 if(va==a->set){if(self!=W+0xE8||n!=(type?1:3)||(!type&&args[2]!=1)||atomic_load(&refs)!=2)atomic_store(&bad,6);
   if((s2_touch_text_status(text_serial)&255)!=S2_SLIDER_IN_PROGRESS)atomic_store(&bad,9);
   atomic_fetch_add(&nset,1);
   if(atomic_load(&block)){atomic_store(&blocked,1);while(!atomic_load(&unblock)){} }
   unsigned len=0;while(len<513&&MEM8(args[0]+len))++len;
   if((!type&&len!=args[1])||len>512){atomic_store(&bad,7);return 0;}
   if(callback_mode!=2){value_len=len;memcpy(value,GPTR(args[0]),len);}
   if(callback_mode==1){hit=MOD;MEM32(M+0x34)=MOD;s2_cs_text_native_changed();}
   if(callback_mode==3){s2_cs_text_native_changed();s2_cs_text_native_changed();}
   return 0; /* byte equality, not AL, is the success oracle */
 }
 atomic_store(&bad,8);return 0;
}

#define API __declspec(dllexport)
API void prepare(void *clock,unsigned t,int native_modal){
 fixture_clock=clock;type=t;memset(memory,0,sizeof memory);memset(&text_session,0,sizeof text_session);
 memset(&cs_touch,0,sizeof cs_touch);memset(&cs_text_offer,0,sizeof cs_text_offer);
 memset(&cs_text_command,0,sizeof cs_text_command);cs_text_running=0;cs_packet.serial=0;pick_serial=100;
 atomic_store(&cs_text_native_epoch,0);atomic_store(&text_epoch,0);atomic_store(&pick_lock,0);
 text_state=text_result=text_serial=text_abandoned=0;atomic_store(&text_lock,0);atomic_store(&text_ready,0);
 atomic_store(&marker,0);atomic_store(&nset,0);atomic_store(&refs,1);atomic_store(&bad,0);atomic_store(&frees,0);
 atomic_store(&block,0);atomic_store(&blocked,0);atomic_store(&unblock,0);
 value_len=3;memcpy(value,"old",3);arena=callback_mode=drag=miss_dispatch=held=0;
 current_thread=7;current_hwnd=0x10010;mwidth=1212;mheight=540;layout=2;awake=1;hit=W;context=0;
 g_eax=0xAA;g_ecx=0xBB;g_esp=0xCC;
 cs_touch.manager=M;cs_touch.root=R;cs_touch.thread=current_thread;cs_touch.width=mwidth;cs_touch.height=mheight;
 MEM32(M)=CS_MANAGER_VT;MEM32(M+4)=CS_MANAGER_INIT_VT;MEM8(M+0x2c)=1;MEM32(M+0x40)=R;
 MEM32(R)=CS_ROOT_VT;MEM32(R+4)=M;MEM32(R+0x54)=0x23000;MEM32(0x23000)=0x23010;MEM32(R+0xD8)=3;
 MEM32(CS_ROOT_VT+0x2C)=0x005B335C;MEM32(CS_ROOT_VT+0xC0)=CS_MOUSE_PICK;
 const s2_editor_api *a=&cs_editors[type];
 MEM32(W)=a->primary;MEM32(W+4)=M;MEM32(W+0x58)=R;MEM32(W+0xD8)=0x8003;MEM32(W+0xE8)=a->secondary;
 MEM32(a->primary)=a->qi;MEM32(a->primary+4)=CS_TEXT_ADDREF;MEM32(a->primary+8)=CS_TEXT_RELEASE;
 MEM32(a->primary+0x2C)=0x005B335C;
 if(type){MEM32(W+0x100)=cs_text.string;MEM32(W+0x118)=FONT;MEM8(W+0x149)=1;
   MEM32(cs_text.string+0x18)=a->get;MEM32(cs_text.string+0x1C)=a->length;MEM32(a->secondary+0x58)=a->set;}
 else{MEM8(W+0x138)=1;MEM32(a->secondary+0xC0)=a->get;MEM32(a->secondary+0xC4)=a->length;MEM32(a->secondary+0xCC)=a->set;}
 if(native_modal){modal=(struct cs_modal_scope){0,MOD,1};cs_touch.modal=&modal;context=S2_TOUCH_MODAL;
   MEM32(M+0x38)=MOD;MEM32(M+0x17C)=1;MEM32(W+0x58)=MOD;
   MEM32(MOD)=CS_ROOT_VT;MEM32(MOD+4)=M;MEM32(MOD+0x58)=R;MEM32(MOD+0xD8)=3;}
}
API unsigned click(unsigned mode){
 if(!cs_text_scope_locked(M,&cs_text_offer.scope,1)||!cs_text_lineage(W,M,&cs_text_offer.scope))return 0;
 cs_text_offer.stage=1;cs_text_offer.serial=1;cs_text_offer.field=W;cs_text_offer.primary=MEM32(W);
 cs_text_offer.x=700;cs_text_offer.y=500;cs_text_offer.expires=void_monotonic_ns()+2000000000u;
 unsigned point=(500u<<16)|700u;s2_touch_cs_text_click(current_hwnd,0x201,point);
 if(mode!=1){MEM32(M+0x34)=W;s2_cs_text_native_changed();}
 unsigned c=s2_touch_cs_text_click(current_hwnd,0x202,point);if(mode==2)s2_cs_text_native_changed();
 if(c)s2_touch_cs_text_clicked(c);return c;
}
API unsigned read(uint8_t *out){unsigned n=0;return s2_touch_text_read(700,500,out,&n)?n+1:0;}
API uint64_t replace(uint8_t *bytes,unsigned n){return s2_touch_text_replace(bytes,n);}
API uint64_t receipt(unsigned serial){return s2_touch_text_status(serial);}
API void owner(void){unsigned serial=__c11_atomic_exchange(&marker,0,5);if(serial){cs_text_barrier(serial);cs_text_barrier(serial);}}
API void change(unsigned k){switch(k){
 case 0:MEM32(M+0x34)=0;break; case 1:MEM32(M+0x40)=0;break; case 2:++cs_touch.lifetime;break;
 case 3:MEM32(M+0x17C)++;break;case 4:++mwidth;break;case 5:s2_touch_cancel_text();break;
 case 6:s2_cs_text_native_changed();s2_cs_text_native_changed();break;case 7:MEM32(W+4)=0;break;
 case 8:if(type)MEM8(W+0x149)=0;else MEM8(W+0x138)=0x10;break;case 9:MEM8(W+0x139)=0x20;break;
 case 10:miss_dispatch=cs_editors[type].set;break;case 11:++current_hwnd;break;case 12:awake=0;break;
 case 13:value[0]='X';break;case 14:MEM32(M+0x30)=W;break;case 15:held=1;break;
 case 16:cs_packet.serial=1;break;case 17:s2_touch_cs_cancel_packet();break;case 18:current_thread++;break;
 case 19:MEM32(W+0xB8)=1;break;case 20:++layout;break;case 21:value_len=0;break;
 case 22:if(type)MEM32(W+0x118)=0;break;case 23:MEM32(MOD+0xD8)=1;break;
 case 24:current_thread=7;break;
 }}
API void mode(unsigned k){callback_mode=k;}
API void start_block(void){atomic_store(&block,1);}
API void release(void){atomic_store(&unblock,1);}
API void cleanup(void){s2_touch_text_pump(0);}
API unsigned command(unsigned kind){return s2_touch_ui_command(kind,2);}
API unsigned stat(unsigned select){switch(select){case 0:return atomic_load(&marker);case 1:return atomic_load(&refs);
 case 2:return atomic_load(&nset);case 3:return atomic_load(&blocked);case 4:return atomic_load(&bad);
 case 5:return arena==atomic_load(&frees);case 6:return g_eax==0xAA&&g_ecx==0xBB&&g_esp==0xCC;default:return value_len;}}
'''


def compile_fixture():
    source = OUT/'fixtures'/'cs-threads.c'
    source.parent.mkdir(parents=True, exist_ok=True)
    def strip(s):
        return '\n'.join(line for line in s.splitlines() if not line.startswith('#include'))
    front = PRELUDE[:PRELUDE.index('static unsigned s2_context=')]
    front = '#define VOID_HAS_CASTAWAY 1\n'+front
    for intrinsic in ('memcpy', 'memset'):
        front = front.replace(f'static void *{intrinsic}(', f'void *{intrinsic}(')
    front = front.replace('||(a>=0xA0E50000u&&(uint64_t)a+n<=0xA0E60000u)',
                          '||(a>=0x01195000u&&(uint64_t)a+n<=0x0137A000u)')
    touch = (ROOT/'android/host/sims2_touch.c').read_text()
    states = touch[touch.index('struct cs_modal_scope {'):touch.index('static _Atomic int cs_modal_active;')]
    states += touch[touch.index('static struct cs_reward_snapshot {'):touch.index('static struct cs_packet_world cs_packet_world;')]
    states += touch[touch.index('static unsigned cs_packet_serial;'):touch.index('unsigned s2_touch_cs_world_context')]
    constants = touch[touch.index('enum {\n    CS_MANAGER_VT'):touch.index('static uint32_t cs_manager_root(')]
    parts = ''.join(function(touch, sig) for sig in ('static uint32_t cs_manager_root(', 'static int cs_owned_window(',
                                                     'static int cs_pick_ready(', 'static int cs_text_barrier(',
                                                     'void s2_touch_cs_cancel_packet('))
    cs_scope = touch[touch.index('static int cs_text_scope_locked('):touch.index('/* Original packet preflight.')]
    command = function(touch, 'int s2_touch_ui_command(')
    command = command[:command.index('#endif\n    float delta')]+'#endif\n    return 0;\n}\n'
    import re
    binding_source=(ROOT/'android/host/controls_binding.c').read_text(encoding='utf-8')
    cs_table=re.search(r'static const s2_text_binding cs_text=.*?;',binding_source).group(0)
    editor_header=strip((ROOT/'android/host/stories_text.h').read_text(encoding='utf-8'))
    editor_core=strip((ROOT/'android/host/stories_text.c').read_text(encoding='utf-8'))
    editor_binding=editor_header+'\n'+cs_table+'\n'+'typedef struct {const s2_text_binding *text;} s2_control_binding;\nstatic const s2_control_binding editor_controls={&cs_text};\nstatic const s2_control_binding *s2_controls_binding(void){return &editor_controls;}\n'
    text = strip((ROOT/'android/host/sims2_text.c').read_text())
    source.write_text(front+STUBS+states+constants+editor_binding+editor_core+text+'\n'+command+parts+cs_scope+GUEST)
    obj, dll = source.with_suffix('.obj'), source.with_suffix('.dll')
    run([B.CLANG, '--target=x86_64-pc-windows-msvc', '-O2', '-std=c11', '-fno-builtin',
         '-fno-stack-protector', '-mno-stack-arg-probe', '-I'+str(ROOT/'android/host'), '-c', source, '-o', obj])
    run([B.CLANG.with_name('ld.lld.exe'), '-flavor', 'link', '/dll', '/noentry', '/out:'+str(dll), obj])
    return dll


def main():
    d=C.CDLL(str(compile_fixture()))
    d.prepare.argtypes=[C.c_void_p,C.c_uint,C.c_int]
    d.replace.argtypes=[C.c_char_p,C.c_uint];d.replace.restype=d.receipt.restype=C.c_uint64
    now=C.CFUNCTYPE(C.c_uint64,C.c_int)(lambda k:time.monotonic_ns() if k==1 else time.time_ns())
    result={}; cases=0
    def thread(key,fn):
        t=threading.Thread(target=lambda:result.__setitem__(key,fn()),daemon=True);t.start();return t
    def join(t):
        t.join(2);assert not t.is_alive(),'stuck worker'
    def wait(s):
        end=time.monotonic()+2
        while not d.stat(s):
            assert time.monotonic()<end,('timeout',s)
            time.sleep(.001)
    def send(key,fn):
        t=thread(key,fn);wait(0);d.owner();join(t);return result[key]
    def setup(t,modal):d.prepare(now,t,modal)
    storage=C.create_string_buffer(513)
    def open_session(expected=b'old'):
        assert d.click(0) and send('open',lambda:d.read(storage))==len(expected)+1
        assert storage.value==expected and d.stat(1)==2 and d.stat(6) and not d.stat(4)
    def replace(b):return d.replace(b,len(b))
    def close_case(calls):
        nonlocal cases
        assert d.stat(1)==1 and d.stat(2)==calls and not d.stat(4) and d.stat(5) and d.stat(6)
        cases+=1
    for t in range(2):
        for val in (b'', 'é☀'.encode()):
            setup(t,1);open_session();assert send('replace', lambda:replace(val))&255==2 and d.stat(7)==len(val);close_case(1)
        setup(t,0);d.change(21);open_session(b'');assert send('replace',lambda:replace(b''))&255==3;close_case(0)
        for state in (0,1,2,3,4,5,6,7,8,10,11,12,13,14,15,19,20,23):
            setup(t,1);open_session();d.change(state)
            if state==12:assert replace(b'new')&255==6;d.change(5);d.cleanup()
            else:assert send('replace',lambda:replace(b'new'))&255==4,state
            close_case(0)
        for mode in (1,2):
            setup(t,0);d.click(mode);assert send('no-read',lambda:d.read(storage))==0;close_case(0)
        for state in ((8,10,22) if t else (8,9,10)):
            setup(t,0);d.change(state);assert not d.click(0);assert send('no-read',lambda:d.read(storage))==0;close_case(0)
        for mode in (1,2,3):
            setup(t,0);open_session();d.mode(mode);assert send('replace',lambda:replace(b'change'))&255==7
            # The first write may have changed bytes before its callback
            # invalidated the field. That consumed session cannot write again.
            assert send('retry-after-unconfirmed',lambda:replace(b'change'))&255==4
            close_case(1)
        setup(t,0);d.mode(6);assert d.click(0) and not send('no-read',lambda:d.read(storage));close_case(0)
        setup(t,0);open_session();assert all(not d.command(k) for k in (1,2,5,6,7,8))
        d.change(16);assert replace(b'new')&255==6;d.change(17);assert send('replace',lambda:replace(b'new'))&255==2;close_case(1)
        setup(t,0);u=thread('late-focus-read',lambda:d.read(storage));wait(0);assert d.click(0)
        d.owner();join(u);assert result['late-focus-read']==4 and d.stat(1)==2;d.change(5);d.cleanup();close_case(0)
        setup(t,0);open_session();d.start_block();u=thread('started',lambda:replace(b'live'));wait(0)
        owner=thread('owner',d.owner);wait(3);join(u);r=result['started'];assert r&255==1 and r>>32 and d.receipt(r>>32)==r
        assert replace(b'other')&255==6 and d.stat(1)==2;d.change(5);d.cleanup();assert d.stat(1)==2
        d.release();join(owner);assert d.receipt(r>>32)&255==7;close_case(1)
        setup(t,0);open_session();assert replace(b'late')&255==5;d.owner();d.change(5);d.cleanup();close_case(0)
        setup(t,0);open_session();u=thread('wrong-owner',lambda:replace(b'late'));wait(0)
        d.change(18);d.owner();d.change(5);d.cleanup();assert d.stat(1)==2
        join(u);assert result['wrong-owner']&255==5;d.change(24);d.cleanup();close_case(0)
    print(f'PASS CS owner/field/thread fixture: {cases} cases')

if __name__=='__main__': main()
