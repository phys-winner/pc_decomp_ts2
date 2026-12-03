"""Host checks for production VM/host-origin attribution and surface cleanup.

No device, game data writes, or GPU. Uses the same Zig host harness as the
existing heap-accounting tests. Caps tables to force overflow/reuse paths.
"""
from pathlib import Path
from check_mem_diag import compile_probe, mock_heap, function

ROOT = Path(__file__).resolve().parents[1]
memory = (ROOT / 'android/host/memory.c').read_text(encoding='utf-8')
diag = (ROOT / 'android/host/memdiag.inc').read_text(encoding='utf-8').replace('#include <malloc.h>', '')
off = r'''
#define void_heaptrack_enabled 0
typedef struct { uint32_t pc[3]; } ht_key;
#define ht_caller() ((ht_key){{0}})
#define ht_add(...) ((void)guest_entry)
#define ht_remove(block) ((void)0)
#define ht_resize(old, block, size) ((void)0)
#define ht_destroy(handle) ((void)0)
'''
heap = mock_heap(off).split('static void expect(')[0]
setup = r'''
#include <stdlib.h>
#include <errno.h>
#include <time.h>
#include <stdarg.h>
#undef ht_add
#define ht_add(...) ((void)0)
static int *ht;
#undef void_log
static char log_lines[1024][300];
static unsigned log_count, starts, sleeps, dumps;
static const char *test_env;
static void void_log(const char *fmt,...) {
    assert(log_count<1024);
    va_list ap;va_start(ap,fmt);vsnprintf(log_lines[log_count++],300,fmt,ap);va_end(ap);
}
static char *env_mock(const char *name) {assert(!strcmp(name,"PORT_MEM_DIAG"));return (char *)test_env;}
#define getenv env_mock
#define pthread_t int
#define pthread_create(t,a,f,b) (++starts,*(t)=1,(void)(f),0)
#define pthread_detach(t) ((void)(t))
#define CLOCK_MONOTONIC 1
#define TIMER_ABSTIME 1
static int clock_mock(int id,struct timespec *t) {assert(id==1);*t=(struct timespec){7,456};return 0;}
static int sleep_mock(int id,int flags,const struct timespec *t,struct timespec *rem) {
    assert(id==1 && flags==1 && !rem && t->tv_nsec==456);
    assert(t->tv_sec==(sleeps<2?67:127));
    return ++sleeps==1?EINTR:sleeps==2?0:EINVAL;
}
#define clock_gettime clock_mock
#define clock_nanosleep sleep_mock
struct mallinfo {size_t uordblks;};
static struct mallinfo mallinfo(void) {return (struct mallinfo){123};}
#define MD_SITES 20u
#define MD_BLOCKS 8u
#define MD_BUCKETS 2u
#define PAGES 64u
#define GUEST_PAGE 4096u
#define VOID_MEM_DIAG_IMPL 1
enum {ST_FREE,ST_RESERVE,ST_COMMIT};
static uint8_t page_state[PAGES];
static uint16_t page_protect[PAGES],page_alloc[PAGES];
static int vm_lock,fail_vm;
static void vm_invalidate(void) {}
static void md_pages(uint32_t first,uint32_t count,uint8_t state);
/* SET PAGES */
static uint32_t void_vm_alloc(uint32_t a,uint32_t n,uint32_t t,uint32_t p) {
    (void)t;(void)p;if(fail_vm)return 0;set_pages(a>>12,n>>12,ST_COMMIT,4,a>>12);return a;
}
static uint32_t void_vm_map_file(int f,uint64_t o,uint32_t n,int w,int s) {
    (void)f;(void)o;(void)w;(void)s;return void_vm_alloc(0x20000,n,0,4);
}
static uint32_t void_process_heap(void) {return 1;}
static uint32_t void_galloc(uint32_t n) {return heap_alloc(1,n,1,0);}
'''.replace('/* SET PAGES */', function(memory, 'static void set_pages('))
cases = r'''
void d3d_mem_diag_dump(void) {++dumps;}
void d3d_rt_mem_diag_dump(void) {++dumps;}
void s2r_gles_mem_diag_dump(void) {++dumps;}
int main(void) {
    heaps[0].space=heaps[1].space=(void *)1;
    md_init();assert(!md && !starts);
    test_env="0";md_init();assert(!md && !starts);
    test_env="01";md_init();assert(!md && !starts);
    int before=locks;assert(void_md_galloc(1,"disabled",1));assert(locks==before);
    test_env="1";md_init();md_init();assert(md && starts==1);
    md_scope=(md_context){"outer",99,0xA0001111};
    fail_vm=1;assert(!void_md_vm_alloc(0x10000,8192,0,4,"VirtualAlloc",20,0xA0002222));
    assert(md->vm_count==1 && md_scope.line==99);
    fail_vm=0;assert(void_md_vm_alloc(0x10000,8192,0,4,"VirtualAlloc",20,0xA0002222));
    assert(md->vm[1].bytes==8192 && md->vm[1].blocks==2 && md->vm[1].creates==2);
    assert(md_scope.line==99 && md->vm[1].caller==0xA0002222);
    assert(void_md_vm_alloc(0x10000,8192,0,4,"other",21,0xA0003333));
    assert(md->vm[1].bytes==8192 && md->vm[2].bytes==0); /* same committed pages */
    set_pages(16,1,ST_RESERVE,0,16);assert(md->vm[1].bytes==4096);
    set_pages(16,1,ST_COMMIT,4,16);assert(md->vm[3].bytes==4096);
    set_pages(16,2,ST_FREE,0,0);assert(!md->vm[1].bytes && !md->vm[3].bytes);
    assert(void_md_vm_map_file(1,0,4096,0,0,"MapViewOfFile",30,0xA0004444));
    assert(md->vm[4].bytes==4096);set_pages(32,1,ST_FREE,0,0);assert(!md->vm[4].bytes);
    md_scope=(md_context){0};
    for(unsigned i=0;i<30;++i) {
        md_scope=(md_context){"many",i,0xA0005000+i};set_pages(1,1,ST_COMMIT,4,0);
        set_pages(1,1,ST_FREE,0,0);
    }
    assert(md->vm_site_drops && !md->vm[0].bytes);
    uint32_t a=void_md_galloc(100,"surface_storage",10), b=void_md_galloc(200,"buffer_create",11);
    assert(a && b && md->guest[1].bytes==100 && md->guest[2].bytes==200);
    fail_alloc=1;assert(!void_md_galloc(40,"failed",12));
    assert(!void_md_heap_realloc(1,a,250,0,0) && md->guest[1].bytes==100);
    fail_alloc=0;uint32_t moved=void_md_heap_realloc(1,a,250,0,0);
    assert(moved && moved!=a && !*md_link(a) && *md_link(moved) && md->guest[1].bytes==250);
    assert(void_md_heap_realloc(1,moved,50,0,1)==moved && md->guest[1].bytes==50);
    assert(!void_md_heap_free(2,moved) && md->guest[1].bytes==50);
    assert(void_md_heap_free(1,moved) && void_md_heap_free(1,b));
    assert(!md->guest[1].bytes && !md->guest[2].bytes && md->guest[1].releases==1);
    unsigned used=md->used;
    for(unsigned i=0;i<30;++i) {a=void_md_galloc(0,"zero",14);assert(a);assert(void_md_heap_free(1,a));}
    assert(md->used==used);
    uint32_t blocks[MD_BLOCKS+1];
    for(unsigned i=0;i<=MD_BLOCKS;++i)blocks[i]=void_md_galloc(i+1,"full",15);
    assert(md->block_drops==1);
    for(unsigned i=0;i<=MD_BLOCKS;++i)assert(void_md_heap_free(1,blocks[i]));
    for(unsigned i=0;i<md->guest_count;++i)assert(!md->guest[i].bytes && !md->guest[i].blocks);
    log_count=0;md_reporter(NULL);assert(sleeps==3 && dumps==3);
    assert(strstr(log_lines[0],"vm total_bytes=0") && strstr(log_lines[1],"host_guest total_bytes=0"));
    /* Rank by exact bytes, retaining only ten live rows. */
    memset(md->vm,0,sizeof md->vm);md->vm_count=15;
    for(unsigned i=1;i<15;++i){md->vm[i].bytes=i*4096;md->vm[i].file="rank";md->vm[i].line=i;}
    log_count=0;md_top("vm",md->vm,md->vm_count,0,0);
    assert(log_count==11 && strstr(log_lines[1],"host=rank:14 ") && strstr(log_lines[10],"host=rank:5 "));
    puts("PASS production memdiag: exact enable, 60s/EINTR reporter, page transitions/recommit, file map, scope restoration, host allocation/free/realloc/failure, collisions, overflow, reuse, top ten");
    return 0;
}
'''
compile_probe('basemem-attribution', heap + setup + diag + cases)

