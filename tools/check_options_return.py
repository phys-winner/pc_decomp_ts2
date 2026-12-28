"""Castaway keeps the mode behind Options; the Stories keep the screen of the start. Host execution of the production code."""
from pathlib import Path
import sys
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'tools'))
import audio_probe
from check_virtual_query import function
host=root/'android/host'
menu=(host/'sims2_cs_menu.c').read_text(encoding='utf-8')
state=menu[menu.index('struct cs_options_origin {'):menu.index('unsigned s2_cs_tracked_mode(')]
commit=function(menu,'void s2_cs_controls_mode_changed(')
screens=[]
for name in('petstories','lifestories'):
    text=(host/f'{name}_platform.c').read_text(encoding='utf-8')
    if 'static int screen_w,screen_h;' in text:part=text[text.index('static int screen_w,screen_h;'):text.index('#else',text.index('static int screen_w,screen_h;'))]
    else:part='void s2_stories_screen_start(void){}\n'+next(line for line in text.splitlines() if line.startswith('void s2_physical_size('))+'\n' # the size follows the window
    for word in('screen_w','screen_h','s2_stories_screen_start','s2_physical_size'):part=part.replace(word,name+'_'+word)
    screens.append(part)
features=(host/'stories_features.c').read_text(encoding='utf-8')
start=features.find('s2_stories_screen_start();')
assert start<features.index('s2_game_resolution(&w,&h);void_input_set_screen_size(w,h);'),'the screen must be known before the first canvas'
source=r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#define __thread
enum {S2_TOUCH_LIVE=128,S2_TOUCH_BUY=256,S2_TOUCH_BUILD=512,OWNER=0x1000};
static uint32_t memory[0x800],global=OWNER;
#define MEM32(a) (*((a)==0x014440ECu?&global:&memory[(a)/4]))
static int void_vm_readable(uint32_t a,uint32_t n){return a==0x014440ECu||(a>=0x1000&&a+n<=0x2000);}
static void void_log(const char *f,...){(void)f;}
static int native_w,native_h;
static void petstories_native_size(int *w,int *h){*w=native_w;*h=native_h;}
static void lifestories_native_size(int *w,int *h){*w=native_w;*h=native_h;}
/* PRODUCTION */
int main(void){
 static const struct {unsigned mode,kept;} modes[]={{2,S2_TOUCH_LIVE},{3,S2_TOUCH_BUY},{4,S2_TOUCH_BUILD},{11,S2_TOUCH_LIVE},{8,0}};
 MEM32(OWNER)=0x011ACC80u;MEM32(OWNER+0x6C)=0x9000;
 for(unsigned n=0;n<5;++n){
  s2_cs_controls_mode_changed(OWNER,2,modes[n].mode);assert(!options_origin.context);
  s2_cs_controls_mode_changed(OWNER,modes[n].mode,6);assert(options_origin.context==modes[n].kept);
 }
 for(unsigned n=0;n<2;++n){
  void (*size)(int*,int*)=n?lifestories_s2_physical_size:petstories_s2_physical_size;int w,h;
  native_w=1080;native_h=2340;size(&w,&h);assert(w==1080&&h==2340); /* before the start: the window */
  if(n)lifestories_s2_stories_screen_start();else petstories_s2_stories_screen_start();
  static const int windows[][2]={{1080,2340},{2340,1080},{1118,1080},{1080,1118}};
  for(unsigned i=0;i<4;++i){native_w=windows[i][0];native_h=windows[i][1];size(&w,&h);assert(w==2340&&h==1080);}
 }
 puts("PASS Castaway: Options over Live, Buy, Build and the rewards panel; Stories: one screen size in split screen");return 0;
}
'''.replace('/* PRODUCTION */',state+commit+'\n'+'\n'.join(screens))
audio_probe.ROOT=root/'build/gen114/parityport/out/host-fixtures'
audio_probe.compile_probe('options-return',source,{},compiler_override=audio_probe.CLANG,
    extra_flags=['/clang:--target=x86_64-pc-windows-msvc','/clang:-Wno-unused-function'])
