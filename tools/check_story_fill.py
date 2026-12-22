"""Run actual typed binding/tools/fill code in all three Stories owners."""
from pathlib import Path
import audio_probe
root=Path(__file__).resolve().parents[1]
source=(root/'tools/fixtures/story_fill.c').read_text()
headers=''.join(f'#include "{(root/"android/host"/name).as_posix()}"\n' for name in ('controls_binding.h','sims2_settings.h','stories_fill.h'))
parts=[]
for name in ('controls_binding.c','stories_tools.c','stories_fill.c'):
    parts.append('\n'.join(l for l in (root/'android/host'/name).read_text().splitlines() if not l.startswith('#include "') and l!='#include <stdatomic.h>'))
source=source.replace('/* HEADERS */',headers).replace('/* PRODUCTION */','\n'.join(parts))
pthread='''#ifndef FIXTURE_PTHREAD_H
#define FIXTURE_PTHREAD_H
typedef int pthread_mutex_t;
#define PTHREAD_MUTEX_INITIALIZER 0
static int pthread_mutex_lock(int *p){assert(!*p);*p=1;return 0;}
static int pthread_mutex_unlock(int *p){assert(*p);*p=0;return 0;}
#endif
'''
audio_probe.ROOT=root/'build/gen114/parityport/out/host-fixtures'
for edition,name in ((1,'CS'),(2,'PS'),(3,'LS')):
    audio_probe.compile_probe('fill-'+name,source,{'pthread.h':pthread},compiler_override=audio_probe.CLANG,extra_flags=['/I.','/clang:--target=x86_64-pc-windows-msvc','/clang:-Wno-unused-function',f'/DTEST_ED={edition}'])
