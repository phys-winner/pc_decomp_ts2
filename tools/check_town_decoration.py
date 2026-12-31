"""The turn button for decorations held over the town, Legacy and Castaway: the actual tool query and hold of
stories_tools.c on a guest memory of the original tool's layout, and its callers."""
from pathlib import Path
import audio_probe
root=Path(__file__).resolve().parents[1]
host=root/'android/host'
text=(host/'stories_tools.c').read_text(encoding='utf-8')
start,end=text.find('static const struct decoration_tool'),text.find('static _Atomic unsigned build_mode;')
assert 0<=start<end,'stories_tools.c does not know the decoration tool of the town'
production=text[start:end]
source=(root/'tools/fixtures/town_decoration.c').read_text(encoding='utf-8').replace('/* PRODUCTION */',production)
for edition,name in ((0,'Legacy'),(1,'Castaway'),(2,'Pet Stories'),(3,'Life Stories')):
    audio_probe.compile_probe('town-decoration-%d'%edition,source,{},compiler_override=audio_probe.CLANG,
        extra_flags=['/clang:--target=x86_64-pc-windows-msvc','/clang:-Wno-unused-function',f'/DTEST_ED={edition}'])
# The kind reaches Java: Legacy and Castaway publish it in the town, and the gesture of a held lot serves it.
touch=(host/'sims2_touch.c').read_text(encoding='utf-8')
pump=touch[touch.index('void s2_touch_pump(void)'):]
for part in ('s2_decoration_tool_kind(tool)','s2_decoration_hold(tool)','s2_decoration_pump(fill_binding)','lot == S2_TOUCH_TOWN'):
    assert part in pump,'s2_touch_pump: '+part
assert 'kind?kind:s2_decoration_tool_kind(tool)' in text,'s2_build_tool_kind'
layer=(root/'android/app/src/org/sims2/port/TouchLayer.java').read_text(encoding='utf-8')
navigation=layer[layer.index('private boolean navigation(){'):][:260]
assert navigation.index('!townLotGesture()')<navigation.index(';'),'Castaway pans the camera instead of moving the decoration'
assert '(int)next==TOWN_LOT_TOOL||tool==TOWN_LOT_TOOL' in layer,'Castaway keeps an old tool in the town'
assert '!(mode==TOWN&&(int)expected==TOWN_LOT_TOOL)' in layer,'Castaway asks for targets under a held decoration'
# Remove: the production reader and command on a model of the tool, in the two games with decorations.
cancel=(host/'tool_cancel.c').read_text(encoding='utf-8')
body=cancel[cancel.index('enum { TOOL_CANCEL'):cancel.index('/* The release that the drag tools share')]+cancel[cancel.index('static unsigned send_tool_message('):cancel.index("int s2_tool_cancel(void)")]
source=(root/'tools/fixtures/decoration_delete.c').read_text(encoding='utf-8').replace('/* PRODUCTION */',production+body)
for edition in (0,1):
    audio_probe.compile_probe('decoration-delete-%d'%edition,source,{},compiler_override=audio_probe.CLANG,
        extra_flags=['/clang:--target=x86_64-pc-windows-msvc','/clang:-Wno-unused-function','/DVOID_ANDROID_APP',f'/DTEST_ED={edition}'])
assert 's2_decoration_publish(s2_touch_context() == S2_TOUCH_TOWN ? tool : 0)' in touch,'Legacy does not publish the state'
assert 's2_decoration_publish(s2_touch_cs_lot_context() == S2_TOUCH_TOWN ? active : 0)' in (host/'sims2_cs_targets.c').read_text(encoding='utf-8'),'Castaway does not publish the state'
barrier=touch[touch.index('void s2_touch_barrier(unsigned serial)'):]
assert barrier.index('decoration_barrier(serial)')<barrier.index('cs_touch_barrier(serial)'),'Castaway misses the command'
command=touch[touch.index('static int decoration_barrier('):touch.index('void s2_touch_barrier(unsigned serial)')]
assert 0<command.index('decoration_ready(&r)')<command.index('s2_decoration_delete('),'removed without the checks at delivery'
# The buttons: nothing for Pet and Life Stories, a tap removes only from the idle Hand it began with, Back ends the mode first.
java=root/'android/app/src/org/sims2/port'
read=lambda name:(java/name).read_text(encoding='utf-8')
wrapper=read('GameInput.java')
assert 'return backend!=null?0:GameActivity.nativeDecorationToken()' in wrapper and 'return backend==null?GameActivity.nativeRemoveDecoration(' in wrapper
tap=layer[layer.index('private void removeDecorationAt('):][:420]
assert 'stableOrigin()' in tap and 'GameInput.nativeDecorationToken()==originDecoration' in tap
assert "else if(originRemoval)removeDecorationAt(downX,downY);" in layer
back=layer[layer.index('    void back(){'):]
assert back.index('if(removeArmed)')<back.index('controllerKey(ESC)'),'Back leaves the panel while Remove is latched'
states=dict(zip(('HAND','NEW','PICKED'),(1,2,3)))
for name,value in states.items():assert f'DECORATION_{name}={value}' in layer
assert 'enum { S2_DECO_HAND=1, S2_DECO_NEW, S2_DECO_PICKED };' in (host/'stories_tools.h').read_text(encoding='utf-8')
for values in sorted((root/'android/app/res').glob('values*/strings.xml')):
    strings=values.read_text(encoding='utf-8')
    if 'name="build_remove"' in strings:
        for name in('decoration_hint','decoration_rejected','rotate_left','rotate_right'):assert f'name="{name}"' in strings,f'{values.parent.name}: {name}'
