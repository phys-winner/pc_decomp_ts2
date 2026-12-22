"""Execute the actual shared logging/CPU policy with recorded OS boundaries."""
from pathlib import Path
import audio_probe
root=Path(__file__).resolve().parents[1]
native=(root/'android/host/settings_runtime.c').read_text()
native='\n'.join(l for l in native.splitlines() if not l.startswith('#include '))
fixture=r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdarg.h>
#define __ANDROID__ 1
typedef struct {uint32_t bits;} cpu_set_t;
#define CPU_SETSIZE 16
#define CPU_ISSET(n,p) ((p)->bits&(1u<<(n)))
#define CPU_ZERO(p) ((p)->bits=0)
#define CPU_SET(n,p) ((p)->bits|=1u<<(n))
static int void_verbose,logging=-1,single,get_failure,set_failure,gets,sets,logs;
static uint32_t allowed=0x88,applied;
static int s2_setting_read(const char *key,int fallback){return !strcmp(key,"verboseLogging")?(logging<0?fallback:logging):single;}
static int sched_getaffinity(int process,size_t size,cpu_set_t *mask){assert(!process&&size==sizeof *mask);++gets;mask->bits=allowed;return get_failure;}
static int sched_setaffinity(int process,size_t size,const cpu_set_t *mask){assert(!process&&size==sizeof *mask);++sets;applied=mask->bits;return set_failure;}
static void void_log(const char *text,...){(void)text;++logs;}
/* PRODUCTION */
int main(void){
 void_verbose=7;s2_setting_apply_runtime();assert(void_verbose==7&&!gets&&!sets);
 logging=0;s2_setting_apply_runtime();assert(!void_verbose&&!gets&&!sets);
 logging=1;single=1;s2_setting_apply_runtime();assert(void_verbose==1&&gets==1&&sets==1&&applied==8&&logs==1&&single==1);
 set_failure=1;s2_setting_apply_runtime();assert(sets==2&&single==1&&logs==2);
 get_failure=1;s2_setting_apply_runtime();assert(sets==2&&single==1&&logs==3);
 get_failure=0;allowed=0;s2_setting_apply_runtime();assert(sets==2&&single==1&&logs==4);
 single=0;s2_setting_apply_runtime();assert(sets==2&&logs==4);
 puts("PASS actual shared runtime policy: logging, lowest allowed CPU, disabled policy, OS errors retain desired state");return 0;
}
'''
audio_probe.ROOT=root/'build/gen114/parityport/out/host-fixtures'
audio_probe.compile_probe('settings-runtime',fixture.replace('/* PRODUCTION */',native),{},compiler_override=audio_probe.CLANG,extra_flags=['/clang:--target=x86_64-pc-windows-msvc'])
for path in ('main.c','petstories_main.c','lifestories_main.c'):
    text=(root/'android/host'/path).read_text()
    assert text.count('s2_setting_apply_runtime();')==1,path
print('PASS shared runtime adapter is called by B/CS, PS and LS startup owners')
