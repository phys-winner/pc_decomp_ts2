"""The port's "Cancel" for a build drag and the release of a cancelled drag, in every game. tool_cancel.c runs on a guest
memory with the original's event queue and tools; its addresses are compared with the original executables; the key code
of the touch layer becomes a marker in order with the mouse, and a real Escape stays a key."""
from pathlib import Path
import re,struct
import audio_probe
from check_virtual_query import function
root=Path(__file__).resolve().parents[1]
host=root/'android/host'
read=lambda name:(host/name).read_text(encoding='utf-8')
assert (host/'tool_cancel.c').is_file(),'no command to cancel a drag: the port sends Escape, which comes after the release in Legacy and opens the hotkey help or the "..." drawer in the other games'
text=read('tool_cancel.c')
production=text[text.index('enum { TOOL_CANCEL'):]
NAMES={0:'Legacy',1:'Castaway',2:'Pet Stories',3:'Life Stories'}
def table(name):
    part=text[text.index('static const '+name):];part=part[:part.index('\n};')]
    return {n:[int(x,16) for x in row.split(',')] for n,row in re.findall(r'\[S2_EDITION_(BASE|CS|PS|LS)\] = \{ ([^}]+) \}',part)}
bind,ends=table('cancel_binding'),table('release_binding')
assert set(bind)==set(ends)=={'BASE','CS','PS','LS'}

# 1. The addresses. The Escape handler: allocate and construct the message, take the tool twice, hand it over. The manager's loop.
CALL=lambda target,at:b'\xE8'+struct.pack('<I',(target-at-5)&0xffffffff)
class Image:
    def __init__(self,name):
        path=root/'original'/name;assert path.is_file(),f'{path} is needed for the addresses'
        self.d=d=path.read_bytes();pe=struct.unpack_from('<I',d,60)[0];self.base=struct.unpack_from('<I',d,pe+52)[0]
        f=pe+24+struct.unpack_from('<H',d,pe+20)[0]
        self.s=[struct.unpack_from('<IIII',d,f+40*i+8) for i in range(struct.unpack_from('<H',d,pe+6)[0])]
    def at(self,va,n):
        for _,a,size,p in self.s:
            if a<=va-self.base<a+size:return self.d[p+va-self.base-a:][:n]
        raise AssertionError(hex(va))
    def word(self,va):return struct.unpack('<I',self.at(va,4))[0]
#         program       allocate   tool       hand over  loop       the register with the message there
SITES={'CS':('SimsCS.exe',0x53B682,0x53B776,0x53B7A1,0x60A71B,b'\x56'),
       'PS':('SimsPS.exe',0x52DA35,0x52DB22,0x52DB49,0x5F62A2,b'\x56'),
       'LS':('SimsLS.exe',0x519FB8,0x51A0B9,0x51A0E0,0x5CA2E4,b'\x53')}
for name,(program,alloc,tool,over,loop,register) in SITES.items():
    x=Image(program);table,manager,allocate,construct,take,hand=bind[name]
    assert x.at(alloc,7)==b'\x6A\x2C'+CALL(allocate,alloc+2),name+' allocate'
    assert x.at(alloc+21,5)==CALL(construct,alloc+21),name+' construct'
    for place in(tool,over):assert x.at(place,12)==CALL(manager,place)+bytes.fromhex('8b108bc8ff5214'),name+' manager and its current tool'
    assert x.at(over+12,10)==b'\x8B\x10\x6A\x00'+register+bytes.fromhex('8bc8ff5228'),name+' the tool takes (message, 0)'
    assert x.at(x.word(table+0x14),4)==bytes.fromhex('8b4120c3'),name+' current tool of the manager'
    code=x.at(loop,45);push=code.index(b'\xFF\x75')
    assert code[:4]==bytes.fromhex('8b338d7d') and code[5:12]==bytes.fromhex('a5a5a58bcba5e8') and code[11:16]==CALL(take,loop+11),name+' next event'
    event=code[4];assert code[19:22]==bytes([0x8D,0x45,(event+8)&255]) and code[23:29]==bytes([0xFF,0x75,event,0xFF,0x75,event+4]),name+' (keys, kind, place)'
    assert code[29:34]==CALL(hand,loop+29),name+' hand out'
    assert any(x.word(p)==0x8CA297E2 for p in range(alloc,over-3)),name+' the command'