resource = (ROOT / 'android/host/d3d9_resource.c').read_text(encoding='utf-8')
hist = (ROOT / 'android/host/d3d9_memdiag.inc').read_text(encoding='utf-8')
gpu_setup = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define MD_D3D_ROWS 8u
static int void_mem_diag_enabled=1,md_d3d_locks;
#define pthread_mutex_t int
#define PTHREAD_MUTEX_INITIALIZER 0
#define pthread_mutex_lock(p) (++md_d3d_locks,(void)(p))
#define pthread_mutex_unlock(p) ((void)(p))
static void void_log(const char *fmt,...) {(void)fmt;}
#define D3DRTYPE_SURFACE 1u
#define D3DRTYPE_VERTEXBUFFER 6u
#define D3DRTYPE_INDEXBUFFER 7u
#define D3DPOOL_MANAGED 1u
#define D3DPOOL_SYSTEMMEM 2u
#define D3DPOOL_SCRATCH 3u
typedef struct void_com_object {unsigned guest;int refs;void (*destroy)(struct void_com_object *);} void_com_object;
typedef struct {unsigned bits,block_bytes;} d3d_format;
typedef struct d3d_surface d3d_surface;
typedef struct {void_com_object com;unsigned rtype,pool,format,width,height,depth,levels;int faces,screen_sized;unsigned gl;const d3d_format *fmt;d3d_surface **surfaces;uint32_t *sysmem;uint64_t gl_bytes;} d3d_texture;
struct d3d_surface {void_com_object com;unsigned pool,format,width,height,sysmem,lock_mem,locked,screen_sized,gl_msaa_depth,gl_msaa_samples,gl;uint64_t gl_bytes;const d3d_format *fmt;d3d_texture *container;};
typedef struct {unsigned index,pool,format,size;} d3d_buffer;
static unsigned d3d_format_pitch(const d3d_format *f,unsigned w) {return f->block_bytes?((w+3)/4)*f->block_bytes:w*f->bits/8;}
static unsigned d3d_format_rows(const d3d_format *f,unsigned h) {return f->block_bytes?(h+3)/4:h;}
static int native_backend;
static unsigned alive[4096],frees,deletes,backend_deletes;
static uint64_t stat_surfaces,stat_surface_bytes,stat_textures,stat_texture_bytes;
static int s2r_on(void) {return native_backend;}
static void s2r_surface_release(d3d_surface *s) {(void)s;++backend_deletes;}
static void s2r_texture_release(d3d_texture *t) {(void)t;++backend_deletes;}
static void d3d_scaled_remove(void *p) {(void)p;}
static void d3d_gl_forget_texture(unsigned n) {(void)n;}
static void glDeleteTextures(int n,unsigned *p) {assert(n==1 && *p);++deletes;}
static void glDeleteRenderbuffers(int n,unsigned *p) {assert(n==1 && *p);++deletes;}
static void void_gfree(unsigned va) {assert(va<4096 && alive[va]);alive[va]=0;++frees;}
typedef struct {void (*fn)(void *);void *p;} job;
static job queue[16];static unsigned jobs;
static void d3d_rt_call(void (*fn)(void *),const void *p,unsigned n) {assert(n==sizeof(void *));memcpy(&queue[jobs].p,p,n);queue[jobs++].fn=fn;}
static void drain(void) {for(unsigned i=0;i<jobs;++i)queue[i].fn(&queue[i].p);jobs=0;}
static unsigned void_com_release(void_com_object *o) {if(--o->refs>0)return (unsigned)o->refs;o->destroy(o);return 0;}
'''
gpu_functions = '\n'.join(function(resource, x) for x in (
    'static void run_surface_destroy(', 'static void surface_destroy(',
    'static void run_texture_destroy(', 'static void texture_destroy('))
gpu_cases = r'''
static const d3d_format rgba={32,0},dxt={4,8};
static d3d_surface *surface(unsigned pool,unsigned temp,unsigned persistent,d3d_texture *parent) {
    d3d_surface *s=calloc(1,sizeof *s);assert(s);s->pool=pool;s->width=s->height=32;s->fmt=&rgba;
    s->com.refs=1;s->com.destroy=surface_destroy;s->container=parent;
    s->sysmem=persistent;s->lock_mem=temp?temp:persistent;s->locked=temp?2:persistent?1:0;
    if(temp)alive[temp]=1;if(persistent)alive[persistent]=1;
    if(!parent){s->gl=5;s->gl_bytes=4096;++stat_surfaces;stat_surface_bytes+=4096;}
    md_surface_event(s,0);return s;
}
static uint64_t pending(void) {uint64_t n=0;for(unsigned i=0;i<md_d3d_used;++i)n+=md_d3d_rows[i].releases-md_d3d_rows[i].destroys;return n;}
int main(void) {
    assert(md_d3d_bytes(&rgba,32,32,1,2,1)==5120);
    assert(md_d3d_bytes(&dxt,5,5,1,1,6)==192);
    void_mem_diag_enabled=0;md_d3d_event(1,0,21,4096,10,0);assert(!md_d3d_locks && !md_d3d_rows);
    void_mem_diag_enabled=1;
    d3d_surface *s=surface(0,100,0,NULL);void_com_release(&s->com);
    assert(!alive[100] && frees==1 && deletes==0 && pending()==1);drain();assert(deletes==1 && !pending());
    s=surface(2,0,101,NULL);void_com_release(&s->com);assert(!alive[101] && frees==2);drain();
    /* Unlocked temporary: Unlock already returned its allocation. */
    s=surface(0,102,0,NULL);void_gfree(102);s->locked=0;s->lock_mem=0;void_com_release(&s->com);drain();assert(frees==3);
    /* Destroying a texture also ends its locked level views, without freeing
       persistent alias memory twice. Test both a temporary and a managed copy. */
    for(unsigned pool=0;pool<=1;++pool) {
        d3d_texture *t=calloc(1,sizeof *t);t->pool=pool;t->rtype=3;t->format=21;t->fmt=&rgba;
        t->width=t->height=32;t->depth=t->faces=1;t->levels=1;t->com.refs=1;t->com.destroy=texture_destroy;
        t->surfaces=calloc(1,sizeof *t->surfaces);
        if(pool){t->sysmem=calloc(1,4);t->sysmem[0]=104;alive[104]=1;}
        t->surfaces[0]=surface(pool,pool?0:103,0,t);
        if(pool){t->surfaces[0]->lock_mem=104;t->surfaces[0]->locked=1;}
        t->gl=6;t->gl_bytes=4096;++stat_textures;stat_texture_bytes+=4096;md_texture_event(t,0);
        unsigned old=frees;void_com_release(&t->com);assert(frees==old+1 && pending()==2);drain();assert(!pending());
    }
    native_backend=1;s=surface(0,105,0,NULL);void_com_release(&s->com);drain();assert(!alive[105] && backend_deletes==1);
    for(unsigned i=0;i<md_d3d_used;++i) {
        md_d3d_row *r=&md_d3d_rows[i];assert(r->creates==r->releases && r->creates==r->destroys && !r->live_bytes && !r->host_bytes);
    }
    d3d_buffer b={.index=0,.pool=1,.size=4097};
    md_buffer_event(&b,0);md_buffer_event(&b,1);md_buffer_event(&b,2);
    for(unsigned i=0;i<20;++i)md_d3d_event(6,i,0,4097,20,0);assert(md_d3d_drops);
    puts("PASS production D3D diagnostics and surface/texture destructors: temporary lock release, persistent aliases, prior unlock, queued deletes, GLES/native branches, format/mip/BC bytes, balanced counters, overflow");
    return 0;
}
'''
compile_probe('basemem-lifetime', gpu_setup+hist+gpu_functions+gpu_cases)

gles = (ROOT / 'android/render/s2r_gles.c').read_text(encoding='utf-8')
types = ''
for name in ('gl_stage', 'gl_program'):
    start = gles.index('typedef struct '+name+' {')
    types += gles[start:gles.index('} '+name+';',start)+len('} '+name+';')]+'\n'
cache_setup = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdatomic.h>
typedef unsigned GLuint;
typedef struct s2r_lib_shader s2r_lib_shader;
/* TYPES */
static struct {gl_program *programs[256];gl_stage *stages[256];} G;
static _Atomic uint64_t md_gles_source_bytes;
static unsigned allocated,freed,programs[16],shaders[16],pdeletes,sdeletes;
static void *take(size_t n) {void *p=calloc(1,n);assert(p);++allocated;return p;}
static void give(void *p) {if(p){++freed;free(p);}}
#define free give
static void glDeleteProgram(GLuint p) {assert(p<16 && programs[p]);programs[p]=0;++pdeletes;}
static void glDeleteShader(GLuint p) {assert(p<16 && shaders[p]);shaders[p]=0;++sdeletes;}
'''.replace('/* TYPES */',types)
cache_cases = r'''
int main(void) {
    for(unsigned repeat=0;repeat<100;++repeat) {
        gl_program *a=take(sizeof *a),*b=take(sizeof *b),*c=take(sizeof *c);
        gl_stage *s=take(sizeof *s),*t=take(sizeof *t);
        a->name=1;atomic_store(&a->linked,1); /* adopted: one deletion */
        atomic_store(&b->linked,2);         /* completed but not adopted */
        a->next=b;b->next=c;G.programs[255]=a;programs[1]=programs[2]=1;
        s->src=take(100);s->name=3;s->next=t;t->src=take(10);G.stages[0]=s;shaders[3]=1;
        atomic_store(&md_gles_source_bytes,110);
        gl_program_cache_clear();gl_program_cache_clear();
        assert(!G.programs[255] && !G.stages[0]);
        assert(allocated==freed && pdeletes==(repeat+1)*2 && sdeletes==repeat+1);
    }
    puts("PASS production GLES cache shutdown: repeated cleanup, CPU nodes/source freed, compiled/failed stages, synchronous/adopted/unadopted programs, no double delete");
    return 0;
}
'''
assert gles.index('    linkers_stop();',gles.index('static void gl_shutdown(')) < gles.index('    gl_program_cache_clear();',gles.index('static void gl_shutdown('))
compile_probe('basemem-shader-cleanup',cache_setup+function(gles,'static void gl_program_cache_clear(')+cache_cases)

