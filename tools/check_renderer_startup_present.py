"""No-device fault injection of production linker startup and present control flow.

Run with Linux/WSL Python + cc (real pthreads/monotonic timed waits). Only the
presenters' rendering bodies are elided; their status, pacing, failure and tail
code run verbatim against API spies. Output stays in the worker's scratch tree.
"""
from pathlib import Path
import os
import subprocess

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'build/gen178/w/gl3/check'


def function(source, signature):
    start = source.index(signature)
    return source[start:source.index('\n}\n', start) + 3]


def run(name, source):
    if (ROOT / 'build/gen178/NOCOMPILE').exists():
        raise SystemExit('NOCOMPILE is present; no compiler was started')
    OUT.mkdir(parents=True, exist_ok=True)
    c = OUT / (name + '.c')
    exe = OUT / name
    c.write_text(source, encoding='utf-8')
    subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-O1', '-g',
                    '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                    '-Wno-missing-field-initializers', '-pthread', str(c), '-o', str(exe)], check=True, cwd=OUT)
    subprocess.run([str(exe)], check=True, timeout=20, cwd=OUT)


LINK_PRELUDE = r'''
#define _GNU_SOURCE
#include <assert.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
typedef unsigned GLuint, GLenum;
typedef int GLint, GLsizei, EGLContext, EGLSurface, EGLint;
typedef unsigned d3d_program_key;
typedef struct { _Atomic unsigned linked; _Atomic int link_state; } gl_program;
enum { LINK_PENDING=1, LINK_DONE, LINK_FAILED, LINK_NONE, GL_VERTEX_SHADER,
 GL_FRAGMENT_SHADER, GL_COMPILE_STATUS, GL_LINK_STATUS, GL_PROGRAM_BINARY_RETRIEVABLE_HINT,
 GL_TRUE, EGL_CONTEXT_MAJOR_VERSION, EGL_CONTEXT_MINOR_VERSION, EGL_NONE, EGL_WIDTH, EGL_HEIGHT };
#define EGL_NO_CONTEXT 0
#define EGL_NO_SURFACE 0
#define GL_NO_ERROR 0
#define LOGGL(...) ((void)0)
static struct { int display, config, context, gles_minor; } G = {1,1,1,2};
static int unshared, fail_current, delayed, lost, fail_create, fail_pbuffer, fail_thread;
static int cpus=4, next_context, creates, deletes, destroyed_contexts, destroyed_surfaces;
static _Atomic int queries, linked_jobs;
static _Thread_local int current=1, error, local_queries, local_creates;
static struct { int live, creator; char source[96]; } shaders[4][128];
static unsigned next_shader[4];
static pthread_mutex_t api_lock=PTHREAD_MUTEX_INITIALIZER;
static unsigned ns(void){return unshared&&current>1?(unsigned)current-1:0;}
static uint64_t s2r_now_ns(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000000000+t.tv_nsec;}
static GLuint glCreateShader(GLenum type){
 ++local_creates;
 pthread_mutex_lock(&api_lock);unsigned n=ns(),s=++next_shader[n];assert(s<128);
 shaders[n][s].live=1;shaders[n][s].creator=current;++creates;
 if(lost&&current==lost)error=0x507;
 pthread_mutex_unlock(&api_lock);return s;
}
static void glShaderSource(GLuint s,int count,const char **text,const int *length){
 pthread_mutex_lock(&api_lock);assert(shaders[ns()][s].live);snprintf(shaders[ns()][s].source,96,"%s",*text);pthread_mutex_unlock(&api_lock);
}
static void glGetShaderSource(GLuint s,int size,int *len,char *out){
 ++local_queries;
 atomic_fetch_add(&queries,1);pthread_mutex_lock(&api_lock);
 if(s>=128||!shaders[ns()][s].live){error=0x501;*len=0;out[0]=0;}
 else {snprintf(out,size,"%s",shaders[ns()][s].source);*len=(int)strlen(out);}
 pthread_mutex_unlock(&api_lock);
}
static int glGetError(void){int e=error;error=0;return e;}
static void glDeleteShader(GLuint s){
 pthread_mutex_lock(&api_lock);assert(s<128&&shaders[ns()][s].live);
 assert(shaders[ns()][s].creator==current);shaders[ns()][s].live=0;++deletes;pthread_mutex_unlock(&api_lock);
}
static void glFinish(void){}
static void glCompileShader(GLuint s){}
static void glGetShaderiv(GLuint s,GLenum q,GLint *ok){*ok=1;}
static void glGetShaderInfoLog(GLuint s,int n,int *len,char *out){out[0]=0;}
static GLuint glCreateProgram(void){return 91;}
static void glAttachShader(GLuint p,GLuint s){}
static void glProgramParameteri(GLuint p,GLenum q,int v){}
static void glLinkProgram(GLuint p){atomic_fetch_add(&linked_jobs,1);}
static void glGetProgramiv(GLuint p,GLenum q,int *ok){*ok=1;}
static void glGetProgramInfoLog(GLuint p,int n,int *len,char *out){out[0]=0;}
static void glDeleteProgram(GLuint p){}
static void d3d_program_cache_store(d3d_program_key key,GLuint p){}
static void d3d_rt_wait_begin(void){}
static void d3d_rt_wait_end(void){}
static int eglMakeCurrent(int d,int s,int read,int ctx){
 if(delayed&&ctx==delayed)usleep(3000000);
 if(fail_current&&ctx==fail_current)return 0;
 current=ctx;return 1;
}
static int eglCreateContext(int d,int cfg,int share,const int *args){
 assert(share==1);int c=++next_context;return c==fail_create?0:c;
}
static int eglCreatePbufferSurface(int d,int cfg,const int *args){return next_context==fail_pbuffer?0:next_context;}
static void eglDestroyContext(int d,int c){++destroyed_contexts;}
static void eglDestroySurface(int d,int s){++destroyed_surfaces;}
static void __system_property_get(const char *key,char *v){v[0]=0;}
static long test_sysconf(int n){return cpus;}
#define sysconf test_sysconf
static int test_pthread_create(pthread_t *t,const pthread_attr_t *a,void *(*f)(void *),void *arg){
 if(fail_thread&&(intptr_t)arg==fail_thread-1)return 11;
 return pthread_create(t,a,f,arg);
}
#define pthread_create test_pthread_create
'''

