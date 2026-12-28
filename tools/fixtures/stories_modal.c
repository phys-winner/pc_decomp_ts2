/* Runs the RunModal hook of stories_controls.c with the layout code of stories_features.c on fake windows (tools/check_stories_modal.py puts them in). */
#include <assert.h>
#include <math.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#ifdef NDEBUG
#error "the asserts are the test"
#endif
static uint8_t memory[0x4000];
#define BASE 0x1000u
#define MEM32(a) (*(uint32_t *)at((a),4))
static void *at(uint32_t a,uint32_t n){assert(a>=BASE&&a-BASE+n<=sizeof memory);return memory+(a-BASE);}
static int void_vm_readable(uint32_t a,uint32_t n){return a>=BASE&&a-BASE<=sizeof memory&&n<=sizeof memory-(a-BASE);}
static uint32_t g_ecx,g_esp;
typedef struct {uint32_t r[2];} void_regs;
static void void_regs_save(void_regs *s){s->r[0]=g_ecx;s->r[1]=g_esp;}
static void void_regs_load(const void_regs *s){g_ecx=s->r[0];g_esp=s->r[1];}
static uint64_t void_monotonic_ns(void){return 1;}
static void void_log(const char *f,...){(void)f;}
static void s2_game_resolution(int *w,int *h){*w=1300;*h=600;}
enum {MANAGER=0x1100,ROOT=0x1300,HUD=0x1400,FLYOUT=0x1500,DIALOG=0x1600,PIE=0x1700,TABLE=0x1800,STACK=0x1F00,SET=0x7777,PIE_VT=0x1900,SLOT=0x5C};
static struct {const char *edition;uint32_t pie_vt;} names={"Test",PIE_VT};
static struct {uint32_t area_slot,area[2];} sites={SLOT-4,{SET,SET}};
#define ADAPTIVE (&sites)
static double adaptive_factor;static uint64_t adaptive_next;
static uint32_t void_call_guest_this(uint32_t f,uint32_t self,int n,const uint32_t *a)
{
    assert(f==SET&&n==4);
    int dy=(int)a[3]-(int)MEM32(self+0x30);memcpy(at(self+0x24,16),a,16);
    if(self==ROOT)for(uint32_t w=HUD;w<=FLYOUT;w+=FLYOUT-HUD){MEM32(w+0x28)+=(uint32_t)dy;MEM32(w+0x30)+=(uint32_t)dy;} /* the HUD hangs on the lower edge */
    return 0;
}
#define binding() (&names)
/* FEATURES */
#undef binding
#define binding (&names)
static struct {uint32_t manager,root,thread;unsigned modal_scope;} observed={MANAGER,ROOT,1,0};
static int control_lock;
#define pthread_mutex_lock(m) (void)(m)
#define pthread_mutex_unlock(m) (void)(m)
static void invalidate_locked(void){}
static uint32_t void_thread_id(void){return 1;}
static uint32_t manager_root(uint32_t m){return m==MANAGER?ROOT:0;}
static uint32_t table(uint32_t w){return MEM32(w);}
static void (*original_modal)(void);
/* CONTROLS */
static uint32_t nested;static double inner,outer;static unsigned runs;
static void run(uint32_t window);
static void modal(void)
{
    ++runs;
    if(nested){uint32_t w=nested;nested=0;outer=adaptive_factor;run(w);inner=adaptive_factor;}
    else inner=adaptive_factor;
}
static void run(uint32_t window)
{
    g_ecx=MANAGER;g_esp=STACK;MEM32(STACK+4)=window;unsigned scope=observed.modal_scope;
    modal_hook();
    assert(observed.modal_scope==scope);
}
static void window(uint32_t w,uint32_t parent,int l,int t,int r,int b)
{
    MEM32(w)=w==PIE?PIE_VT:TABLE;MEM32(w+4)=MANAGER;MEM32(w+0x58)=parent;
    MEM32(w+0x24)=(uint32_t)l;MEM32(w+0x28)=(uint32_t)t;MEM32(w+0x2C)=(uint32_t)r;MEM32(w+0x30)=(uint32_t)b;
}
static void lot(void) /* 300 % on .155: HUD wheel in the compact root, script areas of ui_A99D8A11_4905F85B */
{
    memset(memory,0,sizeof memory);MEM32(TABLE+SLOT-4)=MEM32(PIE_VT+SLOT-4)=SET;
    window(ROOT,0,0,0,1024,472);window(HUD,ROOT,0,274,189,472);window(FLYOUT,HUD,61,328,149,397);
    window(DIALOG,ROOT,346,104,678,367);window(PIE,ROOT,400,200,500,300);
    adaptive_factor=1.2695;nested=0;runs=0;inner=outer=0;
}
#define KEPT 1.2695
int main(void)
{
    original_modal=modal;
    lot();run(FLYOUT);assert(runs==1&&inner==KEPT&&MEM32(ROOT+0x2C)==1024&&MEM32(FLYOUT+0x28)==328); /* D1 */
    lot();run(DIALOG);assert(inner==1.0&&MEM32(ROOT+0x2C)==1300&&MEM32(ROOT+0x30)==600);
    assert(MEM32(DIALOG+0x24)==484&&MEM32(DIALOG+0x28)==168);                /* centred again */
    lot();MEM32(DIALOG+0x58)=0;run(DIALOG);assert(inner==1.0);               /* not attached yet */
    lot();MEM32(FLYOUT+0x28)=(uint32_t)-1;run(FLYOUT);assert(inner==1.0);    /* does not fit: above, right, below, too tall */
    lot();MEM32(FLYOUT+0x2C)=1025;run(FLYOUT);assert(inner==1.0);
    lot();MEM32(FLYOUT+0x30)=473;run(FLYOUT);assert(inner==1.0);
    lot();MEM32(FLYOUT+0x28)=0;MEM32(FLYOUT+0x30)=580;run(FLYOUT);assert(inner==1.0);
    lot();MEM32(FLYOUT+0x2C)=61;run(FLYOUT);assert(inner==1.0);              /* no area */
    lot();MEM32(HUD+4)=1;run(FLYOUT);assert(inner==1.0);                     /* a foreign or endless parent chain */
    lot();MEM32(HUD+0x58)=FLYOUT;run(FLYOUT);assert(inner==1.0);
    lot();run(PIE);assert(inner==KEPT);
    lot();nested=DIALOG;run(FLYOUT);assert(runs==2&&outer==KEPT&&inner==1.0); /* a dialog over the flyout */
    lot();nested=DIALOG;run(PIE);assert(runs==2&&inner==KEPT);               /* over a pie: as before */
    lot();nested=FLYOUT;run(FLYOUT);assert(runs==2&&inner==KEPT);
    lot();run(DIALOG);assert(inner==1.0);                                    /* the scopes are balanced */
    lot();adaptive_factor=1.0;MEM32(ROOT+0x2C)=1300;MEM32(ROOT+0x30)=600;run(FLYOUT);assert(inner==1.0&&MEM32(ROOT+0x2C)==1300);
    puts("RunModal: HUD flyout keeps the compact layout; dialogs, oversized panels and dialogs over a flyout get the full one");
    return 0;
}
