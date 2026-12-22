"""Run production GLES helpers with pthreads and real Mesa EGL (Linux/WSL).

No device or game data is used. --baseline SOURCE accepts an earlier s2r_gles.c
to demonstrate the disappearing-draw policy and snapshot/fallback failures.
"""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]

FIXTURE = r'''
#define _GNU_SOURCE
#include <assert.h>
#include <stdarg.h>
#include <stdio.h>
#include <time.h>
#include <string.h>
#define S2_DESKTOP_SYSTEM_PROPERTIES_H
#define PROP_VALUE_MAX 92
static const char *pixel_probe = "";
static int __system_property_get(const char *name,char *value) {
    const char *s = !strcmp(name,"debug.s2.pixel") ? pixel_probe : "";
    strcpy(value,s); return (int)strlen(s);
}
#include "@RENDER_SOURCE@"
int s2r_trace_frame, s2r_tilesafe;
static unsigned probe_logs;
static char probe_log[2048];
void void_log(const char *fmt, ...) {
    ++probe_logs; va_list ap; va_start(ap,fmt); vsnprintf(probe_log,sizeof probe_log,fmt,ap); va_end(ap);
}
uint64_t s2r_now_ns(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC,&t); return (uint64_t)t.tv_sec*1000000000+t.tv_nsec; }
void d3d_rt_wait_begin(void) {}
void d3d_rt_wait_end(void) {}
static uint64_t event_sequence, last_draw_sequence;
static struct { GLsync sync; uint64_t sequence; } fence_events[256];
static unsigned fence_count;
GLsync __real_glFenceSync(GLenum,GLbitfield);
GLsync __wrap_glFenceSync(GLenum condition,GLbitfield flags) {
    GLsync sync=__real_glFenceSync(condition,flags);
    unsigned at=fence_count++%256;fence_events[at].sync=sync;fence_events[at].sequence=++event_sequence;
    return sync;
}
void __real_glDrawArrays(GLenum,GLint,GLsizei);
void __wrap_glDrawArrays(GLenum mode,GLint first,GLsizei count) {
    last_draw_sequence=++event_sequence;__real_glDrawArrays(mode,first,count);
}
static uint64_t fence_sequence(GLsync sync) {
    for(unsigned i=0;i<fence_count && i<256;++i){unsigned at=(fence_count-1-i)%256;if(fence_events[at].sync==sync)return fence_events[at].sequence;}
    assert(0);return 0;
}
static unsigned subdata_calls;
void __real_glBufferSubData(GLenum,GLintptr,GLsizeiptr,const void *);
void __wrap_glBufferSubData(GLenum target,GLintptr offset,GLsizeiptr size,const void *data) {
    ++subdata_calls; __real_glBufferSubData(target,offset,size,data);
}

static gl_program delayed;
static int fail_link;
static void *complete_link(void *unused) {
    (void)unused;
    struct timespec t={0,50000000}; nanosleep(&t,0);
    pthread_mutex_lock(&L.lock);
    /* Spurious wakeups must not expose an incomplete program. */
    pthread_cond_broadcast(&L.done);
    pthread_mutex_unlock(&L.lock);
    t.tv_nsec=10000000; nanosleep(&t,0);
    atomic_store(&delayed.linked,fail_link ? 0 : 42);
    pthread_mutex_lock(&L.lock);
    atomic_store(&delayed.link_state,fail_link ? LINK_FAILED : LINK_DONE);
    pthread_cond_broadcast(&L.done);
    pthread_mutex_unlock(&L.lock);
    return 0;
}
static void links(int baseline) {
    pthread_condattr_t a; pthread_condattr_init(&a); pthread_condattr_setclock(&a,CLOCK_MONOTONIC);
    pthread_cond_destroy(&L.done); pthread_cond_init(&L.done,&a); pthread_condattr_destroy(&a);
    s2r_image scene={0}; scene.screen_sized=1;
    s2r_target c[4]={{0}}; c[0].img=&scene;
    int policy=WAIT_POLICY;
    for (int test=0;test<4;++test) {
        memset(&delayed,0,sizeof delayed);
        @RESET_BUDGET@
        fail_link=test==3; atomic_store(&delayed.link_state,LINK_PENDING);
        @EXHAUST_BUDGET@
        if(test==2)policy=1; /* offscreen always required a complete draw */
        pthread_t thread; assert(!pthread_create(&thread,0,complete_link,0));
        uint64_t start=s2r_now_ns();
        gl_program *got=@WAIT_CALL@;
        uint64_t elapsed=s2r_now_ns()-start;
        int omitted=baseline && test<2;
        assert((got==0)==(omitted||fail_link));
        if(!omitted)assert(elapsed>=50000000);
        if(got)assert(got->name==42 && atomic_load(&got->link_state)==LINK_NONE);
        assert(!pthread_join(thread,0));
        printf("%s link case=%d policy=%d omitted=%d elapsed_ms=%.1f\n",baseline?"BASELINE":"PASS",test,policy,got==0,(double)elapsed/1e6);
    }
}

static EGLDisplay display;
static void context(void) {
    display=eglGetDisplay(EGL_DEFAULT_DISPLAY); assert(eglInitialize(display,0,0));
    const EGLint attr[]={EGL_SURFACE_TYPE,EGL_PBUFFER_BIT,EGL_RENDERABLE_TYPE,EGL_OPENGL_ES3_BIT,EGL_RED_SIZE,8,EGL_GREEN_SIZE,8,EGL_BLUE_SIZE,8,EGL_ALPHA_SIZE,8,EGL_NONE};
    EGLConfig cfg; EGLint n=0; assert(eglChooseConfig(display,attr,&cfg,1,&n)&&n==1);
    assert(eglBindAPI(EGL_OPENGL_ES_API));
    const EGLint ca[]={EGL_CONTEXT_MAJOR_VERSION,3,EGL_CONTEXT_MINOR_VERSION,2,EGL_NONE};
    const EGLint pa[]={EGL_WIDTH,4,EGL_HEIGHT,4,EGL_NONE};
    EGLContext ctx=eglCreateContext(display,cfg,EGL_NO_CONTEXT,ca); assert(ctx!=EGL_NO_CONTEXT);
    EGLSurface surf=eglCreatePbufferSurface(display,cfg,pa); assert(surf!=EGL_NO_SURFACE);
    assert(eglMakeCurrent(display,surf,surf,ctx));
    G.thread=gettid();
    printf("GPU %s\n",glGetString(GL_RENDERER));
}
static GLuint shader(GLenum kind,const char *src) {
    GLuint s=glCreateShader(kind); glShaderSource(s,1,&src,0); glCompileShader(s);
    GLint ok=0; glGetShaderiv(s,GL_COMPILE_STATUS,&ok); assert(ok); return s;
}
static GLuint sample_program(void) {
    GLuint p=glCreateProgram();
    GLuint v=shader(GL_VERTEX_SHADER,"#version 310 es\nvoid main(){vec2 p=vec2((gl_VertexID<<1)&2,gl_VertexID&2);gl_Position=vec4(p*2.-1.,0.,1.);}");
    GLuint f=shader(GL_FRAGMENT_SHADER,"#version 310 es\nprecision highp float;layout(binding=0)uniform sampler2D s;layout(location=0)out vec4 c;void main(){c=texture(s,vec2(.5));}");
    glAttachShader(p,v); glAttachShader(p,f); glLinkProgram(p);
    GLint ok=0; glGetProgramiv(p,GL_LINK_STATUS,&ok); assert(ok); glDeleteShader(v); glDeleteShader(f); return p;
}
static void snapshots(int baseline) {
    GLuint source,fb,output,ofb; glGenTextures(1,&source); glBindTexture(GL_TEXTURE_2D,source);
    glTexStorage2D(GL_TEXTURE_2D,1,GL_RGBA8,4,4);
    glGenFramebuffers(1,&fb); glBindFramebuffer(GL_FRAMEBUFFER,fb);
    glFramebufferTexture2D(GL_FRAMEBUFFER,GL_COLOR_ATTACHMENT0,GL_TEXTURE_2D,source,0);
    assert(glCheckFramebufferStatus(GL_FRAMEBUFFER)==GL_FRAMEBUFFER_COMPLETE);
    glClearColor(.2f,.4f,.6f,0); glClear(GL_COLOR_BUFFER_BIT);
    glGenTextures(1,&output); glBindTexture(GL_TEXTURE_2D,output); glTexStorage2D(GL_TEXTURE_2D,1,GL_RGBA8,4,4);
    glGenFramebuffers(1,&ofb); glBindFramebuffer(GL_FRAMEBUFFER,ofb);
    glFramebufferTexture2D(GL_FRAMEBUFFER,GL_COLOR_ATTACHMENT0,GL_TEXTURE_2D,output,0);
    GLuint prog=sample_program(); glUseProgram(prog); glViewport(0,0,4,4);
    s2r_image img={0}; img.width=img.height=4; img.render_target=1;
    img.swizzle[0]=S2R_SW_R; img.swizzle[1]=S2R_SW_G; img.swizzle[2]=S2R_SW_B; img.swizzle[3]=S2R_SW_ONE;
    gl_tex tex={0}; tex.name=source; tex.target=GL_TEXTURE_2D; tex.internal=GL_RGBA8;
    for(int test=0;test<3;++test) {
        if(test==1)img.swizzle[3]=S2R_SW_A;
        if(test==2){img.swizzle[0]=S2R_SW_B;img.swizzle[2]=S2R_SW_R;img.swizzle[3]=S2R_SW_ONE;}
        glBindFramebuffer(GL_FRAMEBUFFER,fb); G.cur_fbo=fb;
        assert(feedback_snapshot(&img,&tex));
        glBindFramebuffer(GL_FRAMEBUFFER,ofb); glActiveTexture(GL_TEXTURE0); glBindTexture(GL_TEXTURE_2D,G.feedback_tex);
        glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_NEAREST); glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MAG_FILTER,GL_NEAREST);
        glDrawArrays(GL_TRIANGLES,0,3);
        unsigned char px[4]; glReadPixels(0,0,1,1,GL_RGBA,GL_UNSIGNED_BYTE,px); assert(glGetError()==GL_NO_ERROR);
        unsigned char expected[]={51,102,153,255};
        if(test==1)expected[3]=0;
        if(test==2){expected[0]=153;expected[2]=51;}
        if(baseline){assert(px[3]==0);if(test!=1)assert(memcmp(px,expected,4));}
        else assert(!memcmp(px,expected,4));
        printf("%s feedback case=%d pixel=%u,%u,%u,%u\n",baseline?"BASELINE":"PASS",test,px[0],px[1],px[2],px[3]);
    }
}

/* Captured P5 composition: RGBA8 RGB=(.63,.63,.85), alpha=1*.4,
 * SRCALPHA/INVSRCALPHA ADD. This verifies the renderer's factor mapping,
 * not whether the engine selected the intended shadow material/colour. */
static void shadow_blend(void) {
    GLuint tex,fb,out;glGenTextures(1,&tex);glBindTexture(GL_TEXTURE_2D,tex);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_NEAREST);glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MAG_FILTER,GL_NEAREST);
    glGenTextures(1,&out);glBindTexture(GL_TEXTURE_2D,out);glTexStorage2D(GL_TEXTURE_2D,1,GL_RGBA8,4,4);
    glGenFramebuffers(1,&fb);glBindFramebuffer(GL_FRAMEBUFFER,fb);glFramebufferTexture2D(GL_FRAMEBUFFER,GL_COLOR_ATTACHMENT0,GL_TEXTURE_2D,out,0);
    assert(glCheckFramebufferStatus(GL_FRAMEBUFFER)==GL_FRAMEBUFFER_COMPLETE);
    glUseProgram(sample_program());glViewport(0,0,4,4);glEnable(GL_BLEND);
    glBlendEquation(gl_blend_op(1));glBlendFunc(gl_blend(5),gl_blend(6));
    glActiveTexture(GL_TEXTURE0);glBindTexture(GL_TEXTURE_2D,tex);
    for(int test=0;test<2;++test){
        unsigned char src[4]={161,161,217,102};if(test)src[0]=src[1]=src[2]=0;
        glTexImage2D(GL_TEXTURE_2D,0,GL_RGBA8,1,1,0,GL_RGBA,GL_UNSIGNED_BYTE,src);
        glClearColor(.1f,.1f,.1f,1);glClear(GL_COLOR_BUFFER_BIT);glDrawArrays(GL_TRIANGLES,0,3);
        unsigned char px[4];glReadPixels(0,0,1,1,GL_RGBA,GL_UNSIGNED_BYTE,px);
        unsigned char expected[3]={80,80,102};if(test)expected[0]=expected[1]=expected[2]=15;
        for(unsigned c=0;c<3;++c)assert(abs((int)px[c]-expected[c])<=1);
        printf("PASS captured P5 blend %s source -> RGB %u,%u,%u on dark floor\n",test?"black":"light",px[0],px[1],px[2]);
    }
    glDisable(GL_BLEND);assert(glGetError()==GL_NO_ERROR);
}

/* A real immutable GL buffer, then force only the replacement map to fail. */
static void GL_APIENTRY fail_store(GLenum target,GLsizeiptr size,const void *data,GLbitfield flags) {
    (void)target;(void)size;(void)data;(void)flags;
}
static void buffers(int baseline) {
    s2r_buffer b={0}; b.size=64; b.usage=D3DUSAGE_DYNAMIC;
    G.buffer_storage=(s2r_buffer_storage_fn)eglGetProcAddress("glBufferStorageEXT"); assert(G.buffer_storage);
    G.persistent_buffers=1; gl_buf *g=gl_buffer_create(0,&b); assert(g&&g->map); b.backend=g;
    GLuint immutable=g->name; uint8_t bytes[64]; memset(bytes,0x5a,sizeof bytes);
    G.nooverwrite_subdata=1; subdata_calls=0;
    gl_buffer_write(0,&b,0,sizeof bytes,bytes,S2R_WRITE_NOOVERWRITE);
    assert(subdata_calls==(baseline?0u:1u));
    assert(glGetError()==GL_NO_ERROR);
    printf("%s persistent NOOVERWRITE subdata calls=%u\n",baseline?"BASELINE":"PASS",subdata_calls);
    G.buffer_storage=fail_store;
    gl_buffer_write(0,&b,0,sizeof bytes,bytes,S2R_WRITE_DISCARD);
    GLenum error=glGetError();
    if(baseline){assert(g->name==immutable); assert(error==GL_INVALID_OPERATION);}
    else {
        assert(error==GL_NO_ERROR && !g->map);
        glBindBuffer(GL_COPY_READ_BUFFER,g->name);
        uint8_t *map=glMapBufferRange(GL_COPY_READ_BUFFER,0,sizeof bytes,GL_MAP_READ_BIT); assert(map);
        assert(!memcmp(map,bytes,sizeof bytes)); assert(glUnmapBuffer(GL_COPY_READ_BUFFER));
    }
    printf("%s persistent map failure error=%04x host_map_cleared=%d\n",baseline?"BASELINE":"PASS",error,!g->map);
    gl_buffer_destroy(0,&b);
}
static void uniforms(int baseline) {
    G.uniforms.align=16; G.uniforms.chunk_size=16;
    memset(G.last_block_size,0,sizeof G.last_block_size);
    unsigned char bytes[64]={0};
    @UNIFORM_CALL@
    assert(!G.last_block_size[0]);
    printf("%s oversized uniform upload %s\n",baseline?"BASELINE":"PASS",baseline?"has no failure return":"reports failure to draw");
}
static void rings(int baseline) {
    /* Cached VS constants in chunk 0, changed PS constants roll into chunk 1.
     * The old fence is before the command that actually reads the cached VS. */
    G.buffer_storage=0;
    assert(ring_create(&G.uniforms,GL_UNIFORM_BUFFER,32,3,16));
    memset(G.last_block_size,0,sizeof G.last_block_size);
    unsigned char vs[16]={1},ps[16]={2};
    @RING_BEGIN@
    @RING_UPLOAD_INITIAL@
    glDrawArrays(GL_TRIANGLES,0,3);
    @RING_FINISH@
    @RING_BEGIN@
    @RING_UPLOAD_CACHED@
    ps[0]=3;@RING_UPLOAD_CHANGED@
    assert(G.uniforms.chunk==1 && G.uniforms.fence[0]);
    glDrawArrays(GL_TRIANGLES,0,3);
    @RING_FINISH@
    uint64_t fence=fence_sequence(G.uniforms.fence[0]);
    assert(baseline ? fence<last_draw_sequence : fence>last_draw_sequence);
    printf("%s cached VS chunk fence %s consuming draw (fence=%llu draw=%llu)\n",baseline?"BASELINE":"PASS",baseline?"PRECEDES":"follows",(unsigned long long)fence,(unsigned long long)last_draw_sequence);
    /* UP vertex and index data crossing a chunk have the same ordering. */
    assert(ring_create(&G.stream,GL_ARRAY_BUFFER,32,3,16));
    unsigned char data[32]={0};
    @STREAM_BEGIN@
    assert(ring_put(&G.stream,data,32)==0);assert(ring_put(&G.stream,data,16)==32);
    glDrawArrays(GL_TRIANGLES,0,3);
    @STREAM_FINISH@
    fence=fence_sequence(G.stream.fence[0]);
    assert(baseline ? fence<last_draw_sequence : fence>last_draw_sequence);
    printf("%s UP chunk fence %s consuming draw\n",baseline?"BASELINE":"PASS",baseline?"PRECEDES":"follows");
    assert(glGetError()==GL_NO_ERROR);
}

@PIXEL_TEST@
int main(int argc,char **argv) {
    (void)argv; int baseline=argc>1;
    links(baseline); context(); snapshots(baseline); shadow_blend(); buffers(baseline); uniforms(baseline);
    rings(baseline);
    @PIXEL_CALL@
    return 0;
}
'''

