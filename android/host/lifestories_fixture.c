/* Offline ARM64/Unicorn fixtures only; absent from production engine code. */
#ifdef VOID_LIFESTORIES_FIXTURE
#include "host.h"
recomp_machine_t g_m;
x87_window_t g_x87;
int g_fp_bias;
uint16_t g_fpu_sw,g_fpu_tw;
unsigned g_fpu_top_bias;
ptrdiff_t g_mem_base=(ptrdiff_t)VOID_GUEST_BASE;
uint32_t g_icall_trace[ICALL_TRACE_SIZE],g_icall_from[ICALL_TRACE_SIZE],g_icall_trace_idx,g_icall_count;
uint32_t fixture_out[12],fixture_error,fixture_capture_count,fixture_kind;
uint32_t seed_count,seed_numbers[16];
char seed_keys[16][256],seed_names[16][64],seed_values[16][512];
uintptr_t fixture_profile,fixture_game;
void *memset(void *dst,int c,size_t n) { volatile unsigned char *p=dst; while(n--) *p++=(unsigned char)c; return dst; }
void *memcpy(void *dst,const void *src,size_t n) { unsigned char *d=dst; const unsigned char *s=src; while(n--) *d++=*s++; return dst; }
static void copy_string(char *dst,const char *src) { while((*dst++=*src++)!=0) {} }
void void_log(const char *fmt,...) { (void)fmt; }
void void_set_last_error(uint32_t value) { fixture_error=value; }
int void_vm_writable(uint32_t address,uint32_t size) { return address>=0x03000000u && address+size<=0x03010000u; }
void void_reg_set_string(const char *key,const char *name,const char *value)
{
    unsigned n=seed_count++; copy_string(seed_keys[n],key); copy_string(seed_names[n],name); copy_string(seed_values[n],value);
}
void void_reg_set_dword(const char *key,const char *name,uint32_t value)
{
    unsigned n=seed_count++; copy_string(seed_keys[n],key); copy_string(seed_names[n],name); seed_numbers[n]=value;
}
#include "lifestories_main.c"
#include "lifestories_shims.c"
#include "lifestories_control.c"
#include <fixtures_kernel.inc>
static void capture(void) { ++fixture_capture_count; }
const char *void_thunk_name(uint32_t target) { return target>=0x7FF01000u && target<0x7FF01040u?"fixture host":NULL; }
recomp_func_t void_resolve(uint32_t target)
{
    if(target==0x7FF01000u) return GetVersionExA_entry;
    if(target==0x7FF01010u) return GetStartupInfoA_entry;
    if(target==0x7FF01020u) return LifeStoriesDirectSoundCreate_entry;
    if(target==0x7FF01030u) return GetCurrentProcessId_entry;
    return capture; /* controlled fixture frontier; not a production resolver */
}
#include <fixtures_lifted.inc>
void fixture_run_case(uint32_t kind)
{
    memset(&g_m,0,sizeof g_m);
    g_m.m_stp=g_x87.v+X87_CENTRE;
    g_m.m_flag_k=FK_EFLAGS; g_m.m_flag_a=0x246;
    g_eax=0x11223344u; g_ecx=0x55667788u; g_edx=0xAABBCCDDu;
    g_ebx=0x12345678u; g_esp=0x0300E000u; g_ebp=0x0300F000u; g_esi=0x11112222u; g_edi=0x33334444u;
    memset(GPTR(0x03000000u),0x5A,0x10000);
    fixture_kind=kind; fixture_error=0; fixture_capture_count=0;
    if(kind<3) {
        MEM32(0x03002000u)=kind==0?148u:kind==1?156u:147u;
        MEM32(g_esp)=0x03002000u; PUSH32(g_esp,0x00C225D0u); GetVersionExA_entry();
    } else if(kind==3) {
        MEM32(g_esp)=0x03002000u; PUSH32(g_esp,0x00C22709u); GetStartupInfoA_entry();
    } else if(kind==4 || kind==5) {
        MEM32(g_esp)=kind==5?0x00F9FAF0u:RECOMP_RETADDR;
        MEM32(g_esp+4)=0; MEM32(g_esp+8)=0x03002000u; MEM32(g_esp+12)=0;
        MEM32(0x0107707Cu)=0x7FF01020u;
        sub_00F9FAEA();
    } else if(kind==6) {
        MEM32(g_esp)=RECOMP_RETADDR; MEM32(0x01077234u)=0x7FF01030u; sub_00C34A2C();
    } else {
        seed_count=0; registry_seed(14);
        fixture_profile=(uintptr_t)s2_profile_game_name(); fixture_game=(uintptr_t)s2_game_image_path();
    }
    fixture_out[0]=g_eax; fixture_out[1]=g_ecx; fixture_out[2]=g_edx; fixture_out[3]=g_ebx;
    fixture_out[4]=g_esp; fixture_out[5]=g_ebp; fixture_out[6]=g_esi; fixture_out[7]=g_edi;
    fixture_out[8]=recomp_eflags(g_flag_k,g_flag_a,g_flag_b,g_flag_cf,1);
    fixture_out[9]=fixture_error; fixture_out[10]=fixture_capture_count;
}
#endif
