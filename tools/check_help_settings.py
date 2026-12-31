"""Run actual typed help provenance and controller-byte rollback, using the existing native fixture."""
import argparse, ast
from pathlib import Path
import audio_probe
from check_virtual_query import function

ROOT=Path(__file__).resolve().parents[1]
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--scratch',type=Path,default=ROOT/'build/check-help-settings')
    args=ap.parse_args();args.scratch.mkdir(parents=True,exist_ok=True)
    tree=ast.parse((ROOT/'tools/check_native_settings.py').read_text(encoding='utf-8'))
    constants={n.targets[0].id:ast.literal_eval(n.value) for n in tree.body if isinstance(n,ast.Assign)
        and len(n.targets)==1 and isinstance(n.targets[0],ast.Name) and n.targets[0].id in ('prelude','harness')}
    prelude=constants['prelude'];harness=constants['harness']
    old_uint=prelude[prelude.index('static int s2_xml_uint('):prelude.index('static int s2_xml_bool(')]
    seed=r'''static const char *graphics_names[]={"MaterialDetail","EffectsQuality","LightingQuality","ObjectDetail","Shadows","Reflection","ObjectHiding"};
static int graphics_seed,graphics_held[7];static unsigned graphics_writes;
'''
    new_uint=old_uint.replace('{','''{if(graphics_seed&&!strncmp(k,"option",6)){
 for(unsigned i=0;i<7;i++)if(!strcmp(k+6,graphics_names[i])){*v=graphics_seed==2&&i==4?4:i==3?2:i>=5?0:1;return 1;}return 0;}
''',1)
    prelude=prelude.replace(old_uint,seed+new_uint,1)
    original=function(harness,'static int actual_store(')
    harness=harness.replace(original,r'''static int fail_store,held;
static int actual_store(const char *key,int value,int mode,void *unused){
 (void)unused;++store_calls;
 if(!strncmp(key,"graphics.",9)){
  for(unsigned i=0;i<7;i++)if(!strcmp(key+9,graphics_names[i])){
   if(mode==2)return graphics_held[i];assert(mode==1);++graphics_writes;
   if(fail_store)return -1;if(graphics_held[i]<0)graphics_held[i]=value;return graphics_held[i];
  }assert(0);
 }
 if(strncmp(key,"graphics.",9)&&(graphics_seed||!strcmp(key,"s2FrameRateLimit")))return -1;
 if(mode==2)return held;
 if(fail_store)return -1;held=value;return value;
}''',1)
    harness=harness[:harness.index('int main(void)')]
    source=''
    for name in ('edition_binding.h','settings_policy.h','settings_commit.h','graphics_preset.h','settings_xml.h','settings_policy.c','settings_commit.c'):
        text=(ROOT/'android/host'/name).read_text(encoding='utf-8')
        source+='\n'.join(line for line in text.splitlines() if not line.startswith('#include "'))+'\n'
    native=(ROOT/'android/host/sims2_settings.c').read_text(encoding='utf-8')
    changed=function(native,'static void changed(const char *key')
    recorders=(ROOT/'android/runtime/recomp_types.h').read_text(encoding='utf-8')
    import re
    match=re.search(r'#ifdef RECOMP_TRACE\n(#define RECOMP_ICALL_RECORD.*?)#else\n(#define RECOMP_ICALL_RECORD.*?)#endif',recorders,re.S)
    recorders=match[1].replace('RECOMP_ICALL_RECORD','HOST_ICALL_RECORD')+match[2].replace('RECOMP_ICALL_RECORD','LIFTED_ICALL_RECORD')
    # This fixture uses the normal non-tracing lifted last-slot recorder.
    harness=harness.replace('static unsigned legacy_stack_shape;', 'static unsigned legacy_stack_shape,ring_trace;')
    checks=r'''
static uint32_t help_setup(unsigned ed,const char *key,int notifying){
 setup(ed,key,1,notifying);held=0;fail_store=0;
 int xray=!strcmp(key,"showXRayCursor");
 uint32_t origin=ed==0?0xA061BC58:xray?0x533DD2:0x50158E;
 uint32_t name=g_ebp+(ed==0?0x28:xray?-0x1E8:-0x40),any=g_ebp+(ed==0?-0x14:xray?-0x28:-0x20);
 memcpy(GPTR(name),GPTR(0x3000),24);MEM32(any)=setting_current()->boolean_type;MEM32(any+4)=1;
 MEM32(g_esp+4)=name;MEM32(g_esp+8)=any;
 if(notifying){MEM32(g_esp+24)=name;MEM32(g_esp+28)=any;MEM32(g_esp+12)=0x80F7;}
 g_esi=notifying?0x2000:0x80F7;
 MEM8(g_ebp-4)=ed==0?0x3A:xray?0x30:0x21;
 MEM32(g_ebp+0x50)=0x8000;uint32_t field=ed==0?0x8103:0x80F7;MEM8(field)=1;
 origin(ed,origin,notifying);return field;
}
int main(void){
 (void)missing_voice;(void)invoke;
 const char *names[]={"legacy","castaway","petstories","lifestories"};
 s2_setting_store_bind(actual_store,0);s2_setting_observe(observed);
 for(unsigned ed=0;ed<2;ed++)for(unsigned hint=0;hint<(ed?2u:1u);hint++){
  assert(!_putenv_s("PORT_DISTRIBUTION",names[ed]));const char *key=hint?"showWantHints":"showXRayCursor";
  for(int notify=0;notify<2;notify++){
   uint32_t field=help_setup(ed,key,notify),live=0;
   assert(help_user_entry(key,g_cur_func,g_esp,MEM32(g_esp+4),MEM32(g_esp+8),&live));
   assert(live==(hint?0:field));
   MEM8(g_ebp-4)^=1;assert(!help_user_entry(key,g_cur_func,g_esp,MEM32(g_esp+4),MEM32(g_esp+8),&live));
   field=help_setup(ed,key,notify);s2_setting_property(original_set,ed==0,setting_current()->uint32_type);
   assert(held==1&&g_eax==1&&MEM8(field)==1);
  }
  uint32_t field=help_setup(ed,key,0);fail_store=1;
  s2_setting_property(original_set,ed==0,setting_current()->uint32_type);
  assert(held==0&&!(g_eax&255)&&original_calls==2);
  if(!hint)assert(MEM8(field)==0);
  help_setup(ed,key,0);MEM8(g_ebp-4)=0;unsigned before=store_calls;
  s2_setting_property(original_set,ed==0,setting_current()->uint32_type);assert(store_calls==before);
 }
 for(unsigned ed=0;ed<4;ed++){
  assert(!_putenv_s("PORT_DISTRIBUTION",names[ed]));
  assert(valid("showXRayCursor",1)==(ed<2));assert(valid("showWantHints",1)==(ed==1));assert(valid("force12HrTime",1)==(ed==0));
  static const uint32_t handlers[]={0xA064D4AD,0x50AD24,0x4FB4F0,0x4E7E70};
  setup(ed,"s2FrameRateLimit",30,0);set_icall(handlers[ed],0x123456);g_cur_func=handlers[ed];
  assert(s2_setting_user_call(handlers[ed],0x123456));
  s2_setting_internal_begin();assert(!s2_setting_user_call(handlers[ed],0x123456));s2_setting_internal_end();
  assert(!s2_setting_user_call(handlers[ed]+1,0x123456)&&!s2_setting_user_call(handlers[ed],0x123457));
  MEM32(g_esp)++;assert(!s2_setting_user_call(handlers[ed],0x123456));
 }
 assert(!_putenv_s("PORT_DISTRIBUTION","legacy"));
 for(unsigned key=0;key<2;key++)for(int notify=0;notify<2;notify++){
  const char *name=key?"showXRayCursor":"force12HrTime";
  setup(0,name,1,notify);MEM32(0x4000)=setting_current()->boolean_type;held=0;fail_store=0;
  s2_setting_property(original_set,1,setting_current()->uint32_type);assert(held==1&&g_eax==1);
  setup(0,name,0,notify);MEM32(0x4000)=setting_current()->boolean_type;held=1;fail_store=1;
  s2_setting_property(original_set,1,setting_current()->uint32_type);assert(held==1&&!(g_eax&255)&&original_calls==2);
 }
 puts("PASS original EP9 resource-bound XRay/force12h generic radio: direct/raw notifying paths, durable save and rollback; original clock uses the same user-property factory");
 held=0;fail_store=0;graphics_seed=1;
 for(unsigned i=0;i<7;i++)graphics_held[i]=-1;
 s2_setting_migrate_profile("fixture-only");assert(graphics_writes==0);
 for(unsigned i=0;i<7;i++){assert(graphics_held[i]==-1);graphics_held[i]=i>=5?1:3;}
 s2_setting_migrate_profile("fixture-only");assert(graphics_writes==0);
 for(unsigned i=0;i<7;i++)assert(graphics_held[i]==(i>=5?1:3));
 held=1;s2_setting_migrate_profile("fixture-only");assert(graphics_writes==0);held=0;
 FILE *snapshot=fopen(MIGRATION_SNAPSHOT,"wb");assert(snapshot);assert(fputc('1',snapshot)!=EOF);assert(!fclose(snapshot));
 s2_setting_migrate_profile(MIGRATION_XML);assert(graphics_writes==0);assert(!remove(MIGRATION_SNAPSHOT));
 for(unsigned i=0;i<7;i++)graphics_held[i]=-1;
 graphics_seed=2;s2_setting_migrate_profile("fixture-only");assert(graphics_writes==0&&graphics_held[4]==-1);
 graphics_seed=0;held=-1;s2_setting_migrate_profile("fixture-only");assert(graphics_writes==0);
 puts("PASS actual graphics XML migration: seven typed aliases, newer shared values win, missing/invalid values and active/resumable preset defaults never publish");
 puts("PASS B/CS exact help frames, direct/raw-wrapper provenance, startup/default exclusion, failed durable save restores original XRay byte, edition capability gates");return 0;
}
'''.replace('uint32_t origin=ed==0?', 'uint32_t handler=ed==0?').replace('origin(ed,origin,notifying);','origin(ed,handler,notifying);')
    audio_probe.ROOT=args.scratch.resolve()
    migration=args.scratch.resolve()/'migration';migration.mkdir(exist_ok=True)
    import json
    defines='#define MIGRATION_SNAPSHOT '+json.dumps((migration/'port-graphics-before-minimal.txt').as_posix())+'\n#define MIGRATION_XML '+json.dumps((migration/'userProps.xml').as_posix())+'\n'
    audio_probe.compile_probe('help-settings',defines+prelude+recorders+source+changed+harness+checks,{},compiler_override=audio_probe.CLANG,
        extra_flags=['/clang:--target=x86_64-pc-windows-msvc'])

if __name__=='__main__':main()
