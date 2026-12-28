"""Exercise the production GLES FBO cache without a GL context or game assets."""
from pathlib import Path
from audio_probe import compile_probe

ROOT = Path(__file__).resolve().parents[1]
source = (ROOT / 'android/render/s2r_gles.c').read_text(encoding='utf-8')
start = source.index('static GLuint fbo_for(')
body = source[start:source.index('\n}', start) + 2]
start = source.index('typedef struct gl_fbo_key {')
key = source[start:source.index('} gl_fbo_key;', start) + len('} gl_fbo_key;')]
harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef unsigned GLuint, GLenum;
typedef int GLint, GLsizei;
#define GL_FRAMEBUFFER 1
#define GL_FRAMEBUFFER_COMPLETE 2
#define GL_NONE 0
#define GL_TEXTURE_CUBE_MAP 3
#define GL_TEXTURE_CUBE_MAP_POSITIVE_X 4
#define GL_TEXTURE_2D 10
#define GL_COLOR_ATTACHMENT0 20
#define GL_DEPTH_STENCIL_ATTACHMENT 30
#define GL_RENDERBUFFER 40
#define LOGGL(...) ((void)0)
#define DRAW_GL(label, call) do { call; } while (0)
#define DRAW_GL_RET(label, call) (call)
/* KEY */
static unsigned next_name, next_status = GL_FRAMEBUFFER_COMPLETE;
static unsigned char alive[8192];
static void glBindFramebuffer(GLenum target, GLuint fbo) {(void)target; assert(!fbo || alive[fbo]);}
static void glDeleteFramebuffers(int n, const GLuint *fbo) {assert(n==1); alive[*fbo]=0;}
static void glGenFramebuffers(int n, GLuint *fbo) {assert(n==1); *fbo=++next_name; alive[*fbo]=1;}
static void glFramebufferTexture2D(GLenum a, GLenum b, GLenum c, GLuint d, GLint e) {(void)a;(void)b;(void)c;(void)d;(void)e;}
static void glFramebufferRenderbuffer(GLenum a, GLenum b, GLenum c, GLuint d) {(void)a;(void)b;(void)c;(void)d;}
static void glDrawBuffers(GLsizei n, const GLenum *p) {(void)n;(void)p;}
static GLenum glCheckFramebufferStatus(GLenum target) {(void)target; return next_status;}
static struct {
    struct {gl_fbo_key key; GLuint fbo; GLenum status;} fbos[64];
    int fbo_count;
    GLuint cur_fbo;
    void (*msaa_texture)(GLenum, GLenum, GLenum, GLuint, GLint, GLsizei);
} G;
/* PRODUCTION */
int main(void) {
    for (unsigned slot=0; slot<64; ++slot) {
        memset(&G,0,sizeof G);
        for (unsigned i=0;i<64;++i) {
            gl_fbo_key k={0}; k.color[0]=i+1; (void)fbo_for(&k,NULL);
        }
        gl_fbo_key src=G.fbos[slot].key, dst={0}; dst.color[0]=1000;
        GLuint sf=fbo_for(&src,NULL), tf=fbo_for(&dst,NULL);
        assert(alive[sf] && alive[tf] && sf!=tf && G.fbo_count==64);
    }
    memset(&G,0,sizeof G);
    gl_fbo_key k={0}; k.depth_rb=7;
    GLenum status=0;
    next_status=123;
    GLuint f=fbo_for(&k,&status); assert(status==123);
    next_status=GL_FRAMEBUFFER_COMPLETE;
    assert(fbo_for(&k,&status)==f && status==123);
    puts("PASS production GLES FBO cache: 64 source slots survive destination miss; incomplete status survives cache hit");
    return 0;
}
'''
compile_probe('gles-fbo-cache', harness.replace('/* KEY */', key).replace('/* PRODUCTION */', body), {})
