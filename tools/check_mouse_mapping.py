"""Run actual Android cursor mapping C as ARM64, without JNI/device access.

Window/input/picker boundaries are stubs. All production mapping bodies run;
the lroundf boundary uses ARM64's matching finite ties-away instruction.
"""
import hashlib
import io
import json
from pathlib import Path
import subprocess

from build_android import CLANG, COMMON, ROOT
from check_virtual_query import function
from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM
from unicorn import arm64_const as A


def main():
    source = (ROOT / 'android/host/android_main.c').read_text(encoding='utf-8')
    signatures = ('static int view_to_game(',
                  'static void view_open(',
                  'JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeTouchPanCas(',
                  'JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeTouchCamera(',
                  'static float pan_shift(',
                  'JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeTouchPan(',
                  'static void pointer_place(',
                  'JNIEXPORT void JNICALL Java_org_sims2_port_GameActivity_nativeMouseButton(',
                  'JNIEXPORT jint JNICALL Java_org_sims2_port_GameActivity_nativeTouchHitKind(',
                  'JNIEXPORT jfloatArray JNICALL Java_org_sims2_port_GameActivity_nativeTouchUiPick(',
                  'JNIEXPORT jlong JNICALL Java_org_sims2_port_GameActivity_nativeTouchGameSize(',
                  'JNIEXPORT jlong JNICALL Java_org_sims2_port_GameActivity_nativeTouchCursor(',
                  'JNIEXPORT void JNICALL Java_org_sims2_port_GameActivity_nativeMouseMove(',
                  'JNIEXPORT void JNICALL Java_org_sims2_port_GameActivity_nativeMouseWarp(')
    bodies = '\n'.join(function(source, signature) for signature in signatures)
    bodies = '#include "view_map.h"\n' + function((ROOT / 'android/render/s2r_present.c').read_text(encoding='utf-8'), 'void s2r_fit(') + bodies
    prelude = r'''
void *memset(void *d,int c,__SIZE_TYPE__ n);void *memcpy(void *d,const void *s,__SIZE_TYPE__ n);
#define JNI_FALSE 0
#define JNI_TRUE 1
#include <stdint.h>
#include "sims2_settings.h"
#define JNIEXPORT
#define JNICALL
#define isfinite(x) __builtin_isfinite(x)
typedef int jint,jboolean;
typedef float jfloat;
typedef int64_t jlong;
typedef void *jclass,*jobject;
typedef float *jfloatArray;
typedef const struct jni_table *JNIEnv;
struct jni_table {jfloatArray (*NewFloatArray)(JNIEnv *,int);void (*SetFloatArrayRegion)(JNIEnv *,jfloatArray,int,int,const jfloat *);};
#define abs(x) __builtin_abs(x)
static float fminf(float a,float b){return a<b?a:b;}
static float fmaxf(float a,float b){return a>b?a:b;}
static long lroundf(float v){long r;__asm__("fcvtas %x0, %s1":"=r"(r):"w"(v));return r;}
static int screen_w,screen_h,surface_w,surface_h,cursor_x,cursor_y,window_lock;
static unsigned context=S2_TOUCH_BUILD,picks,moves,warps;
static int picked_x,picked_y,mock_area=2;
static void *window=(void *)1;
static void pthread_mutex_lock(int *p){}
static void pthread_mutex_unlock(int *p){}
static void void_input_screen_size(int *w,int *h){*w=screen_w;*h=screen_h;}
static void void_input_cursor(uint32_t *x,uint32_t *y){*x=cursor_x;*y=cursor_y;}
static int ANativeWindow_getWidth(void *p){return surface_w;}
static int ANativeWindow_getHeight(void *p){return surface_h;}
static void clamp(void){
 if(cursor_x<0)cursor_x=0;if(cursor_x>=screen_w)cursor_x=screen_w-1;
 if(cursor_y<0)cursor_y=0;if(cursor_y>=screen_h)cursor_y=screen_h-1;
}
static void void_input_mouse_move(int dx,int dy){++moves;cursor_x+=dx;cursor_y+=dy;clamp();}
static void void_input_mouse_warp(int x,int y){++warps;cursor_x=x;cursor_y=y;clamp();}
void s2_touch_camera_pointer_intent(void){}
unsigned s2_touch_context(void){return context;}
int s2_touch_pick(int x,int y){++picks;picked_x=x;picked_y=y;return mock_area;}
/* The pick knows Back by a side of one or two game pixels (touch_drawer_query); its button is at drawer_x, drawer_y. */
static int ui_x,ui_y,ui_side,ui_picks,castaway,drawer_x,drawer_y;
int s2_is_castaway(void){return castaway;}
unsigned s2_touch_layout_epoch(void){return 1;}
int s2_touch_ui_pick(int x,int y,int side,uint64_t *point){
 ++ui_picks;ui_x=x;ui_y=y;ui_side=side;if(side<=0)return 0;
 if(side<=2){*point=(uint64_t)(uint32_t)drawer_y<<32|(uint32_t)drawer_x;return 1|131072;}
 return 2;
}
/* A pan or a stick, as the engine receives it, and the buttons of the mouse. */
static float panned[4],turned[2],cas_panned;static int pans,presses,lifts;
int s2_touch_pan(float x,float y,float xx,float yy){if(!(x>=0 && x<=1 && y>=0 && y<=1 && xx>=0 && xx<=1 && yy>=0 && yy<=1))return 0;
 ++pans;panned[0]=x;panned[1]=y;panned[2]=xx;panned[3]=yy;return 1;}
int s2_touch_camera(float x,float y,float turn,float zoom,float pitch){turned[0]=x;turned[1]=y;return turn==.25f && zoom==.5f && pitch==.125f;}
int s2_touch_ui_command(unsigned kind,uint32_t value){memcpy(&cas_panned,&value,4);return kind==S2_UI_CAS_PAN && cas_panned>=-1 && cas_panned<=1;}
static void void_input_mouse_button(int b,int down){if(down)++presses;else ++lifts;}
static int floor_clicks;void s2_touch_floor_click(int b,int down){(void)b;(void)down;++floor_clicks;}
void *memset(void *d,int c,__SIZE_TYPE__ n){volatile char *p=d;while(n--)*p++=(char)c;return d;}
void *memcpy(void *d,const void *s,__SIZE_TYPE__ n){volatile char *p=d;const char *q=s;while(n--)*p++=*q++;return d;}
static float ui_result[3];
static jfloatArray new_floats(JNIEnv *env,int n){return ui_result;}
static void set_floats(JNIEnv *env,jfloatArray a,int at,int n,const jfloat *v){for(int i=0;i<n;++i)a[at+i]=v[i];}
static unsigned query_prectx_logs;
static void void_log(const char *format,...){(void)format;++query_prectx_logs;}
'''
    checks = r'''
uint32_t checks,roundtrips,geometries;
#define CHECK(x) do{++checks;if(!(x))return __LINE__;}while(0)
static void setup(int w,int h,int sw,int sh){screen_w=w;screen_h=h;surface_w=sw;surface_h=sh;window=(void *)1;context=S2_TOUCH_BUILD;cursor_x=w/2;cursor_y=h/2;}
static int roundtrip(int x,int y){
 cursor_x=x;cursor_y=y;
 uint64_t p=(uint64_t)Java_org_sims2_port_GameActivity_nativeTouchCursor(NULL,NULL);
 Java_org_sims2_port_GameActivity_nativeMouseMove(NULL,NULL,(float)(uint32_t)p/1000000.f,(float)(uint32_t)(p>>32)/1000000.f,0);
 ++roundtrips;return cursor_x==x && cursor_y==y;
}
static float normalized_x(float x){float s=fminf((float)surface_w/screen_w,(float)surface_h/screen_h);return(x*s+(surface_w-screen_w*s)*.5f)/surface_w;}
static float normalized_y(float y){float s=fminf((float)surface_w/screen_w,(float)surface_h/screen_h);return(y*s+(surface_h-screen_h*s)*.5f)/surface_h;}
static void ui_pick(float x,float y,float diameter){
 struct jni_table table;table.NewFloatArray=new_floats;table.SetFloatArrayRegion=set_floats;JNIEnv env=&table;
 ui_side=ui_x=ui_y=-1;Java_org_sims2_port_GameActivity_nativeTouchUiPick(&env,NULL,x,y,diameter);
}
static float distance(float a,float b){return a>b?a-b:b-a;}
/* TouchLayer.back asks with the point .5,.5 and 1.5 view pixels. In split screen that corner is in a bar. */
static uint32_t back_cases(void){
 static const int sizes[][4]={{1300,600,1118,1080},{1300,600,2340,1080},{1300,600,1080,2340},{1300,600,2340,1000},{2340,1080,1118,1080},{2340,1080,1118,516}};
 for(castaway=0;castaway<2;++castaway)for(unsigned i=0;i<sizeof sizes/sizeof sizes[0];++i){
  int w=sizes[i][0],h=sizes[i][1];float sw=sizes[i][2],sh=sizes[i][3];setup(w,h,sizes[i][2],sizes[i][3]);
  drawer_x=w-30;drawer_y=h-20;ui_pick(.5f/sw,.5f/sh,1.5f/sw);
  CHECK((int)ui_result[0]==(1|131072));CHECK(ui_x>=0 && ui_x<=2 && ui_y>=0 && ui_y<=2);
  CHECK(distance(ui_result[1],normalized_x(drawer_x))*sw<1 && distance(ui_result[2],normalized_y(drawer_y))*sh<1);
  int before=ui_picks;                                   /* a finger is no Back, and in a bar it asks nothing */
  ui_pick(.5f,.5f,48.f/sw);CHECK((int)ui_result[0]==2 && ui_side>2 && ui_picks==before+1);
  if(normalized_y(0)>.01f || normalized_x(0)>.01f){ui_pick(.5f/sw,.5f/sh,48.f/sw);CHECK(!ui_result[0] && ui_picks==before+1);}
  context=S2_TOUCH_LOADING;before=ui_picks;if(!castaway){ui_pick(.5f/sw,.5f/sh,1.5f/sw);CHECK((int)ui_result[0]==1 && ui_picks==before);}
 }
 castaway=0;setup(1300,600,1118,1080);
 int before=ui_picks;ui_pick(__builtin_nanf(""),.5f,1.5f/1118);CHECK(!ui_result[0] && ui_picks==before);
 surface_w=0;ui_pick(.5f,.5f,1.5f/1118);CHECK(!ui_result[0] && ui_picks==before);
 return 0;
}
#define PRESS(down) Java_org_sims2_port_GameActivity_nativeMouseButton(NULL,NULL,0,down)
#define POINT(x,y) Java_org_sims2_port_GameActivity_nativeMouseMove(NULL,NULL,x,y,0)
#define PAN(a,b,c,d) Java_org_sims2_port_GameActivity_nativeTouchPan(NULL,NULL,a,b,c,d)
/* Castaway's floor buttons hear every press that reaches the game, never one beside the picture; the other editions none. */
static uint32_t floor_cases(void){
 setup(1300,600,1118,1080);
 for(castaway=0;castaway<2;++castaway){
  floor_clicks=0;POINT(.5f,.5f);PRESS(1);PRESS(0);CHECK(floor_clicks==2*castaway);
  POINT(.5f,.02f);PRESS(1);PRESS(0);CHECK(floor_clicks==2*castaway);
 }
 castaway=0;return 0;
}
/* Split screen: distances count from the picture, a press beside it does not arrive. */
static uint32_t bar_cases(void){
 static const int sizes[][4]={{1300,600,1118,1080},{1300,600,2340,1000},{1300,600,1080,2340},{2340,1080,1118,1080},{800,600,2340,1080}};
 for(unsigned i=0;i<sizeof sizes/sizeof sizes[0];++i){
  int w=sizes[i][0],h=sizes[i][1];setup(w,h,sizes[i][2],sizes[i][3]);
  float bx=normalized_x(0)>.01f?.001f:.5f,by=normalized_y(0)>.01f?.001f:.5f;
  CHECK(PAN(normalized_x(w*.4f),normalized_y(h*.4f),normalized_x(w*.5f),normalized_y(h*.6f)));
  CHECK(distance(panned[2]-panned[0],.1f)<.001f && distance(panned[3]-panned[1],.2f)<.001f);
  /* From the picture into the bar, along the bar and back: every step has its full distance. */
  float step=.02f,sx=step*surface_w/(w*fminf((float)surface_w/w,(float)surface_h/h)),sy=step*surface_h/(h*fminf((float)surface_w/w,(float)surface_h/h));
  for(int side=0;side<2;++side){
   float x=side?1-bx:bx,y=side?1-by:by,d=side?-step:step;int before=pans;
   CHECK(PAN(x,y,x+d,y+d) && pans==before+1);
   CHECK(distance(panned[2]-panned[0],side?-sx:sx)<.001f && distance(panned[3]-panned[1],side?-sy:sy)<.001f);
   CHECK(PAN(x+d,y+d,x,y) && distance(panned[3]-panned[1],side?sy:-sy)<.001f);
  }
  CHECK(!PAN(-.1f,.5f,.2f,.5f) && !PAN(.5f,.5f,.5f,1.1f) && !PAN(__builtin_nanf(""),.5f,.5f,.5f));
  CHECK(Java_org_sims2_port_GameActivity_nativeTouchCamera(NULL,NULL,step,step,.25f,.5f,.125f));
  CHECK(distance(turned[0],sx)<.0001f && distance(turned[1],sy)<.0001f);
  CHECK(Java_org_sims2_port_GameActivity_nativeTouchPanCas(NULL,NULL,step) && distance(cas_panned,sy)<.0001f);
  CHECK(Java_org_sims2_port_GameActivity_nativeTouchPanCas(NULL,NULL,1) && cas_panned==1);
  /* Every pixel at the border of the picture still takes a press, a bar none. */
  for(int n=0;n<4;++n){int down=presses;POINT(normalized_x(n&1?w-1:0),normalized_y(n&2?h-1:0));PRESS(1);CHECK(presses==down+1);PRESS(0);}
  for(int side=0;side<2;++side){
   float x=side?1-bx:bx,y=side?1-by:by;int down=presses,up=lifts;
   POINT(x,y);CHECK(cursor_x>=0 && cursor_x<w && cursor_y>=0 && cursor_y<h);PRESS(1);PRESS(0);CHECK(presses==down && lifts==up);
   Java_org_sims2_port_GameActivity_nativeMouseWarp(NULL,NULL,x,y);PRESS(1);PRESS(0);CHECK(presses==down && lifts==up);
   POINT(.5f,.5f);PRESS(1);POINT(x,y);PRESS(0);CHECK(presses==down+1 && lifts==up+1);
   POINT(x,y);PRESS(1);POINT(.5f,.5f);PRESS(0);CHECK(presses==down+1 && lifts==up+1);
   POINT(x,y);Java_org_sims2_port_GameActivity_nativeMouseMove(NULL,NULL,3,3,1);PRESS(1);PRESS(0);CHECK(presses==down+2 && lifts==up+2);
  }
 }
 /* The picture fills the window: the bits of every distance arrive untouched and the edge takes a press. */
 static const int full[][4]={{1300,600,2340,1080},{2340,1080,1118,516},{1300,600,1300,602}};
 for(unsigned i=0;i<3;++i){
  setup(full[i][0],full[i][1],full[i][2],full[i][3]);
  for(int n=0;n<1000;++n){float a=n/999.f,b=(n*7%1000)/999.f;
   CHECK(PAN(a,b,b,a) && panned[0]==a && panned[1]==b && panned[2]==b && panned[3]==a);
   CHECK(Java_org_sims2_port_GameActivity_nativeTouchCamera(NULL,NULL,a,b,.25f,.5f,.125f) && turned[0]==a && turned[1]==b);
   CHECK(Java_org_sims2_port_GameActivity_nativeTouchPanCas(NULL,NULL,a) && cas_panned==a);}
  for(int n=0;n<4;++n){int down=presses;POINT(n&1?1.f:0.f,n&2?1.f:0.f);PRESS(1);PRESS(0);CHECK(presses==down+1);}
 }
 return 0;
}
uint32_t selftest(void){
 {uint32_t line=bar_cases();if(line)return line;}
 {uint32_t line=floor_cases();if(line)return line;}
 uint32_t failed=back_cases();if(failed)return failed;
 static const int sizes[][4]={{1212,540,2424,1080},{1600,900,2424,1080},{800,600,2424,1080},{2424,1080,2424,1080},{4096,2160,2424,1080},{1080,2424,1080,2424},{1,1,2424,1080}};
 for(unsigned i=0;i<sizeof sizes/sizeof sizes[0];++i){
  int w=sizes[i][0],h=sizes[i][1];setup(w,h,sizes[i][2],sizes[i][3]);++geometries;
  CHECK((uint64_t)Java_org_sims2_port_GameActivity_nativeTouchGameSize(NULL,NULL)==((uint64_t)(uint32_t)h<<32|(uint32_t)w));
  for(int x=0;x<w;++x)CHECK(roundtrip(x,h/2));
  for(int y=0;y<h;++y)CHECK(roundtrip(w/2,y));
  CHECK(roundtrip(0,0));CHECK(roundtrip(w-1,h-1));CHECK(roundtrip(0,h-1));CHECK(roundtrip(w-1,0));
  unsigned before=picks;
  CHECK(Java_org_sims2_port_GameActivity_nativeTouchHitKind(NULL,NULL,normalized_x(w-.125f),normalized_y(h-.125f))==2);
  CHECK(picks==before+1 && picked_x==w-1 && picked_y==h-1);
  before=picks;
  CHECK(Java_org_sims2_port_GameActivity_nativeTouchHitKind(NULL,NULL,normalized_x(-.25f),normalized_y(h/2))==1);
  CHECK(Java_org_sims2_port_GameActivity_nativeTouchHitKind(NULL,NULL,normalized_x(w+.25f),normalized_y(h/2))==1);
  CHECK(Java_org_sims2_port_GameActivity_nativeTouchHitKind(NULL,NULL,normalized_x(w/2),normalized_y(-.25f))==1);
  CHECK(Java_org_sims2_port_GameActivity_nativeTouchHitKind(NULL,NULL,normalized_x(w/2),normalized_y(h+.25f))==1);
  CHECK(picks==before);
  Java_org_sims2_port_GameActivity_nativeMouseMove(NULL,NULL,-10,-10,0);CHECK(cursor_x==0 && cursor_y==0);
  Java_org_sims2_port_GameActivity_nativeMouseWarp(NULL,NULL,10,10);CHECK(cursor_x==w-1 && cursor_y==h-1);
  // Game-originated warp remains the new authoritative starting position.
  cursor_x=0;cursor_y=h-1;CHECK(roundtrip(0,h-1));
 }
 setup(1212,540,2424,1080);
 unsigned before=picks;
 CHECK(Java_org_sims2_port_GameActivity_nativeTouchHitKind(NULL,NULL,1,.5f)==1);
 CHECK(Java_org_sims2_port_GameActivity_nativeTouchHitKind(NULL,NULL,.5f,1)==1 && picks==before);
 float nan=__builtin_nanf(""),inf=__builtin_inff();
 for(unsigned i=0;i<4;++i){
  float x=i==0?nan:i==1?inf:i==2?-inf:.5f,y=i==3?nan:.5f;
  unsigned oldmoves=moves,oldwarps=warps;int gx=2,gy=2;
  CHECK(!view_to_game(x,y,&gx,&gy) && gx==-1 && gy==-1);
  CHECK(Java_org_sims2_port_GameActivity_nativeTouchHitKind(NULL,NULL,x,y)==1 && picks==before);
  Java_org_sims2_port_GameActivity_nativeMouseMove(NULL,NULL,x,y,0);
  Java_org_sims2_port_GameActivity_nativeMouseMove(NULL,NULL,x,y,1);
  Java_org_sims2_port_GameActivity_nativeMouseWarp(NULL,NULL,x,y);
  CHECK(moves==oldmoves && warps==oldwarps);
 }
 for(unsigned i=0;i<4;++i){
  setup(1212,540,2424,1080);if(i==0)screen_w=0;if(i==1)screen_h=-1;if(i==2)surface_w=0;if(i==3)surface_h=-1;
  int gx=2,gy=2;CHECK(!view_to_game(.5f,.5f,&gx,&gy) && gx==-1 && gy==-1);
  CHECK(Java_org_sims2_port_GameActivity_nativeTouchCursor(NULL,NULL)==0);
  CHECK(Java_org_sims2_port_GameActivity_nativeTouchHitKind(NULL,NULL,.5f,.5f)==1);
  if(i<2)CHECK(Java_org_sims2_port_GameActivity_nativeTouchGameSize(NULL,NULL)==0);
 }
 setup(1212,540,0,0);window=NULL;CHECK(roundtrip(190,416));
 context=0;mock_area=1;unsigned oldpicks=picks;
 CHECK(Java_org_sims2_port_GameActivity_nativeTouchHitKind(NULL,NULL,.5f,.5f)==1 && picks==oldpicks+1);
 mock_area=0;CHECK(Java_org_sims2_port_GameActivity_nativeTouchHitKind(NULL,NULL,.5f,.5f)==0);
 context=S2_TOUCH_OPTIONS;mock_area=17;CHECK(Java_org_sims2_port_GameActivity_nativeTouchHitKind(NULL,NULL,.5f,.5f)==17);
 context=S2_TOUCH_LOADING;oldpicks=picks;CHECK(Java_org_sims2_port_GameActivity_nativeTouchHitKind(NULL,NULL,.5f,.5f)==1 && picks==oldpicks);
 return 0;
}
'''
    output = ROOT / 'build/test/cas-slider-diagnostics/mapping'
    output.mkdir(parents=True, exist_ok=True)
    cfile, binary = output / 'check.c', output / 'check.elf'
    cfile.write_text(prelude + bodies + checks, encoding='utf-8')
    subprocess.run([str(CLANG), *COMMON, '-O2', '-mno-outline-atomics', '-fno-builtin', '-fno-stack-protector', '-nostdlib',
                    '-Iandroid/host', '-Wl,--gc-sections,-e,selftest', str(cfile), '-o', str(binary)], check=True, cwd=ROOT)
    elf = ELFFile(io.BytesIO(binary.read_bytes()))
    symbols = {s.name: s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    base, stack, stop = 0x10000000, 0x50000000, 0x60000000
    uc.mem_map(base, 0x1000000)
    uc.mem_map(stack, 0x10000)
    uc.mem_map(stop, 0x1000)
    for segment in elf.iter_segments():
        if segment['p_type'] == 'PT_LOAD':
            uc.mem_write(base + segment['p_vaddr'], segment.data())
    relocations = elf.get_section_by_name('.rela.dyn')
    if relocations:
        for r in relocations.iter_relocations():
            assert r['r_info_type'] == 1027
            uc.mem_write(base + r['r_offset'], (base + r['r_addend']).to_bytes(8, 'little'))
    uc.reg_write(A.UC_ARM64_REG_SP, stack + 0xF000)
    uc.reg_write(A.UC_ARM64_REG_LR, stop)
    uc.emu_start(base + symbols['selftest'], stop, count=100000000)
    line = uc.reg_read(A.UC_ARM64_REG_X0)
    assert uc.reg_read(A.UC_ARM64_REG_PC) == stop, 'ARM64 instruction budget exhausted'
    assert line == 0, f'actual-C assertion failed at generated check.c:{line}'
    counts = {name: int.from_bytes(uc.mem_read(base + symbols[name], 4), 'little') for name in ('checks', 'roundtrips', 'geometries')}
    result = dict(status='PASS', **counts, actual_C_functions_sha256=hashlib.sha256(bodies.encode()).hexdigest(),
                  scope='Actual production JNI C bodies, NDK ARM64 under Unicorn; window/input/picker/finite-lroundf boundary stubs; no device operations.')
    (output / 'results.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
