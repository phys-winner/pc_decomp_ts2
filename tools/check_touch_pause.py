"""Run the production touch picker/target expansion against the measured pause failures."""
from pathlib import Path
from audio_probe import compile_probe
from check_virtual_query import function

PRELUDE = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <math.h>
#include <stdio.h>
static uint32_t memory[16384];
#define MEM32(p) memory[(p)/4]
#define GPTR(p) ((unsigned char*)memory+(uint32_t)(p))
enum { S2_TOUCH_MODAL=1,S2_TOUCH_OPTIONS=2,S2_TOUCH_LOT_INFO=32 };
static uint32_t scene_window=0x1800;
static unsigned ui_target_logs, fixture_context=128, fixture_epoch=1;
static double fixture_factor=1;
static int paused;
static int void_vm_readable(uint32_t p,size_t n){return p>0&&(uint64_t)p+n<sizeof memory;}
static void void_log(const char *s,...){(void)s;}
static unsigned s2_touch_context(void){return fixture_context;}
static unsigned s2_touch_layout_epoch(void){return fixture_epoch;}
static uint32_t s2_touch_owner_manager(void){return 0x800;}
static double s2_ui_factor(void){return fixture_factor;}
static void void_input_screen_size(int *w,int *h){*w=(int)(2400*fixture_factor);*h=(int)(1080*fixture_factor);}
static uint32_t touch_open_pie(uint32_t manager,uint32_t root){(void)manager;(void)root;return 0;}
static const char *touch_type(uint32_t w){return MEM32(w)==0xA0E53EECu?".?AVcGZWinBtn@@":"";}
static unsigned touch_widget(uint32_t w){(void)w;return 0;}
static uint32_t touch_pie_owner(uint32_t w){(void)w;return 0;}
static int touch_pie_item(uint32_t w,uint32_t p){(void)w;(void)p;return 0;}
static uint32_t touch_pie_label(uint32_t w){(void)w;return 0;}
static const uint32_t *touch_vertical_set(uint32_t w,uint32_t *p){(void)w;(void)p;return NULL;}
static uint32_t touch_vertical_band(uint32_t r,int x,int y){(void)r;(void)x;(void)y;return 0;}
static int contains(uint32_t w,int x,int y){
 return x>=(int)MEM32(w+0x24)&&x<(int)MEM32(w+0x2C)&&y>=(int)MEM32(w+0x28)&&y<(int)MEM32(w+0x30);
}
/* Boundary model: the observed ignore-mouse HUD bitmap covers Pause but not speed 1.
 * The original mouse router sees the native Pause button beneath that bitmap. */
