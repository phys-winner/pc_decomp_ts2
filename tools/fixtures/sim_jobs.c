/* Desktop fixture. Only the allocator and the world notification sinks are
 * modeled. The guest funclet, reset thunk and vector implementations are lifted. */
#include <assert.h>
#include <sys/mman.h>
#include "eh.c"
#include "state_storage.inc"

void sub_A0577951(void), sub_A0514FB6(void), sub_A05799B0(void), sub_A0530610(void);
enum { TH=0x20004, FP=0x30000, VEC=0x40030, IDX=0x41008, WORLD=0x42000 };
static int resets, stopped, flushes, reports;
static char last[1024];
int void_verbose;
int void_vm_readable(uint32_t a, uint32_t n) {
    return (a>=0x10000 && a<0x100000 && n<=0x100000-a) ||
           (a>=0xA0000000 && a<0xA2000000 && n<=0xA2000000-a);
}
void void_log(const char *fmt,...) {
    va_list ap; va_start(ap,fmt); vsnprintf(last,sizeof last,fmt,ap); va_end(ap);
    ++reports;
}
void void_log_flush(void) { ++flushes; }
void void_lift_trap(uint32_t a,const char *why) { fprintf(stderr,"%08X %s\n",a,why); abort(); }
void void_guest_jmp_unwind(uint32_t sp) { assert(sp==FP+4); }
void sub_A01443B0(void) { abort(); }
void sub_A0194BE0(void) {
    uint32_t n=MEM32(ARG(1)); assert(n<=0x8000);
    g_eax=MEM32(VEC)==0x50000?0x60000:0x50000;
    memset(GPTR(g_eax),0xcc,2*n);
    g_esp+=4;
}
void sub_A0197100(void) { assert(ARG(0)==MEM32(VEC)); g_esp+=12; }
static void notify(void) {
    assert(g_ecx==WORLD && ARG(0)==24 && ARG(1)==4 && ARG(2)==1);
    ++resets; g_esp+=16;
}
static void running(void) {
    assert(g_ecx==WORLD && !ARG(0));
    ++stopped; g_esp+=8;
}
void_fn void_resolve(uint32_t va) {
    switch(va) {
    case 0xA0577951: return sub_A0577951;
    case 0xA0514FB6: return sub_A0514FB6;
    case 1: return notify;
    case 2: return running;
    default: fprintf(stderr,"unexpected call %08X\n",va); abort();
    }
}
static void fail_sim(unsigned code) {
    static recomp_ehframe_t owner;
    owner.entry_esp=FP+4;
    recomp_eh_push(&owner);
    g_esp=FP-0x100;
    MEM32(g_fs_base)=FP-12;
    MEM32(FP-12)=~0u; MEM32(FP-8)=0xA0D48BF0; MEM32(FP-4)=0;
    MEM32(FP-16)=FP-0x30; MEM32(FP-24)=TH;
    MEM16(0x44000)=code;
    if (!_setjmp(owner.jb)) {
        dispatch(0x44000,0xA0F52A40);
        abort();
    }
    assert(g_eax==0xA057793C && g_esp==FP-0x30 && g_ebp==FP);
    assert(MEM16(TH+0x34)==code && (MEM32(TH-4+0x230)&0x100));
    recomp_eh_pop(&owner);
}
int main(int argc,char **argv) {
    assert(argc==2);
    void *base=GPTR(0);
    assert(mmap(base,VOID_GUEST_SPAN,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS|MAP_NORESERVE,-1,0)==base);
    FILE *f=fopen(argv[1],"rb"); assert(f);
    assert(fread(GPTR(0xA0000000),1,0x2000000,f)>0x1094720); fclose(f);
    g_fs_base=0x10000;
    MEM32(TH)=0xA0DCF30C; MEM16(TH+0x1C8)=24;
    MEM32(TH+0x1C0)=WORLD; MEM32(TH+0x48)=WORLD;
    MEM32(WORLD)=WORLD+0x100; MEM32(WORLD+0x228)=1; MEM32(WORLD+0x15c)=2;
    MEM32(TH+0x194)=VEC-48; MEM32(TH+0x198)=VEC+12;
    MEM32(TH+0x1A0)=IDX-8; MEM32(TH+0x1A4)=IDX+2;
    MEM32(VEC)=0x50000; MEM32(VEC+4)=MEM32(VEC+8)=0x50004;
    MEM32(TH+0x1C)=0x70000; MEM32(TH+0x20)=0x70008;
    MEM32(0x70000)=0x71000; MEM32(0x70004)=0x72000;
    MEM16(0x72008)=0x2017; MEM16(0x7200A)=24; MEM16(0x7200C)=11;
    fail_sim(0x55); /* synthetic predecessor, not a claim about the field event */
    assert(!reports && !flushes);
    MEM16(TH+0x1C8)=25; log_sim_error(FP);
    MEM16(TH+0x1C8)=24; MEM16(0x71008)=0x256C; MEM16(0x72008)=0x21E5; MEM16(0x7200C)=1;
    for (unsigned cycle=1;cycle<=10;++cycle) {
        for (unsigned i=0;i<40;++i) {
            g_esp=FP-0x100; MEM32(g_esp)=RECOMP_RETADDR;
            MEM16(0x45000)=i+1; ARG(0)=0x45000; g_ecx=VEC;
            sub_A05799B0();
        }
        unsigned n=2+40*cycle;
        MEM16(IDX)=1;
        g_esp=FP-0x100; MEM32(g_esp)=RECOMP_RETADDR; ARG(0)=4; g_ecx=TH-4;
        sub_A0530610(); assert(g_eax==MEM32(VEC)+2 && !MEM16(g_eax));
        fail_sim(0x1C);
        assert(MEM32(VEC+4)-MEM32(VEC)==n*2 && MEM16(IDX)==1 && !MEM32(MEM32(VEC)));
        for(unsigned j=2;j<n;++j) assert(MEM16(MEM32(VEC)+j*2)==(j-2)%40+1);
        assert(resets==cycle+1 && stopped==resets && reports==1 && flushes==1);
    }
    puts(last);
    assert(strstr(last,"prior={error=0055") && strstr(last,"array4=2 head=0,0") && strstr(last,"2017:11"));
    assert(strstr(last,"current={error=001C") && strstr(last,"array4=42 head=0,0 index=1") && strstr(last,"21E5:1"));
    void_verbose=1; MEM32(0x70004)=0xFFFFF000; log_sim_error(FP);
    assert(reports==2 && strstr(last,"tree=0000 node=0"));
    MEM32(TH)=1; log_sim_error(FP); log_sim_error(0); assert(reports==2);
    puts("PASS lifted growth, dispatch, reset, preserved vector and index, once-only report, opt-in and invalid frames");
}