thread = (ROOT / 'android/host/d3d9_thread.c').read_text(encoding='utf-8')
queue_setup = r'''
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <stdatomic.h>
typedef void (*d3d_rt_fn)(void *);
typedef struct {uint32_t size,wrap;d3d_rt_fn fn;} rec_t;
static union {uint64_t align;uint8_t bytes[128];} data;
static uint8_t *ring=data.bytes;
static int threaded=1,on_render,inline_depth,void_mem_diag_enabled;
static d3d_rt_fn inline_fn[1],open_fn;
static uint8_t *inline_payload[1];
static void *open_big;
static uint32_t open_payload_bytes,open_size,unpublished;
static uint64_t open_at,written;
static _Atomic uint64_t head,md_rt_big,md_rt_big_allocs,md_rt_big_frees;
#define RING_BYTES 128u
#define PUBLISH_RECORDS 48u
#define PUBLISH_BYTES 65536u
static void publish(void) {atomic_store(&head,written);}
static unsigned received;
static void callback(void *p) {assert(*(unsigned *)p==1234);++received;}
'''
queue_cases = r'''
int main(void) {
    for(unsigned mode=0;mode<2;++mode) {
        void_mem_diag_enabled=mode;
        open_at=0;open_size=64;open_fn=callback;open_payload_bytes=100;
        open_big=malloc(100);*(unsigned *)open_big=1234;
        if(mode){atomic_fetch_add(&md_rt_big,100);atomic_fetch_add(&md_rt_big_allocs,1);}
        d3d_rt_commit();assert(!open_big && written==64);
        rec_t *r=(rec_t *)ring;assert(r->fn==run_big);r->fn(ring+sizeof *r);
        assert(received==mode+1 && !atomic_load(&md_rt_big));
    }
    assert(atomic_load(&md_rt_big_allocs)==1 && atomic_load(&md_rt_big_frees)==1);
    puts("PASS production render queue big-payload serialization/free with diagnostics off/on");
}
'''
compile_probe('basemem-render-queue',queue_setup+function(thread,'static void run_big(')+function(thread,'void d3d_rt_commit(')+queue_cases)