# Legacy: the sender of the command in A061xxxx, the manager's update and its loop. The port sees the manager start.
x=Image('Sims2EP9.exe');table_,manager,allocate,construct,take,hand=bind['BASE'];assert manager==take==0
assert x.at(0xA061CF47,5)==bytes.fromhex('8b11ff5214') and x.at(x.word(table_+0x14),4)==bytes.fromhex('8b4120c3'),'Legacy current tool of the manager'
assert x.at(0xA061CF53,7)==b'\x6A\x2C'+CALL(allocate,0xA061CF55),'Legacy allocate'
assert x.at(0xA061CF68,5)==CALL(construct,0xA061CF68),'Legacy construct'
assert x.at(0xA061CF7E,7)==bytes.fromhex('8b068bceff5004') and x.at(0xA061CF89,5)==b'\x68'+struct.pack('<I',0x8CA297E2) and x.at(0xA061CF92,3)==bytes.fromhex('ff5014'),'Legacy the command'
assert x.at(0xA061CF98,7)==bytes.fromhex('53568b01ff5028') and x.at(0xA061CFA7,7)==bytes.fromhex('8b068bceff5008'),'Legacy the tool takes (message, 0)'
update=x.word(table_+0x28);assert x.at(update+0x0F,3)==x.at(update+0x17,3)==bytes.fromhex('8d4ff8'),'Legacy the object 8 bytes before'
mouse,commands=0xA076C179,0xA076C117
assert x.at(update+0x12,5)==CALL(mouse,update+0x12) and x.at(update+0x1A,5)==CALL(commands,update+0x1A),'Legacy the mouse events go before the commands'
assert x.at(mouse,0x3B)==bytes.fromhex('83ec10538bd98b4b4c85c9744c5556578d6b488b43448d7c24108b5500488b734023c28b34868d41ff8bcda5a5a5a589434c85c074038d42018901'),'Legacy ring'
assert x.at(mouse+0x3B,15)==bytes.fromhex('8d44241850ff7424148bcbff74241c')and x.at(mouse+0x4A,5)==CALL(hand,mouse+0x4A),'Legacy (keys, kind, place)'
assert re.search(r'sub_A076C5EB_lifted\(\);\s*if \(g_eax & 0xFF\) \{ tool_handler = self;',read('sims2_touch.c')) and x.word(table_+0x0C)==0xA076C5EB and x.word(table_+0x10)==0xA076CABE,'Legacy the manager starts and ends'
print('addresses of Legacy,',', '.join(SITES),'PASS')

# The release the drag tools share: clear the mark, over the ground?, the tool's own release with the place there. The
# stairs call it themselves. The wall's own release looks at "good drag"; the hook resets that where its "Cancel" does not.
def target(x,at):
    assert x.at(at,1)==b'\xE8',hex(at);return (at+5+struct.unpack('<i',x.at(at+1,4))[0])&0xffffffff
WALL=0xA9E3B32B
#      the wall tool's table, "Cancel" there, "good drag"
WALLS={'BASE':(0xA0DE9CB8,0xC8,0x11C),'CS':(0x11A3FA0,0xC0,0xDC),'PS':(0x112DFF0,0xC0,0xDC),'LS':(0x1083D28,0xC0,0xDC)}
for name,(release,stairs,mark,ground,place,slot,wall,good) in ends.items():
    x=Image({'BASE':'Sims2EP9.exe'}.get(name) or SITES[name][0])
    assert x.at(release,7)==bytes.fromhex('56ff7424088bf1'),name+' shared release'
    assert x.at(target(x,release+7),7)==bytes([0xC6,0x41,mark,0,0xC2,4,0]),name+' clears the mark first'
    code=x.at(release+12,24)
    assert re.fullmatch(re.escape(bytes([0x80,0x7E,ground,0,0x74,0x0E,0x8B]))+b'[\x06\x16]\x8D[\x4E\x46]'+re.escape(bytes([place]))+b'[\x50\x51]\x8B\xCE\xFF[\x90\x92]'+re.escape(struct.pack('<I',slot)+b'\x5E\xC2\x04\x00'),code,re.S),name+' over the ground, the place, the own release'
    assert release in [target(x,p) for p in range(stairs+10,stairs+32) if x.at(p,1)==b'\xE8'],name+' the stairs call the shared release'
    its,cancel,byte=WALLS[name];kind=x.at(x.word(its+0x3C),6);assert kind==b'\xB8'+struct.pack('<I',WALL)+b'\xC3',name+' the table is the wall tool\'s'
    assert x.at(x.word(its+slot),64).count(bytes([0x80,0xBB])+struct.pack('<I',byte)+b'\0')==1,name+' good drag'
    body=x.at(x.word(its+cancel),0x60);body=body[:re.search(rb'\x5E\xE9',body).end()]
    resets=b'\xC6\x86'+struct.pack('<I',byte)+b'\0' in body
    assert (wall,good)==((0,0) if resets else (its,byte)),name+' the wall\'s "Cancel" '+('resets' if resets else 'does not reset')+' "good drag"'
