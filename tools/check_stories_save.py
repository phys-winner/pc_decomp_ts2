"""Execute the actual Stories whole-save recognizer with synthetic native frames."""
from pathlib import Path
import audio_probe
from check_castaway_save import c_function
root=Path(__file__).resolve().parents[1]
parts=[]
for name in ('edition_binding.h','save_signal.h','save_signal.c'):
 text=(root/'android/host'/name).read_text()
 parts.append('\n'.join(line for line in text.splitlines() if not line.startswith('#include "')))
parts.append(c_function((root/'android/host/files.c').read_text(encoding='utf-8'),'int void_files_neighborhood_active(int interaction)'))
source=r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static unsigned char memory[0x1000000];
#define P(a) (memory+((uint32_t)(a)&0xFFFFFF))
#define MEM8(a) (*P(a))
#define MEM32(a) (*(uint32_t*)P(a))
static uint32_t denied;
static int void_vm_readable(uint32_t p,uint32_t n){return p&&n<=0x1000000u-(p&0xFFFFFF)&&!(denied&&p<=denied&&denied-p<n);}
static unsigned file_handles_ready,neighborhood_clean,neighborhood_saved;
static unsigned enters,leaves,markers,allow_marker=1;
static uint64_t neighborhood_last_mutation;
static char neighborhood_mutation_path[1200];
static void void_machine_enter(void){++enters;}
static void void_machine_leave(void){++leaves;}
static uint64_t neighborhood_millis(void){return 1234;}
static int neighborhood_marker(const char *state){assert(!strcmp(state,"running"));++markers;return allow_marker;}
static void void_log(const char *format,...){(void)format;}
PRODUCTION
int main(void){
 assert(void_files_neighborhood_active(1)&&!enters&&!leaves);file_handles_ready=1;
 neighborhood_saved=1;assert(void_files_neighborhood_active(0)&&neighborhood_saved&&!markers);
 assert(void_files_neighborhood_active(1)&&!neighborhood_saved&&neighborhood_last_mutation==1234&&!markers);
 neighborhood_clean=neighborhood_saved=1;allow_marker=0;
 assert(!void_files_neighborhood_active(1)&&neighborhood_clean&&neighborhood_saved&&markers==1);
 allow_marker=1;assert(void_files_neighborhood_active(0)&&!neighborhood_clean&&!neighborhood_saved&&markers==2&&enters==leaves);
 const char *names[]={"legacy","castaway","petstories","lifestories"};
 for(unsigned ed=0;ed<4;++ed){_putenv_s("PORT_DISTRIBUTION",names[ed]);
  if(ed<2){assert(!s2_save_signal_server_global());assert(s2_save_signal_result(0,0,0,0)==-1);continue;}
  const save_binding *b=save_edition();uint32_t frame=0x500,service=0x700,msg=0x900;
  memset(memory,0,sizeof memory);MEM32(b->server_global)=service;MEM32(msg+0xC)=0x6CCE5438;
  MEM8(frame-4)=b->publication_state;MEM8(frame-b->hood_result)=MEM8(frame-b->lot_result)=1;
  assert(s2_save_signal_server_global()==b->server_global);
  assert(s2_save_signal_result(b->caller,service,frame,msg)==1);
  MEM8(frame-b->hood_result)=0;assert(s2_save_signal_result(b->caller,service,frame,msg)==0);MEM8(frame-b->hood_result)=1;
  MEM8(frame-b->lot_result)=0;assert(s2_save_signal_result(b->caller,service,frame,msg)==0);MEM8(frame-b->lot_result)=1;
  MEM8(frame-b->lot_result)=2;assert(s2_save_signal_result(b->caller,service,frame,msg)==-1);MEM8(frame-b->lot_result)=1;
  MEM8(frame-4)=0x88;assert(s2_save_signal_result(b->caller,service,frame,msg)==-1);MEM8(frame-4)=b->publication_state;
  assert(s2_save_signal_result(b->caller+1,service,frame,msg)==-1);
  assert(s2_save_signal_result(b->caller,service+4,frame,msg)==-1);
  MEM32(msg+0xC)=0;assert(s2_save_signal_result(b->caller,service,frame,msg)==-1);MEM32(msg+0xC)=0x6CCE5438;
  denied=frame-b->hood_result;assert(s2_save_signal_result(b->caller,service,frame,msg)==-1);denied=0;
  assert(s2_save_signal_result(b->caller,service,0,msg)==-1);
 }
 puts("PASS actual Stories whole-Save recognizer: both tables, normalized success/failure, earlier notification/owner/caller/address rejection");return 0;
}
'''.replace('PRODUCTION','\n'.join(parts))
audio_probe.compile_probe('stories-save',source,{},compiler_override=audio_probe.CLANG,extra_flags=('/clang:--target=x86_64-pc-windows-msvc',))