LINK_CHECK = r'''
static void reset(void){
 current=1;cpus=4;unshared=fail_current=delayed=lost=fail_create=fail_pbuffer=fail_thread=0;
 next_context=1;creates=deletes=destroyed_contexts=destroyed_surfaces=0;
 local_queries=local_creates=0;
 memset(shaders,0,sizeof shaders);memset(next_shader,0,sizeof next_shader);
 atomic_store(&queries,0);atomic_store(&linked_jobs,0);
}
static void cleanup(int contexts,int surfaces){
 linkers_stop();assert(creates==deletes);assert(!L.threads&&!L.stop&&!L.startup&&!L.state);
 assert(destroyed_contexts==contexts&&destroyed_surfaces==surfaces);
}
static void ready_is_cached(int expected){
 int q=local_queries,c=local_creates;
 for(int i=0;i<1000;++i)assert(linkers_ready()==expected);
 assert(q==local_queries&&c==local_creates);
}
int main(void){
 reset();assert(linkers_ready());assert(L.threads==2);ready_is_cached(1);
 for(int n=0;n<20;++n){
  gl_program p={0};atomic_store(&p.link_state,LINK_PENDING);
  link_job *j=calloc(1,sizeof *j);j->p=&p;j->vs="vertex";j->ps="pixel";
  pthread_mutex_lock(&L.lock);if(L.tail)L.tail->next=j;else L.head=j;L.tail=j;
  pthread_cond_signal(&L.wake);pthread_mutex_unlock(&L.lock);
  assert(program_wait(&p)==&p&&p.name==91);
 }
 assert(atomic_load(&linked_jobs)==20);cleanup(2,2);
 /* Two nonsharing namespaces can both contain shader id 1, but wrong text. */
 reset();unshared=1;shaders[1][1].live=shaders[2][1].live=1;
 strcpy(shaders[1][1].source,"unrelated id collision");strcpy(shaders[2][1].source,"another shader");
 assert(!linkers_ready());ready_is_cached(0);cleanup(2,2);
 /* The second worker must also pass; testing only the first is insufficient. */
 reset();fail_current=3;assert(!linkers_ready());ready_is_cached(0);cleanup(2,2);
 reset();lost=3;assert(!linkers_ready());cleanup(2,2);
 reset();delayed=3;uint64_t start=s2r_now_ns();assert(!linkers_ready());
 uint64_t elapsed=s2r_now_ns()-start;assert(elapsed>=1900000000ull&&elapsed<2800000000ull);
 printf("startup timeout %.1f ms (worker delayed 3000 ms)\n",(double)elapsed/1e6);
 ready_is_cached(0);cleanup(2,2);
 reset();fail_create=2;assert(!linkers_ready());cleanup(0,0);
 reset();fail_pbuffer=2;assert(!linkers_ready());cleanup(1,0);
 reset();fail_thread=1;assert(!linkers_ready());cleanup(1,1);
 reset();fail_create=3;assert(linkers_ready());assert(L.threads==1);cleanup(1,1);
 reset();cpus=8;assert(linkers_ready());assert(L.threads==3);cleanup(3,3);
 reset();cpus=8;fail_current=4;assert(!linkers_ready());cleanup(3,3);
 reset();assert(linkers_ready());cleanup(2,2);
 puts("PASS linker: bidirectional/all-worker sharing, colliding IDs, make-current failure, context loss, bounded timeout, partial creation, ownership cleanup, restart, 20 jobs, 1000 cached misses without GL queries");
}
'''

