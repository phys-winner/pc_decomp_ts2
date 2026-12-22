"""Exercise the shared service repair and actual runtime dispatch in fresh processes."""
from pathlib import Path
import audio_probe
root=Path(__file__).resolve().parents[1]

def fixture_source(windows=False):
    fixture=(root/'tools/fixtures/castaway_lifetime.c').read_text(encoding='utf-8').replace('#define VOID_HAS_CASTAWAY 1','')
    if windows:
        fixture=fixture.replace('#include <pthread.h>',r'''#include <windows.h>
typedef HANDLE pthread_t;
struct thread_start {void *(*function)(void *);void *argument;};
static DWORD WINAPI thread_entry(LPVOID pointer){struct thread_start start=*(struct thread_start *)pointer;free(pointer);start.function(start.argument);return 0;}
static int pthread_create(pthread_t *thread,void *attributes,void *(*function)(void *),void *argument){
 (void)attributes;struct thread_start *start=malloc(sizeof *start);if(!start)return 1;*start=(struct thread_start){function,argument};
 *thread=CreateThread(0,0,thread_entry,start,0,0);if(!*thread)free(start);return !*thread;
}
static int pthread_join(pthread_t thread,void **result){(void)result;DWORD status=WaitForSingleObject(thread,10000);CloseHandle(thread);return status!=WAIT_OBJECT_0;}
''')
        # Standard C declarations must precede the Windows thread boundary.
        fixture='#include <stdlib.h>\n'+fixture.replace('#include <unistd.h>','').replace('    alarm(15);','')
    originals=(root/'android/host/stories_originals.c').read_text(encoding='utf-8')
    native=(root/'android/host/stories_lifetime.c').read_text(encoding='utf-8')
    bridge=(root/'android/host/sims2_castaway_lifetime.c').read_text(encoding='utf-8')
    includes=(root/'android/host/stories_originals.h').read_text()+f'#include "{(root/"android/host/edition_binding.h").as_posix()}"\n'+(root/'android/host/stories_lifetime.h').read_text()
    body='\n'.join(line for line in (originals+'\n'+native+'\n#define VOID_HAS_CASTAWAY 1\n'+bridge).splitlines() if not line.startswith('#include "'))
    before='''typedef void (*void_fn)(void);
static void_fn void_dispatch_find(uint32_t);
static void void_dispatch_add(uint32_t,void_fn);
static void getter_call(void);static void server_call(void);static void unsubscribe_call(void);
'''
    after='''
#ifndef TEST_ED
#define TEST_ED 1
#endif
static struct {uint32_t va;void_fn fn;} entries[3];static unsigned entry_count;
static const lifetime_binding *selected(void){return lifetime_bindings+TEST_ED-1;}
static void_fn void_dispatch_find(uint32_t va){
 for(unsigned i=0;i<entry_count;++i)if(entries[i].va==va)return entries[i].fn;
 const lifetime_binding *b=selected();return va==b->allocator?sub_00E4AFF0_lifted:va==b->destroy?sub_00E53162_lifted:va==b->unsubscribe?sub_0040FB70_lifted:0;
}
static void void_dispatch_add(uint32_t va,void_fn fn){assert(entry_count<3);entries[entry_count].va=va;entries[entry_count++].fn=fn;}
static void getter_call(void){if(TEST_ED==1)sub_00E4AFF0();else void_dispatch_find(selected()->allocator)();}
static void server_call(void){if(TEST_ED==1)sub_00E53162();else void_dispatch_find(selected()->destroy)();}
static void unsubscribe_call(void){if(TEST_ED==1)sub_0040FB70();else void_dispatch_find(selected()->unsubscribe)();}
'''
    fixture=fixture.replace('sub_00E4AFF0();','getter_call();').replace('sub_00E53162();','server_call();').replace('sub_0040FB70();','unsubscribe_call();')
    fixture=fixture.replace('/* PRODUCTION */',before+includes+'\n'+body+'\n'+after)
    distribution=['castaway','petstories','lifestories']
    init='const char *edition=TEST_ED==1?"castaway":TEST_ED==2?"petstories":"lifestories";\n'
    init+=('_putenv_s("PORT_DISTRIBUTION",edition);' if windows else 'setenv("PORT_DISTRIBUTION",edition,1);')
    init+='s2_lifetime_hooks_init();assert(entry_count==(TEST_ED==1?0:3));\n'
    fixture=fixture.replace('int main(void)\n{','int main(void)\n{\n'+init)
    return fixture

if __name__=='__main__':
    audio_probe.ROOT=root/'build/gen114/parityport/out/host-fixtures'
    for ed,name in enumerate(('CS','PS','LS'),1):
        print(name,flush=True)
        audio_probe.compile_probe('lifetime-'+name,fixture_source(True),{},compiler_override=audio_probe.CLANG,
            extra_flags=['/clang:--target=x86_64-pc-windows-msvc','/clang:-Wno-unused-function',f'/DTEST_ED={ed}'])
