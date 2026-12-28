"""Actual changed()/shared-native transaction -> real locked Java store, fresh JVM per call."""
from pathlib import Path
import concurrent.futures,json,subprocess,sys,tempfile
import audio_probe
from check_touch import JDK
from check_virtual_query import function

root=Path(__file__).resolve().parents[1]
parts=[]
for name in ('edition_binding.h','settings_policy.h','settings_commit.h','graphics_preset.h','settings_xml.h','settings_policy.c','settings_commit.c'):
    text=(root/'android/host'/name).read_text(encoding='utf-8')
    parts.append('\n'.join(line for line in text.splitlines() if not line.startswith('#include "')))
# The engine's own recorders: host sources (RECOMP_TRACE) write a ring and move the index, lifted code writes the last slot.
import re
types=(root/'android/runtime/recomp_types.h').read_text(encoding='utf-8')
recorders=re.search(r'#ifdef RECOMP_TRACE\n(#define RECOMP_ICALL_RECORD.*?)#else\n(#define RECOMP_ICALL_RECORD.*?)#endif',types,re.S)
recorders=recorders[1].replace('RECOMP_ICALL_RECORD','HOST_ICALL_RECORD')+recorders[2].replace('RECOMP_ICALL_RECORD','LIFTED_ICALL_RECORD')
# Both build modes of the reader (--trace defines S2_CRT_LIFT_TRACE for the host); ring_trace selects one.
reader=function(parts[-1],'static void last_indirect_call(')
modes=[reader.replace('last_indirect_call',name,1) for name in ('last_call_slot','last_call_ring')]
parts[-1]=parts[-1].replace(reader,'#undef S2_CRT_LIFT_TRACE\n'+modes[0]+'\n#define S2_CRT_LIFT_TRACE 1\n'+modes[1]+
    '\n#undef S2_CRT_LIFT_TRACE\nstatic unsigned ring_trace;\nstatic void last_indirect_call(uint32_t *from,uint32_t *target){(ring_trace?last_call_ring:last_call_slot)(from,target);}',1)
native=(root/'android/host/sims2_settings.c').read_text(encoding='utf-8')
changed=function(native,'static void changed(const char *key')
java={
 'android/content/Context.java':'''package android.content;public class Context{private final java.io.File file;public Context(java.io.File f){file=f;}public java.io.File getFilesDir(){return file;}}''',
 'org/sims2/port/launcher/Work.java':'''package org.sims2.port.launcher;final class Work{static void warn(String s,Throwable e){System.err.println("expected store rejection: "+e.getClass().getSimpleName());}}''',
 'org/sims2/port/NativeStoreProbe.java':'''package org.sims2.port;
public class NativeStoreProbe {public static void main(String[] args)throws Exception{
 android.content.Context c=new android.content.Context(new java.io.File(args[0]));NativeSettings.initialize(c);
 int result=NativeSettings.commit(args[1],Integer.parseInt(args[2]),Integer.parseInt(args[3]));
 try(java.io.FileOutputStream out=new java.io.FileOutputStream(args[4])){out.write(Integer.toString(result).getBytes("US-ASCII"));}
}}'''}
java['org/sims2/port/NativeSettings.java']=(root/'android/app/src/org/sims2/port/NativeSettings.java').read_text(encoding='utf-8')
java['org/sims2/port/launcher/NativeChoices.java']=(root/'android/app/src/org/sims2/port/launcher/NativeChoices.java').read_text(encoding='utf-8')
java['org/sims2/port/launcher/State.java']=(root/'android/launcher/android/src/port/launcher/State.java').read_text(encoding='utf-8').replace('package port.launcher;','package org.sims2.port.launcher;',1)
prelude=r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <process.h>
#include <direct.h>
#include <io.h>
typedef int pthread_mutex_t;
#define PTHREAD_MUTEX_INITIALIZER 0
static int pthread_mutex_lock(int *p){assert(!*p);*p=1;return 0;}
static int pthread_mutex_unlock(int *p){assert(*p);*p=0;return 0;}
static unsigned char memory[65536];
#define GPTR(a) (memory+(a))
static uint32_t sound_vt,sound_fn,sound_method,sound_calls,sound_group,sound_value;
static uint32_t *word(uint32_t p){if(p==sound_vt+0xCC&&sound_vt)return &sound_method;assert(p<sizeof memory-3);return(uint32_t*)GPTR(p);}
#define MEM32(a) (*word(a))
static uint32_t g_esp,g_eax,g_ecx,g_cur_func,g_ebp;
#define ICALL_TRACE_SIZE 128
#define RECOMP_RETADDR 0xDEAD0000u
static uint32_t g_icall_trace[ICALL_TRACE_SIZE],g_icall_from[ICALL_TRACE_SIZE],g_icall_trace_idx;
typedef struct {uint32_t esp,eax,ecx,caller,ebp;} void_regs;
static void void_regs_save(void_regs *r){*r=(void_regs){g_esp,g_eax,g_ecx,g_cur_func,g_ebp};}
static void void_regs_load(void_regs *r){g_esp=r->esp;g_eax=r->eax;g_ecx=r->ecx;g_cur_func=r->caller;g_ebp=r->ebp;}
typedef void (*void_fn)(void);
static int void_vm_readable(uint32_t p,uint32_t n){return (p==sound_vt+0xCC&&sound_vt&&n==4)||(p&&p<sizeof memory&&n<=sizeof memory-p);}
static unsigned fixture_ed,fixture_uint,notifications,notification_value;
static void original_set(void);
void s2_setting_property(void (*)(void),int,uint32_t);
static int notifier(uint32_t p){return p==0xA0C299E2||p==0xE6FF8E||p==0xE032ED||p==0xD927BC;}
static void getter_stub(void){}
static void_fn void_dispatch_find(uint32_t p){return notifier(p)||p==sound_fn||p==0xA01BF670||p==0xE4FBBD||p==0xDE3B5A||p==0xD7334F?getter_stub:0;}
static uint32_t void_call_guest_this(uint32_t fn,uint32_t self,int n,const uint32_t *args){
 if(notifier(fn)){
  assert(self==0x2000&&n==2&&args[0]==0x3000&&args[1]==0x4000);++notifications;
  notification_value=MEM32(args[1]+4);g_esp=0x9000;MEM32(g_esp+4)=args[0];MEM32(g_esp+8)=args[1];
  s2_setting_property(original_set,fixture_ed==0,fixture_uint);return 1;
 }
 if(fn==sound_fn){assert(self==0x6000&&n==2&&args[1]<=1);++sound_calls;sound_group=args[0];sound_value=args[1];g_eax=0x76543210;g_ecx=0;g_ebp=0;return 0;}
 assert(void_dispatch_find(fn)&&self==0x2000&&n==1&&args[0]==0x3000);return 0x5000;}
