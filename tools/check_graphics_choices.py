"""Execute original-quality transactions, distinct from preset and Any-property paths."""
from pathlib import Path
import argparse,json,tempfile
import audio_probe
from check_virtual_query import function
ROOT=Path(__file__).resolve().parents[1]

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--scratch',type=Path,default=ROOT/'build/check-graphics-choices')
    args=ap.parse_args();args.scratch.mkdir(parents=True,exist_ok=True);audio_probe.ROOT=args.scratch.resolve()
    prelude=r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdatomic.h>
#include <io.h>
#define fsync _commit
#define fileno _fileno
#define unlink _unlink
static unsigned char memory[0x1000000];
#define GPTR(a) (memory+((uint32_t)(a)&0xFFFFFF))
#define MEM32(a) (*(uint32_t*)GPTR(a))
#define MEM8(a) (*(uint8_t*)GPTR(a))
static uint32_t g_esp=0xE0000,g_ecx,g_eax,g_cur_func,last_target;
typedef struct {uint32_t sp,cx,ax,fn;} void_regs;
static void void_regs_save(void_regs *r){*r=(void_regs){g_esp,g_ecx,g_eax,g_cur_func};}
static void void_regs_load(void_regs *r){g_esp=r->sp;g_ecx=r->cx;g_eax=r->ax;g_cur_func=r->fn;}
static int void_vm_readable(uint32_t p,uint32_t n){return p&&n<=0x1000000u-(p&0xFFFFFF);}
static void void_log(const char *format,...){(void)format;}
static uint32_t void_galloc(uint32_t n){assert(n==64);return 0xD0000;}
static void void_gfree(uint32_t block){assert(block==0xD0000);}
static int void_is_main_guest_thread(void){return 1;}
static uint64_t now=2000000000;
static uint64_t void_monotonic_ns(void){return now;}
static unsigned internal_depth;
static void s2_setting_internal_begin(void){++internal_depth;}
static void s2_setting_internal_end(void){assert(internal_depth);--internal_depth;}
static int s2_setting_read(const char *,int);
static int s2_setting_commit(const char *,int,int);
static int s2_setting_user_call(uint32_t origin,uint32_t target){return !internal_depth&&g_cur_func==origin&&last_target==target&&MEM32(g_esp)==0xDEAD0000;}
typedef struct {const char *name,*element,*type,*value;} s2_xml_change;
static int s2_xml_update(const char *p,const s2_xml_change *c,size_t n){assert(p&&c&&n);return 1;}
static void s2_setting_restore_quality(int);
static void native_set(void);
static void stub(void){}
static void (*installed)(void);
static uint32_t setter_address;
static void (*void_dispatch_find(uint32_t p))(void){return p==setter_address?(installed?installed:native_set):p?stub:0;}
static void void_dispatch_add(uint32_t target,void (*callback)(void)){assert(target==setter_address);installed=callback;}
static uint32_t void_call_guest_this(uint32_t,uint32_t,unsigned,const uint32_t*);
'''
    prelude+=function((ROOT/'android/host/settings_commit.c').read_text(encoding='utf-8'),'int s2_setting_graphics_valid(')
    commit=(ROOT/'android/host/settings_commit.c').read_text(encoding='utf-8')
    prelude+=r"""
static int store(const char *,int,int,void *);
static void *store_context;
static void (*observer)(const char *,uint32_t);
static int store_owned(const char *key){(void)key;return 0;}
static int mirror_commit(const char *key,int v){(void)key;(void)v;return 1;}
static void s2_policy_committed(const char *key,int v){(void)key;(void)v;}
"""+commit[commit.index('static _Thread_local struct {'):commit.index('int s2_setting_commit(')]
    production=''
    for name in ('edition_binding.h','graphics_preset.h','graphics_preset.c'):
        text=(ROOT/'android/host'/name).read_text(encoding='utf-8')
        production+='\n'.join(l for l in text.splitlines() if not l.startswith('#include "') and l!='#include <unistd.h>')+'\n'
    harness=r'''