PRESENT_PRELUDE = r'''
#include <assert.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef int EGLint,EGLSurface,VkResult;
typedef unsigned GLuint;
enum { EGL_TRUE=1,EGL_NO_SURFACE=0,EGL_CONTEXT_LOST=0x300e,
 VK_SUCCESS=0,VK_SUBOPTIMAL_KHR=1,VK_ERROR_OUT_OF_DATE_KHR=-1,VK_ERROR_SURFACE_LOST_KHR=-2,
 VK_TIMEOUT=2,VK_NOT_READY=3,VK_NULL_HANDLE=0,VK_STRUCTURE_TYPE_PRESENT_INFO_KHR=1 };
typedef struct {int backend_kind;} unused;
typedef struct {void *backend;} s2r_image;
typedef struct {int unused;} vk_tex;
typedef struct {int frame;} d3d_device;
typedef struct s2r_device s2r_device;
typedef struct {int (*present)(s2r_device *);} backend;
struct s2r_device {d3d_device *dev;int frame;backend *be;uint64_t async_links,async_link_ns;double present_ms;};
typedef struct {int acquire;} vk_slot;
typedef struct {int sType,waitSemaphoreCount,*pWaitSemaphores,swapchainCount,*pSwapchains;uint32_t *pImageIndices;} VkPresentInfoKHR;
static struct {int surface,pbuffer,display,swap_applied,gpu_arm,raster_valid;GLuint cur_fbo;} G;
static struct {_Atomic uint64_t links,link_ns;} L;
static struct {int ready,sc_fifo,sc_dirty,swapchain,sc_result,window_serial,cur,dev,queue,sc_done[1];
 uint64_t sc_acquire_stall_start;int qa_frames,sc_retry_count,sc_retry_start,pipes_new;vk_slot slots[1];} V;
static int gpusync;static char gpusync_what[100];
static int s2r_tilesafe;
static s2r_image bb;static vk_tex texture;
static s2r_device device,*s2r_dev=&device;
static int swap_ok,swap_error,acquire_result,queue_result,has_bb;
static int pace,swap_calls,displayed_count,android_count,tail,waits,queries,slots,submits,saves,trims,retries,suboptimal;
static int ui,scale,texcache,stats,hud;
static uint64_t now;
#define LOGGL(...) ((void)0)
static uint64_t s2r_now_ns(void){return ++now;}
static void own_thread(void){}
static void gpusync_wait(void){}
static void gpusync_follow(void){}
static void follow_window(void){}
static s2r_image *s2r_backbuffer_image(s2r_device *d){return has_bb?&bb:NULL;}
static void gpu_timer_end(void){}
static void frames_close(void){}
static void glFlush(void){}
static void glFinish(void){}
static void s2r_pace(void){++pace;}
static void eglSwapInterval(int d,int i){}
static void d3d_rt_wait_begin(void){++waits;}
static void d3d_rt_wait_end(void){--waits;}
static int eglSwapBuffers(int d,int s){++swap_calls;return swap_ok;}
static int eglGetError(void){return swap_error;}
static void s2r_renderer_failed(const char *reason,int lost){assert(0);}
static void s2r_renderer_lost(const char *reason){assert(0);}
static int s2r_renderer_has_presented(void){return displayed_count>0;}
static int window_still_current(void){return 0;}
static void make_surface(void){G.surface=0;}
static void s2r_renderer_presented(void){++displayed_count;}
static void ring_report(int f){++tail;}
static void gl_check(const char *what){++queries;}
static void qa_submit_read(void){}
static void pass_end(void){}
static void swapchain_refresh(void){}
static int vkAcquireNextImageKHR(int dev,int sc,uint64_t timeout,int sem,int fence,uint32_t *image){*image=0;return acquire_result;}
static void acquire_stall_end(void){V.sc_acquire_stall_start=0;}
static void swapchain_retry(int result,const char *op){++retries;}
static void check(int result,const char *op){assert(result==VK_SUCCESS);}
static void slot_submit(int a,int b){++submits;}
static void slot_next(void){++slots;}
static void pipeline_cache_save(void){++saves;}
static void swapchain_suboptimal(void){++suboptimal;}
static int vkQueuePresentKHR(int q,const VkPresentInfoKHR *pi){++swap_calls;return queue_result;}
static void buf_trim(void){++trims;}
static void s2r_ui_presented(void){++ui;}
static void s2r_scale_follow(s2r_device *d){++scale;}
static void d3d_texcache_report(void){++texcache;}
static void s2r_frame_presented(s2r_device *d,uint64_t a,uint64_t b,uint64_t c,uint64_t e){++stats;}
static void void_hud_present(void){++hud;}
static void android_presented(void){++android_count;}
static void (*void_android_frame_presented)(void)=android_presented;
static int picture_ready=1,first_callback,ready_callback;
static int s2_stories_picture_ready(void){return picture_ready;}
static void s2_frame_stats_present(void){++android_count;}
static void stories_callback(const char *method,int code){
 if(!strcmp(method,"storiesFirstFrame"))++first_callback;
 else {assert(!strcmp(method,"storiesPictureReady")&&code==1);++ready_callback;}
}
#define void_log(...) ((void)0)
'''

