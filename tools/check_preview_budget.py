"""Real shared PS/LS native budget hooks, nested update ABI and retained ownership."""
from pathlib import Path
import audio_probe
root=Path(__file__).resolve().parents[1]
native=(root/'android/host/stories_originals.c').read_text(encoding='utf-8')+'\n'+(root/'android/host/preview_budget.c').read_text(encoding='utf-8')
native='\n'.join(line for line in native.splitlines() if not line.startswith('#include "') and line!='#include <stdatomic.h>')
fixture=r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static uint32_t mem[16384],g_eax,g_ecx,g_esp=0x5000;
#define MEM32(a) mem[(uint32_t)(a)/4]
typedef void (*void_fn)(void);
typedef struct {uint32_t ax,cx,sp;} void_regs;
static void void_regs_save(void_regs *r){*r=(void_regs){g_eax,g_ecx,g_esp};}
static void void_regs_load(const void_regs *r){g_eax=r->ax;g_ecx=r->cx;g_esp=r->sp;}
static int main_thread=1,input_active,paused,refs,seen,recurse,enqueue;
static int void_is_main_guest_thread(void){return main_thread;}
static int void_input_active(void){return input_active;}
static uint64_t void_audio_pause_state(void){return paused;}
static int void_vm_readable(uint32_t p,uint32_t n){return p&&p<sizeof mem&&n<=sizeof mem-p;}
static int void_vm_writable(uint32_t p,uint32_t n){return void_vm_readable(p,n);}
static void void_log(const char *text,...){(void)text;}
static void_fn installed;
static void update_original(void);
static void dummy(void){}
static void_fn void_dispatch_find(uint32_t va){return va==11||va==12?dummy:installed?installed:update_original;}
static void void_dispatch_add(uint32_t va,void_fn fn){assert(va);installed=fn;}
static uint32_t void_call_guest_this(uint32_t fn,uint32_t object,int n,const uint32_t *args){assert(object==0x1000&&!n&&!args);if(fn==11)++refs;else{assert(fn==12&&refs);--refs;}g_eax=0xBAD;g_esp=0xBAD;return 0;}
/* PRODUCTION */
static void update_original(void){
 const budget_binding *b=budget_bindings+TEST_ED-1;uint32_t head=MEM32(g_ecx+b->pending);
 if(enqueue){MEM32(head)=head+8;enqueue=0;}
 seen=(int)MEM32(g_ecx+b->cap);
 if(recurse){recurse=0;installed();assert(seen==0);seen=(int)MEM32(g_ecx+b->cap);}
 g_esp+=8;g_eax=0x1234;
}
int main(void){
 _putenv_s("PORT_DISTRIBUTION",TEST_ED==2?"petstories":"lifestories");
 const budget_binding *b=budget_bindings+TEST_ED-1;MEM32(0x1000)=0x3000;MEM32(0x3004)=11;MEM32(0x3008)=12;MEM32(0x3014)=b->update;
 MEM32(0x1000+b->pending)=0x2000;MEM32(0x2000)=0x2008;MEM32(0x1000+b->cap)=9;
 s2_preview_budget_hooks_init();assert(installed);g_ecx=0x1000;uint32_t sp=g_esp;
 recurse=1;installed();assert(seen==1&&!refs&&MEM32(0x1000+b->cap)==9&&g_esp==sp+16&&g_eax==0x1234);
 installed();assert(seen==0&&!refs);s2_preview_budget_frame();installed();assert(seen==1);
 s2_preview_budget_frame();s2_preview_budget_input();installed();assert(!seen);s2_preview_budget_frame();installed();assert(seen==1);
 s2_preview_budget_frame();input_active=1;installed();assert(!seen);input_active=0;paused=1;installed();assert(!seen);paused=0;installed();assert(seen==1);
 s2_preview_budget_frame();MEM32(0x2000)=0x2000;enqueue=1;installed();assert(!seen);installed();assert(seen==1);
 main_thread=0;installed();assert(seen==9&&!refs);main_thread=1;MEM32(0x1000+b->cap)=0;installed();assert(!seen&&!refs);
 s2_preview_budget_frame();MEM32(0x1000+b->cap)=0xFFFFFFFF;installed();assert(seen==1&&MEM32(0x1000+b->cap)==0xFFFFFFFF&&!refs);
 printf("PASS %s actual original optional-work hook: counted frame budget, empty-list preamble, input/pause, nested ABI, retained owner and original cap restored\n",s2_edition()->distribution);
 return 0;
}
'''
edition=(root/'android/host/edition_binding.h').as_posix()
source=fixture.replace('/* PRODUCTION */',f'#include "{edition}"\n'+(root/'android/host/stories_originals.h').read_text()+native)
audio_probe.ROOT=root/'build/gen114/parityport/out/host-fixtures'
for ed,name in [(2,'PS'),(3,'LS')]:
    audio_probe.compile_probe('preview-budget-'+name,source,{},compiler_override=audio_probe.CLANG,
        extra_flags=['/clang:--target=x86_64-pc-windows-msvc','/clang:-Wno-unused-function',f'/DTEST_ED={ed}'])
