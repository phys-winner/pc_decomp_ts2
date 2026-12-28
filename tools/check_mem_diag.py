"""Host-only probes of production sampler lifetime and guest heap accounting."""
from pathlib import Path
import shutil
import subprocess
import zig_build
import re

ROOT = Path(__file__).resolve().parents[1]


def compile_probe(name, harness):
    # Zig supplies a host C11 stdatomic.h; the NDK clang-cl resource header
    # includes Android sys/cdefs.h even when targeting Windows.
    zig = shutil.which('zig')
    assert zig, 'host zig cc is required'
    out = ROOT / 'build/tests' / name
    out.mkdir(parents=True, exist_ok=True)
    source = out / 'probe.c'
    source.write_text(harness, encoding='utf-8')
    exe = out / 'probe.exe'
    zig_build.run([zig, 'cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                    str(source), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], check=True, timeout=10)


def function(source, signature):
    start = source.index(signature)
    return source[start:source.index('\n}', start) + 2]


gles = (ROOT / 'android/render/s2r_gles.c').read_text(encoding='utf-8')
sampler = function(gles, 'static GLuint sampler_for(')
shutdown = function(gles, 'static void gl_shutdown(')
cleanup_start = shutdown.index('    /* Delete while this context')
cleanup = shutdown[cleanup_start:shutdown.index('    eglMakeCurrent', cleanup_start)]
constants = sorted(set(re.findall(r'\bGL_[A-Z0-9_]+', sampler)))
sampler_harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdatomic.h>
typedef unsigned GLuint, GLenum;
typedef int GLint;
#define LOGGL(...) ((void)0)
#define DRAW_GL(label, call) do { call; } while (0)
/* CONSTANTS */
static struct {
    struct {uint64_t key; GLuint name;} samplers[256];
    int sampler_count, has_aniso;
    float max_aniso;
    GLuint sampler_unit[32];
} G;
static _Atomic uint64_t sampler_entries, sampler_creates, sampler_deletes, sampler_overflow;
static _Atomic uint64_t gles_program_entries, gles_stage_entries, md_gles_source_bytes;
static unsigned alive[257], bound[32], creates, deletes, live, binds, gen_fail;
static void glGenSamplers(int n, GLuint *s) {
    assert(n==1); *s=0;
    if(gen_fail) return;
    for(unsigned i=1;i<=256;++i) if(!alive[i]) {*s=i;break;}
    assert(*s); alive[*s]=1; ++creates; assert(++live<=256);
}
static void glDeleteSamplers(int n, const GLuint *s) {
    assert(n==1 && *s && alive[*s]); alive[*s]=0; ++deletes; --live;
    for(unsigned i=0;i<32;++i) if(bound[i]==*s) bound[i]=0;
}
static void glBindSampler(unsigned u, GLuint s) {assert(s && alive[s]); bound[u]=s; ++binds;}
static void glSamplerParameteri(GLuint s, GLenum k, GLint v) {(void)k;(void)v; assert(alive[s]);}
static void glSamplerParameterf(GLuint s, GLenum k, float v) {(void)k;(void)v; assert(alive[s]);}
/* PRODUCTION */
static GLuint select_sampler(unsigned key, unsigned unit) {
    uint32_t ss[16]={0}; ss[5]=1; ss[6]=1;
    ss[1]=key%6; ss[2]=(key/6)%6; ss[3]=(key/36)%6;
    GLuint s=sampler_for(ss,16,key/216);
    if(G.sampler_unit[unit]!=s) {glBindSampler(unit,s); G.sampler_unit[unit]=s;}
    assert(bound[unit]==s);
    return s;
}
int main(void) {
    uint32_t ss[16]={0}; ss[5]=ss[6]=1;
    GLuint s=sampler_for(ss,16,0);
    float bias=1.5f; memcpy(&ss[8],&bias,4);
    assert(sampler_for(ss,16,0)==s && creates==1);
    for(unsigned i=0;i<256;++i) select_sampler(i,i%32);
    assert(live==256 && G.sampler_count==256);
    /* A hit must protect every already selected unit in this draw from eviction. */
    GLuint selected[20];
    for(unsigned i=0;i<20;++i) selected[i]=select_sampler(i,i);
    select_sampler(700,20);
    for(unsigned i=0;i<20;++i) assert(alive[selected[i]] && bound[i]==selected[i]);
    for(unsigned i=256;i<512;++i) {
        unsigned unit=i%32, before=binds;
        select_sampler(i,unit);
        assert(binds>before); /* allocator reuses the deleted name immediately */
        assert(creates==deletes+live && live<=256);
        assert(sampler_entries==live && sampler_creates==creates && sampler_deletes==deletes);
        assert(sampler_overflow==deletes);
        for(int j=0;j<G.sampler_count;++j) assert(alive[G.samplers[j].name]);
        for(unsigned j=0;j<32;++j) if(G.sampler_unit[j]) assert(bound[j]==G.sampler_unit[j]);
    }
    /* Force the oldest cached name into every unit, then reuse it on a miss. */
    GLuint oldest=G.samplers[0].name;
    for(unsigned u=0;u<32;++u) {G.sampler_unit[u]=oldest; glBindSampler(u,oldest);}
    s=select_sampler(600,7); assert(s==oldest);
    for(unsigned u=0;u<32;++u) assert(G.sampler_unit[u]==(u==7?s:0));
    gen_fail=1;
    ss[1]=5; assert(sampler_for(ss,16,15)==0);
    assert(creates==deletes+live && sampler_entries==live);
    /* Every generated object is either deleted or present in the capped table. */
    assert((unsigned)G.sampler_count==live);
    /* CLEANUP */
    assert(live==0 && creates==deletes && sampler_entries==0);
    assert(sampler_creates==sampler_deletes);
    puts("PASS production sampler cache: >256 keys, capped live count, balance, bias key, LRU, reused-name invalidation, generation failure");
    return 0;
}
'''
defines = '\n'.join(f'#define {name} {i+1}' for i, name in enumerate(constants))
if __name__ == '__main__':
    compile_probe('mem-diag-samplers', sampler_harness.replace('/* CONSTANTS */', defines)
              .replace('/* PRODUCTION */', sampler).replace('/* CLEANUP */', cleanup))

memory = (ROOT / 'android/host/memory.c').read_text(encoding='utf-8')
heap_type = next(line for line in memory.splitlines() if line.startswith('typedef struct { uint32_t handle; mspace space;'))
functions = '\n'.join(function(memory, signature) for signature in (
    'static uint32_t heap_alloc_raw(', 'static int block_valid(', 'static int heap_free_raw(',
    'static uint32_t heap_realloc_raw(', 'static uint32_t heap_alloc(',
    'uint32_t void_heap_alloc(', 'int void_heap_free(',
    'uint32_t void_heap_realloc(', 'int void_heap_destroy(', 'void void_heap_stats(',
    'void void_heap_live_stats('))
heap_harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdatomic.h>
typedef void *mspace;
/* HEAP TYPE */
static heap_t heaps[2];
static int heap_count=2, heap_lock, locks, reads_for_stack;
static uint32_t process_heap=1, g_cur_func;
static uint64_t heap_released_bytes;
static union {uint64_t align; unsigned char data[65536];} storage;
static unsigned next_offset=8, fail_alloc;
#define BLOCK_MAGIC 0x48454150u
#define GPTR(va) (storage.data+(va)-0x10000u)
#define GVA(p) ((uint32_t)((unsigned char *)(p)-storage.data)+0x10000u)
#define MEM32(va) (*(uint32_t *)GPTR(va))
#define void_log(...) ((void)g_cur_func)
static heap_t *heap_find(uint32_t h) {return h>=1 && h<=2 && heaps[h-1].space ? &heaps[h-1] : NULL;}
static int void_vm_readable(uint32_t p, uint32_t n) {
    if(p>=0x1c000u) ++reads_for_stack;
    return p>=0x10000u && (uint64_t)p+n<=0x20000u;
}
static void *mspace_malloc(mspace h, size_t n) {
    (void)h; if(fail_alloc) return NULL;
    unsigned at=next_offset; next_offset+=(unsigned)((n+7)&~7u);
    assert(next_offset<sizeof storage.data); return storage.data+at;
}
static void *mspace_calloc(mspace h, size_t a, size_t b) {
    void *p=mspace_malloc(h,a*b); if(p) memset(p,0,a*b); return p;
}
static void mspace_free(mspace h, void *p) {(void)h;(void)p;}
static void *mspace_realloc(mspace h, void *p, size_t n) {
    unsigned old_size=*(uint32_t *)p+8;
    void *q=mspace_malloc(h,n); if(q) memcpy(q,p,n<old_size?n:old_size); return q;
}
static void *mspace_realloc_in_place(mspace h, void *p, size_t n) {
    (void)h;(void)n; return fail_alloc?NULL:p;
}
static void heap_release_pages(uint32_t p, uint32_t n) {(void)p;(void)n;}
static void destroy_mspace(mspace h) {(void)h;}
static void pthread_mutex_lock(int *p) {++locks; (void)p;}
static void pthread_mutex_unlock(int *p) {(void)p;}
static uint64_t mspace_footprint(mspace h) {(void)h;return 1000;}
static uint64_t mspace_max_footprint(mspace h) {(void)h;return 2000;}
/* PRODUCTION */
static void expect(uint64_t bytes, uint64_t blocks, int heaps_expected) {
    uint64_t footprint,peak,released,b,n; int count;
    void_heap_stats(&footprint,&peak,&count,&released);
    void_heap_live_stats(&b,&n);
    assert(b==bytes && n==blocks && count==heaps_expected);
}
int main(void) {
    heaps[0].space=heaps[1].space=(void *)1;
    expect(0,0,2);
    uint32_t a=void_heap_alloc(1,100,0), b=void_heap_alloc(2,50,1);
    assert(a && b); expect(150,2,2);
    fail_alloc=1; assert(!void_heap_alloc(1,90,0)); expect(150,2,2);
    assert(!void_heap_realloc(1,a,200,0,0)); expect(150,2,2);
    assert(!void_heap_realloc(1,a,200,0,1)); expect(150,2,2);
    fail_alloc=0; a=void_heap_realloc(1,a,200,1,0); assert(a); expect(250,2,2);
    for(unsigned i=100;i<200;++i) assert(!*(unsigned char *)GPTR(a+i));
    a=void_heap_realloc(1,a,25,0,1); assert(a); expect(75,2,2);
    a=void_heap_realloc(1,a,0,0,0); assert(a); expect(50,2,2);
    assert(!void_heap_free(2,a)); expect(50,2,2);
    assert(void_heap_free(1,0)); expect(50,2,2);
    assert(void_heap_free(1,a)); expect(50,1,2);
    assert(!void_heap_free(1,a)); expect(50,1,2);
    uint32_t c=void_heap_alloc(1,75,0); assert(c); expect(125,2,2);
    assert(void_heap_free(1,c)); expect(50,1,2);
    assert(!void_heap_destroy(1)); expect(50,1,2);
    assert(void_heap_destroy(2)); expect(0,0,1);
    puts("PASS production guest heap accounting: alloc/free, zero bytes, realloc grow/shrink/fail, invalid free, heap destruction");
    return 0;
}
'''


def mock_heap(tracker):
    return (heap_harness.replace('/* HEAP TYPE */', heap_type)
            .replace('/* PRODUCTION */', tracker + '\n' + functions))


if __name__ == '__main__':
    off = """
#define void_heaptrack_enabled 0
typedef struct { uint32_t pc[3]; } ht_key;
#define ht_caller() ((ht_key){{0}})
#define ht_add(...) ((void)guest_entry)
#define ht_remove(block) ((void)0)
#define ht_resize(old, block, size) ((void)0)
#define ht_destroy(handle) ((void)0)
"""
    compile_probe('mem-diag-heap', mock_heap(off))