PRESENT_CHECK = r'''
static backend glbe={gl_present},vkbe={vk_present};
static void reset(backend *be){
 memset(&G,0,sizeof G);memset(&V,0,sizeof V);memset(&device,0,sizeof device);
 G.surface=G.pbuffer=1;V.ready=V.sc_fifo=V.swapchain=V.window_serial=1;V.pipes_new=1;
 has_bb=1;bb.backend=&texture;swap_ok=1;swap_error=0;acquire_result=queue_result=VK_SUCCESS;
 pace=swap_calls=displayed_count=android_count=tail=waits=queries=slots=submits=saves=trims=retries=suboptimal=0;
 ui=scale=texcache=stats=hud=0;device.be=be;
}
static void frame(int success){
 d3d_device d={600};int old=android_count,markers=displayed_count;
 assert(s2r_present(&d,0,0,0,0)==success);
 assert(android_count==old+success&&displayed_count==markers+success&&!waits);
 assert(ui==stats&&scale==stats&&texcache==stats&&hud==stats);
}
int main(void){
 reset(&glbe);frame(1);assert(pace==1&&swap_calls==1&&tail==1&&queries==1&&G.gpu_arm&&G.cur_fbo==(GLuint)-1);
 swap_ok=0;frame(0);assert(pace==2&&swap_calls==2&&tail==2&&queries==2);
 frame(0);assert(pace==3&&swap_calls==2&&tail==2); /* failed swap removed surface */
 G.surface=1;swap_ok=1;frame(1);assert(pace==4&&swap_calls==3&&android_count==2);
 reset(&glbe);has_bb=0;frame(0);assert(pace==1&&!swap_calls);
 reset(&glbe);bb.backend=NULL;frame(0);assert(pace==1&&!swap_calls);
 reset(&vkbe);frame(1);assert(pace==1&&slots==1&&tail==1&&saves==1&&trims==1);
 const int bad[]={VK_ERROR_OUT_OF_DATE_KHR,VK_ERROR_SURFACE_LOST_KHR,VK_SUBOPTIMAL_KHR};
 for(unsigned i=0;i<sizeof bad/sizeof *bad;++i){
  reset(&vkbe);queue_result=bad[i];int shown=bad[i]==VK_SUBOPTIMAL_KHR;frame(shown);
  assert(pace==1&&swap_calls==1&&slots==1&&tail==1&&saves==1&&trims==1);
  assert(bad[i]==VK_SUBOPTIMAL_KHR?suboptimal==1:retries==1);
  queue_result=VK_SUCCESS;frame(1);assert(slots==2&&tail==2&&android_count==1+shown);
 }
 reset(&vkbe);acquire_result=VK_SUBOPTIMAL_KHR;frame(1);assert(suboptimal==1&&slots==1&&tail==1);
 const int noimage[]={VK_ERROR_OUT_OF_DATE_KHR,VK_ERROR_SURFACE_LOST_KHR,VK_TIMEOUT,VK_NOT_READY};
 for(unsigned i=0;i<sizeof noimage/sizeof *noimage;++i){
  reset(&vkbe);acquire_result=noimage[i];frame(0);assert(pace==1&&!swap_calls&&slots==1&&submits==1&&saves==1);
 }
 reset(&vkbe);has_bb=0;frame(0);assert(pace==1&&!swap_calls&&slots==1&&submits==1);
 reset(&vkbe);bb.backend=NULL;frame(0);assert(pace==1&&!swap_calls&&slots==1);
 reset(&vkbe);V.window_serial=0;frame(0);assert(pace==1&&!swap_calls&&slots==1);
 reset(&vkbe);V.swapchain=0;frame(0);assert(pace==1&&!swap_calls&&slots==1);
 reset(&vkbe);V.ready=0;frame(0);assert(!pace&&!slots);
 reset(&glbe);for(int i=0;i<100;++i){G.surface=1;swap_ok=i%3!=0;frame(swap_ok);}
 assert(android_count==66&&swap_calls==100&&pace==100&&queries==100&&tail==100);
 void (*callbacks[])(void)={ps_frame_presented,ls_frame_presented};
 for(unsigned i=0;i<sizeof callbacks/sizeof *callbacks;++i){
  reset(&glbe);void_android_frame_presented=callbacks[i];first_callback=ready_callback=0;
  G.surface=0;frame(0);assert(!first_callback&&!ready_callback&&!android_count);
  G.surface=1;frame(1);assert(first_callback==1&&ready_callback==1&&android_count==1);
  swap_ok=0;frame(0);assert(first_callback==1&&android_count==1);
  G.surface=1;swap_ok=1;frame(1);assert(first_callback==1&&android_count==2);
 }
 puts("PASS present: EGL failure/no surface/no image/recovery; Vulkan missing image/window, acquire timeout/out-of-date/suboptimal, queue out-of-date/suboptimal/recovery; displayed callbacks equal confirmed swaps; pacing, wait balance and full epilogues preserved");
 puts("PASS actual PS/LS lifecycle callbacks: failed first frame does not announce a picture; first successful recovery announces once, later recovery keeps frame statistics advancing");
}
'''