threads = (ROOT / 'android/host/threads.c').read_text(encoding='utf-8')
thread_setup = r'''
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <setjmp.h>
typedef struct void_object {int refs,signaled,count;void *data;void (*destroy)(struct void_object *);} void_object;
typedef struct void_thread {
    uint32_t tib,stack_lo,stack_hi,id,start,param,exit_code,suspended;
    int wake,pt,guest_owned,exit_armed;
    jmp_buf exit_jb;
    void_object *object;
    struct void_thread *next_thread;
} void_thread;
static void_thread *all_threads,*t_self;
static unsigned words[0x10000/4],heap_alive[0x10000],maps_alive[0x10000];
static uint32_t g_esp,g_fs_base,error,args[6];
static int threads_lock,wait_lock,handle_lock,machine_owned,exit_mode;
static unsigned vm_frees,guest_frees,host_frees,cond_destroys,wakes,attr_destroys;
#define MEM32(a) words[(a)/4]
#define STATIC_TLS_MAX 8u
#define GUEST_STACK_DEFAULT (1u<<20)
#define HOST_STACK_SIZE (32u<<20)
#define ERROR_NOT_ENOUGH_MEMORY_ 8u
#define VOID_OBJ_THREAD 1
#define PTHREAD_CREATE_DETACHED 1
#define VLOG(...) ((void)0)
static void void_log(const char *fmt,...) {(void)fmt;assert(0);}
static void mutex_lock(int *p) {(void)p;}
static void mutex_unlock(int *p) {(void)p;}
#define pthread_mutex_lock mutex_lock
#define pthread_mutex_unlock mutex_unlock
static void pthread_cond_destroy(int *p) {(void)p;++cond_destroys;}
static void host_free(void *p) {if(p){++host_frees;free(p);}}
#define free host_free
static void void_gfree(unsigned va) {assert(machine_owned && heap_alive[va]);heap_alive[va]=0;++guest_frees;}
static int void_vm_free(unsigned va,unsigned size,unsigned type) {assert(machine_owned && !size && type==0x8000 && maps_alive[va]);maps_alive[va]=0;++vm_frees;return 1;}
static void pin_guest_thread(void) {}
static void void_machine_enter(void) {assert(!machine_owned);machine_owned=1;}
static void void_machine_leave(void) {assert(machine_owned && !t_self->tib && !t_self->stack_lo);machine_owned=0;}
static void wake_waiters(void_object *o) {assert(o->signaled && !((void_thread *)o->data)->tib);++wakes;}
static unsigned void_call_guest(unsigned start,int n,const unsigned *a,int pops) {
    (void)start;(void)a;assert(n==1 && pops && t_self->exit_armed);
    if(exit_mode){t_self->exit_code=77;longjmp(t_self->exit_jb,1);}return 42;
}
/* CLEANUP AND OBJECT FUNCTIONS */
static void_thread *thread_new(unsigned stack) {
    (void)stack;void_thread *t=calloc(1,sizeof *t);assert(t);t->stack_lo=0x4000;t->stack_hi=0x8000;t->tib=0x1000;t->id=100;
    assert(!maps_alive[t->stack_lo] && !maps_alive[t->tib]);maps_alive[t->stack_lo]=maps_alive[t->tib]=1;
    MEM32(t->tib+0x2c)=0x200;memset(&MEM32(0x200),0,32);MEM32(0x200)=0x300;MEM32(0x204)=0x400;
    heap_alive[0x200]=heap_alive[0x300]=heap_alive[0x400]=1;t->next_thread=all_threads;all_threads=t;return t;
}
static void_object *void_object_new(int kind,size_t extra) {(void)kind;(void)extra;return calloc(1,sizeof(void_object));}
static void_object *handle;
static unsigned void_handle_new(void_object *o) {handle=o;return 0x1004;}
static int void_handle_close(unsigned h) {assert(h==0x1004 && handle);void_object_release(handle);handle=NULL;return 1;}
static void void_set_last_error(unsigned e) {error=e;}
#define pthread_attr_t int
#define pthread_attr_init(a) (*(a)=0)
#define pthread_attr_setstacksize(a,n) ((void)(a),(void)(n))
#define pthread_attr_setdetachstate(a,n) ((void)(a),(void)(n))
#define pthread_attr_destroy(a) (++attr_destroys,(void)(a))
#define pthread_create(t,a,f,b) ((void)(t),(void)(a),(void)(f),(void)(b),1)
#define WINAPI_EXPORT(k,n,c) static uint32_t test_##n(void)
#define ARG(n) args[n]
'''
thread_setup=thread_setup.replace('/* CLEANUP AND OBJECT FUNCTIONS */','\n'.join(function(threads,x) for x in (
    'static void thread_guest_cleanup(', 'static void thread_object_destroy(', 'void void_object_release(')))
