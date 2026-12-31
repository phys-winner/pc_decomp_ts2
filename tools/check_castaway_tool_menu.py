"""Castaway wheel: original visible toolbar, exact context/epoch/generation and hit."""
from pathlib import Path
import audio_probe
from check_virtual_query import function

root=Path(__file__).resolve().parents[1]
text=(root/'android/host/sims2_touch.c').read_text(encoding='utf-8')
source=r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
/* Guest window addresses use integer zero, not a host void pointer. */
#undef NULL
#define NULL 0
enum {S2_TOUCH_BUY=8,S2_TOUCH_BUILD=16,ROOT=0x100,PANEL=0x300,BUTTON=0x500};
static uint32_t mem[2048];
#define MEM32(a) mem[(a)/4]
static struct { int action; unsigned context,epoch; uint64_t size,generation; } cs_tools_request;
static struct { uint32_t modal; } cs_touch;
static unsigned context=S2_TOUCH_BUILD,epoch=7;
static uint64_t generation=9;
static unsigned sent,occluded;
static double factor=2.5;
static double s2_ui_factor(void){return factor;}
static void s2_pie_center(uint32_t w,double f,int *x,int *y){assert(w==BUTTON);*x=(int)(20*f);*y=(int)(30*f);}
static void void_input_screen_size(int *w,int *h){*w=800;*h=600;}
static uint64_t void_input_generation(void){return generation;}
static unsigned s2_touch_cs_lot_context(void){return context;}
static unsigned s2_touch_layout_epoch(void){return epoch;}
static int void_vm_readable(uint32_t a,unsigned n){return a&&a+n<=sizeof mem;}
static int cs_owned_window(uint32_t a,uint32_t manager){return manager==1&&(a==ROOT||a==PANEL||a==BUTTON);}
static int cs_pick_ready(uint32_t manager,uint32_t root){return manager==1&&root==ROOT;}
static int cs_button_hit(uint32_t w,uint32_t m,uint32_t r,uint32_t modal){return w==BUTTON&&m==1&&r==ROOT&&!modal&&(MEM32(w+0xD8)&3)==3;}
static int cs_window_rect(uint32_t w,int *l,int *t,int *r,int *b){assert(w==BUTTON);*l=10;*t=20;*r=30;*b=40;return 1;}
static uint32_t touch_guest_pick(uint32_t root,int x,int y,int slot,int zero){assert(root==ROOT&&slot==0xC0&&!zero);return occluded||(int)(x/factor)!=20||(int)(y/factor)!=30?PANEL:BUTTON;}
static int void_input_point_if_generation(int x,int y,int wheel,uint64_t gen){assert(x==(int)(20*factor)&&y==(int)(30*factor)&&!wheel);if(gen!=generation)return 0;++sent;return 1;}
static void cs_push_children(uint32_t w,uint32_t *s,unsigned *n,unsigned cap){assert(cap>=*n+1);if(w==ROOT)s[(*n)++]=PANEL;else if(w==PANEL)s[(*n)++]=BUTTON;}
static void void_log(const char *fmt,...){(void)fmt;}
'''+function(text,'static int cs_tool_menu_apply(uint32_t manager, uint32_t root)\n{')+r'''
static void setup(unsigned mode,unsigned action,uint32_t id){
 memset(mem,0,sizeof mem);context=mode;epoch=7;generation=9;sent=occluded=cs_touch.modal=0;
 MEM32(ROOT+0xD8)=MEM32(PANEL+0xD8)=MEM32(BUTTON+0xD8)=3;
 MEM32(PANEL+0x58)=ROOT;MEM32(BUTTON+0x58)=PANEL;
 MEM32(PANEL+0x10)=mode==S2_TOUCH_BUILD?0x17D986A3u:0x37D986A2u;MEM32(BUTTON+0x10)=id;
 cs_tools_request.action=action;cs_tools_request.context=mode;cs_tools_request.epoch=7;
 cs_tools_request.size=(UINT64_C(600)<<32)|800;cs_tools_request.generation=9;
}
int main(void){
 static const uint32_t ids[2][9]={{0xCC607031u,0xCC607032u,0xCC607030u,0xAEu,0xCC607035u,0,0xCC607036u,0xCC607033u,0xCC607034u},{0xA5,0xA4,0xAB,0xAE,0xAA,0,0xA3,0xA1,0xA2}};
 for(unsigned build=0;build<2;build++)for(unsigned action=0;action<9;action++){
  setup(build?S2_TOUCH_BUILD:S2_TOUCH_BUY,action,ids[build][action]);
  assert(cs_tool_menu_apply(1,ROOT)==(action!=5)&&sent==(action!=5));
 }
 setup(S2_TOUCH_BUILD,0,0xA5);generation++;assert(!cs_tool_menu_apply(1,ROOT));generation--;
 epoch++;assert(!cs_tool_menu_apply(1,ROOT));epoch--;
 context=S2_TOUCH_BUY;assert(!cs_tool_menu_apply(1,ROOT));context=S2_TOUCH_BUILD;
 cs_touch.modal=1;assert(!cs_tool_menu_apply(1,ROOT));cs_touch.modal=0;
 occluded=1;assert(!cs_tool_menu_apply(1,ROOT));occluded=0;
 MEM32(BUTTON+0xD8)=1;assert(!cs_tool_menu_apply(1,ROOT));MEM32(BUTTON+0xD8)=3;
 MEM32(PANEL+0xD8)=0;assert(!cs_tool_menu_apply(1,ROOT));MEM32(PANEL+0xD8)=3;
 MEM32(BUTTON+0x58)=ROOT;assert(!cs_tool_menu_apply(1,ROOT));
 assert(!sent);puts("Castaway wheel: eight original controls in Buy/Build, stale/hidden/modal/covered guards: PASS");return 0;
}
'''
audio_probe.compile_probe('castaway-tool-menu',source,{},compiler_override=audio_probe.CLANG,
                         extra_flags=['/clang:--target=x86_64-pc-windows-msvc'])
java=(root/'android/app/src/org/sims2/port/GameActivity.java').read_text(encoding='utf-8')
assert 'action->!isCastaway()||action!=ToolWheel.ANGLE_45' in java
assert '!inputOverlayOpen()&&!isCastaway()&&GamePreferences.showGameTools()' not in java
assert 'if (s2_is_castaway()) return cs_tool_menu_queue(action, context, size, epoch);' in text