static void void_dispatch_add(uint32_t p,void_fn fn){(void)p;(void)fn;}
static unsigned voice_conflicts,missing_voice;
static void void_log(const char *fmt,...){if(strstr(fmt,"ambiguous VOXVolume/VoxVolume"))++voice_conflicts;}
static int s2_is_isolated_stories(void){return 0;}
static int s2_graphics_preset_active(void){return 0;}
static unsigned store_calls,observations,original_calls,raw_value,original_ok=1;
static unsigned xml_seed,mirror_audio,mirror_writes;static int mirror_ok=1;static char mirror_name[48],mirror_element[16],mirror_value[16];
static const char *mirror_gain="55",*mirror_bool="true";
static int edge_seed=-1;static char edge_mirror[8];
static char *s2_xml_read(const char *p,size_t *n){(void)p;(void)n;return 0;}
static int s2_xml_uint(const char *p,const char *k,int *v){(void)p;
 if(!strcmp(k,"VOXVolume")&&xml_seed==2)return 0;
 if(!strcmp(k,"VoxVolume")&&xml_seed<2)return 0;
 if(xml_seed&&strstr(k,"Volume")){*v=77;return 1;}return 0;}
static int s2_xml_bool(const char *p,const char *k,int *v){(void)p;if(edge_seed>=0&&!strcmp(k,"edgeScrolling")){*v=edge_seed;return 1;}if(xml_seed&&!strncmp(k,"SoundMasterGroup",16)){*v=0;return 1;}return 0;}
static int s2_graphics_preset_user_apply(int on,int (*guard)(void*),void *scope){(void)on;(void)guard;(void)scope;return 0;}
static int clamp(int v,int lo,int hi){return v<lo?lo:v>hi?hi:v;}
static int fps_limit=30,render_scale=100,render_msaa,ui_scale=200,ui_scale_choice=200;
static int minimal_requested,minimal_user_pending,phys_w=1920,phys_h=1080;
static uint32_t graphics_panel,graphics_panel_table;
static void s2_touch_reset_cas_pan(void){}
static void s2_ui_scale_requested(int value){assert(value>=100&&value<=300);}
static int persist_graphics_setting(const char *key,int v){(void)key;(void)v;assert(0);return 0;}
'''
harness=r'''
int s2_xml_update(const char *p,const s2_xml_change *c,size_t n){
 (void)p;
 if(!xml_seed){ /* a user commit writes the original profile XML through (one key); startup mirrors use xml_seed */
  assert(n==1);++mirror_writes;snprintf(mirror_name,sizeof mirror_name,"%s",c[0].name);snprintf(mirror_element,sizeof mirror_element,"%s",c[0].element);
  snprintf(mirror_value,sizeof mirror_value,"%s",c[0].value);return mirror_ok;
 }
 mirror_audio=0;edge_mirror[0]=0;assert(n<=20);
 for(size_t i=0;i<n;i++){
  if(!strcmp(c[i].name,"edgeScrolling")){assert(!strcmp(c[i].element,"AnyBoolean"));snprintf(edge_mirror,sizeof edge_mirror,"%s",c[i].value);}
  if(audio_gain(c[i].name)||!strcmp(c[i].name,"VoxVolume")){
   assert(!strcmp(c[i].element,"AnyUint32")&&!strcmp(c[i].value,mirror_gain));++mirror_audio;
   if(strstr(c[i].name,"Volume")&&(!strcmp(c[i].name,"VOXVolume")||!strcmp(c[i].name,"VoxVolume")))assert(!strcmp(c[i].name,xml_seed==2?"VoxVolume":"VOXVolume"));
  }
  if(audio_group(c[i].name)){assert(!strcmp(c[i].element,"AnyBoolean")&&!strcmp(c[i].value,mirror_bool));++mirror_audio;}
 }
 return 1;
}
static int actual_store(const char *key,int value,int mode,void *unused){
 assert(!(xml_seed==3&&mode==1&&!strcmp(key,"VOXVolume"))); /* No guessed precedence for two typed aliases. */
 if(missing_voice&&mode==2&&!strcmp(key,"VOXVolume"))return -1; /* Recorded boundary: absent canonical voice request. */
 (void)unused;++store_calls;char number[32],action[8];snprintf(number,sizeof number,"%d",value);snprintf(action,sizeof action,"%d",mode);
 const char *args[]={JAVA,JVM_FAST "-ea","-cp",CLASSES,"org.sims2.port.NativeStoreProbe",DIRECTORY,key,number,action,RECEIPT,NULL};
 assert(_spawnv(_P_WAIT,JAVA,args)==0);FILE *f=fopen(RECEIPT,"r");assert(f);int saved=-100;assert(fscanf(f,"%d",&saved)==1);assert(!fclose(f));return saved;
}
static void observed(const char *key,uint32_t value){++observations;changed(key,value);}
static void original_set(void){++original_calls;uint32_t any=MEM32(g_esp+8);raw_value=MEM32(any+4);g_eax=original_ok;g_esp+=12;}
static unsigned legacy_stack_shape;
/* The handler's call as lifted code records it, after transfers of host objects that moved the ring index. */
#define RECOMP_CALLER_VA g_cur_func
static void set_icall(uint32_t from,uint32_t target){
 uint32_t kept=g_cur_func;
 g_cur_func=0x7777;for(int i=0;i<3;++i)HOST_ICALL_RECORD(0x8888);
 g_cur_func=from;if(ring_trace)HOST_ICALL_RECORD(target);else LIFTED_ICALL_RECORD(target);
 g_cur_func=kept;
}
static void setup(unsigned ed,const char *key,uint32_t value,int notifying){
 memset(memory,0,sizeof memory);g_esp=0x1000;g_ecx=0x2000;g_eax=0xabcdef00;g_ebp=0x7000;
 const audio_binding *a=audio_editions+ed;sound_vt=a->sound_vt;sound_fn=sound_method=a->sound_apply;sound_calls=notifications=0;fixture_ed=ed;fixture_uint=setting_current()->uint32_type;
 MEM32(0x6000)=sound_vt;MEM32(g_ebp+a->sound_frame)=0x6000;
 static const uint32_t callers[]={0xA0649C97,0x4FFC0A,0x4F0F5A,0x4DF483}; /* real radio entries (Base A0649C97, not the mid-prologue A0649C9B) */
 static const uint32_t returns[]={0xA0649E62,0x4FFDE5,0x4F1134,0x4DF65D};
 static const uint32_t notify[]={0xA0C299E2,0xE6FF8E,0xE032ED,0xD927BC};
 static const uint32_t any_types[]={0xA0D9F534,0x11A8878,0x112A534,0x1080868};
 if(legacy_stack_shape){ /* audio only: original return PCs, a shape the lifted engine never produces */
  g_cur_func=notifying?notify[ed]:callers[ed];MEM32(g_esp)=notifying?notify[ed]+17:returns[ed];MEM32(g_esp+20)=returns[ed];
 }else{ /* the shape of the lifted engine: dummy returns, radio entry -> wrapper recorded as the last indirect call */
  set_icall(callers[ed],notify[ed]);
  g_cur_func=notifying?notify[ed]:callers[ed];MEM32(g_esp)=RECOMP_RETADDR;
  if(notifying){MEM32(g_esp+20)=RECOMP_RETADDR;MEM32(g_esp+24)=0x3000;MEM32(g_esp+28)=0x4000;}
 }
 MEM32(g_esp+4)=0x3000;MEM32(g_esp+8)=0x4000;
 uint32_t length=(uint32_t)strlen(key);MEM32(0x3000)=0x3100;memcpy(GPTR(0x3100),key,length+1);
 if(ed==0){MEM32(0x3010)=length;MEM32(0x3014)=length<=15?15:31;if(length<=15)memcpy(GPTR(0x3000),key,length+1);}else{MEM32(0x3004)=0x3100+length;MEM32(0x3008)=0x3140;}
 MEM32(0x4000)=any_types[ed];MEM32(0x4004)=value;original_calls=observations=mirror_writes=0;
}
/* The handler (radio/slider/group entry) made the last indirect call, to the wrapper; as the engine records it. */
static void origin(unsigned ed,uint32_t from,int notifying){(void)ed;set_icall(from,setting_current()->notify);g_cur_func=notifying?setting_current()->notify:from;}
static void invoke(unsigned ed){s2_setting_property(original_set,ed==0,setting_current()->uint32_type);assert(g_esp==0x100c&&g_ecx==0x2000&&g_ebp==0x7000);}
int main(void){
 assert(sizeof(void*)==POINTER_BYTES);s2_setting_store_bind(actual_store,0);
 assert(actual_store("s2FrameRateLimit",30,0,0)==30);assert(s2_setting_read("s2FrameRateLimit",60)==30);
 // Original authored voice spelling fills an ABSENT semantic shared request.
 mirror_gain="77";mirror_bool="false";xml_seed=2;s2_setting_migrate_profile("fixture-only");
 assert(mirror_audio==8&&actual_store("VOXVolume",0,2,0)==77);xml_seed=0;mirror_gain="55";mirror_bool="true";
 const char *names[]={"legacy","castaway","petstories","lifestories"};
 /* PS/LS (windowed, inert greyed row): their own ON never becomes the shared choice and is reset to the port's OFF;
  * an absent or OFF value adds nothing. CS still shares its value, and a shared choice is mirrored everywhere. */
 xml_seed=1;mirror_gain="77";mirror_bool="false";
 for(unsigned ed=2;ed<4;++ed){assert(!_putenv_s("PORT_DISTRIBUTION",names[ed]));
  for(edge_seed=1;edge_seed>=-1;--edge_seed){s2_setting_migrate_profile("fixture-only");
   assert(actual_store("edgeScrolling",0,2,0)==-1&&!strcmp(edge_mirror,edge_seed==1?"false":""));}
 }
 edge_seed=1;assert(!_putenv_s("PORT_DISTRIBUTION",names[1]));s2_setting_migrate_profile("fixture-only");
 assert(actual_store("edgeScrolling",0,2,0)==1&&!strcmp(edge_mirror,"true"));
 edge_seed=0;assert(!_putenv_s("PORT_DISTRIBUTION",names[2]));s2_setting_migrate_profile("fixture-only");
 assert(actual_store("edgeScrolling",0,2,0)==1&&!strcmp(edge_mirror,"true"));
 edge_seed=-1;xml_seed=0;mirror_gain="55";mirror_bool="true";puts("PASS edgeScrolling: inert PS/LS value is not shared, CS value is, shared choice mirrored");
 for(unsigned ed=0;ed<4;++ed){assert(!_putenv_s("PORT_DISTRIBUTION",names[ed]));s2_setting_observe(ed<2?observed:0);
  for(int notify=0;notify<2;++notify){
   int value=144+(int)ed+notify;setup(ed,"s2FrameRateLimit",(uint32_t)value,notify);unsigned before=store_calls;
   invoke(ed);assert(g_eax==1&&original_calls==1&&raw_value==(unsigned)value&&store_calls==before+1&&!mirror_writes); /* s2 keys are not taste-mirrored */
   assert(s2_policy_fps_limit()==value);if(ed<2)assert(fps_limit==value&&observations==1);
   assert(actual_store("s2FrameRateLimit",0,2,0)==value); // entirely fresh Java process reads the canonical file
  }
  setup(ed,"s2FrameRateLimit",60,0);g_cur_func=0x999;unsigned before=store_calls;invoke(ed);assert(store_calls==before&&!observations);
  /* L5: the real Apply/radio frame of the lifted engine commits exact 20 FPS and 100 % render scale, in both record modes. */
  for(ring_trace=0;ring_trace<2;++ring_trace)for(int notify=0;notify<2;++notify){
   setup(ed,"s2FrameRateLimit",20,notify);before=store_calls;invoke(ed);
   assert(g_eax==1&&store_calls==before+1&&raw_value==20&&s2_policy_fps_limit()==20&&actual_store("s2FrameRateLimit",0,2,0)==20);
   setup(ed,"s2RenderScale",100,notify);before=store_calls;invoke(ed);
   assert(g_eax==1&&store_calls==before+1&&raw_value==100&&s2_policy_render_scale()==100&&actual_store("s2RenderScale",0,2,0)==100);
   if(ed<2)assert(fps_limit==20&&render_scale==100);
  }
  ring_trace=0;
  /* L5: shapes that must stay rejected although they carry valid values. */
  {
   unsigned stores=store_calls;
   legacy_stack_shape=1;setup(ed,"s2FrameRateLimit",25,1);invoke(ed);legacy_stack_shape=0;assert(store_calls==stores); /* original return PCs alone prove nothing */
   setup(ed,"s2FrameRateLimit",25,1);set_icall(0x1234,setting_current()->notify);invoke(ed);assert(store_calls==stores); /* a load: another function wrote through the wrapper */
   setup(ed,"s2FrameRateLimit",25,1);set_icall(setting_current()->radio,0x1234);invoke(ed);assert(store_calls==stores); /* radio called something else last */
   setup(ed,"s2FrameRateLimit",25,1);MEM32(0x1014)=0x4242;invoke(ed);assert(store_calls==stores); /* not the radio's outer frame */
   setup(ed,"s2FrameRateLimit",25,1);MEM32(0x1018)=0x3040;invoke(ed);assert(store_calls==stores); /* different key forwarded */
   setup(ed,"s2FrameRateLimit",25,1);MEM32(0x1000)=0x1234;invoke(ed);assert(store_calls==stores); /* host/direct call, no dummy return */
   setup(ed,"s2FrameRateLimit",25,1);g_cur_func=0xA0C299E3;invoke(ed);assert(store_calls==stores); /* not the wrapper */
   setup(ed,"s2FrameRateLimit",25,0);g_cur_func=setting_current()->notify;MEM32(0x1000)=RECOMP_RETADDR;invoke(ed);assert(store_calls==stores); /* wrapper without the radio frame */
   {int fps=s2_policy_fps_limit(),scale=s2_policy_render_scale(); /* invalid values in a valid frame fail and keep the shared request */
    setup(ed,"s2RenderScale",10,1);invoke(ed);assert(!g_eax&&!observations&&s2_policy_render_scale()==scale);
    setup(ed,"s2FrameRateLimit",4,1);invoke(ed);assert(!g_eax&&!observations&&s2_policy_fps_limit()==fps);
    setup(ed,"s2FrameRateLimit",241,1);invoke(ed);assert(!g_eax&&!observations&&s2_policy_fps_limit()==fps);
    stores=store_calls;}
   setup(ed,"activeDeviceDisplayMode",1,1);invoke(ed);assert(store_calls==stores); /* geometry key is not mapped */
   setup(ed,"s2UIScale",250,1);set_icall(0x1234,setting_current()->notify);invoke(ed);assert(store_calls==stores); /* adaptive fit write */
  }
  setup(ed,"s2FrameRateLimit",60,1);MEM32(0x1014)++;before=store_calls;invoke(ed);assert(store_calls==before&&!observations);
  setup(ed,"s2FrameRateLimit",60,0);s2_setting_internal_begin();before=store_calls;invoke(ed);s2_setting_internal_end();assert(store_calls==before&&!observations);
  setup(ed,"s2FrameRateLimit",60,0);original_ok=0;before=store_calls;invoke(ed);original_ok=1;assert(store_calls==before&&!observations);
  setup(ed,"s2FrameRateLimit",60,0);assert(!_putenv_s("S2_FPS_LIMIT","120"));before=store_calls;invoke(ed);assert(store_calls==before&&!observations);assert(!_putenv_s("S2_FPS_LIMIT",""));
  int old=s2_policy_requested("s2FrameRateLimit",60);assert(!_mkdir(DIRECTORY "/launcher/choices.tmp"));
  setup(ed,"s2FrameRateLimit",240,ed&1);before=store_calls;invoke(ed);
  assert(!g_eax&&original_calls==2&&raw_value==(unsigned)old&&store_calls==before+2&&MEM32(0x4004)==240&&!observations&&notifications==(unsigned)(ed&1)); /* explicit repaint notify only inside the wrapper */
  assert(!_rmdir(DIRECTORY "/launcher/choices.tmp"));assert(actual_store("s2FrameRateLimit",0,2,0)==old);
  const setting_binding *b=setting_current();
  /* L5.neg: a load/refresh write of the taste (not the radio) neither stores nor touches the profile XML. */
  setup(ed,"edgeScrolling",0xAABBCC00,1);MEM32(0x4000)=b->boolean_type;set_icall(0x1234,b->notify);before=store_calls;
  invoke(ed);assert(store_calls==before&&!mirror_writes&&!observations);
  setup(ed,"edgeScrolling",0xAABBCC01,1);
  MEM32(0x4000)=b->boolean_type;MEM32(0x2000)=0x2100;MEM32(0x2100+b->getter_slot)=b->getter;
  MEM32(0x5000)=b->boolean_type;MEM32(0x5004)=0x12345600;
  invoke(ed);assert(g_eax==1&&actual_store("edgeScrolling",0,2,0)==1&&MEM32(0x4004)==0xAABBCC01);
  /* L5.neg: the Edge Scrolling click reaches the launcher store AND the profile XML the game reloads (old code: store only). */
  assert(mirror_writes==1&&!strcmp(mirror_name,"edgeScrolling")&&!strcmp(mirror_element,"AnyBoolean")&&!strcmp(mirror_value,"true"));
  setup(ed,"edgeScrolling",0xAABBCC00,1);MEM32(0x4000)=b->boolean_type;
  invoke(ed);assert(g_eax==1&&actual_store("edgeScrolling",0,2,0)==0&&mirror_writes==1&&!strcmp(mirror_value,"false"));
  /* An unwritable profile XML never undoes the durable store commit; the next start mirrors it. */
  setup(ed,"edgeScrolling",0xAABBCC01,1);MEM32(0x4000)=b->boolean_type;mirror_ok=0;
  invoke(ed);mirror_ok=1;assert(g_eax==1&&actual_store("edgeScrolling",0,2,0)==1&&mirror_writes==1);
  assert(!_mkdir(DIRECTORY "/launcher/choices.tmp"));
  setup(ed,"edgeScrolling",0xAABBCC00,1);MEM32(0x4000)=b->boolean_type;
  invoke(ed);assert(!g_eax&&original_calls==2&&raw_value==0xAABBCC01&&MEM32(0x4004)==0xAABBCC00);
  assert(!_rmdir(DIRECTORY "/launcher/choices.tmp"));
  /* Audio keys require their own handler as the wrapper's caller (real engine frame), not a radio/default/mute write. */
  const audio_binding *audio=audio_editions+ed;
  for(int channel=0;channel<4;channel++){
   const char *key=audio_gains[channel];assert(actual_store(key,40,0,0)==40);
   for(int notify=0;notify<2;notify++){
    setup(ed,key,51+ed+notify,notify);origin(ed,audio->gain,notify);
    invoke(ed);assert(g_eax==1&&original_calls==1&&actual_store(key,0,2,0)==51+(int)ed+notify);
    assert(mirror_writes==1&&!strcmp(mirror_name,!strcmp(key,"VOXVolume")?"VOXVolume":key)&&!strcmp(mirror_element,"AnyUint32")&&atoi(mirror_value)==51+(int)ed+notify);
   }
   setup(ed,key,99,1);unsigned before=store_calls;invoke(ed);assert(store_calls==before); /* generic radio rejected */
   setup(ed,key,99,0);origin(ed,audio->group,0);
   before=store_calls;invoke(ed);assert(store_calls==before); /* group-derived gain is not a user slider */
   setup(ed,key,99,1);origin(ed,audio->gain,1);MEM32(g_esp+20)=0x4242;before=store_calls;invoke(ed);assert(store_calls==before); /* not the handler's outer frame */
   setup(ed,key,99,1);origin(ed,audio->gain,1);MEM32(g_esp+24)=0x3040;before=store_calls;invoke(ed);assert(store_calls==before);
   setup(ed,key,99,1);set_icall(0x1234,b->notify);g_cur_func=b->notify;before=store_calls;invoke(ed);assert(store_calls==before); /* a load/other function wrote */
   setup(ed,key,99,1);origin(ed,audio->gain,1);MEM32(g_esp)=RECOMP_RETADDR+1;before=store_calls;invoke(ed);assert(store_calls==before); /* no dummy return */
   legacy_stack_shape=1;setup(ed,key,99,1);set_icall(audio->gain,b->notify);g_cur_func=b->notify;MEM32(g_esp)=b->notify+17;MEM32(g_esp+20)=audio->gain_return[channel];
   before=store_calls;invoke(ed);legacy_stack_shape=0;assert(store_calls==before); /* the x86 return PCs alone prove nothing */
   assert(!_mkdir(DIRECTORY "/launcher/choices.tmp"));
   setup(ed,key,100,1);origin(ed,audio->gain,1);
   invoke(ed);assert(!g_eax&&original_calls==2&&raw_value==52+ed&&MEM32(0x4004)==100&&notifications==1&&notification_value==52+ed);
   assert(!_rmdir(DIRECTORY "/launcher/choices.tmp"));
   assert(s2_setting_commit(key,101,0)==-1&&s2_setting_commit(key,-1,0)==-1);
  }
  for(int channel=0;channel<4;channel++){
   const char *key=audio_groups[channel];assert(actual_store(key,0,0,0)==0);
   for(int notify=0;notify<2;notify++){
    setup(ed,key,0xABCDEF01,notify);MEM32(0x4000)=b->boolean_type;
    origin(ed,audio->group,notify);
    invoke(ed);assert(MEM32(0x4004)==0xABCDEF01);
    assert(g_eax==1&&actual_store(key,0,2,0)==1);
    assert(mirror_writes==1&&!strcmp(mirror_name,key)&&!strcmp(mirror_element,"AnyBoolean")&&!strcmp(mirror_value,"true"));
   }
   setup(ed,key,0xABCDEF00,1);MEM32(0x4000)=b->boolean_type;origin(ed,audio->group,1);
   MEM32(0x6000)=0;unsigned before=store_calls;invoke(ed);assert(store_calls==before&&!sound_calls);
   setup(ed,key,0xABCDEF00,1);MEM32(0x4000)=b->boolean_type;origin(ed,audio->group,1);
   sound_method++;before=store_calls;invoke(ed);assert(store_calls==before&&!sound_calls);
   setup(ed,key,0xABCDEF00,1);MEM32(0x4000)=b->boolean_type;origin(ed,audio->group,1);
   original_ok=0;invoke(ed);original_ok=1;assert(!g_eax&&original_calls==1&&sound_calls==1&&sound_value==1);
   {
    assert(!_mkdir(DIRECTORY "/launcher/choices.tmp"));
    setup(ed,key,0xABCDEF00,1);MEM32(0x4000)=b->boolean_type;origin(ed,audio->group,1);
    invoke(ed);assert(!g_eax&&original_calls==2&&raw_value==0xABCDEF01&&MEM32(0x4004)==0xABCDEF00);
    static const unsigned groups[]={1,0,4,2};assert(sound_calls==1&&sound_group==groups[channel]&&sound_value==1&&notifications==1&&notification_value==0xABCDEF01);
    assert(!_rmdir(DIRECTORY "/launcher/choices.tmp"));
   }
  }
  /* Restore Defaults (Game page, Audio page): an existing shared choice follows, nothing else changes. */
  static const uint32_t restore[4][2]={{0xA0650E0D,0xA064EC93},{0x506C48,0x5096EE},{0x4F767B,0x4F9F39},{0x4E44EC,0x4E6915}};
  for(int page=0;page<2;page++)for(int notify=0;notify<2;notify++){
   const char *key=page?"SoundMasterGroupFXEnabled":"quickTips";
   assert(actual_store(key,0,0,0)==0);
   setup(ed,key,0xABCDEF01,notify);MEM32(0x4000)=b->boolean_type;origin(ed,restore[ed][page],notify);
   invoke(ed);assert(g_eax==1&&original_calls==1&&actual_store(key,0,2,0)==1&&MEM32(0x4004)==0xABCDEF01);
   assert(mirror_writes==1&&!strcmp(mirror_name,key)&&!strcmp(mirror_value,"true"));
   setup(ed,key,0xABCDEF01,notify);MEM32(0x4000)=b->boolean_type;origin(ed,restore[ed][page],notify);
   invoke(ed);assert(g_eax==1&&!mirror_writes); /* already the shared value */
   setup(ed,key,0xABCDEF00,notify);MEM32(0x4000)=b->boolean_type;origin(ed,restore[ed][page]+4,notify);
   invoke(ed);assert(actual_store(key,0,2,0)==1&&!mirror_writes); /* any other function: a load or refresh */
   setup(ed,key,0xABCDEF00,notify);MEM32(0x4000)=b->boolean_type;origin(ed,restore[ed][page],notify);
   s2_setting_internal_begin();invoke(ed);s2_setting_internal_end();assert(actual_store(key,0,2,0)==1&&!mirror_writes);
   setup(ed,key,0xABCDEF00,notify);MEM32(0x4000)=b->boolean_type;origin(ed,restore[ed][page],notify);original_ok=0;
   invoke(ed);original_ok=1;assert(!g_eax&&original_calls==1&&actual_store(key,0,2,0)==1&&!mirror_writes);
   assert(!_mkdir(DIRECTORY "/launcher/choices.tmp"));
   setup(ed,key,0xABCDEF00,notify);MEM32(0x4000)=b->boolean_type;origin(ed,restore[ed][page],notify);
   invoke(ed);assert(g_eax==1&&original_calls==1&&!notifications&&!sound_calls&&!mirror_writes); /* failed save: live value stays */
   assert(!_rmdir(DIRECTORY "/launcher/choices.tmp"));assert(actual_store(key,0,2,0)==1);
   setup(ed,"displayCustomObjectInfo",0xABCDEF01,notify);MEM32(0x4000)=b->boolean_type;origin(ed,restore[ed][page],notify);
   invoke(ed);assert(g_eax==1&&actual_store("displayCustomObjectInfo",0,2,0)==-1&&!mirror_writes); /* never chosen: not added */
   assert(actual_store("edgeScrolling",0,0,0)==0);
   setup(ed,"edgeScrolling",0xABCDEF01,notify);MEM32(0x4000)=b->boolean_type;origin(ed,restore[ed][page],notify);
   invoke(ed);assert(g_eax==1&&actual_store("edgeScrolling",0,2,0)==(ed<2)&&mirror_writes==(ed<2)); /* inert in PS/LS */
  }
  assert(actual_store("simInBackground",1,0,0)==1); /* the handler's own spelling reaches the authored key */
  setup(ed,"SimInBackground",0xABCDEF00,1);MEM32(0x4000)=b->boolean_type;origin(ed,restore[ed][0],1);
  invoke(ed);assert(actual_store("simInBackground",0,2,0)==0&&mirror_writes==1&&!strcmp(mirror_name,"simInBackground"));
  int gain=actual_store("MusicVolume",0,2,0);
  assert(actual_store("neighborhoodPropFadeDistance",500,0,0)==500&&actual_store("MusicVolume",7,0,0)==7);
  setup(ed,"neighborhoodPropFadeDistance",50,1);origin(ed,restore[ed][0],1);
  invoke(ed);assert(actual_store("neighborhoodPropFadeDistance",0,2,0)==50&&mirror_writes==1&&!strcmp(mirror_element,"AnyUint32"));
  setup(ed,"MusicVolume",42,1);origin(ed,restore[ed][1],1);
  invoke(ed);assert(actual_store("MusicVolume",0,2,0)==42&&mirror_writes==1&&!strcmp(mirror_value,"42"));
  assert(actual_store("MusicVolume",gain,0,0)==gain);
  setup(ed,"s2FrameRateLimit",45,1);origin(ed,restore[ed][0],1);
  {int held=actual_store("s2FrameRateLimit",0,2,0);assert(held!=45);invoke(ed);assert(actual_store("s2FrameRateLimit",0,2,0)==held&&!mirror_writes);}
  printf("PASS %s Restore Defaults: both pages, both caller paths update held shared choices only; absent key, other origin, internal, failed set/save and port keys unchanged\n",names[ed]);
  printf("PASS %s actual original property -> changed/shared policy -> fresh-JVM locked store; exact rate, both caller paths, load/refresh/internal/QA/native/store failure rejection and original-value rollback\n",names[ed]);
 }
 // The actual migration/startup mirror covers all eight new keys; canonical current values win old XML.
 xml_seed=1;s2_setting_migrate_profile("fixture-only");assert(mirror_audio==8);
 xml_seed=2;s2_setting_migrate_profile("fixture-only");assert(mirror_audio==8);
 xml_seed=3;s2_setting_migrate_profile("fixture-only");assert(mirror_audio==7&&voice_conflicts==1);
 missing_voice=1;voice_conflicts=0;s2_setting_migrate_profile("fixture-only");assert(mirror_audio==7&&voice_conflicts==1);
 missing_voice=0;assert(actual_store("VOXVolume",0,2,0)==55);
 xml_seed=0;
 // Migration is a conditional write inside the same lock. Current global intent always wins.
 assert(s2_setting_commit("s2FrameRateLimit",30,1)==s2_policy_requested("s2FrameRateLimit",60));
 assert(s2_setting_commit("unknown",0,0)==-1&&s2_setting_commit("s2RenderMSAA",3,0)==-1);
 assert(s2_setting_commit("SoundOutputMode",0,0)==-1); /* Original string choice is never guessed as an integer. */
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='native-settings-',dir=root/'build/gen114/parityport/out') as name:
    folder=Path(name);classes=folder/'classes';classes.mkdir();files=[]
    for path,text in java.items():
        target=classes/path;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(text,encoding='utf-8');files.append(str(target))
    subprocess.run([str(JDK/'bin/javac.exe'),'--release','8','-encoding','UTF-8','-d',str(classes),*files],check=True)
    # Every store gets its own process (about 1000 per architecture, 0.17 s each): no parallel collector or optimizing
    # compiler, so that a loaded machine is not flooded by their threads; the architectures run side by side.
    FAST=['-XX:+UseSerialGC','-XX:TieredStopAtLevel=1','-XX:-UsePerfData']
    targets=[('x64','x86_64-pc-windows-msvc',8),('x86','i686-pc-windows-msvc',4)]
    # `--arch x64` / `--arch x86`: one half, so that both can run side by side; without it the check covers both.
    if '--arch' in sys.argv:
        only=sys.argv[sys.argv.index('--arch')+1];targets=[row for row in targets if row[0]==only];assert targets,only
    audio_probe.ROOT=folder  # Per-run output: concurrent/retried probes cannot lock each other.
    def probe(row):
        architecture,target,bytes_=row
        state=folder/architecture;state.mkdir()
        defines='\n'.join('#define '+key+' '+json.dumps(str(value)) for key,value in dict(JAVA=JDK/'bin/java.exe',CLASSES=classes,DIRECTORY=state,RECEIPT=state/'result.txt').items())
        source=defines+'\n#define JVM_FAST '+''.join(json.dumps(flag)+',' for flag in FAST)+f'\n#define POINTER_BYTES {bytes_}\n'+prelude+recorders+'\n'.join(parts)+'\n'+changed+harness
        # Measured 2026-12-26: one probe (x64) needs ~196 s solo (fresh JVM per store call;
        # some spawns take 10-20 s). 120 s was a false hang, not a stuck probe.
        audio_probe.compile_probe('native-settings-'+architecture,source,{},compiler_override=audio_probe.CLANG,extra_flags=('/clang:--target='+target,),architecture=architecture,run_timeout=900)
    with concurrent.futures.ThreadPoolExecutor(len(targets)) as pool:list(pool.map(probe,targets))
