"""Execute the actual shared undo-anchor core for all three Stories tables."""
from pathlib import Path
import audio_probe
root=Path(__file__).resolve().parents[1]
native=(root/'android/host/stories_preview.c').read_text()
native='\n'.join(line for line in native.splitlines() if not line.startswith('#include "') and line!='#include <stdatomic.h>')
fixture=r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define _Atomic
static unsigned char memory[0x02000000];
#define GPTR(a) (memory+(uint32_t)(a))
#define MEM8(a) (*(uint8_t*)GPTR(a))
#define MEM32(a) (*(uint32_t*)GPTR(a))
typedef void (*void_fn)(void);
static uint32_t g_esp=0x10000,g_ecx,g_eax;
typedef struct {uint32_t sp,cx,ax;} void_regs;
static void void_regs_save(void_regs *r){*r=(void_regs){g_esp,g_ecx,g_eax};}
static void void_regs_load(const void_regs *r){g_esp=r->sp;g_ecx=r->cx;g_eax=r->ax;}
static int void_vm_readable(uint32_t p,uint32_t n){return p&&p<sizeof memory&&n<=sizeof memory-p;}
static int void_vm_writable(uint32_t p,uint32_t n){return void_vm_readable(p,n);}
static void void_log(const char *text,...){(void)text;}
enum {S2_TOUCH_BUY=3,S2_TOUCH_BUILD=4};
typedef struct {uint32_t object_vt;unsigned hand_state;} tool_binding;
typedef struct {uint32_t owner_global,owner_vt;unsigned owner_scene;const tool_binding *tools;} s2_control_binding;
typedef struct {uint32_t tool,selection,object;unsigned context,kind;} s2_tool_scope;
static tool_binding tools={0x1800000,0x58};
static s2_control_binding binding={0x1000,0x1234,0x10,&tools};
static s2_tool_scope scope={0x3000,0x4000,0x5000,S2_TOUCH_BUY,2};
static const s2_control_binding *s2_controls_binding(void){return &binding;}
static int scope_valid=1;
static int s2_tools_snapshot(const s2_control_binding *b,uint32_t scene,s2_tool_scope *out){assert(b==&binding&&scene==0x6000);*out=scope;g_eax=0xBAD;g_esp=0xBAD;return scope_valid;}
static unsigned calls;static uint32_t seen,point[3];
static void original(void){++calls;seen=MEM32(g_esp+4);memcpy(point,GPTR(seen),12);g_esp+=8;g_eax=0xFFFF1234;}
static void_fn installed[3];static uint32_t addresses[3];
static void_fn s2_original_find(uint32_t va){for(unsigned n=0;n<3;++n)if(addresses[n]==va)return original;return 0;}
static void void_dispatch_add(uint32_t va,void_fn fn){for(unsigned n=0;n<3;++n)if(addresses[n]==va){installed[n]=fn;return;}assert(0);}
/* PRODUCTION */
static void anchor(unsigned expected,uint32_t expected_arg){
 uint32_t sp=0x10000;g_esp=sp;g_ecx=scope.tool;g_eax=0xABCD0000;MEM32(sp+4)=0x7000;
 installed[2]();assert(calls==expected&&g_esp==sp+8&&g_ecx==scope.tool&&MEM32(sp+4)==0x7000);
 if(expected_arg)assert(seen==expected_arg&&g_eax==0xFFFF1234);else assert(g_eax==0xABCD0001);
}
int main(void){
 _putenv_s("PORT_DISTRIBUTION",TEST_ED==1?"castaway":TEST_ED==2?"petstories":"lifestories");
 const preview_binding *p=preview_bindings+TEST_ED-1;
 addresses[0]=p->move;addresses[1]=p->quantize;addresses[2]=p->anchor;
 MEM32(tools.object_vt+p->move_slot)=p->move;MEM32(tools.object_vt+p->quantize_slot)=p->quantize;MEM32(tools.object_vt+p->anchor_slot)=p->anchor;
 MEM32(binding.owner_global)=0x2000;MEM32(0x2000)=binding.owner_vt;MEM32(0x2000+binding.owner_scene)=0x60E8;
 MEM32(scope.selection+tools.hand_state)=3;MEM8(scope.selection+p->valid)=1;
 MEM32(scope.selection+p->hand_point)=11;MEM32(scope.selection+p->hand_point+4)=22;MEM32(scope.selection+p->hand_point+8)=3;MEM32(0x7000)=999;
 s2_preview_hooks_init();assert(installed[0]&&installed[1]&&installed[2]);
 anchor(1,scope.tool+p->tool_point);assert(point[0]==11&&point[1]==22&&point[2]==3);
 MEM32(scope.selection+p->container)=0x8000;anchor(1,0);MEM32(scope.selection+p->container)=0;
 MEM8(scope.selection+p->valid)=0;anchor(1,0);MEM8(scope.selection+p->valid)=1;
 s2_preview_approve(scope.object);anchor(2,0x7000);assert(point[0]==999);
 s2_preview_reset();anchor(3,scope.tool+p->tool_point);
 MEM32(scope.selection+tools.hand_state)=1;anchor(4,0x7000);
 MEM32(scope.selection+tools.hand_state)=3;s2_preview_approve(scope.object);scope.selection=0x8000;MEM32(scope.selection+tools.hand_state)=3;MEM8(scope.selection+p->valid)=0;anchor(4,0);
 scope_valid=0;anchor(5,0x7000);
 printf("PASS %s actual shared anchor: original undo position, invalid/container records, approval/selection reset, exact ABI and original argument restoration\n",s2_edition()->distribution);return 0;
}
'''
source=fixture.replace('/* PRODUCTION */',f'#include "{(root/"android/host/edition_binding.h").as_posix()}"\n'+native)
audio_probe.ROOT=root/'build/gen114/parityport/out/host-fixtures'
for edition in (1,2,3):
    audio_probe.compile_probe('anchor-'+str(edition),source,{},compiler_override=audio_probe.CLANG,
        extra_flags=['/clang:--target=x86_64-pc-windows-msvc',f'/DTEST_ED={edition}'])