static int lose_readback,lose_owner,shared_minimal;
static uint32_t manager_id=0x4000;
static int requested[8],save_ok=1,available=1,unknown=-1,native_reject;
static uint32_t actual[8];static unsigned stores,sets,applies;
static int s2_setting_read(const char *key,int fallback){if(!strcmp(key,"s2MinimalGraphics"))return shared_minimal;assert(!strncmp(key,"graphics.",9));int i=choice_index(key+9);assert(i>=0);return requested[i]<0?fallback:requested[i];}
static int s2_setting_commit(const char *key,int value,int migrate){assert(!internal_depth&&!migrate&&!strncmp(key,"graphics.",9));assert(s2_setting_graphics_valid(key,value));if(batch.depth)return stage(key,value);int i=choice_index(key+9);assert(i>=0);++stores;if(!save_ok)return -1;return requested[i]=value;}
static void s2_setting_restore_quality(int v){stage("graphics.SoundQuality",v);}
static int store(const char *packet,int defaults,int mode,void *unused){
 assert(mode==3&&!unused);++stores;if(!save_ok)return -1;
 int mask=0;char copy[256];strcpy(copy,packet);int bit=1;
 for(char *p=strtok(copy,",");p;p=strtok(NULL,","),bit<<=1){
  char *eq=strchr(p,'=');assert(eq);*eq=0;int i=choice_index(p+9);assert(i>=0);
  if(!defaults||requested[i]>=0){requested[i]=atoi(eq+1);mask|=bit;}
 }
 return mask;
}
static void native_set(void){
 assert(g_ecx==manager_id);int i=choice_index((char*)GPTR(MEM32(g_esp+4)));assert(i>=0);++sets;
 if(!native_reject)actual[i]=MEM32(g_esp+8);native_reject=0;g_esp+=12;g_eax=0x77777777;
}
static int display_ready=1,service_ready=1,drop_service;
static uint32_t void_call_guest_this(uint32_t fn,uint32_t self,unsigned count,const uint32_t *args){
 const s2_graphics_binding *b=s2_graphics_binding_current();
 if(fn==b->app_get){assert(!self&&!count);return available?0x3000:0;}
 if(fn==b->text_begin+64){assert(self==0x3000&&!count);return display_ready?0x6000:0;}
 if(fn==b->text_begin+80){assert(self==0x6000&&!count);return service_ready?0x6200:0;}
 if(fn==b->apply){assert(display_ready&&service_ready&&MEM32(0x6318));assert(!self&&!count&&internal_depth);++applies;if(lose_owner)available=0;return 0;}
 if(fn==b->text_begin+16){assert(self==0x3000&&!count);return manager_id;}
 assert(self==manager_id&&count==2);int i=choice_index((char*)GPTR(args[0]));
 if(i<0){assert(fn==b->text_begin+32);MEM32(args[1])=UINT32_MAX;return 0;}
 if(fn==b->text_begin+32){MEM32(args[1])=i==unknown?UINT32_MAX:actual[i];return i!=unknown;}
 assert(fn==setter_address);void_regs saved;void_regs_save(&saved);
 g_esp=0xC0000;g_ecx=self;MEM32(g_esp)=0xDEAD0000;MEM32(g_esp+4)=args[0];MEM32(g_esp+8)=args[1];void_dispatch_find(fn)();
 if(lose_readback){unknown=i;lose_readback=0;native_reject=1;} /* Also refuse undo, so Apply remains owed. */
 if(drop_service){drop_service=service_ready=0;}
 assert(g_esp==0xC000C);void_regs_load(&saved);return 0;
}
static void user(unsigned index,uint32_t value,int trusted){
 g_esp=0xE0000;g_ecx=manager_id;g_eax=0x1234;static const uint32_t resets[]={0xA064EC93,0x5096EE,0x4F9F39,0x4E6915};g_cur_func=trusted==4?resets[TEST_ED]:trusted==3?sound_slider[TEST_ED]:trusted==2?choice_apply[TEST_ED]:trusted?choice_click[TEST_ED]:0x999;
 last_target=setter_address;MEM32(g_esp)=0xDEAD0000;MEM32(g_esp+4)=0xD0100;MEM32(g_esp+8)=value;
 snprintf((char*)GPTR(0xD0100),48,"%s",choice_names[index]);installed();
 assert(g_esp==0xE000C&&g_ecx==manager_id&&g_eax==0x77777777);
}
static void tick(void){now+=2000000000;s2_graphics_choices_tick();}
int main(void){
 const char *names[]={"legacy","castaway","petstories","lifestories"};assert(!_putenv_s("PORT_DISTRIBUTION",names[TEST_ED]));
 const s2_graphics_binding *b=s2_graphics_binding_current();setter_address=b->text_begin+48;
 MEM32(0x3000)=0x3100;MEM32(0x3100+b->manager_slot)=b->text_begin+16;
 MEM32(0x3158)=b->text_begin+64;MEM32(0x6000)=0x6100;MEM32(0x6150)=b->text_begin+80;
 MEM32(0x6200)=0x6300;MEM32(0x6318)=b->text_begin+96;
 MEM32(0x4000)=0x4100;MEM32(0x4100+b->get_slot)=b->text_begin+32;MEM32(0x4100+b->set_slot)=setter_address;
 for(unsigned i=0;i<8;i++){requested[i]=-1;actual[i]=i==3?2:i==5||i==6?0:1;}
 s2_graphics_preset_init("fixture-only");available=0;tick();assert(!installed&&!sets&&!stores);
 available=1;display_ready=0;requested[0]=3;tick();assert(!sets&&!choice_finished);
 display_ready=1;service_ready=0;tick();assert(!sets&&!applies&&!choice_finished);
 service_ready=1;MEM32(0x6318)=0;tick();assert(!sets&&!applies&&!choice_finished);
 MEM32(0x6318)=b->text_begin+96;
 requested[0]=-1;tick();assert(installed&&!sets&&!stores&&choice_finished);
 user(0,3,1);assert(actual[0]==3&&requested[0]==3&&stores==1);
 user(0,1,0);assert(actual[0]==1&&requested[0]==3&&stores==1);
 save_ok=0;unsigned before=sets;user(0,2,1);assert(actual[0]==1&&requested[0]==3&&sets==before+2&&stores==2);save_ok=1;
 native_reject=1;before=stores;user(0,2,1);assert(actual[0]==1&&requested[0]==3&&stores==before);
 available=0;user(0,2,1);assert(actual[0]==2&&requested[0]==3&&stores==before);available=1;
 s2_graphics_preset_init("fixture-only");before=stores;tick();assert(actual[0]==3&&requested[0]==3&&stores==before&&applies==1);
 s2_graphics_preset_init("fixture-only");atomic_store(&preset_active,1);actual[0]=1;before=sets;tick();assert(actual[0]==1&&requested[0]==3&&sets==before);
 atomic_store(&preset_active,0);s2_graphics_preset_init("fixture-only");unknown=0;tick();assert(!choice_finished&&requested[0]==3);
 unknown=-1;s2_setting_batch_begin(0);before=sets;tick();
 assert(sets==before&&!choice_finished);assert(s2_setting_batch_decide(0));s2_setting_batch_end();
 tick();assert(choice_finished&&actual[0]==3&&requested[0]==3);
 for(unsigned i=0;i<8;i++){
  char key[48];snprintf(key,sizeof key,"graphics.%s",choice_names[i]);
  assert(s2_setting_graphics_valid(key,(int)actual[i]));assert(!s2_setting_graphics_valid(key,-1));assert(!s2_setting_graphics_valid(key,4));
 }
 /* Pending restore must not consume or overwrite newer shared choices. */
 FILE *file=fopen(PROFILE "/port-graphics-before-minimal.txt","w");assert(file);fprintf(file,"MaterialDetail 1\n");fclose(file);
 actual[0]=1;requested[0]=3;s2_graphics_preset_init(PROFILE "/userProps.xml");
 unsigned oldap=applies;tick();assert(actual[0]==1&&applies==oldap&&s2_graphics_preset_pending());
 assert(s2_graphics_preset_apply(0,0,NULL,NULL));tick();
 assert(choice_finished&&actual[0]==3&&requested[0]==3&&applies==oldap+2);
 /* A fresh enable captures the projected value. Resume must never raise it. */
 shared_minimal=1;actual[0]=1;s2_graphics_preset_init(PROFILE "/userProps.xml");tick();assert(actual[0]==3);
 assert(s2_graphics_preset_apply(1,0,NULL,NULL)&&actual[0]==1);
 s2_graphics_preset_init(PROFILE "/userProps.xml");tick();assert(actual[0]==1);
 assert(s2_graphics_preset_apply(1,1,NULL,NULL));assert(s2_graphics_preset_apply(0,0,NULL,NULL)&&actual[0]==3);
 shared_minimal=0;
 /* Missing later option: preflight first. Lost readback: retry Apply even if all values match. */
 actual[0]=1;requested[1]=(int)actual[1];unknown=1;s2_graphics_preset_init("fixture-only");
 oldap=applies;tick();assert(!choice_finished&&actual[0]==1&&applies==oldap);
 unknown=-1;lose_readback=1;tick();assert(!choice_finished&&actual[0]==3&&applies==oldap);
 unknown=-1;before=sets;tick();tick();assert(choice_finished&&sets==before&&applies==oldap+1);
 actual[0]=1;lose_readback=1;s2_graphics_preset_init("fixture-only");tick();assert(!choice_finished&&actual[0]==3);
 unknown=-1;manager_id=0x5000;MEM32(manager_id)=0x4100;tick();assert(choice_finished&&applies==oldap+1);
 actual[0]=1;lose_owner=1;s2_graphics_preset_init("fixture-only");tick();assert(!choice_finished&&applies==oldap+2);
 before=sets;lose_owner=0;available=1;tick();assert(choice_finished&&sets==before&&applies==oldap+3);
 puts("PASS restore reconciliation, fresh capture, resume, preflight, lost readback Apply and manager replacement");
 unsigned apply_stores=stores;s2_setting_batch_begin(0);user(0,2,2);assert(requested[0]==3);assert(s2_setting_batch_decide(1));s2_setting_batch_end();assert(actual[0]==2&&requested[0]==2&&stores==apply_stores+1);
 save_ok=0;s2_setting_batch_begin(0);user(0,1,2);assert(!s2_setting_batch_decide(1));user(0,2,2);s2_setting_batch_end();assert(actual[0]==2&&requested[0]==2&&stores==apply_stores+2);save_ok=1;
 before=stores;user(7,2,1);assert(stores==before&&requested[7]<0);
 user(7,3,3);assert(stores==before+1&&requested[7]==3);
 save_ok=0;user(7,1,3);assert(actual[7]==3&&requested[7]==3);save_ok=1;
 actual[7]=1;s2_graphics_preset_init("fixture-only");tick();assert(actual[7]==3);
 s2_setting_batch_begin(1);user(7,2,4);assert(requested[7]==3);s2_setting_batch_end();assert(requested[7]==2);
 shared_minimal=0;requested[4]=3;actual[4]=3;s2_graphics_preset_init(PROFILE "/userProps.xml");
 assert(s2_graphics_preset_apply(1,0,NULL,NULL));
 for(int k=0;k<3;k++){
  before=stores;s2_setting_batch_begin(0);user(4,2,2);user(5,1,2);
  assert(requested[4]==3&&requested[5]<0&&stores==before);
  if(k<2){assert(s2_setting_batch_decide(0));user(4,1,2);user(5,0,2);}
  s2_setting_batch_end();assert(stores==before&&requested[4]==3&&requested[5]<0);
 }
 actual[6]=0;requested[6]=1;actual[7]=1;requested[7]=3;shared_minimal=1;
 s2_graphics_preset_init(PROFILE "/userProps.xml");tick();assert(actual[6]==1&&actual[7]==3&&choice_finished);
 assert(s2_graphics_preset_apply(0,0,NULL,NULL));tick();assert(actual[4]==3&&requested[4]==3);
 actual[0]=3;shared_minimal=0;s2_graphics_preset_init(PROFILE "/userProps.xml");lose_readback=1;
 assert(!s2_graphics_preset_user_apply(1,NULL,NULL));assert(preset_pending&&preset_snapshot&&!preset_desired);
 unknown=-1;assert(s2_graphics_preset_apply(preset_desired,0,NULL,NULL));assert(actual[0]==3&&!preset_pending);
 puts("PASS No, timeout, lost decision, masked and absent keys, audio reset, resume independent keys and failed-enable recovery");
 actual[0]=actual[1]=1;requested[0]=requested[1]=3;oldap=applies;
 s2_graphics_preset_init("fixture-only");drop_service=1;tick();
 assert(!choice_finished&&actual[0]==1&&actual[1]==1&&applies==oldap);
 service_ready=1;tick();assert(choice_finished&&actual[0]==3&&actual[1]==3&&applies==oldap+1);
 puts("PASS replay with no +50 / +18 service, service loss between setters, atomic retry");
 printf("PASS %s actual graphics quality: original direct and changed-only Apply origins, typed domains, user-only persistence, failed native/store writes, exact native rollback, startup replay, unknown/replaced owner refusal, preset intent retained\n",names[TEST_ED]);return 0;
}
'''
    for ed in range(4):
        with tempfile.TemporaryDirectory(dir=args.scratch) as profile:
            source='#define PROFILE '+json.dumps(Path(profile).resolve().as_posix())+'\n'+prelude+production+harness
            audio_probe.compile_probe('graphics-choices-'+str(ed),source,{},
                ['/experimental:c11atomics','/DTEST_ED='+str(ed)])

if __name__=='__main__':main()
