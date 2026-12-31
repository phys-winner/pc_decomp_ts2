"""The black first frames of the 3D window stay behind the loading picture.
1. The four original executables: the paint is in the window's table, counts itself, clears
   while the game asks for it, and posts "scene ready" at count 3.
2. The real scene_start.c and the present code of d3d9_device.c on a fake window: which frames are kept
   back, and that only an independent copy can survive a lost surface or a pause."""
from pathlib import Path
import re, struct, subprocess, tempfile
import capstone
import zig_build
def function(source, signature):
    start = source.index(signature)
    return source[start:source.index("\n}\n", start) + 3]
root = Path(__file__).resolve().parents[1]
host = root / 'android/host'
device = (host / 'd3d9_device.c').read_text(encoding='utf-8')
assert (host / 'scene_start.c').is_file(), 'only Castaway knows the first frames: Legacy, Pet Stories and Life Stories show them black'
text = (host / 'scene_start.c').read_text(encoding='utf-8')
bindings = {e: [int(x, 16) for x in v] for e, *v in re.findall(
    r'\[S2_EDITION_(BASE|CS|PS|LS)\] = \{ 0x([0-9A-F]+), 0x([0-9A-F]+), 0x([0-9A-F]+), 0x([0-9A-F]+) \}', text)}
assert set(bindings) == {'BASE', 'CS', 'PS', 'LS'}
decoder = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
for name, exe in (('BASE', 'Sims2EP9'), ('CS', 'SimsCS'), ('PS', 'SimsPS'), ('LS', 'SimsLS')):
    table, slot, paint, count = bindings[name]
    data = (root / f'original/{exe}.exe').read_bytes()
    pe, = struct.unpack_from('<I', data, 60)
    first = pe + 24 + struct.unpack_from('<H', data, pe + 20)[0]
    base, = struct.unpack_from('<I', data, pe + 52)
    sections = [struct.unpack_from('<III', data, first + 40 * i + 12) for i in range(struct.unpack_from('<H', data, pe + 6)[0])]
    def offset(va):
        return next(p + va - base - a for a, size, p in sections if a <= va - base < a + size)
    assert struct.unpack_from('<I', data, offset(table + slot))[0] == paint, name + ': not the paint slot'
    todo, seen = [paint], {}
    while todo:
        at = todo.pop()
        for i in decoder.disasm(data[offset(at):offset(at) + 4000], at):
            if i.address in seen: break
            seen[i.address] = f'{i.mnemonic} {i.op_str}'
            if i.mnemonic.startswith('j') and i.op_str.startswith('0x'): todo.append(int(i.op_str, 16))
            if i.mnemonic in ('jmp', 'ret'): break
    code = [seen[a] for a in sorted(seen)]
    field = f'dword ptr [ebx + {count:#x}]'
    assert code.count(f'inc {field}') == 1, name + ': the paint does not count itself'
    assert f'cmp {field}, 3' in code and 'push 0x2ef0d374' in code, name + ': no "scene ready" at count 3'
    colors = [int(a[5:], 16) for a, b in zip(code, code[1:]) if re.fullmatch('push 0x[0-9a-f]{7,8}', a) and b == 'push 1']
    assert len(colors) == 1, name + ': one clear with a colour'
    print(f'PASS {name}: paint {paint:08X} counts at +{count:X}, one clear, scene ready at 3')

for name in ('main.c', 'petstories_main.c', 'lifestories_main.c'):
    code = re.sub(r'/\*.*?\*/|//[^\n]*', '', (host / name).read_text(encoding='utf-8'), flags=re.S).replace('void s2_scene_start_init(void);', '')
    assert code.count('s2_scene_start_init();') == 1, name + ': the hook is not installed'
    assert code.index('void_modules_init(') < code.index('s2_scene_start_init();') < code.index('void_machine_enter();'), name + ': wrong place'