# Run the production enqueue, expiry, barrier and poll against an explicitly stepped pump.
queue=touch[touch.index('static struct decoration_request'):touch.index('static int decoration_ready(')]
assert 'pthread_cond_timedwait' not in queue and 'pthread_mutex_lock(' not in queue
assert 'void_input_touch_barrier(serial)' in queue and 'pthread_mutex_trylock' in queue
assert 'r->generation != void_input_generation()' in touch and 'r->token != s2_decoration_token()' in touch
assert 'r->epoch != s2_touch_layout_epoch()' in touch
assert 'nativeDecorationResult' in wrapper and 'originRemoval?null:GameInput.nativeTouchUiPick' in layer
assert 's2_decoration_result(serial)' in (host/'android_main.c').read_text(encoding='utf-8')
fixture=r"""
#include <assert.h>
#include <stdio.h>
#include <stdint.h>
#include <time.h>
#include <stdlib.h>
enum { S2_DECO_HAND=1, S2_DECO_PICKED=3, CLOCK_MONOTONIC=1 };
static unsigned pick_serial,pick_pending,ui_command_kind,ui_command_started,pick_lock;
static unsigned token=5,epoch=7,generation=10,queued[64],count,full,now,hit=1,deleted;
static int pthread_mutex_trylock(unsigned *lock){if(*lock)return 1;*lock=1;return 0;}
static void pthread_mutex_lock(unsigned *lock){assert(!pthread_mutex_trylock(lock));}
static void pthread_mutex_unlock(unsigned *lock){assert(*lock);*lock=0;}
static unsigned s2_decoration_token(void){return token;}
static unsigned s2_touch_layout_epoch(void){return epoch;}
static uint64_t void_input_generation(void){return generation;}
static int void_input_touch_barrier(unsigned serial){if(full)return 0;queued[count++]=serial;return 1;}
static int clock_gettime(int id,struct timespec *t){assert(id==1);t->tv_sec=now;t->tv_nsec=0;return 0;}
typedef int void_regs;
#define void_regs_save(s) (*(s)=1)
#define void_regs_load(s) assert(*(s)==1)
#define s2_touch_pump() ((void)0)
#define void_log(...) ((void)0)
#define decoration 0
QUEUE
static int decoration_ready(const struct decoration_request *r){
 return r->token==token&&r->epoch==epoch&&r->generation==generation?(int)hit:0;
}
static int s2_decoration_delete(int object,int x,int y){
 assert(!object&&x==3&&y==4);++deleted;
 ++now;assert(s2_decoration_result(removal.serial)==0); /* started beyond the deadline */
 assert(!s2_decoration_remove(token,x,y,20,epoch,0));return 1;
}
BARRIER
static unsigned send(unsigned down){return s2_decoration_remove(token,3,4,20,epoch,down);}
int main(void){
 pick_lock=1;assert(!send(0));pick_lock=0;pick_pending=1;assert(!send(0));pick_pending=0;
 full=1;assert(!send(0));full=0;
 unsigned d=send(0),u=send(d);
 assert(d&&u&&queued[0]==d&&queued[1]==u&&!deleted&&!send(0));
 assert(decoration_barrier(d)&&!deleted);assert(decoration_barrier(u)&&deleted==1);
 assert(s2_decoration_result(u)==1&&!send(d)&&decoration_barrier(u)&&deleted==1);
 d=send(0);u=send(d);++now;assert(s2_decoration_result(u)==-1);
 decoration_barrier(d);decoration_barrier(u);assert(deleted==1);
 d=send(0);u=send(d);decoration_barrier(d);++generation;decoration_barrier(u);assert(s2_decoration_result(u)==-1);
 d=send(0);u=send(d);decoration_barrier(d);++epoch;decoration_barrier(u);assert(s2_decoration_result(u)==-1);
 d=send(0);u=send(d);decoration_barrier(d);token+=4;decoration_barrier(u);assert(s2_decoration_result(u)==-1);
 hit=2;d=send(0);u=send(d);decoration_barrier(d);decoration_barrier(u);assert(s2_decoration_result(u)==2);
 d=send(0);u=send(d);decoration_barrier(d);hit=1;decoration_barrier(u);assert(s2_decoration_result(u)==-1&&deleted==1);
 token=7;u=send(0);assert(u&&decoration_barrier(u)&&s2_decoration_result(u)==1&&deleted==2);
 puts("PASS ordered Hand probe and picked removal, busy/full, late delivery, panel, stale generation/layout/token, no duplicate");
 return 0;
}
"""
audio_probe.compile_probe('decoration-queue',fixture.replace('QUEUE',queue).replace('BARRIER',command.split('#endif')[0]),{},
    compiler_override=audio_probe.CLANG,extra_flags=['/clang:--target=x86_64-pc-windows-msvc'])