LOADING_PRELUDE = r'''
#include <stdint.h>
#include <stdio.h>
#include <assert.h>
#include <string.h>
enum { S2R_TEX_2D, D3DUSAGE_RENDERTARGET };
typedef struct { uint32_t width,height,d3dfmt,d3d_width,d3d_height;float scale;int *backend; } s2r_image;
typedef struct { s2r_image *img; } s2r_target;
typedef struct { s2r_image *backbuffer; } d3d_device;
typedef struct s2r_device s2r_device;
typedef struct {
 void (*image_destroy)(s2r_device *,s2r_image *);
 int (*image_create)(s2r_device *,s2r_image *);
 int (*blit)(s2r_device *,s2r_target *,uint32_t *,s2r_target *,uint32_t *,int);
 int (*present)(s2r_device *);
} backend;
struct s2r_device { d3d_device *dev; backend *be; };
static int guest=7,copy,shown,creates,destroys,blits,fail,callbacks;
static uint64_t now;
static uint64_t s2r_now_ns(void){return now;}
static s2r_image *s2r_surface_image(s2r_image *s){return s;}
static int s2r_image_describe(s2r_image *i,int k,uint32_t w,uint32_t h,int depth,int levels,uint32_t f,int usage,int internal){
 assert(usage==D3DUSAGE_RENDERTARGET);*i=(s2r_image){w,h,f};return 1;
}
static void destroy(s2r_device *d,s2r_image *i){assert(i->backend==&copy);++destroys;}
static int create(s2r_device *d,s2r_image *i){if(fail==1)return 0;++creates;i->backend=&copy;return 1;}
static int blit(s2r_device *d,s2r_target *src,uint32_t *r,s2r_target *dst,uint32_t *dr,int linear){
 assert(src->img==d->dev->backbuffer&&dst->img->backend==&copy);
 assert(src->img->scale==dst->img->scale&&r[2]==1300&&dr[3]==600);
 ++blits;copy=*src->img->backend;return fail!=2;
}
static void counted(void){++callbacks;}
static void (*void_android_frame_presented)(void)=counted;
static s2r_device *s2r_dev;
'''