settings = (host / 'sims2_settings.c').read_text(encoding='utf-8')
allowed = function(settings, 'int s2_ui_scene_hold_allowed(void)')
assert allowed.index('S2_TOUCH_MODAL') < allowed.index('if (!s2_is_castaway()) return 1;'), 'Legacy: a dialog must end the hold'
stories = function((host / 'stories_controls.c').read_text(encoding='utf-8'), 'int s2_controls_scene_hold(void)')
assert '!observed.modal_scope' in stories and 'S2_TOUCH_MODAL' in stories, 'Stories: a dialog must end the hold'
for name in ('petstories_platform.c', 'lifestories_platform.c'):
    assert 'return s2_controls_scene_hold();' in (host / name).read_text(encoding='utf-8'), name

start = device.index('static struct {\n    d3d_device *device;\n    uint64_t deadline')
production = device[start:device.index('} scene_start;', start) + 15] + ''.join(function(device, s) for s in (
    'static void run_loading_replay(', 'static int scene_start_covers(', 'static int scene_start_picture(', 'static void scene_start_clear(', 'static int defer_scene_start_present('))
clear = function(device, 'COM_METHOD(dev, Clear, 7)')
clear = clear[clear.index('    if ((a->flags & 1u) && d->rt[0] == d->backbuffer) {'):clear.index('    d3d_rt_commit();')]
pictures = re.findall(r'if \((?:prim_count && )?scene_start_picture\(([^;]*?)\)\) scene_start\.content = 1;', device)
assert sorted(pictures) == sorted(['d, dst', 'DEV, s', 'd, d->rt[0]']), 'draws, blits and fills count as pictures, each with its target'
source = r'''
#include <assert.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef void (*void_fn)(void);
static uint32_t mem[1<<20],g_ecx;
#define MEM32(a) mem[((uint32_t)(a)&0x3FFFFFu)/4]
enum {S2_EDITION_BASE,S2_EDITION_CS,S2_EDITION_PS,S2_EDITION_LS};
typedef struct {unsigned id;} edition_t;static edition_t edition;
static edition_t *s2_edition(void){return &edition;}
static int void_vm_readable(uint32_t p,uint32_t n){return p&&n;}
static void void_log(const char *t,...){(void)t;}
static uint32_t dispatch_va;static void_fn dispatch_fn;
static void_fn void_dispatch_find(uint32_t va){return va==dispatch_va?dispatch_fn:0;}
static void void_dispatch_add(uint32_t va,void_fn f){assert(va==dispatch_va);dispatch_fn=f;}
''' + '\n'.join(l for l in text.splitlines() if not l.startswith('#include')) + r'''
typedef struct {uint32_t width,height;} surface;typedef surface d3d_surface;
typedef struct {surface *backbuffer,*rt[4];struct {uint32_t viewport[4];} st;} d3d_device;
static uint64_t now=1;static int allowed=1,ui,paused;
static uint64_t void_monotonic_ns(void){return now;}

static int s2_ui_scene_hold_allowed(void){return allowed;}
static int s2_ui_drawing(void){return ui;}
static int s2_is_castaway(void){return edition.id==S2_EDITION_CS;}
static uint64_t void_audio_pause_state(void){return (uint64_t)paused;}
static void d3d_rt_sync_state(d3d_device *d){(void)d;}
static void d3d_rt_flush(void){}
static void d3d_rt_call(void (*fn)(void*),const void *arg,uint32_t size){assert(!size);fn(NULL);}
#define VOID_ANDROID_APP
#define pthread_mutex_t int
#define PTHREAD_MUTEX_INITIALIZER 0
#define pthread_mutex_lock(p) assert(!(*(p))++)
#define pthread_mutex_unlock(p) assert(--(*(p))==0)
static uint32_t serial;
static int window_up,replays,swap_ok,cross,refs;
static void *void_android_window_current(uint32_t *s,int block){*s=serial;if(!window_up)return NULL;++refs;return &serial;}
static void ANativeWindow_release(void *w){assert(w==&serial&&refs>0);--refs;}
static int s2r_on(void){return 1;}
static int released,*s2r_dev=&released;
static void s2r_ui_release(int *dev){assert(dev==s2r_dev);++*dev;}
static int s2r_keep_loading(int loading){assert(!loading);return 0;}
static int s2r_replay_loading(void);
''' + device[device.index('typedef struct { uint64_t pause;'):device.index('/* A black clear of the whole')] + r'''
static int s2r_replay_loading(void){
 assert(!scene_present_lock&&window_up&&!(paused&1));++replays;
 if(cross==1)++serial;
 if(cross==2)paused+=2;
 if(cross==3)scene_present_reset();
 return swap_ok;
}
static int s2_ui_scene_clear_rect(uint32_t *r){(void)r;return 0;}
static double factor=1;static double s2_ui_factor(void){return factor;}
''' + production + r'''
static surface back={1300,600},other={64,64};
static d3d_device dev={&back,{&back},{{0,0,1300,600}}};
typedef struct {uint32_t flags,color;float ui_scale;uint32_t rects[4];} clear_args;
static void game_clear(uint32_t count,uint32_t w,uint32_t h,uint32_t color){
 d3d_device *d=&dev;clear_args args={1,color,1.0f,{0,0,w,h}},*a=&args;
#define a_rects rects
 struct {uint32_t flags,color;float ui_scale;} *unused=0;(void)unused;
''' + clear.replace('(a + 1)', '(a->rects)') + r'''
}
static void draw(void){if(scene_start_picture(&dev,dev.rt[0]))scene_start.content=1;}
static void draw_texture(void){dev.rt[0]=&other;draw();dev.rt[0]=&back;}
static uint32_t count_at,window=0x20000,black_left,color=0xFF000000u,rect_w=1300;static int late_draw;
/* the original paint: the scene, then the clear while black frames are left. With black frames left no scene from
 * count 3 on; there Legacy draws into a texture after the clear, and the viewport is the interface's (seen on phones) */
static void interface_viewport(void){dev.st.viewport[2]=(uint32_t)((uint32_t)(1300/factor)*factor);dev.st.viewport[3]=(uint32_t)((uint32_t)(600/factor)*factor);}
static void paint(void){
 if(factor>1){if(MEM32(window+count_at)<3){dev.st.viewport[2]=1300;dev.st.viewport[3]=600;}else interface_viewport();}
 uint32_t n=MEM32(window+count_at);if(!black_left||n<3)draw();if(black_left){game_clear(edition.id==S2_EDITION_BASE?0:1,rect_w,600,color);--black_left;if(n>=3)draw_texture();if(late_draw)draw();}
 ++MEM32(window+count_at);
}
/* one frame of the game: the scene, the interface, Present. 1: kept back */
static int frame(void){g_ecx=window;dispatch_fn();ui=1;draw();ui=0;
 int held=defer_scene_start_present(&dev);if(!held)scene_start.skipped=0;now+=900000000ull;return held;}
static void lot(uint32_t frames){MEM32(window+count_at)=0;black_left=frames;memset(&scene_start,0,sizeof scene_start);
 window_up=swap_ok=allowed=1;replays=cross=paused=late_draw=0;
 int prev=released;scene_present_reset();assert(released==prev+1);scene_present.device=&dev;scene_present.ready=1;scene_present.surface=scene_surface_current();
 color=0xFF000000u;rect_w=1300;factor=1;dev.st.viewport[2]=1300;dev.st.viewport[3]=600;}
int main(void){
 for(unsigned e=0;e<4;++e){
  const scene_binding *b=scene_bindings+e;edition.id=e;scene_current=0;scene_original=0;count_at=b->count;
  memset(mem,0,sizeof mem);dispatch_va=b->paint;dispatch_fn=paint;
  s2_scene_start_init();assert(!scene_current&&dispatch_fn==paint);   /* a foreign table: the original stays */
  MEM32(b->table+b->slot)=b->paint;MEM32(window)=b->table;s2_scene_start_init();s2_scene_start_init();
  assert(scene_current==b&&dispatch_fn!=paint&&scene_original==paint);
  lot(4);for(int i=0;i<4;++i)assert(frame());assert(!frame()&&!frame());               /* a lot */
  lot(4);factor=1300.0/1024;for(int i=0;i<4;++i)assert(frame());assert(dev.st.viewport[3]==599);assert(!frame()); /* 1024x472 units */
  lot(4);dev.st.viewport[3]=599;assert(!frame());                                      /* no scale: a part of the screen */
  lot(4);factor=2.7;for(int i=0;i<4;++i)assert(frame());assert(dev.st.viewport[2]==1298); /* 481x222 units */
  lot(4);factor=2;MEM32(window+count_at)=3;dev.st.viewport[3]=597;scene_window=window; /* more than one unit is missing */
  game_clear(e?1:0,1300,600,color);assert(!scene_start.candidate&&scene_start.content);scene_window=0;
  lot(1);assert(frame());assert(!frame());                                             /* the town */
  black_left=3;MEM32(window+count_at)=4;for(int i=0;i<3;++i)assert(!frame());          /* a black screen later */
  lot(9);for(int i=0;i<4;++i)assert(frame());for(int i=0;i<5;++i)assert(!frame());     /* a longer one: four frames */
  lot(4);assert(frame());allowed=0;assert(!frame());                                   /* a dialog */
  lot(4);scene_present.ready=0;assert(!frame());                                                  /* nothing on the screen to keep */
  lot(4);paused=1;assert(!frame());
  lot(4);++serial;assert(!frame());                       /* an old window alone is never reusable */
  lot(4);scene_present.saved=1;assert(frame()&&!replays);
  paused=3;window_up=0;++serial;assert(frame()&&!replays&&!scene_present.ready);
  paused=4;d3d_replay_loading();assert(!replays);
  ++serial;window_up=1;swap_ok=0;d3d_replay_loading();assert(replays==1&&!scene_present.ready);
  swap_ok=1;assert(frame()&&replays==2&&scene_present.ready);
  assert(frame()&&replays==2);assert(!frame());            /* real world goes through */
  for(int n=1;n<=3;++n){
   lot(4);scene_present.saved=1;cross=n;++serial;d3d_replay_loading();
   assert(!scene_present.ready&&replays==1&&!refs);      /* TERM, pause epoch or Reset inside swap */
   cross=0;d3d_replay_loading();assert(replays==(n==3?1:2));
   if(n==3)assert(!frame());
  }
  lot(4);scene_present.saved=1;scene_present.device=NULL;assert(!frame());
  lot(4);scene_present.saved=1;paused=3;allowed=0;assert(!frame());
  lot(4);scene_present.saved=1;paused=3;assert(frame());now+=60000000000ull;assert(!frame());
  lot(4);assert(frame());now+=15000000000ull;assert(frame());now+=45000000000ull;assert(!frame());                         /* the time limit */
  lot(4);late_draw=1;assert(!frame());                                                 /* a picture over the clear */
  lot(4);for(int i=0;i<3;++i)assert(frame());late_draw=1;assert(!frame());             /* also over the last one */
  lot(4);color=0xFF202020u;assert(!frame());
  lot(4);if(e){rect_w=700;assert(!frame());}else{dev.st.viewport[2]=700;assert(!frame());} /* a part of the screen */
  lot(4);MEM32(window)=1;assert(!frame());MEM32(window)=b->table;                      /* another window */
  lot(4);dev.rt[0]=&other;assert(!frame());dev.rt[0]=&back;
  lot(4);game_clear(0,0,0,0xFF000000u);assert(!defer_scene_start_present(&dev));       /* not the 3D window */
 }
 puts("PASS first frames: 4 editions, lot and town kept back; dialog, later black, pause without copy, time limit, partial clear shown; saved loading survives Home; failed/crossed swaps and resets checked");
 return 0;}
'''
with tempfile.TemporaryDirectory() as folder:
    c, exe = Path(folder) / 'start.c', Path(folder) / 'start.exe'
    c.write_text(source, encoding='utf-8')
    zig_build.run(['zig', 'cc', '-O1', '-w', '-fno-sanitize=undefined', str(c), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