# Remove asks what a tap would hit. The description of the last item may still be on the screen: the tap counts for what lies under it.
request=queue[queue.index('static struct decoration_request'):]
request=request[request.index('{'):request.index('}')+1]
under=touch[touch.index('static uint32_t touch_under_description('):touch.index('static uint32_t touch_pie_owner(')]
ready=touch[touch.index('static int decoration_ready('):touch.index('static int decoration_barrier(')]
fixture=r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
enum { S2_TOUCH_TOWN=64,S2_TOUCH_MODAL=1,S2_TOUCH_OPTIONS=2,S2_TOUCH_CHOOSER=4,S2_TOUCH_FOCUSED_TEXT=8,S2_DECO_HAND=1,CS_SCENE_VT=0x5555,
       ROOT=0x1000,DESC=0x2000,SCENE=0x3000,PANEL=0x4000,MANAGER=0x5000 };
struct decoration_request REQUEST;
static uint32_t mem[0x1800];
#define MEM32(a) mem[(a)/4]
#define atomic_load(p) (*(p))
static struct { int modal; uint32_t manager,root; } cs_touch={0,MANAGER,ROOT};
static unsigned cs_lot_context=S2_TOUCH_TOWN,cs_ui_context,win_manager_thread,win_manager=MANAGER,scene_window=SCENE;
static uint32_t under=SCENE;static int flag=TEST_ED?0xD8:0xE8,asked;
static int s2_is_castaway(void){return TEST_ED;}
static void void_input_screen_size(int *w,int *h){*w=800;*h=600;}
static unsigned s2_touch_layout_epoch(void){return 7;}
static unsigned s2_decoration_token(void){return 5;}
static uint64_t void_input_generation(void){return 10;}
static unsigned void_audio_pause_state(void){return 0;}
static int void_input_key_state(unsigned key){(void)key;return 0;}
static unsigned void_thread_id(void){return 0;}
static unsigned s2_touch_context(void){return S2_TOUCH_TOWN;}
static int void_vm_readable(uint32_t a,unsigned n){return a&&a+n<sizeof mem;}
static int cs_pick_ready(uint32_t m,uint32_t r){return m==MANAGER&&r==ROOT;}
static const char *touch_type(uint32_t w){(void)w;return "";}
static uint32_t pick(void){return MEM32(DESC+flag)&1?DESC:under;}
static uint32_t touch_input_pick(uint32_t r,int x,int y){assert(r==ROOT&&x==3&&y==4);return pick();}
static uint32_t touch_guest_pick(uint32_t r,int x,int y,unsigned slot,int logical){
 assert(r==ROOT&&x==3&&y==4&&!logical&&(slot==0xBC||slot==0xC0));++asked;return pick();}
UNDER
READY
int main(void){
 struct decoration_request r={0};r.size=600ull<<32|800;r.epoch=7;r.token=5;r.generation=10;r.x=3;r.y=4;
 MEM32(MANAGER+0x44)=ROOT;MEM32(SCENE)=CS_SCENE_VT;MEM32(PANEL)=0x7777;
 assert(decoration_ready(&r)==1);                                   /* nothing over the ground */
 MEM32(DESC)=TEST_ED?0x011CC088:0xA0E54498;MEM32(DESC+0x58)=ROOT;MEM32(DESC+flag)=0x103;
 asked=0;assert(decoration_ready(&r)==1&&MEM32(DESC+flag)==0x103&&asked==1+TEST_ED); /* a description: the ground under it */
 under=PANEL;assert(decoration_ready(&r)==2&&MEM32(DESC+flag)==0x103); /* a panel under it stays a panel */
 under=SCENE;MEM32(DESC+0x10)=0xC9615A3F;assert(decoration_ready(&r)==2); /* any other window over the ground */
 printf("PASS %s Remove through a description\n",TEST_ED?"Castaway":"Legacy");
 return 0;
}
"""
for edition in (0,1):
    audio_probe.compile_probe('decoration-ready-%d'%edition,fixture.replace('REQUEST',request).replace('UNDER',under).replace('READY',ready),{},
        compiler_override=audio_probe.CLANG,extra_flags=['/clang:--target=x86_64-pc-windows-msvc','/clang:-Wno-unused-function','/DVOID_HAS_CASTAWAY',f'/DTEST_ED={edition}'])
print('town decoration: PASS')