print('the shared release in',', '.join(ends),'PASS')
# SetActive(false) dispatches deactivation but omits capture release in every original.
for ed,(active,ungrab,slot) in enumerate(((0xA078DC46,0xA078DB5C,0xB0),(0x5DC40F,0x5DC7F0,0xA8),
                                        (0x5C9F2C,0x5CA35E,0xA8),(0x5A3DDC,0x5A421E,0xA8))):
    key=('BASE','CS','PS','LS')[ed]
    image=Image(('Sims2EP9.exe','SimsCS.exe','SimsPS.exe','SimsLS.exe')[ed])
    assert image.at(active,5)==bytes.fromhex('807c240400')
    body=image.at(active,28)
    assert bytes.fromhex('ff90')+struct.pack('<I',0xC4 if ed==0 else 0xBC) in body
    assert image.at(ungrab+3,4) in (bytes.fromhex('807d1000'),bytes.fromhex('807f1000'))
    assert image.word(WALLS[key][0]+slot)==ends[key][0]
    deactivate=image.word(WALLS[key][0]+(0xC4 if ed==0 else 0xBC))
    assert image.at(deactivate,4)==bytes.fromhex('568bf1e8')
    common=target(image,deactivate+3)
    assert bytes((0xC6,0x46,ends[key][3],0)) in image.at(common,24),key+' deactivation clears over-ground before any stale Up'
print('original deactivation/capture/release-slot witnesses: PASS')
for ed,(mouse,commands) in enumerate(((0xA076C179,0xA076C117),(0x60A6FF,0x60A74C),(0x5F628C,0x5F62D0),(0x5CA2CE,0x5CA312))):
    key=('BASE','CS','PS','LS')[ed];image=Image(('Sims2EP9.exe','SimsCS.exe','SimsPS.exe','SimsLS.exe')[ed])
    update=image.word(bind[key][0]+0x28);body=image.at(update,64)
    calls=[]
    for i in range(len(body)-4):
        if body[i]==0xE8:
            dst=(update+i+5+struct.unpack_from('<i',body,i+1)[0])&0xffffffff
            if dst in (mouse,commands):calls.append(dst)
    assert calls==[mouse,commands],key+' input drains before per-frame tool tick'
print('original owner-only mouse/command queue order in all four: PASS')

# 2. The drag of a model tool with the production code, for every edition.
source=(root/'tools/fixtures/tool_cancel.c').read_text(encoding='utf-8').replace('/* PRODUCTION */',production)
flags=['/clang:--target=x86_64-pc-windows-msvc','/clang:-Wno-unused-function']
for edition,name in NAMES.items():
    key=('BASE','CS','PS','LS')[edition];manager=bind[key][0]
    audio_probe.compile_probe('tool-cancel-%d'%edition,source,{},compiler_override=audio_probe.CLANG,extra_flags=flags+[f'/DTEST_ED={edition}',f'/DTABLE={manager}u',f'/DWALL={ends[key][6]}u'])

