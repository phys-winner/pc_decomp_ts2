/* Runs the layout tick of the adaptive interface with a fake catalogue panel (tools/check_panel_fit.py puts the production code in). */
#include <assert.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#ifdef NDEBUG
#error "the asserts are the test"
#endif
static uint8_t memory[0x4000];
#define BASE 0x1000u
#define MEM8(a) (*(uint8_t *)at((a),1))
#define MEM32(a) (*(uint32_t *)at((a),4))
static void *at(uint32_t a,uint32_t n){assert(a>=BASE&&a-BASE+n<=sizeof memory);return memory+(a-BASE);}
static int void_vm_readable(uint32_t a,uint32_t n){return a>=BASE&&a-BASE<=sizeof memory&&n<=sizeof memory-(a-BASE);}
static uint32_t g_ecx;
typedef struct {uint32_t r;} void_regs;
static void void_regs_save(void_regs *s){s->r=g_ecx;}
static void void_regs_load(const void_regs *s){g_ecx=s->r;}
static void void_log(const char *f,...){(void)f;}
typedef void (*void_fn)(void);
typedef void_fn adaptive_fn;
enum {MANAGER=0x1100,ROOT=0x1300,HUD=0x1400,WINDOW=0x1500,PANEL=0x1600,FACE_VT=0x1700,PANEL_VT=0x1800,LAYOUT=0x7777};
/* The dispatch table: only the free-width method can be hooked. */
static uint32_t width_va;static void free_width(void);static void_fn width_now=free_width;
static void nothing(void){}
static void_fn void_dispatch_find(uint32_t a){return a==width_va?width_now:a==LAYOUT?nothing:0;}
static void void_dispatch_add(uint32_t a,void_fn f){assert(a==width_va);width_now=f;}
static int content=1100,free_px;static unsigned layouts,window_at,resize_at;
/* As in the originals: free width = root width - left + 24, asked through the panel's table; the panel is as wide as its contents at most. */
static void free_width(void){assert(g_ecx==PANEL);free_px=(int)MEM32(ROOT+0x2C)-(int)MEM32(WINDOW+0x24)+24;}
static void game_layout(void)
{
    ++layouts;free_px=9999;
    if(MEM8(PANEL+resize_at)&1){g_ecx=PANEL;width_now();}
    MEM32(WINDOW+0x2C)=MEM32(WINDOW+0x24)+(uint32_t)(content<free_px-55?content:free_px-55);
}
static uint32_t void_call_guest_this(uint32_t f,uint32_t self,int n,const uint32_t *a)
{
    (void)a;assert(f==LAYOUT&&self==PANEL+8&&n==0);game_layout();return 0;
}
#ifdef STORIES
static uint64_t clock_ns=1;
static uint64_t void_monotonic_ns(void){return clock_ns+=UINT64_C(1000000000);}
static int adaptive_on=1,hud_last=1;static double adaptive_factor;
static void s2_game_resolution(int *w,int *h){*w=1300;*h=600;}
static void void_input_screen_size(int *w,int *h){*w=1300;*h=600;}
static void s2_physical_size(int *w,int *h){*w=2340;*h=1080;}
static double s2_stories_scale_value(void){return 3;}
static double s2_stories_compact(int w,int h,int pw,int ph,double s,int *lw,int *lh){(void)w;(void)h;(void)pw;(void)ph;(void)s;*lw=1024;*lh=472;return 1.2695;}
static int adaptive_apply(uint32_t root,double f,int w,int h)
{
    int moved=adaptive_factor!=f;adaptive_factor=f;MEM32(root+0x2C)=(uint32_t)w;MEM32(root+0x30)=(uint32_t)h;return moved;
}
static void adaptive_keep_children(uint32_t r,int w,int h){(void)r;(void)w;(void)h;}
static struct {const char *edition;} names __attribute__((unused))={"Test"};
#define binding() (&names)
#else
static int reserved,busy;
static int s2_touch_cs_layout_begin(uint32_t m,uint32_t r){assert(m==MANAGER&&r==ROOT&&!reserved);if(busy)return 0;reserved=1;return 1;}
static void s2_touch_cs_layout_end(void){assert(reserved);reserved=0;}
#endif
/* PRODUCTION */
static void tick(int play)
{
#ifdef STORIES
    s2_stories_fit_tick(ROOT,play);s2_stories_fit_tick(ROOT,play);
#else
    MEM32(ROOT+0x2C)=play?1024:1300;MEM32(ROOT+0x30)=play?472:600;
#ifdef FIXED
    cs_fit_panels(MANAGER,ROOT);cs_fit_panels(MANAGER,ROOT);assert(!reserved);
#endif
#endif
}
static void window(uint32_t w,uint32_t parent,int l,int t,int r,int b)
{
    MEM32(w+4)=MANAGER;MEM32(w+0x58)=parent;MEM32(w+0x24)=(uint32_t)l;MEM32(w+0x28)=(uint32_t)t;MEM32(w+0x2C)=(uint32_t)r;MEM32(w+0x30)=(uint32_t)b;
}
static int right(void){return (int)MEM32(WINDOW+0x2C);}
static void start(void)
{
    memset(memory,0,sizeof memory);width_now=free_width;content=1100;
#ifdef FIXED
    memset(s2_panel_seen,0,sizeof s2_panel_seen);s2_panel_next=0;
#ifdef STORIES
    panel_width=width_now;width_now=panel_width_hook;   /* s2_stories_adaptive_init */
#else
    cs_panel_width=0;busy=0;
#endif
#endif
    MEM32(PANEL)=PANEL_VT;MEM32(PANEL+8)=FACE_VT;MEM32(FACE_VT+0xC)=LAYOUT;MEM32(PANEL+window_at)=WINDOW;MEM8(PANEL+resize_at)=1;
    MEM32(PANEL_VT+SLOT)=width_va;
    window(ROOT,0,0,0,1024,472);window(HUD,ROOT,0,274,1300,472);window(WINDOW,HUD,526,330,526,472);
    tick(1);tick(1);game_layout();assert(right()==993&&layouts);
}
int main(void)
{
    width_va=WIDTH;window_at=WINDOW_AT;resize_at=RESIZE_AT;
    start();tick(0);game_layout();assert(right()==1269);        /* options: laid out for the wide root */
    layouts=0;tick(1);assert(right()==993&&layouts==1);          /* D2: back on the lot it ends inside the root */
    layouts=0;tick(1);tick(1);assert(!layouts);                  /* and is not asked again */
    start();content=300;tick(0);game_layout();layouts=0;tick(1);assert(right()==826&&!layouts); /* fits: left alone */
    start();tick(0);game_layout();MEM32(WINDOW+0x24)=700;layouts=0;tick(1);assert(!layouts); /* slides or is parked elsewhere */
    start();tick(0);game_layout();MEM32(HUD+0x58)=0;layouts=0;tick(1);assert(!layouts);      /* not in this root */
    start();tick(0);game_layout();MEM32(PANEL_VT+SLOT)=1;layouts=0;tick(1);assert(!layouts); /* the memory is no panel any more */
    start();tick(0);game_layout();MEM8(PANEL+resize_at)=0;layouts=0;tick(1);assert(!layouts); /* a fixed panel */
#ifndef STORIES
    start();tick(0);game_layout();busy=1;layouts=0;tick(1);assert(!layouts);                  /* the guest is busy: later */
    busy=0;tick(1);assert(layouts==1&&right()==993);
#endif
    puts("catalogue laid out for the wide root gets its layout again; panels that fit, move, left or are fixed stay alone");
    return 0;
}