QA_PROFILES = r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
@QA_FUNCTION@
int main(void) {
    const char *names[] = {"userdata", "castaway-userdata", "petstories-userdata", "lifestories-userdata", "userdata-qa-", "petstories-userdata-qa-", "unknown-userdata-qa-test"};
    assert(!qa_profile(NULL));
    for (unsigned i=0;i<sizeof names/sizeof names[0];++i)assert(!qa_profile(names[i]));
    const char *qa[]={"userdata-qa-r1","castaway-userdata-qa-r1","petstories-userdata-qa-r1","lifestories-userdata-qa-r1"};
    for (unsigned i=0;i<4;++i) {
        char path[256]; snprintf(path,sizeof path,"/data/Sims2/%s",qa[i]);
        assert(qa_profile(path));assert(qa_profile(qa[i]));
    }
    puts("PASS production frame diagnostics: QA profiles in all four editions, owner profiles excluded");
    return 0;
}
'''

PIXEL_TEST = r'''
static void pixels(void) {
    s2r_device device={0};device.frame_draws=7;
    s2r_image img={0};img.width=img.height=4;img.gpu=S2R_GPU_RGBA8;img.d3dfmt=22;
    img.swizzle[0]=S2R_SW_R;img.swizzle[1]=S2R_SW_G;img.swizzle[2]=S2R_SW_B;img.swizzle[3]=S2R_SW_ONE;
    gl_tex tex={0};tex.target=GL_TEXTURE_2D;img.backend=&tex;
    glGenTextures(1,&tex.name);glBindTexture(GL_TEXTURE_2D,tex.name);glTexStorage2D(GL_TEXTURE_2D,1,GL_RGBA8,4,4);
    GLuint fb,pack;glGenFramebuffers(1,&fb);glBindFramebuffer(GL_FRAMEBUFFER,fb);
    glFramebufferTexture2D(GL_FRAMEBUFFER,GL_COLOR_ATTACHMENT0,GL_TEXTURE_2D,tex.name,0);
    assert(glCheckFramebufferStatus(GL_FRAMEBUFFER)==GL_FRAMEBUFFER_COMPLETE);
    glClearColor(.2f,.4f,.6f,0);glClear(GL_COLOR_BUFFER_BIT);
    glGenFramebuffers(1,&G.read_fbo);
    glGenBuffers(1,&pack);glBindBuffer(GL_PIXEL_PACK_BUFFER,pack);glBufferData(GL_PIXEL_PACK_BUFFER,4,0,GL_STREAM_READ);
    glPixelStorei(GL_PACK_ALIGNMENT,8);glPixelStorei(GL_PACK_ROW_LENGTH,7);
    glPixelStorei(GL_PACK_SKIP_PIXELS,3);glPixelStorei(GL_PACK_SKIP_ROWS,2);
    s2r_target target={0};target.img=&img;
    unsigned logs=probe_logs;
    pixel_probe="7,1,2";s2r_trace_frame=0;trace_pixel(&device,&target,"before",0);assert(probe_logs==logs);
    s2r_trace_frame=1;pixel_probe="";trace_pixel(&device,&target,"before",0);assert(probe_logs==logs);
    pixel_probe="8,1,2";trace_pixel(&device,&target,"before",0);assert(probe_logs==logs);
    pixel_probe="7,1,2";trace_pixel(&device,&target,"before",0);
    assert(probe_logs==logs+1 && strstr(probe_log,"sample=1,2 area=1x1 covered=0 raw=51,102,153,0 logical=51,102,153,255"));
    trace_pixel(&device,&target,"source",1);
    assert(probe_logs==logs+2 && strstr(probe_log,"sample=0,0 area=4x4"));
    GLenum names[]={GL_READ_FRAMEBUFFER_BINDING,GL_PIXEL_PACK_BUFFER_BINDING,GL_PACK_ALIGNMENT,GL_PACK_ROW_LENGTH,GL_PACK_SKIP_PIXELS,GL_PACK_SKIP_ROWS};
    GLint expect[]={(GLint)fb,(GLint)pack,8,7,3,2};
    for(unsigned i=0;i<6;++i){GLint actual;glGetIntegerv(names[i],&actual);assert(actual==expect[i]);}
    assert(glGetError()==GL_NO_ERROR);
    puts("PASS scoped GPU readback: trace/draw gate, physical/logical X8 channels, pack and framebuffer state restored");
}
'''

COUNTERS = r'''
#define _GNU_SOURCE
#include <assert.h>
#include <stdio.h>
#include <stdarg.h>
#include "@DRAW_SOURCE@"
s2r_device *s2r_dev;
static unsigned logs;
static char last[2048];
void void_log(const char *fmt,...) {
    ++logs; va_list ap; va_start(ap,fmt); vsnprintf(last,sizeof last,fmt,ap); va_end(ap);
}
int main(void) {
    d3d_device guest={0}; s2r_backend backend={0}; backend.name="fixture";
    s2r_device device={0}; device.dev=&guest; device.be=&backend; s2r_dev=&device;
    for(unsigned i=0;i<100;++i)s2r_draw_skip(&device,"fixture_reason");
    assert(logs==4 && device.frame_skipped==100);
    device.frame=299; s2r_draw_skip(&device,"fixture_reason"); assert(logs==4);
    device.frame=300; s2r_draw_skip(&device,"fixture_reason"); assert(logs==5);
    assert(strstr(last,"total=102 delta=98 frame=300"));
    assert(!setenv("PORT_OPTION_RENDER_DIAG","0",1)); device.frame=330;
    s2r_draw_skip(&device,"fixture_reason"); assert(logs==5 && device.frame_skipped==103);
    assert(!setenv("PORT_OPTION_RENDER_DIAG","2",1)); device.frame=360;
    for(unsigned i=0;i<100;++i)s2r_draw_note(&device,"fixture_event");
    assert(logs==9 && device.frame_skipped==103);
    assert(!setenv("PORT_OPTION_RENDER_DIAG","0",1)); device.frame=390;
    s2r_draw_note(&device,"fixture_event"); assert(logs==9);
    puts("PASS production draw counters: cumulative counts, 300-frame rate limit, disabled logging, separate events");
    return 0;
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path)
    args = parser.parse_args()
    if os.name != 'posix':
        parser.error('run in Linux/WSL with clang and Mesa EGL/GLES development libraries')
    source = (args.baseline or ROOT/'android/render/s2r_gles.c').resolve()
    text = source.read_text(encoding='utf-8-sig')
    old_wait = 'program_wait(gl_program *p, int wait)' in text
    policy = re.search(r'gl_program \*p = program_get\(d, draw, (.+)\);', text)[1] if old_wait else '1'
    out = ROOT/'build/tests/render-draws'
    out.mkdir(parents=True, exist_ok=True)
    cfile = out/('baseline.c' if args.baseline else 'current.c')
    exe = cfile.with_suffix('')
    fixture=FIXTURE.replace('@RENDER_SOURCE@',source.as_posix()).replace('WAIT_POLICY',policy)
    fixture=fixture.replace('@RESET_BUDGET@','L.frame_wait_ns=0;' if old_wait else '')
    fixture=fixture.replace('@EXHAUST_BUDGET@','if(test==1)L.frame_wait_ns=LINK_WAIT_NS;' if old_wait else '')
    fixture=fixture.replace('@WAIT_CALL@','program_wait(&delayed,policy)' if old_wait else 'program_wait(&delayed)')
    fixture=fixture.replace('@UNIFORM_CALL@','upload_block(0,bytes,sizeof bytes);' if old_wait else 'assert(!upload_block(0,bytes,sizeof bytes));')
    fixture=fixture.replace('@PIXEL_TEST@','' if args.baseline else PIXEL_TEST).replace('@PIXEL_CALL@','' if args.baseline else 'pixels();')
    fixture=fixture.replace('@RING_BEGIN@','' if old_wait else 'ring_draw_begin(&G.uniforms);')
    fixture=fixture.replace('@RING_FINISH@','' if old_wait else 'ring_draw_finish(&G.uniforms);')
    fixture=fixture.replace('@STREAM_BEGIN@','' if old_wait else 'ring_draw_begin(&G.stream);')
    fixture=fixture.replace('@STREAM_FINISH@','' if old_wait else 'ring_draw_finish(&G.stream);')
    def upload(binding,data):
        call=f'upload_block({binding},{data},16)'
        return call+';' if old_wait else 'assert('+call+');'
    fixture=fixture.replace('@RING_UPLOAD_INITIAL@',upload(0,'vs')+upload(1,'ps'))
    fixture=fixture.replace('@RING_UPLOAD_CACHED@',upload(0,'vs')).replace('@RING_UPLOAD_CHANGED@',upload(1,'ps'))
    cfile.write_text(fixture,encoding='utf-8')
    subprocess.run([shutil.which('clang') or 'clang','-O1','-g','-std=gnu11','-ffunction-sections','-fdata-sections',
                    '-DVOID_DESKTOP_TEST','-I'+str(ROOT/'tools/desktop/include'),'-I'+str(ROOT/'android/render'),
                    '-I'+str(ROOT/'android/runtime'),'-Wno-unused-function','-Wno-unused-variable',str(cfile),
                    '-Wl,--gc-sections','-Wl,--wrap=glBufferSubData','-Wl,--wrap=glFenceSync','-Wl,--wrap=glDrawArrays','-o',str(exe),'-pthread','-lEGL','-lGLESv2','-lm'],check=True)
    env=dict(os.environ,EGL_PLATFORM='surfaceless',LIBGL_ALWAYS_SOFTWARE='1')
    subprocess.run([str(exe),*(['baseline'] if args.baseline else [])],env=env,check=True,timeout=20)
    if not args.baseline:
        cfile=out/'counters.c'; exe=cfile.with_suffix('')
        cfile.write_text(COUNTERS.replace('@DRAW_SOURCE@',(ROOT/'android/render/s2r_draw.c').as_posix()),encoding='utf-8')
        subprocess.run([shutil.which('clang') or 'clang','-O1','-std=gnu11','-ffunction-sections','-fdata-sections',
                        '-DVOID_DESKTOP_TEST','-I'+str(ROOT/'tools/desktop/include'),'-I'+str(ROOT/'android/runtime'),
                        str(cfile),'-Wl,--gc-sections','-o',str(exe),'-lm'],check=True)
        subprocess.run([str(exe)],check=True,timeout=5)
        present=(ROOT/'android/render/s2r_present.c').read_text(encoding='utf-8-sig')
        qa=re.search(r'static int qa_profile\(.*?\n}\n',present,re.S)[0]
        cfile=out/'qa-profiles.c'; exe=cfile.with_suffix('')
        cfile.write_text(QA_PROFILES.replace('@QA_FUNCTION@',qa),encoding='utf-8')
        subprocess.run([shutil.which('clang') or 'clang','-std=gnu11',str(cfile),'-o',str(exe)],check=True)
        subprocess.run([str(exe)],check=True,timeout=5)


if __name__ == '__main__':
    main()