thread_cases = r'''
static void_object *object_for(void_thread *t,int refs) {void_object *o=void_object_new(1,0);o->refs=refs;o->data=t;o->destroy=thread_object_destroy;t->object=o;return o;}
int main(void) {
    void_thread neighbor={0};all_threads=&neighbor;
    for(unsigned mode=0;mode<3;++mode) {
        void_thread *t=thread_new(0);void_object *o=object_for(t,mode==2?1:2);
        exit_mode=mode==1;unsigned old=host_frees;thread_main(t);
        assert(!machine_owned && !t_self && all_threads==&neighbor && !maps_alive[0x1000] && !maps_alive[0x4000]);
        assert(!heap_alive[0x200] && !heap_alive[0x300] && !heap_alive[0x400]);
        if(mode!=2){assert(o->refs==1 && o->count==(mode==1?77:42) && host_frees==old);void_object_release(o);}
        assert(host_frees==old+2);
    }
    assert(wakes==3 && cond_destroys==3 && vm_frees==6 && guest_frees==9);
    machine_owned=1;unsigned old=host_frees;
    assert(!test_CreateThread() && error==8 && !handle && all_threads==&neighbor && attr_destroys==1);
    assert(host_frees==old+2 && vm_frees==8 && guest_frees==12 && cond_destroys==4);
    /* A completed thread in the middle is unlinked; repeated retirement is safe. */
    void_thread *t=thread_new(0);t->next_thread=NULL;all_threads=&neighbor;neighbor.next_thread=t;
    thread_guest_cleanup(t);thread_guest_cleanup(t);assert(!neighbor.next_thread && all_threads==&neighbor);
    void_object_release(object_for(t,1));
    assert(vm_frees==10 && guest_frees==15 && cond_destroys==5);
    puts("PASS production thread exit and CreateThread failure: return/ExitThread longjmp, running/handle references, list unlink before completion, stack/TIB/static TLS reclamation, final host free, failure cleanup, repeat retirement");
}
'''
compile_probe('basemem-thread-cleanup',thread_setup+function(threads,'static void *thread_main(')+function(threads,'WINAPI_EXPORT(K32, CreateThread, 6)')+thread_cases)
