"""Execute the actual original-options preset and durable restore transaction in all editions."""
from pathlib import Path
import audio_probe,tempfile,json,sys
from check_virtual_query import function
root=Path(__file__).resolve().parents[1]
parts=[]
for name in ('edition_binding.h','graphics_preset.h','graphics_preset.c'):
    text=(root/'android/host'/name).read_text(encoding='utf-8')
    parts.append('\n'.join(line for line in text.splitlines() if not line.startswith('#include "') and line!='#include <unistd.h>'))
prelude=r'''
#include <assert.h>
#include <setjmp.h>
static jmp_buf crash;
static int kill_at,step;
static void checkpoint(void){if(kill_at&&++step==kill_at)longjmp(crash,1);}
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
static uint32_t g_esp=0xE0000,g_ecx,g_cur_func;
static int void_is_main_guest_thread(void){return 1;}
static uint64_t now;
static uint64_t void_monotonic_ns(void){return now;}
static int s2_setting_user_call(uint32_t from,uint32_t target){(void)from;(void)target;return 0;}
static void void_dispatch_add(uint32_t target,void (*callback)(void)){(void)target;(void)callback;}
typedef struct {int guard;} void_regs;
static void void_regs_save(void_regs *r){r->guard=17;}
static void void_regs_load(void_regs *r){assert(r->guard==17);}
static int void_vm_readable(uint32_t p,uint32_t n){return p&&n<=0x1000000u-(p&0xFFFFFF);}
static void original(void){}
static void (*void_dispatch_find(uint32_t p))(void){return p?original:0;}
static uint32_t void_galloc(uint32_t size){assert(size==64);return 0xD0000;}
static void void_gfree(uint32_t block){assert(block==0xD0000);}
static unsigned wait_logs;
static void void_log(const char *format,...){if(strstr(format,"graphics pending: Apply"))++wait_logs;}
typedef struct {const char *name,*element,*type,*value;} s2_xml_change;
static int profile_ok=1,restored_disk,cleanup_ok=1;
static unsigned writes,removals;
static int retire(const char *p){++removals;return cleanup_ok?remove(p):-1;}
#define remove retire
static int s2_xml_update(const char *p,const s2_xml_change *c,size_t n){
 assert(p&&n==10);for(size_t i=0;i<n;++i){assert(!strncmp(c[i].name,"option",6)&&atoi(c[i].value)==50+(int)i+(i>=6));}
 ++writes;if(profile_ok)restored_disk=1;checkpoint();return profile_ok;
}
static void s2_setting_restore_quality(int value){(void)value;assert(0);}
static int shared_minimal=-1,commit_ok=1;
static unsigned internal_depth;
static int s2_setting_read(const char *key,int fallback){assert(!strcmp(key,"s2MinimalGraphics"));return shared_minimal<0?fallback:shared_minimal;}
static int save(const char *key,int value,int mode,void *ctx){assert(!strcmp(key,"s2MinimalGraphics")&&!mode&&!internal_depth&&!ctx);if(!commit_ok)return -1;shared_minimal=value;checkpoint();return value;}
static int (*store)(const char*,int,int,void*)=save;
static void *store_context;
static void (*observer)(const char *,uint32_t);
static int valid(const char *key,int v){return (!strcmp(key,"s2MinimalGraphics")||!strcmp(key,"graphics.Reflection"))&&(v==0||v==1);}
static int store_owned(const char *key){(void)key;return 0;}
static int mirror_commit(const char *key,int v){(void)key;(void)v;return 1;}
static void s2_policy_committed(const char *key,int v){(void)key;(void)v;}
static void s2_setting_internal_begin(void){++internal_depth;}
static void s2_setting_internal_end(void){assert(internal_depth);--internal_depth;}
static uint32_t void_call_guest_this(uint32_t fn,uint32_t self,unsigned count,const uint32_t *args);
'''
commit=(root/'android/host/settings_commit.c').read_text(encoding='utf-8')
prelude+=function(commit,'int s2_setting_graphics_valid(')
prelude+=commit[commit.index('static _Thread_local struct {'):commit.index('int s2_setting_commit(')]
prelude+=function(commit,'int s2_setting_commit(')
settings=(root/'android/host/sims2_settings.c').read_text(encoding='utf-8')
request='minimal_requested = v;minimal_user_pending=1;minimal_retry=0;'
assert request in settings
pump='''
static int minimal_applying,minimal_requested=-1,minimal_resume,minimal_startup,minimal_user_pending,attempts;
static uint64_t minimal_retry;
static int apply_minimal_graphics(int on,int resume){
 ++attempts;
 if(minimal_user_pending){
  int result=s2_graphics_preset_user_try(on,NULL,NULL);
  if(result<0)return 0;
  minimal_user_pending=minimal_startup=minimal_resume=0;return 1;
 }
 return s2_graphics_preset_apply(on,resume,NULL,NULL);
}
static void request(int v){'''+request+'}\n'+function(settings,'static void graphics_tick(')
harness=r'''
static uint32_t values[OPTIONS],original_values[OPTIONS];
static unsigned live=1,available=1,applied,sets,fail_set,expire_set;
static int guard(void *scope){assert(scope==&live);return live;}
static int display_ready=1,service_ready=1,drop_service,expire_apply,change_manager;
static uint32_t manager_id=0x4000;
static uint32_t void_call_guest_this(uint32_t fn,uint32_t self,unsigned count,const uint32_t *args){
 const s2_graphics_binding *b=s2_graphics_binding_current();
 if(fn==b->app_get){assert(!self&&!count);return available?0x3000:0;}
 if(fn==b->text_begin+64){assert(self==0x3000&&!count);return display_ready?0x6000:0;}
 if(fn==b->text_begin+80){assert(self==0x6000&&!count);return service_ready?0x6200:0;}
 if(fn==b->apply){
  assert(display_ready&&service_ready&&MEM32(0x6318));assert(!self&&!count);++applied;
  if(expire_apply){live=0;expire_apply=0;}
  if(change_manager){manager_id=0x5000;change_manager=0;}
  checkpoint();return 0;
 }
 if(fn==b->text_begin+16){assert(self==0x3000&&!count);return manager_id;}
 assert(self==0x4000&&count==2);unsigned index=0;
 while(index<OPTIONS&&strcmp((char*)GPTR(args[0]),options[index].name))++index;assert(index<OPTIONS);
 if(fn==b->text_begin+32){MEM32(args[1])=index==6?0xFFFFFFFFu:values[index];return index!=6;}
 assert(fn==b->text_begin+48);++sets;
 if(fail_set&&index==2){fail_set=0;return 0;}
 values[index]=args[1];checkpoint();if(drop_service){service_ready=drop_service=0;}if(expire_set){live=0;expire_set=0;}return 1;
}
static void kill_matrix(const char *path,int on){
 for(int at=1;;++at){
  assert(at<40);
  shared_minimal=0;live=profile_ok=commit_ok=1;kill_at=0;
  memcpy(values,original_values,sizeof values);s2_graphics_preset_init(path);
  if(!on)assert(s2_graphics_preset_user_apply(1,guard,&live));
  restored_disk=0;step=0;kill_at=at;
  if(!setjmp(crash)){
   assert(s2_graphics_preset_user_apply(on,guard,&live));kill_at=0;
   if(on)assert(s2_graphics_preset_user_apply(0,guard,&live));
   assert(at>=14);printf("PASS %s kill boundaries=%d\n",on?"enable":"disable",at-1);break;
  }
  kill_at=0;internal_depth=0;
  /* Restart with the last profile revision. A kill may leave every applied
   * value in userProps even before the guest returns to its owner. */
  int snapshot=!access(snapshot_path,0);
  if(!snapshot&&!on)assert(restored_disk&&shared_minimal==0);
  if(restored_disk)memcpy(values,original_values,sizeof values);
  s2_graphics_preset_init(path);
  if(s2_graphics_preset_pending())assert(s2_graphics_preset_apply(s2_graphics_preset_desired(),0,guard,&live));
  assert(s2_graphics_preset_active()==shared_minimal);
  if(shared_minimal)assert(s2_graphics_preset_user_apply(0,guard,&live));
  for(unsigned i=0;i<OPTIONS;++i)assert(values[i]==original_values[i]);
  assert(access(snapshot_path,0));
 }
}
int main(void){
 const char *names[]={"legacy","castaway","petstories","lifestories"};
 for(unsigned edition=0;edition<4;++edition){
  shared_minimal=-1;commit_ok=1;
  assert(!_putenv_s("PORT_DISTRIBUTION",names[edition]));assert(!_putenv_s("PORT_OPTION_MINIMAL_GRAPHICS","1"));
  const s2_graphics_binding *b=s2_graphics_binding_current();
  memset(memory,0,sizeof memory);MEM32(0x3000)=0x3100;MEM32(0x3100+b->manager_slot)=b->text_begin+16;
 MEM32(0x3158)=b->text_begin+64;MEM32(0x6000)=0x6100;MEM32(0x6150)=b->text_begin+80;
 MEM32(0x6200)=0x6300;MEM32(0x6318)=b->text_begin+96;
  MEM32(0x4000)=0x4100;MEM32(0x4100+b->get_slot)=b->text_begin+32;MEM32(0x4100+b->set_slot)=b->text_begin+48;
  for(unsigned i=0;i<OPTIONS;++i)original_values[i]=values[i]=50+i;
  char path[1400];snprintf(path,sizeof path,"%s/%s-userProps.xml",DIRECTORY,names[edition]);s2_graphics_preset_init(path);
  assert(s2_graphics_preset_pending()&&!s2_graphics_preset_active());
  commit_ok=0;assert(!s2_graphics_preset_user_apply(0,guard,&live)&&s2_graphics_preset_pending());
  commit_ok=1;assert(s2_graphics_preset_user_apply(0,guard,&live)&&!s2_graphics_preset_pending());
  shared_minimal=-1;s2_graphics_preset_init(path);available=0;
  assert(!s2_graphics_preset_apply(1,0,guard,&live));available=1;
  display_ready=0;assert(!s2_graphics_preset_apply(1,0,guard,&live));display_ready=1;
  /* Actual PS/LS fault: manager readable, +58 succeeds, +50 returns NULL. */
  unsigned initial=sets,logs=wait_logs;uint32_t readable=0;
  assert(read_option(b,manager(b),0xD0000,0,&readable)&&readable==50);
  service_ready=0;
  for(unsigned n=0;n<12;n++)assert(!s2_graphics_preset_apply(1,0,guard,&live));
  assert(preset_pending&&access(snapshot_path,0)&&sets==initial&&!applied&&wait_logs==logs+1);
  service_ready=1;MEM32(0x6318)=0;assert(!s2_graphics_preset_apply(1,0,guard,&live));
  assert(access(snapshot_path,0)&&sets==initial&&!applied);MEM32(0x6318)=b->text_begin+96;
  drop_service=1;assert(!s2_graphics_preset_apply(1,0,guard,&live));
  assert(!memcmp(values,original_values,sizeof values)&&!applied&&preset_pending&&!access(snapshot_path,0));
  service_ready=1;
  fail_set=1;assert(!s2_graphics_preset_apply(1,0,guard,&live));assert(!access(snapshot_path,0));
  assert(!memcmp(values,original_values,sizeof values));
  assert(s2_graphics_preset_apply(1,0,guard,&live)&&s2_graphics_preset_active()&&!s2_graphics_preset_pending());
  for(unsigned i=0;i<OPTIONS;++i)assert(values[i]==(i==6?original_values[i]:options[i].minimum));
  unsigned before=sets;assert(s2_graphics_preset_apply(1,0,guard,&live)&&sets==before);
  service_ready=0;shared_minimal=0;s2_graphics_preset_init(path);
  assert(!s2_graphics_preset_apply(0,0,guard,&live)&&preset_pending&&sets==before&&!access(snapshot_path,0));
  shared_minimal=1;s2_graphics_preset_init(path);
  assert(!s2_graphics_preset_apply(1,1,guard,&live)&&preset_pending&&sets==before&&!access(snapshot_path,0));
  service_ready=1;assert(s2_graphics_preset_apply(1,1,guard,&live));
  puts("PASS readable options with missing +50 / +18, bounded diagnostics, resume and restore deferred, service loss rollback");
  fail_set=1;assert(!s2_graphics_preset_apply(0,0,guard,&live)&&s2_graphics_preset_active()&&!access(snapshot_path,0));
  assert(s2_graphics_preset_apply(0,0,guard,&live)&&!s2_graphics_preset_active()&&access(snapshot_path,0));
  for(unsigned i=0;i<OPTIONS;++i)assert(values[i]==original_values[i]);
  shared_minimal=0;available=0;assert(s2_graphics_preset_user_try(1,guard,&live)==-1&&shared_minimal==0);
  available=1;commit_ok=0;assert(s2_graphics_preset_user_try(1,guard,&live)==0);
  assert(!s2_graphics_preset_active()&&shared_minimal==0&&access(snapshot_path,0));
  commit_ok=1;assert(s2_graphics_preset_user_apply(1,guard,&live)&&shared_minimal==1);
  commit_ok=0;assert(!s2_graphics_preset_user_apply(0,guard,&live));
  assert(s2_graphics_preset_active()&&shared_minimal==1&&!access(snapshot_path,0));
  commit_ok=1;assert(s2_graphics_preset_user_apply(0,guard,&live)&&shared_minimal==0);
  assert(s2_graphics_preset_user_apply(1,guard,&live));shared_minimal=0;s2_graphics_preset_init(path);
  assert(s2_graphics_preset_pending()&&!s2_graphics_preset_desired());
  assert(s2_graphics_preset_apply(s2_graphics_preset_desired(),0,guard,&live)&&!s2_graphics_preset_active());
  expire_set=1;assert(!s2_graphics_preset_apply(1,0,guard,&live)&&!live&&!access(snapshot_path,0));live=1;
  assert(s2_graphics_preset_apply(1,1,guard,&live));assert(s2_graphics_preset_apply(0,0,guard,&live));
  for(unsigned i=0;i<OPTIONS;++i)assert(values[i]==original_values[i]);
  assert(applied==13);applied=0;
  shared_minimal=0;s2_graphics_preset_init(path);
  expire_set=1;assert(!s2_graphics_preset_user_apply(1,guard,&live));
  assert(!live&&preset_pending&&!preset_desired&&preset_snapshot&&!s2_graphics_preset_active());live=1;
  assert(!memcmp(values,original_values,sizeof values));
  expire_apply=1;assert(!s2_graphics_preset_user_apply(1,guard,&live)&&!live&&shared_minimal==0);
  assert(!memcmp(values,original_values,sizeof values));live=1;
  change_manager=1;assert(!s2_graphics_preset_user_apply(1,guard,&live)&&shared_minimal==0);
  assert(manager_id==0x5000&&preset_pending&&preset_snapshot);manager_id=0x4000;
  puts("PASS cancelled setter and Apply rollback immediately, replacement manager untouched");
  assert(s2_graphics_preset_apply(0,0,guard,&live)&&values[0]==50);
  assert(s2_graphics_preset_user_apply(1,guard,&live));s2_graphics_preset_init(path);commit_ok=0;
  assert(!s2_graphics_preset_user_apply(0,guard,&live)&&s2_graphics_preset_active()&&preset_snapshot);
  commit_ok=1;profile_ok=0;assert(!s2_graphics_preset_user_apply(0,guard,&live)&&preset_pending&&preset_snapshot);
  assert(values[0]==options[0].minimum&&shared_minimal==1); /* uncommitted Off still rolls back */
  profile_ok=1;assert(s2_graphics_preset_user_apply(0,guard,&live)&&!preset_pending);
  /* Shared Off arrived from a different edition. Failing storage must not
     alternate between low and original detail, even with repeated pumps. */
  assert(s2_graphics_preset_user_apply(1,guard,&live));shared_minimal=0;s2_graphics_preset_init(path);
  now=0;profile_ok=0;writes=removals=applied=0;
  assert(!s2_graphics_preset_apply(0,0,guard,&live));
  assert(applied==1&&writes==1&&values[0]==50&&preset_pending&&!access(snapshot_path,0));
  before=sets;
  for(unsigned i=0;i<30;i++)assert(!s2_graphics_preset_apply(0,0,guard,&live));
  assert(writes==1&&applied==1&&sets==before);
  now=1000000000;assert(!s2_graphics_preset_apply(0,0,guard,&live)&&writes==2);
  now=2000000000;assert(!s2_graphics_preset_apply(0,0,guard,&live)&&writes==2);
  now=3000000000;manager_id=0x5000;profile_ok=1;
  assert(!s2_graphics_preset_apply(0,0,guard,&live)&&writes==2&&removals==0);
  manager_id=0x4000;cleanup_ok=0;
  assert(!s2_graphics_preset_apply(0,0,guard,&live)&&writes==3&&removals==1&&!access(snapshot_path,0));
  cleanup_ok=1;assert(!s2_graphics_preset_apply(0,0,guard,&live)&&removals==1);
  now+=UINT64_C(4000000000);
  assert(s2_graphics_preset_apply(0,0,guard,&live)&&writes==3&&removals==2);
  assert(applied==1&&sets==before&&!preset_pending&&access(snapshot_path,0));
  puts("PASS committed Off retries XML and cleanup separately with backoff, retaining verified owner and values");
  for(int on=1;on>=0;--on){
   before=sets;applied=writes=removals=0;
   s2_setting_batch_begin(0);
   assert(s2_setting_commit("graphics.Reflection",0,0)==0&&batch.count==1);
   assert(!s2_graphics_preset_user_apply(on,guard,&live)&&batch.count==1);
   assert(!s2_graphics_preset_apply(on,0,guard,&live));
   s2_setting_batch_begin(1);
   assert(!s2_graphics_preset_user_apply(on,guard,&live));s2_setting_batch_end();
   assert(s2_setting_batch_decide(0));
   assert(!s2_graphics_preset_user_apply(on,guard,&live));s2_setting_batch_end();
   assert(shared_minimal==!on&&s2_graphics_preset_active()==!on&&!preset_pending);
   assert(before==sets&&!applied&&!writes&&!removals&&(!access(snapshot_path,0))==!on);
   assert(s2_graphics_preset_user_apply(on,guard,&live));
  }
  puts("PASS rejected original Apply, nested defaults and decided batch refuse Minimal before writes");
  kill_matrix(path,1);kill_matrix(path,0);
  assert(!_putenv_s("PORT_OPTION_MINIMAL_GRAPHICS",""));
  shared_minimal=-1;s2_graphics_preset_init(path);expire_set=1;
  assert(!s2_graphics_preset_user_apply(1,guard,&live));live=1;
  s2_graphics_preset_init(path);assert(preset_pending&&!preset_desired);
  choice_finished=1;attempts=0;now=minimal_retry=0;display_ready=0;
  graphics_tick();assert(attempts==1&&minimal_retry==1000000000);
  now=999999999;graphics_tick();assert(attempts==1);
  now=1000000000;graphics_tick();assert(attempts==2);
  display_ready=1;request(0);graphics_tick();
  assert(attempts==3&&!preset_pending&&!preset_snapshot&&shared_minimal==0&&values[0]==50);
  applied=0;
  puts("PASS interrupted first enable with absent key, owner retry backoff and immediate explicit Off");
  printf("PASS %s actual preset: native slots, unknown-property skip, durable originals, partial failure/retry, resume/restore and owner cancellation\n",names[edition]);
 }
 return 0;
}
'''.replace('access(','_access(')
scratch=Path(sys.argv[sys.argv.index('--scratch')+1]) if '--scratch' in sys.argv else None
if scratch:scratch.mkdir(parents=True,exist_ok=True);audio_probe.ROOT=scratch.resolve()
with tempfile.TemporaryDirectory(prefix='s2-preset-',dir=scratch) as name:
    # Each iteration must have its own Config directory, as on the device.
    for edition in ('legacy','castaway','petstories','lifestories'):(Path(name)/edition).mkdir()
    # The production snapshot name is intentionally identical within each profile.
    harness=harness.replace('"%s/%s-userProps.xml"','"%s/%s/userProps.xml"')
    parts[-1]=parts[-1].replace('preset_snapshot=preset_pending=1;', 'preset_snapshot=preset_pending=1;checkpoint();').replace(
        'preset_snapshot=0;choices_reset();','checkpoint();preset_snapshot=0;choices_reset();').replace(
        'actual!=target[i])goto done;', 'actual!=target[i])goto done;checkpoint();')
    source='#define DIRECTORY '+json.dumps(name)+'\n'+prelude+'\n'.join(parts)+pump+harness
    audio_probe.compile_probe('graphics-preset',source,{},('/experimental:c11atomics',),run_timeout=60)
