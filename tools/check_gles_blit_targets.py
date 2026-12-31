"""Run the production GLES StretchRect path against bound-target/deferred-clear fixtures."""
from pathlib import Path
import sys
from audio_probe import compile_probe
from check_virtual_query import function

ROOT = Path(__file__).resolve().parents[1]
source = (ROOT / 'android/render/s2r_gles.c').read_text(encoding='utf-8')
start = source.index('typedef struct gl_fbo_key {')
key = source[start:source.index('} gl_fbo_key;', start) + len('} gl_fbo_key;')]
prelude = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef unsigned GLuint, GLenum;
typedef int GLint, GLsizei;
typedef struct { GLuint name, rb; int compressed, depth; uint32_t width, height; GLuint stencil_rb; uint32_t stencil_value; int stencil_late; uint32_t stencil_wanted; } gl_tex;
typedef struct { void *backend; float scale; } s2r_image;
typedef struct { s2r_image *img; uint32_t level, face; } s2r_target;
typedef struct { int unused; } s2r_device;
#define GL_NONE 0
#define GL_FRAMEBUFFER 1
#define GL_READ_FRAMEBUFFER 2
#define GL_DRAW_FRAMEBUFFER 3
#define GL_FRAMEBUFFER_COMPLETE 4
#define GL_READ_FRAMEBUFFER_BINDING 8
#define GL_DRAW_FRAMEBUFFER_BINDING 9
#define GL_SCISSOR_TEST 5
#define GL_TRUE 1
#define GL_COLOR_ATTACHMENT0 20
#define GL_DEPTH_BUFFER_BIT 16
#define GL_STENCIL_BUFFER_BIT 32
#define GL_COLOR_BUFFER_BIT 64
#define GL_NEAREST 6
#define GL_LINEAR 7
#define LOGGL(...) ((void)0)
'''
state = r'''
static struct {
    GLuint cur_fbo;
    int raster_valid;
    uint32_t target_w, target_h;
    struct { gl_fbo_key key; GLuint fbo; } fbos[64];
    int fbo_count;
} G;
static int s2r_tilesafe, selected_slot, destination_bound, main_samples;
static int scissor, color_mask, depth_mask, stencil_mask;
static unsigned binds, finishes, copies;
static GLuint fixture_draw_fbo, fixture_read_fbo;
static void glGetIntegerv(GLenum name,GLint *value){assert(name==GL_READ_FRAMEBUFFER_BINDING||name==GL_DRAW_FRAMEBUFFER_BINDING);*value=(GLint)(name==GL_READ_FRAMEBUFFER_BINDING?fixture_read_fbo:fixture_draw_fbo);}
static GLenum draw_buffers[4];
static unsigned pixels[4], source_pixel;
static s2r_target bound_colors[4], bound_depth;
static GLuint expected_draw;
static uint32_t expected_src_end, expected_dst_end;
static GLint expected_dst_begin;
static GLenum expected_filter = GL_LINEAR;
int s2r_trace_frame;
static void own_thread(void) { }
static int s2r_targets(s2r_device *d, s2r_target *colors, s2r_target *depth) {
    (void)d; memcpy(colors,bound_colors,sizeof bound_colors); *depth=bound_depth; return 4;
}
static void glBindFramebuffer(GLenum target, GLuint fb) {
    ++binds;
    if(target==GL_FRAMEBUFFER || target==GL_DRAW_FRAMEBUFFER)fixture_draw_fbo=fb;
    if(target==GL_FRAMEBUFFER || target==GL_READ_FRAMEBUFFER)fixture_read_fbo=fb;
}
static void bind_targets(s2r_device *d) { (void)d; G.cur_fbo=1; glBindFramebuffer(GL_FRAMEBUFFER,1); }
static GLuint fbo_for(const gl_fbo_key *k, GLenum *status) {
    if(status)*status=GL_FRAMEBUFFER_COMPLETE;
    for(int i=0;i<G.fbo_count;++i)if(!memcmp(k,&G.fbos[i].key,sizeof *k))return G.fbos[i].fbo;
    /* Standalone copy FBOs: name 2 reads source, name 3 aliases the destination. */
    return k->color[0]==100 || k->depth_rb==100 ? 2 : 3;
}
static GLuint target_fbo(const s2r_target *target, uint32_t *w, uint32_t *h) {
    gl_tex *t=(gl_tex*)target->img->backend; *w=640;*h=480;
    return t->name==100 ? 2 : 3;
}
static void glFinish(void) { ++finishes; }
static GLenum glCheckFramebufferStatus(GLenum target) { (void)target;return GL_FRAMEBUFFER_COMPLETE; }
static void glDisable(GLenum state) { assert(state==GL_SCISSOR_TEST);scissor=0; }
static void glColorMask(int r,int g,int b,int a) { assert(r&&g&&b&&a);color_mask=1; }
static void glDepthMask(int enabled) { depth_mask=enabled; }
static void glStencilMask(unsigned mask) { stencil_mask=mask==255; }
static void glDrawBuffers(GLsizei n,const GLenum *values) {
    assert(n>=1&&n<=4);memset(draw_buffers,0,sizeof draw_buffers);memcpy(draw_buffers,values,n*sizeof *values);
}
static float s2r_scale_of(const s2r_image *img) { return img->scale; }
static int32_t s2r_scaled(int32_t value,float scale) { return (int32_t)(value*scale+0.5f); }
static void glBlitFramebuffer(GLint x0,GLint y0,GLint x1,GLint y1,GLint dx0,GLint dy0,GLint dx1,GLint dy1,
    unsigned mask,GLenum filter) {
    assert(!x0&&!y0&&dx0==expected_dst_begin&&!dy0);assert(x1==(GLint)expected_src_end&&dx1==(GLint)expected_dst_end);
    assert(y1>0&&dy1>0&&filter==expected_filter);
    assert(fixture_read_fbo==2&&fixture_draw_fbo==expected_draw);
    assert(!scissor&&color_mask&&depth_mask&&stencil_mask);
    if(destination_bound&&!main_samples) {
        /* An alias write would be overwritten by the main framebuffer's deferred clear.
         * Main-FBO writes preserve all other MRTs and replace only the chosen attachment. */
        assert(fixture_draw_fbo==1);
        if(selected_slot<4) {
            assert(mask==GL_COLOR_BUFFER_BIT);
            for(int i=0;i<4;++i)assert(draw_buffers[i]==(i==selected_slot?GL_COLOR_ATTACHMENT0+(GLenum)i:GL_NONE));
            pixels[selected_slot]=source_pixel;
        } else assert(mask==(GL_DEPTH_BUFFER_BIT|GL_STENCIL_BUFFER_BIT));
    } else if(main_samples)assert(finishes);
    ++copies;
}
static int transfer_error;
static int gl_check(const char *label) { (void)label; return transfer_error; }
/* A stencil clear that was put off (clear_rects) is written before the copy, on the framebuffer of its own buffer. */
static unsigned late_writes; static GLuint last_late_fbo; static GLuint bound_depth_rb; static GLuint current_depth_rb(void) { return bound_depth_rb; }
static void stencil_late_write(gl_tex *t) {
    if (!t->stencil_late) return;
    /* 1 is the pass, whose clears reach only the smallest attachment; the others are the buffers' own framebuffers. */
    if(fixture_draw_fbo==1&&bound_depth_rb==t->rb)assert(G.target_w>=t->width&&G.target_h>=t->height);
    else assert(fixture_draw_fbo==(t->rb==100?2u:expected_draw));
    last_late_fbo=fixture_draw_fbo;
    t->stencil_late=0;t->stencil_rb=t->rb;t->stencil_value=t->stencil_wanted;scissor=1;++late_writes;
}
'''
checks = r'''
int main(void) {
    s2r_device dev={0};gl_tex from={100,100,0,0,640,480,0,0,0,0},to={200,200,0,0,640,480,0,0,0,0};
    s2r_image srcimg={&from,0.5f},dstimg={&to,0.75f};
    s2r_target src={&srcimg,0,0},dst={&dstimg,0,0};
    uint32_t rect[4]={0,0,640,480};expected_src_end=320;expected_dst_end=480;
    source_pixel=999;
    for(selected_slot=0;selected_slot<4;++selected_slot) {
        memset(&G,0,sizeof G);memset(bound_colors,0,sizeof bound_colors);
        G.cur_fbo=1;G.fbo_count=1;G.fbos[0].fbo=1;
        for(int i=0;i<4;++i) { G.fbos[0].key.color[i]=200+(unsigned)i;pixels[i]=10+(unsigned)i; }
        G.fbos[0].key.color[selected_slot]=to.name;
        bound_colors[selected_slot]=dst;destination_bound=1;main_samples=0;expected_draw=1;
        scissor=1;color_mask=depth_mask=stencil_mask=0;
        assert(gl_blit(&dev,&src,rect,&dst,rect,1));
        for(int i=0;i<4;++i) {
            assert(pixels[i]==(i==selected_slot?source_pixel:10+(unsigned)i));
            assert(draw_buffers[i]==GL_COLOR_ATTACHMENT0+(GLenum)i);
        }
        assert(G.cur_fbo==(GLuint)-1&&!G.raster_valid);
    }
    /* A multisample attachment cannot be the draw FBO of a single-sample copy. */
    G.cur_fbo=1;G.fbos[0].key.samples=4;main_samples=4;expected_draw=3;
    selected_slot=3;assert(gl_blit(&dev,&src,rect,&dst,rect,1));assert(finishes);
    /* An unbound destination retains the standalone FBO path. */
    memset(bound_colors,0,sizeof bound_colors);destination_bound=0;main_samples=0;
    assert(gl_blit(&dev,&src,rect,&dst,rect,1));
    transfer_error=1;
    assert(!gl_blit(&dev,&src,rect,&dst,rect,1));
    transfer_error=0;
    /* A bound depth/stencil destination uses its main FBO as well. */
    from.depth=to.depth=1;srcimg.scale=dstimg.scale=1;
    expected_src_end=expected_dst_end=640;expected_filter=GL_NEAREST;
    memset(&G,0,sizeof G);G.cur_fbo=1;G.fbo_count=1;G.fbos[0].fbo=1;G.fbos[0].key.depth_rb=200;
    bound_depth=dst;destination_bound=1;selected_slot=4;expected_draw=1;
    from.stencil_rb=100;from.stencil_value=1;to.stencil_rb=200;to.stencil_value=7;
    assert(gl_blit(&dev,&src,rect,&dst,rect,1));
    /* The copy of a whole depth buffer carries the known stencil value (clear_rects); an unknown source ends it. */
    assert(to.stencil_rb==200&&to.stencil_value==1);
    from.stencil_rb=0;assert(gl_blit(&dev,&src,rect,&dst,rect,1));assert(!to.stencil_rb);
    from.stencil_late=to.stencil_late=1;from.stencil_wanted=3;to.stencil_wanted=4;
    assert(gl_blit(&dev,&src,rect,&dst,rect,1));assert(late_writes==2&&to.stencil_rb==200&&to.stencil_value==3);
    /* Bound for the scene that asked for the clear: written before any framebuffer change. */
    from.stencil_late=1;from.stencil_wanted=5;bound_depth_rb=100;
    G.cur_fbo=1;G.target_w=640;G.target_h=480;glBindFramebuffer(GL_FRAMEBUFFER,1);
    assert(gl_blit(&dev,&src,rect,&dst,rect,1));assert(late_writes==3&&last_late_fbo==1&&to.stencil_value==5);
    /* The pass has a colour target smaller than its depth buffer: the clear needs the depth buffer's own framebuffer. */
    from.stencil_late=1;from.stencil_wanted=6;
    G.cur_fbo=1;G.target_w=640;G.target_h=240;glBindFramebuffer(GL_FRAMEBUFFER,1);
    assert(gl_blit(&dev,&src,rect,&dst,rect,1));assert(late_writes==4&&last_late_fbo==2&&to.stencil_value==6);
    G.cur_fbo=1;glBindFramebuffer(GL_FRAMEBUFFER,1);from.stencil_late=1;stencil_late_pass(&from);
    assert(fixture_draw_fbo==1&&fixture_read_fbo==1&&G.cur_fbo==1&&late_writes==5); /* the pass goes on */
    bound_depth_rb=0;
    from.stencil_rb=0;
    /* Exact self-copy is a no-op; overlapping/stretched copies are rejected before GL. */
    unsigned before=binds;assert(gl_blit(&dev,&src,rect,&src,rect,1));assert(before==binds);
    uint32_t overlapping[4]={10,0,650,480};
    assert(!gl_blit(&dev,&src,rect,&src,overlapping,1));assert(before==binds);
    uint32_t stretched[4]={640,0,1000,480};
    assert(!gl_blit(&dev,&src,rect,&src,stretched,1));assert(before==binds);
    /* Non-overlapping same-size copies remain legal. */
    from.depth=to.depth=0;destination_bound=0;expected_draw=2;expected_dst_begin=256;
    expected_src_end=128;expected_dst_end=384;
    uint32_t small[4]={0,0,128,64},disjoint[4]={256,0,384,64};
    assert(gl_blit(&dev,&src,small,&src,disjoint,1));
    assert(copies==13); /* includes the injected post-blit error */
    puts("PASS production GLES blits: bound destination/MRT selected without alias FBO; other MRTs preserved and draw buffers restored; masks/scissor reset; MSAA ends before alias; exact self-copy is a no-op, non-overlapping copy preserved, overlapping/stretched copy rejected; independent render scales retained");
    return 0;
}
'''
bodies = '\n'.join(function(source, name) for name in ('static void stencil_late_pass(', 'static GLuint blit_bound_target(', 'static int gl_blit('))
compile_probe('gles-blit-targets', prelude + key + state + bodies + checks, {})
if '--negative-controls' in sys.argv:
    old = 'GLuint bound = blit_bound_target(d, dst, &bound_slot, &restore);'
    mutant = bodies.replace(old, 'GLuint bound = blit_bound_target(d, dst, &bound_slot, &restore); bound = 0;')
    assert mutant != bodies
    try:
        compile_probe('gles-blit-targets', prelude + key + state + mutant + checks, {})
    except AssertionError as error:
        assert 'Assertion failed:' in str(error), str(error)
        print('PASS negative control rejects alias-FBO destination writes')
    else:
        raise AssertionError('Fixture accepted alias-FBO destination writes')
    fix = 'current_depth_rb() == s->rb) stencil_late_pass(s);'
    mutant = bodies.replace(fix, 'current_depth_rb() == s->rb) stencil_late_write(s);')
    assert mutant != bodies
    try:
        compile_probe('gles-blit-targets', prelude + key + state + mutant + checks, {})
    except AssertionError as error:
        assert 'G.target_w>=t->width' in str(error), str(error)
        print('PASS negative control rejects a put-off clear cut off by a smaller colour target')
    else:
        raise AssertionError('Fixture accepted a put-off clear cut off by a smaller colour target')
    compile_probe('gles-blit-targets', prelude + key + state + bodies + checks, {})
