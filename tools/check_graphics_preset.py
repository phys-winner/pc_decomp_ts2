"""Execute the actual original-options preset and durable restore transaction in all editions."""
from pathlib import Path
import audio_probe,tempfile,json
root=Path(__file__).resolve().parents[1]
parts=[]
for name in ('edition_binding.h','graphics_preset.h','graphics_preset.c'):
    text=(root/'android/host'/name).read_text(encoding='utf-8')
    parts.append('\n'.join(line for line in text.splitlines() if not line.startswith('#include "') and line!='#include <unistd.h>'))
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
typedef struct {int guard;} void_regs;
static void void_regs_save(void_regs *r){r->guard=17;}
static void void_regs_load(void_regs *r){assert(r->guard==17);}
static int void_vm_readable(uint32_t p,uint32_t n){return p&&n<=0x1000000u-(p&0xFFFFFF);}
static void original(void){}
static void (*void_dispatch_find(uint32_t p))(void){return p?original:0;}
static uint32_t void_galloc(uint32_t size){assert(size==64);return 0xD0000;}
static void void_gfree(uint32_t block){assert(block==0xD0000);}
static void void_log(const char *format,...){(void)format;}
static int shared_minimal=-1,commit_ok=1;
static unsigned internal_depth;
static int s2_setting_read(const char *key,int fallback){assert(!strcmp(key,"s2MinimalGraphics"));return shared_minimal<0?fallback:shared_minimal;}
static int s2_setting_commit(const char *key,int value,int migrate){assert(!strcmp(key,"s2MinimalGraphics")&&!migrate&&!internal_depth);if(!commit_ok)return -1;return shared_minimal=value;}
static void s2_setting_internal_begin(void){++internal_depth;}
static void s2_setting_internal_end(void){assert(internal_depth);--internal_depth;}
static uint32_t void_call_guest_this(uint32_t fn,uint32_t self,unsigned count,const uint32_t *args);
'''
harness=r'''
static uint32_t values[OPTIONS],original_values[OPTIONS];
static unsigned live=1,available=1,applied,sets,fail_set,expire_set;
static int guard(void *scope){assert(scope==&live);return live;}
static uint32_t void_call_guest_this(uint32_t fn,uint32_t self,unsigned count,const uint32_t *args){
 const s2_graphics_binding *b=s2_graphics_binding_current();
 if(fn==b->app_get){assert(!self&&!count);return available?0x3000:0;}
 if(fn==b->apply){assert(!self&&!count);++applied;return 0;}
 if(fn==b->text_begin+16){assert(self==0x3000&&!count);return 0x4000;}
 assert(self==0x4000&&count==2);unsigned index=0;
 while(index<OPTIONS&&strcmp((char*)GPTR(args[0]),options[index].name))++index;assert(index<OPTIONS);
 if(fn==b->text_begin+32){MEM32(args[1])=index==6?0xFFFFFFFFu:values[index];return index!=6;}
 assert(fn==b->text_begin+48);++sets;
 if(fail_set&&index==2){fail_set=0;return 0;}
 values[index]=args[1];if(expire_set){live=0;expire_set=0;}return 1;
}
int main(void){
 const char *names[]={"legacy","castaway","petstories","lifestories"};
 for(unsigned edition=0;edition<4;++edition){
  shared_minimal=-1;commit_ok=1;
  assert(!_putenv_s("PORT_DISTRIBUTION",names[edition]));assert(!_putenv_s("PORT_OPTION_MINIMAL_GRAPHICS","1"));
  const s2_graphics_binding *b=s2_graphics_binding_current();
  memset(memory,0,sizeof memory);MEM32(0x3000)=0x3100;MEM32(0x3100+b->manager_slot)=b->text_begin+16;
  MEM32(0x4000)=0x4100;MEM32(0x4100+b->get_slot)=b->text_begin+32;MEM32(0x4100+b->set_slot)=b->text_begin+48;
  for(unsigned i=0;i<OPTIONS;++i)original_values[i]=values[i]=50+i;
  char path[1400];snprintf(path,sizeof path,"%s/%s-userProps.xml",DIRECTORY,names[edition]);s2_graphics_preset_init(path);
  assert(s2_graphics_preset_pending()&&!s2_graphics_preset_active());available=0;
  assert(!s2_graphics_preset_apply(1,0,guard,&live));available=1;
  fail_set=1;assert(!s2_graphics_preset_apply(1,0,guard,&live));assert(!access(snapshot_path,0));
  assert(s2_graphics_preset_apply(1,0,guard,&live)&&s2_graphics_preset_active()&&!s2_graphics_preset_pending());
  for(unsigned i=0;i<OPTIONS;++i)assert(values[i]==(i==6?original_values[i]:options[i].minimum));
  unsigned before=sets;assert(s2_graphics_preset_apply(1,0,guard,&live)&&sets==before);
  fail_set=1;assert(!s2_graphics_preset_apply(0,0,guard,&live)&&s2_graphics_preset_active()&&!access(snapshot_path,0));
  assert(s2_graphics_preset_apply(0,0,guard,&live)&&!s2_graphics_preset_active()&&access(snapshot_path,0));
  for(unsigned i=0;i<OPTIONS;++i)assert(values[i]==original_values[i]);
  shared_minimal=0;commit_ok=0;assert(!s2_graphics_preset_user_apply(1,guard,&live));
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
  printf("PASS %s actual preset: native slots, unknown-property skip, durable originals, partial failure/retry, resume/restore and owner cancellation\n",names[edition]);
 }
 assert(applied==48);return 0;
}
'''.replace('access(','_access(')
with tempfile.TemporaryDirectory(prefix='s2-preset-') as name:
    # Each iteration must have its own Config directory, as on the device.
    for edition in ('legacy','castaway','petstories','lifestories'):(Path(name)/edition).mkdir()
    # The production snapshot name is intentionally identical within each profile.
    harness=harness.replace('"%s/%s-userProps.xml"','"%s/%s/userProps.xml"')
    source='#define DIRECTORY '+json.dumps(name)+'\n'+prelude+'\n'.join(parts)+harness
    audio_probe.compile_probe('graphics-preset',source,{},('/experimental:c11atomics',))
