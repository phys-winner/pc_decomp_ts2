/* Runs the lot geometry code of stories_features.c on fake lot objects (tools/check_stories_lot.py puts it in). */
#include <assert.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef void (*adaptive_fn)(void);
static uint8_t memory[0x4000];
#define BASE 0x1000u
#define MEM8(a) (*(uint8_t *)at((a),1))
#define MEM32(a) (*(uint32_t *)at((a),4))
static void *at(uint32_t a,uint32_t n){assert(a>=BASE&&a-BASE+n<=sizeof memory);return memory+(a-BASE);}
static int void_vm_readable(uint32_t a,uint32_t n){return a>=BASE&&a-BASE<=sizeof memory&&n<=sizeof memory-(a-BASE);}
#define void_vm_writable void_vm_readable
static uint32_t g_eax,g_ecx,g_edx,g_ebx,g_esp,g_ebp,g_esi,g_edi;
typedef struct {uint32_t r[8];} void_regs;
static void void_regs_save(void_regs *s){uint32_t r[8]={g_eax,g_ecx,g_edx,g_ebx,g_esp,g_ebp,g_esi,g_edi};memcpy(s->r,r,sizeof r);}
static void void_regs_load(const void_regs *s){g_eax=s->r[0];g_ecx=s->r[1];g_edx=s->r[2];g_ebx=s->r[3];g_esp=s->r[4];g_ebp=s->r[5];g_esi=s->r[6];g_edi=s->r[7];}
static int ahead=1,dimensions=1,recorder_answer=1;static unsigned released,recorded,originals;static char logged[400];
static int s2_ui_reset_ahead(void){return ahead;}
static int s2_ui_dimensions_reset(void){return dimensions;}
static void void_log(const char *f,...){va_list v;va_start(v,f);vsnprintf(logged,sizeof logged,f,v);va_end(v);}
static struct {const char *edition;} names={"Test"};
#define binding() (&names)
static struct {uint32_t lot_record;} sites={0x7777};
#define ADAPTIVE (&sites)
static double adaptive_factor;static uint64_t adaptive_next;
enum {LOT=0x1100,INDICES=0x1300,VERTICES=0x1320,SOURCE=0x1340,EXTRA=0x1360,PARTS=0x1400,BLOCK=0x1600,TABLE=0x1700,STACK=0x1800,EVENT=0x1900,RELEASE=0x5555};
static uint32_t void_call_guest_this(uint32_t f,uint32_t self,int n,const uint32_t *a)
{
    g_eax=g_ecx=g_edx=g_ebx=g_ebp=g_esi=g_edi=0xDEADu; /* a guest call may change every register */
    if(f==RELEASE){assert(self==BLOCK&&!n);++released;return 0;}
    assert(f==sites.lot_record&&self==LOT&&n==2&&a[0]==1&&a[1]==1);
    assert(!MEM32(PARTS+0x64)&&!MEM32(PARTS+0x68)&&!MEM32(PARTS+0x7C+0x64)); /* the old blocks are gone first */
    ++recorded;return 0xAB00u|(unsigned)recorder_answer; /* only AL counts */
}
/* PRODUCTION */
static uint32_t before[7];
static void original(void)
{
    uint32_t now[7]={g_ecx,g_edx,g_ebx,g_esp,g_ebp,g_esi,g_edi};assert(!memcmp(now,before,sizeof now));
    ++originals;g_eax=2;g_esp+=20;
}
static void lot(void)
{
    memset(memory,0,sizeof memory);
    for(uint32_t r=INDICES;r<=EXTRA;r+=0x20)MEM32(r+0x14)=1;
    MEM32(LOT+0xBC)=INDICES;MEM32(LOT+0xC0)=VERTICES;MEM8(LOT+0x12D)=1; /* finished */
    MEM32(LOT+0x7C)=PARTS;MEM32(LOT+0x80)=PARTS+2*0x7C;
    MEM32(BLOCK)=TABLE;MEM32(TABLE+8)=RELEASE;MEM32(PARTS+0x64)=MEM32(PARTS+0x68)=MEM32(PARTS+0x7C+0x64)=BLOCK;
    MEM32(STACK)=0x11;MEM32(STACK+4)=0xCA7CCBBC;MEM32(STACK+12)=EVENT;MEM32(EVENT+4)=1;
    released=recorded=originals=0;ahead=dimensions=recorder_answer=1;
}
static void run(unsigned kept,unsigned blocks,unsigned records)
{
    const uint32_t regs[7]={LOT,2,3,STACK,5,6,7};memcpy(before,regs,sizeof regs);
    g_eax=9;g_ecx=LOT;g_edx=2;g_ebx=3;g_esp=STACK;g_ebp=5;g_esi=6;g_edi=7;
    lot_event_hook();
    assert(g_esp==STACK+20&&g_ebx==3&&g_ebp==5&&g_esi==6&&g_edi==7);
    assert(originals==!kept&&g_eax==(kept?1u:2u)&&released==blocks&&recorded==records);
}
static void answers(void){g_eax=0;}
int main(void)
{
    lot_event=original;
    lot();run(1,3,1);                                     /* finished: kept, state blocks recorded again */
    lot();MEM8(LOT+0x12D)=0;run(1,3,1);                   /* not drawn yet: the first drawing finishes it */
    lot();MEM32(LOT+0xC4)=SOURCE;MEM32(LOT+0xC8)=EXTRA;run(1,3,1);
    lot();MEM32(PARTS+0x64)=MEM32(PARTS+0x68)=MEM32(PARTS+0x7C+0x64)=0;run(1,0,0); /* nothing recorded */
    lot();MEM32(LOT+0x7C)=MEM32(LOT+0x80)=0;run(1,0,0);
    assert(lot_kept==5&&!lot_refused[LOT_FAILED]);
    lot();MEM8(LOT+0x12C)=1;MEM8(LOT+0x12D)=0;run(0,0,0); /* failed */
    lot();MEM32(LOT+0xBC)=0;run(0,0,0);                   /* a buffer is missing or was destroyed */
    lot();MEM32(VERTICES+0x14)=0;run(0,0,0);
    lot();MEM32(LOT+0xC4)=SOURCE;MEM32(SOURCE+0x14)=0;run(0,0,0);
    lot();MEM32(LOT+0xC8)=EXTRA;MEM32(EXTRA+0x14)=0;run(0,0,0);
    lot();MEM32(LOT+0x80)-=4;run(0,0,0);                  /* not a list of parts */
    lot();recorder_answer=0;run(0,3,1);                   /* the recorder fails: the original rebuild follows */
    assert(lot_refused[LOT_FAILED]==1&&lot_refused[LOT_NO_BUFFER]==4&&lot_refused[LOT_PARTS]==1&&lot_refused[LOT_RECORD]==1&&lot_kept==5);
    lot();dimensions=0;run(0,0,0);                        /* another reset, message or phase: untouched */
    lot();MEM32(STACK+4)=0x5B51E806;run(0,0,0);
    lot();MEM32(EVENT+4)=0;run(0,0,0);
    s2_ui_resized();
    assert(!strcmp(logged,"[resize] Test lot geometry: 5 objects kept, 7 built again (1 failed before, 4 without a buffer, 1 parts, 1 not recorded)"));
    logged[0]=0;s2_ui_resized();assert(!logged[0]&&!lot_kept);
    lot_vertices=lot_indices=answers;
    lot();lot_vertices_hook();assert(g_eax==1);lot_indices_hook();assert(g_eax==1);
    ahead=0;lot_vertices_hook();assert(!g_eax);lot_indices_hook();assert(!g_eax);
    puts("lot objects: finished, unfinished, failed, missing buffer, bad parts, failed recorder, other events: PASS");
    return 0;
}