LOADING_CHECK = r'''
static int swap(s2r_device *d){shown=*s2r_backbuffer_image(d)->backend;return fail!=3;}
int main(void){
 s2r_image bb={650,300,22,1300,600,0.5f,&guest};
 d3d_device dev={&bb};backend be={destroy,create,blit,swap};s2r_device r={&dev,&be};s2r_dev=&r;
 assert(!s2r_replay_loading()&&!s2r_keep_loading(0)&&!creates);
 fail=1;assert(!s2r_keep_loading(1)&&!s2r_replay_loading());
 fail=2;assert(!s2r_keep_loading(1)&&!s2r_replay_loading()&&destroys==1);
 fail=0;assert(s2r_keep_loading(1));guest=0;
 fail=3;assert(!s2r_replay_loading()&&!callbacks);
 fail=0;assert(s2r_replay_loading()&&shown==7&&callbacks==1);
 assert(s2r_backbuffer_image(&r)==&bb&&guest==0);
 guest=9;assert(s2r_keep_loading(1)&&blits==2);now=250000000;
 assert(s2r_keep_loading(1)&&s2r_replay_loading()&&shown==9&&blits==3&&creates==2);
 bb.width*=2;bb.height*=2;bb.scale=1;
 assert(s2r_keep_loading(1)&&creates==3&&destroys==2);
 assert(!s2r_keep_loading(0)&&!s2r_replay_loading()&&creates==destroys&&callbacks==2);
 puts("PASS independent loading image, failed create/blit/swap, capture throttle, render scale, replay and release");
 return 0;
}
'''


def main():
    gl = (ROOT / 'android/render/s2r_gles.c').read_text(encoding='utf-8')
    vk = (ROOT / 'android/render/s2r_vulkan.c').read_text(encoding='utf-8')
    core = (ROOT / 'android/render/s2r_core.c').read_text(encoding='utf-8')
    start = gl.index('#define LINKERS_MAX ')
    end = gl.index('static gl_program *program_get(', start)
    linker = gl[start:end]
    # Add the two fields used only by program_wait, keeping production code unchanged.
    prelude = LINK_PRELUDE.replace('_Atomic unsigned linked;', 'unsigned name; _Atomic unsigned linked;')
    run('linker', prelude + linker + LINK_CHECK)
    gp = function(gl, 'static int gl_present(')
    a = gp.index('    EGLint sw = 0, sh = 0;')
    b = gp.index('    if (s2r_tilesafe) glFinish();\n    if (G.swap_applied', a)
    gp = gp[:a] + gp[b:]
    vp = function(vk, 'static int vk_present(')
    a = vp.index('    if (image >= V.sc_count')
    b = vp.index('    VkPresentInfoKHR pi =', a)
    vp = vp[:a] + vp[b:]
    loading = core[core.index('static s2r_image loading_image;'):core.index('s2r_image *s2r_backbuffer_image(')]
    for signature in ('s2r_image *s2r_backbuffer_image(', 'int s2r_keep_loading(', 'int s2r_replay_loading('):
        loading += function(core, signature)
    run('loading', LOADING_PRELUDE + loading + LOADING_CHECK)
    cp = function(core, 'int s2r_present(')
    callbacks = ''
    for edition, short in (('petstories', 'ps'), ('lifestories', 'ls')):
        source = (ROOT / f'android/host/{edition}_android.c').read_text(encoding='utf-8')
        callbacks += function(source, 'void void_android_frame_presented(void)').replace(
            'void void_android_frame_presented(void)', f'static void {short}_frame_presented(void)')
    run('present', PRESENT_PRELUDE + callbacks + gp + vp + cp + PRESENT_CHECK)
    # This proves the elided recording paths cannot bypass status/epilogue logic.
    assert 'return' not in gl[gl.index('    EGLint sw = 0, sh = 0;', gl.index('static int gl_present(')):
                              gl.index('    if (G.swap_applied', gl.index('static int gl_present('))]
    assert 'return' not in vk[vk.index('    if (image >= V.sc_count', vk.index('static int vk_present(')):
                              vk.index('    VkPresentInfoKHR pi =', vk.index('static int vk_present('))]
    pg = function(gl, 'static gl_program *program_get(')
    assert pg.index('if (linkers_ready())') < pg.index('if (!stage_compile(vs)')
    assert 'linker_probe' not in function(gl, 'static int gl_present(')
    print('PASS source contracts: render-thread link fallback retained; no frame-path probe; rendering blocks have no early returns')


if __name__ == '__main__':
    main()