# 3. The key code in input.c.
source,header=read('input.c'),read('input.h')
define=lambda name:re.search(r'#define '+name+r' \S+',header)[0]
keys='''#include <assert.h>
#include <stdint.h>
#include <stdio.h>
'''+'\n'.join(map(define,('VOID_KEY_DRAW_PAIR','VOID_KEY_CANCEL_TOOL','VOID_TOOL_CANCEL_COOKIE','VOID_TOUCH_QUERY_MESSAGE')))+'''
typedef int pthread_mutex_t; static pthread_mutex_t input_lock;
static void pthread_mutex_lock(pthread_mutex_t *p) { assert(!*p); *p = 1; }
static void pthread_mutex_unlock(pthread_mutex_t *p) { assert(*p); *p = 0; }
static uint8_t vk_down[256], vk_toggle[256], dik_down[256], dik_latched[256];
static int key_ring; static void ring_push(int *ring, uint32_t dik, uint32_t data) { (void)ring; (void)dik; (void)data; }
static uint32_t void_vk_to_dik(uint32_t vk) { return vk == 0x1B ? 1 : 0; }
static int drawing_start=-1, pending_count, pending_cancel;
typedef struct {uint32_t msg,wparam,lparam,warp_hwnd;} pending_t;
static pending_t pending[8];
static struct { uint32_t msg, wparam; } sent[8]; static int count;
static void pend(uint32_t msg, uint32_t wparam, uint32_t lparam) { (void)lparam; assert(input_lock && count < 8); sent[count].msg = msg; sent[count++].wparam = wparam; }
'''+function(source,'void void_input_key(')+'''
int main(void)
{
    for(int i=0;i<4;i++){
        pending_count=0;void_input_key(VOID_KEY_DRAW_PAIR,1);
        pending[0].msg=0x201;pending[1].msg=i==1?0x204:0x202;pending_count=i==2?3:2;
        if(i==3)drawing_start=-1; /* drained and replaced */
        void_input_key(VOID_KEY_DRAW_PAIR,0);
        assert(!count && pending_count==(i==0?0:i==2?3:2));
    }
    void_input_key(VOID_KEY_CANCEL_TOOL, 1);
    assert(count == 1 && sent[0].msg == VOID_TOUCH_QUERY_MESSAGE && sent[0].wparam == VOID_TOOL_CANCEL_COOKIE && !vk_down[0x1B]);
    void_input_key(VOID_KEY_CANCEL_TOOL, 0);
    assert(count == 1 && !vk_down[0x1B]);
    count = 0; void_input_key(0x1B, 1); void_input_key(0x1B, 0); /* the player's own key */
    assert(count == 2 && sent[0].msg == 0x100 && sent[1].msg == 0x101 && sent[0].wparam == 0x1B && sent[1].wparam == 0x1B);
    puts("a marker in the input order, Escape stays a key: PASS"); return 0;
}
'''
audio_probe.compile_probe('tool-cancel-key',keys,{},compiler_override=audio_probe.CLANG,extra_flags=flags)

# 4. The way there: the two native entries let the code through, the marker calls the command, Escape is only the fallback.
code=int(re.search(r'VOID_KEY_CANCEL_TOOL (0x[0-9A-Fa-f]+)u',header)[1],16)
for name in('android_main.c','stories_controls.c'):assert re.search(r'\|\| ?\w+(\[0\])? ?== ?VOID_KEY_CANCEL_TOOL\) ?void_input_key',read(name)),name
user=read('user32.c');marker=user[user.index('static uint32_t dispatch_message('):]
marker=marker[marker.index('VOID_TOOL_CANCEL_COOKIE'):];marker=marker[:marker.index('return 0;')]
assert marker.index('if (!s2_tool_cancel())')<marker.index('0x0100u, 0x1Bu')<marker.index('0x0101u, 0x1Bu'),'dispatch_message'
take=user[user.index('static int queue_take('):user.index('static int queue_read(')]
assert re.search(r's2_cs_drag_defer\(\)[^;]*VOID_TOOL_CANCEL_COOKIE[^;]*continue;',take),'in Castaway the command overtakes the mouse events behind a queued drag'

for name in('main.c','petstories_main.c','lifestories_main.c'):
    lines=[l.strip() for l in read(name).splitlines()];hook='extern void s2_tool_release_init(void); s2_tool_release_init();'
    assert lines.count(hook)==1 and lines.index(hook)<lines.index('void_machine_enter();'),name+' does not install the release hook'

for name in('petstories_platform.c','lifestories_platform.c'):assert 'uint32_t s2_touch_tool_handler(void) { return 0; }' in read(name),name+' does not link'
# 5. The touch layer: every end of a drag uses the command. Back, the town of Legacy and its Cancel button (no drag runs then) send the real key.
layer=(root/'android/app/src/org/sims2/port/TouchLayer.java').read_text(encoding='utf-8')
assert int(re.search(r'int CANCEL=(0x[0-9A-Fa-f]+);',layer)[1],16)==code
def method(signature):
    start=layer.index(signature);line=layer[layer.rindex('\n',0,start)+1:start];indent=line[:len(line)-len(line.lstrip())]
    rest=layer[start:];first=rest[:rest.index('\n')]
    return first if first.rstrip().endswith('}') else rest[:rest.index('\n'+indent+'}')]
assert 'controllerKey(castaway?CANCEL:ESC)' in method('void cancelObjectPreview()')
assert 0<method('void back()').find('if(toolDrags()){releaseAll();return;}')<method('void back()').find('if(GameInput.mouseHeld()){')<method('void back()').index('controllerKey(ESC)'),'Back during a drag sends its own key as well'
assert 'toolPress(' in method('private void startCapture(') and 'toolPress(' in method('boolean capturesWorld()'),'a drag from the panel under a build tool is not cancelled'
for signature in('void cancelWorldCapture()','void clear(boolean send,boolean escape)'):
    body=method(signature);assert 'CANCEL' in body and not re.search(r'\bESC\b',body),signature
assert 'controllerKey(ESC)' in method('void back()')
print('tool cancel: PASS')
