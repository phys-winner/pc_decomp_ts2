"""Exercise the production scheduler and lot-card request ownership."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path('tools').resolve()))
from audio_probe import compile_probe
root = Path(__file__).resolve().parents[1]
host = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static uint32_t mem[65536], tables[3][64];
static uint32_t *word(uint32_t a) {
 if(a>=0xA0E54460u&&a<0xA0E54560u)return &tables[0][(a-0xA0E54460u)/4];
 if(a>=0xA0DE3220u&&a<0xA0DE3320u)return &tables[1][(a-0xA0DE3220u)/4];
 if(a>=0xA0DF3858u&&a<0xA0DF3958u)return &tables[2][(a-0xA0DF3858u)/4];
 assert(a<sizeof mem);return &mem[a/4];
}
#define MEM32(a) (*word(a))
#define MEM8(a) (*(uint8_t *)word(a))
static uint32_t g_eax,g_ebx,g_ecx,g_edx,g_esi,g_edi,g_ebp,g_esp;
typedef struct {uint32_t eax,ebx,ecx,edx,esi,edi,ebp,esp;} void_regs;
static void void_regs_save(void_regs *r) {*r=(void_regs){g_eax,g_ebx,g_ecx,g_edx,g_esi,g_edi,g_ebp,g_esp};}
static void void_regs_load(const void_regs *r) {g_eax=r->eax;g_ebx=r->ebx;g_ecx=r->ecx;g_edx=r->edx;g_esi=r->esi;g_edi=r->edi;g_ebp=r->ebp;g_esp=r->esp;}
static int main_thread=1,visible=1,mrefs,trefs,irefs,draws,clears,sets,synchronous,slot_sets;
static uint32_t original_slot,last_key,published,window_image,next_key;
static uint64_t now_ns=1000000000ull,raw_idle_ns=UINT64_MAX,work_ns;
static int void_is_main_guest_thread(void) {return main_thread;}
static int void_vm_readable(uint32_t a,uint32_t n) {
 return a&&((uint64_t)a+n<=sizeof mem || (a>=0xA0DE0000u && a+n<0xA0E60000u));
}
static int void_vm_writable(uint32_t a,uint32_t n) {return a&&(uint64_t)a+n<=sizeof mem;}
static uint64_t void_monotonic_ns(void) {return now_ns;}
uint64_t void_android_preview_idle_ns(void) {return raw_idle_ns;}
static void void_log(const char *fmt,...) {(void)fmt;}
int s2_preview_card_visible(uint32_t owner) {return visible&&owner==0x1000;}
static void s2_preview_tick(void);
static uint32_t void_call_guest_this(uint32_t va,uint32_t self,int n,const uint32_t *args) {
 switch(va) {
 case 0xA0146A55u:assert(n==0);++mrefs;break;
 case 0xA060BAF7u:assert(n==0&&mrefs);--mrefs;break;
 case 0xA05BDFC7u:assert(n==0&&mrefs);--mrefs;break;
 case 0xA05D8015u:assert(n==1);++slot_sets;last_key=*args;break;
 case 0x101:assert(self==0x3000&&n==0);++trefs;break;
 case 0x102:assert(self==0x3000&&n==0&&trefs);--trefs;break;
 case 0x103:assert(self==0x3000&&n==1);if(window_image)--irefs;window_image=*args;if(*args){++sets;published=*args;++irefs;}else ++clears;break;
 case 0x104:assert(self==0x5000&&n==0&&irefs);--irefs;break;
 case 0xA07269D9u:
  assert(self==0x2000&&n==5&&args[1]==256&&args[2]==128&&args[3]==0x20732180u);
  assert(args[4]!=original_slot&&MEM32(args[4])==0);
  ++draws;last_key=args[0];MEM32(args[4])=0x5000;++irefs;now_ns+=work_ns;
  s2_preview_tick();return 1;
 default:assert(0);
 }
 g_eax=g_ecx=g_esp=0xDEAD;return 1;
}
static void sync_family(void) {++synchronous;g_esp+=24;}
static void (*void_resolve(uint32_t va))(void) {assert(va==0xA07269D9u);return sync_family;}
void sub_A07444D5(void) {}
void sub_A05D8ED0_lifted(void) {}
void sub_A05DBD1C_lifted(void) {}
void sub_A072A65B_lifted(void) {}
void sub_A07588F7_lifted(void) {}
static void request(uint32_t key);
void sub_A07B4096_lifted(void) {request(next_key);}
'''
cases = r'''
static void request(uint32_t key) {
 g_ecx=0x2000;g_ebp=0x8000;g_esp=0x9000;g_esi=0xA0DF3858u;
 MEM32(g_ebp-0x20)=0x3000;
 MEM32(g_esp+4)=key;MEM32(g_esp+8)=256;MEM32(g_esp+12)=128;
 MEM32(g_esp+16)=0x20732180u;original_slot=g_ebp-0x1C;
 MEM32(g_esp+20)=original_slot;MEM32(original_slot)=0;
 card_owner=0x1000;s2_defer_card_family_preview();card_owner=0;
}
int main(void) {
 MEM32(0x2000)=0xA0DF3858u;MEM32(0xA0DF3858u+24)=0xA07269D9u;
 MEM32(0x3000)=0xA0E54460u;
 MEM32(0xA0E54460u+4)=0x101;MEM32(0xA0E54460u+8)=0x102;MEM32(0xA0E54460u+16)=0x103;
 MEM32(0x5000)=0x6000;MEM32(0x6000+8)=0x104;
 request(42);assert(mrefs==1&&trefs==1&&clears==1&&g_eax==0&&g_esp==0x9018&&s2_preview_pending());
 s2_preview_tick();assert(!draws);s2_preview_frame_submitted();
 raw_idle_ns=0;now_ns+=3000000000ull;s2_preview_tick();assert(!draws);
 raw_idle_ns=1999999999ull;work_ns=1300000000ull;
 void_regs saved;void_regs_save(&saved);s2_preview_tick();void_regs returned;void_regs_save(&returned);
 assert(!memcmp(&saved,&returned,sizeof saved));
 assert(draws==1&&sets==1&&published==0x5000&&last_key==42&&!mrefs&&!trefs&&irefs==1&&window_image==0x5000&&!s2_preview_pending());
 assert(MEM32(original_slot)==0); /* never publish through an expired caller-stack output */
 request(43);assert(mrefs==1&&trefs==1);
 saved=(void_regs){1,2,3,4,5,6,7,8};void_regs_load(&saved);
 s2_card_preview_cancel(0x1000);void_regs_save(&returned);assert(!memcmp(&saved,&returned,sizeof saved));
 assert(!mrefs&&!trefs&&!s2_preview_pending());
 request(44);visible=0;s2_preview_frame_submitted();now_ns+=3000000000ull;s2_preview_tick();
 assert(draws==1&&!mrefs&&!trefs&&!s2_preview_pending());visible=1;
 request(45);s2_card_preview_cancel(0x9999);assert(mrefs==1&&trefs==1);
 s2_card_preview_cancel(0x1000);request(46);
 s2_preview_frame_submitted();now_ns+=3000000000ull;s2_preview_tick();
 assert(draws==2&&last_key==46&&!mrefs&&!trefs);
 g_ecx=0x1000;next_key=50;sub_A07B4096();assert(mrefs==1&&trefs==1);
 g_ecx=0x1000;next_key=51;sub_A07B4096();assert(mrefs==1&&trefs==1);
 s2_preview_frame_submitted();now_ns+=3000000000ull;s2_preview_tick();
 assert(draws==3&&last_key==51&&!mrefs&&!trefs&&irefs==1);
 main_thread=0;request(47);assert(synchronous==1&&!mrefs&&!trefs);main_thread=1;
 MEM32(0x3000)=0x4000;request(48);assert(synchronous==2&&!mrefs&&!trefs);
 /* List slots: a shorter page hides slot 1 and keeps its family id. */
 MEM32(0x3000)=0xA0E54460u;work_ns=0;raw_idle_ns=UINT64_MAX;g_esp=0x9000;
 for(uint32_t slot=0x7000;slot<=0x7100;slot+=0x100){
  MEM32(slot)=0xA0DDB040u;MEM32(slot+12)=slot+0x400;MEM32(slot+20)=0x3000;MEM32(slot+0x400+0xE8)=1;
 }
#define NEXT() do{s2_preview_frame_submitted();now_ns+=3000000000ull;s2_preview_tick();}while(0)
#define QUEUE(slot,id) do{MEM32((slot)+4)=(id);assert(queue_preview((slot),FAMILY_THUMBNAIL,0)==1);}while(0)
 QUEUE(0x7000,60);assert(mrefs==1);MEM32(0x74E8)=0;NEXT();NEXT();assert(!slot_sets&&mrefs==1);
 QUEUE(0x7100,61);NEXT();assert(slot_sets==1&&last_key==61&&mrefs==1); /* a held job does not block the others */
 NEXT();assert(slot_sets==1);
 MEM32(0x74E8)=1;NEXT();assert(slot_sets==2&&last_key==60&&!mrefs); /* shown again without a refill */
 QUEUE(0x7000,62);MEM32(0x74E8)=0;NEXT();QUEUE(0x7000,63);MEM32(0x74E8)=1;NEXT();NEXT();
 assert(slot_sets==3&&last_key==63&&!mrefs); /* reused for another family */
 QUEUE(0x7000,64);MEM32(0x74E8)=0;NEXT();g_ecx=0x7000-8;sub_A05D8ED0();
 assert(slot_sets==3&&!mrefs&&!s2_preview_pending()); /* destroyed while hidden */
 puts("PASS card preview: exact five-argument callback, interface references, fresh output stack, original SetImage/release, cancellation, hidden card, input/frame admission, reentry and fallback; hidden list slots are not shown again");
}
'''
scheduler = (root / 'android/host/sims2_previews.c').read_text(encoding='utf-8').split('#include "host.h"', 1)[1]
from preview_budget_fixture import insert
scheduler=insert(scheduler)
card = (root / 'android/host/sims2_card_preview.c').read_text(encoding='utf-8').split('#include "host.h"', 1)[1]
compile_probe('card-preview-queue', host + scheduler + card + cases, {}, ('/DVOID_ANDROID_APP',))

# The guest ABI fixture also needs its actual Show/cancel wiring in production.
from build_android import NATIVE_OVERRIDES
from check_virtual_query import function
assert 'sub_A07B4096' in NATIVE_OVERRIDES
build = (root / 'tools/build_android.py').read_text(encoding='utf-8')
assert 'b"RECOMP_CALL(s2_defer_card_family_preview); /* 0xA07B44F5:"' in build
settings = (root / 'android/host/sims2_settings.c').read_text(encoding='utf-8')
for name in ('sub_A07B6484', 'sub_A07B2A6F'):
    body = function(settings, 'void ' + name + '(void)')
    assert body.index('s2_card_preview_cancel(self);') < body.index(name + '_lifted();')
assert 'return ui_fit_lot_info == owner;' in function(settings, 'int s2_preview_card_visible(')
print('PASS card preview production wiring: call site, native override, visibility, hide and detach cancellation')