static uint32_t s2_ui_pick(uint32_t root,int x,int y){
 assert(root==0x1000);x=(int)(x/fixture_factor);y=(int)(y/fixture_factor);
 if(contains(0x2800,x,y))return 0x2800; /* queue artwork */
 if(contains(0x2000,x,y))return 0x2000; /* HUD bitmap */
 for(uint32_t w=0x2400;w<=0x2600;w+=0x100)if(contains(w,x,y))return w;
 if(paused&&contains(0x2700,x,y))return 0x2700;
 if(contains(0x2900,x,y))return 0x2900; /* ordinary button */
 return scene_window;
}
static uint32_t s2_ui_mouse_pick(uint32_t root,int x,int y){
 if(contains(0x2400,(int)(x/fixture_factor),(int)(y/fixture_factor)))return 0x2400;
 return s2_ui_pick(root,x,y);
}
/* Original guest picking stays at the existing fixture boundary. */
static uint32_t touch_guest_pick(uint32_t root,int x,int y,unsigned slot,int logical){
 (void)logical;return slot==0xC0?s2_ui_mouse_pick(root,x,y):s2_ui_pick(root,x,y);
}
'''
CHECK = r'''
static void window(uint32_t w,uint32_t id,int l,int t,int r,int b,int button){
 MEM32(w)=button?0xA0E53EECu:0xA0E541A8u;MEM32(w+4)=0x800;MEM32(w+0x10)=id;
 MEM32(w+0x58)=0x1000;MEM32(w+0xE8)=3;
 MEM32(w+0x24)=l;MEM32(w+0x28)=t;MEM32(w+0x2C)=r;MEM32(w+0x30)=b;
}
static void reset(void){
 memset(memory,0,sizeof memory);paused=0;
 window(0x1000,0,0,0,2400,1080,0);MEM32(0x1000)=0x9000;MEM32(0x1058)=0;
 MEM32(0x844)=0x1000;
 window(0x1800,0,0,0,2400,1080,0);
 window(0x2000,0,3,879,189,1078,0);MEM32(0x20E8)=0x002EC107u;
 window(0x2400,0x27D7258Fu,175,1051,195,1071,1);
 window(0x2500,0x57E01CC1u,197,1051,217,1071,1);
 window(0x2600,0x37E01CC3u,222,1051,242,1071,1);
 window(0x2700,0x6C364770u,0,0,36,36,1);MEM32(0x27E8)=0;
 window(0x2800,3,55,15,95,55,0);MEM32(0x28E8)=0x004FC147u;
 window(0x2900,0x1234,400,400,420,420,1);
 uint32_t children[]={0x1800,0x2000,0x2400,0x2500,0x2600,0x2700,0x2800,0x2900};
 MEM32(0x1054)=0x4000;MEM32(0x4000)=0x4100;MEM32(0x4100)=0x4200;
 for(unsigned i=0;i<sizeof children/sizeof children[0];++i){
  uint32_t node=0x4200+16*i;MEM32(node)=i==7?0x4100:node+16;MEM32(node+8)=children[i];
 }
}
static uint32_t tap(int *x,int *y){
 uint32_t hit=touch_input_pick(0x1000,*x,*y);
 uint32_t target=touch_ui_target(0x1000,hit,x,y,132);
 return target?target:hit;
}
int main(void){
 for(int scale=1;scale<=3;scale+=2){
  fixture_factor=scale;reset();
  int x=185*scale,y=1061*scale;
  assert(tap(&x,&y)==0x2400&&x==185*scale&&y==1061*scale);
  /* Repeat, including the paused state: a tap resolves to the same button once. */
  paused=1;MEM32(0x27E8)=3;x=185*scale;y=1061*scale;
  assert(tap(&x,&y)==0x2400&&x==185*scale&&y==1061*scale);
  x=75*scale;y=35*scale;
  assert(tap(&x,&y)==0x2800&&x==75*scale&&y==35*scale);
  x=60*scale;y=80*scale;
  assert(tap(&x,&y)==scene_window&&x==60*scale&&y==80*scale);
  x=100*scale;y=650*scale;
  assert(tap(&x,&y)==scene_window&&x==100*scale&&y==650*scale);
  x=18*scale;y=18*scale;
  assert(tap(&x,&y)==0x2700&&x==18*scale&&y==18*scale);
  x=207*scale;y=1061*scale;
  assert(tap(&x,&y)==0x2500&&x==207*scale&&y==1061*scale);
  /* A miss near the time strip must not become a speed selection. */
  x=250*scale;y=1040*scale;
  assert(tap(&x,&y)==scene_window&&x==250*scale&&y==1040*scale);
  /* Ordinary small buttons retain the existing expansion behavior. */
  x=425*scale;y=410*scale;
  assert(tap(&x,&y)==0x2900&&x==410*scale&&y==410*scale);
 }
 puts("PASS touch pause: overlay-covered Pause stays at 185,1061; paused queue stays at 75,35; HUD/ground cannot snap to time controls; direct pause/speed and ordinary target expansion preserved (UI 100/300)");
 return 0;
}
'''

if __name__ == '__main__':
    source=Path(__file__).resolve().parents[1].joinpath('android/host/sims2_touch.c').read_text(encoding='utf-8')
    actual='\n'.join(function(source,name) for name in (
        'static int touch_ui_button(', 'static int touch_overlay_widget(', 'static uint32_t touch_pick_under_overlay(', 'static uint32_t touch_input_pick(', 'static uint32_t touch_ui_target('))
    root=Path(__file__).resolve().parents[1]
    ui=(root/'android/host/ui_targets.h').read_text(encoding='utf-8')+'\n'+(root/'android/host/ui_targets.c').read_text(encoding='utf-8')
    ui='\n'.join(line for line in ui.splitlines() if not line.startswith('#include "'))
    helpers=source[source.index('struct touch_ui_scope {'):source.index('static uint32_t touch_ui_target(')]
    compile_probe('touch-pause',PRELUDE+ui+'static int touch_ui_button(uint32_t);\n'+helpers+actual+CHECK,{})
