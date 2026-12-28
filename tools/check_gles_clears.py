"""Exercise the production GLES clear_rects: split of one-aspect clears, stencil clears left out or put off,
also with a colour target smaller than the depth buffer."""
from pathlib import Path
from audio_probe import compile_probe
from check_virtual_query import function

ROOT = Path(__file__).resolve().parents[1]
source = (ROOT / 'android/render/s2r_gles.c').read_text(encoding='utf-8')
harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef unsigned GLuint, GLenum, GLbitfield;
typedef int GLint, GLsizei;
typedef struct { GLuint depth_rb; } gl_fbo_key;
#define GL_FRAMEBUFFER 0x8D40
typedef struct { GLuint rb; uint32_t width, height; GLuint stencil_rb; uint32_t stencil_value; int stencil_late; uint32_t stencil_wanted; } gl_tex;
#define GL_TRUE 1
#define GL_SCISSOR_TEST 5
#define GL_DEPTH_BUFFER_BIT 0x100
#define GL_STENCIL_BUFFER_BIT 0x400
#define GL_COLOR_BUFFER_BIT 0x4000
#define LOGGL(...) ((void)0)
enum { W = 32, H = 17 };
static struct { int split_aspect_clear, raster_valid; unsigned frame, cur_fbo; uint32_t target_w, target_h; } G;
int s2r_trace_frame;
static GLuint depth_rb = 7;
static GLuint current_depth_rb(void) { return depth_rb; }
static int scissor, box[4], stencil_ref, clears, whole_one_aspect;
static float depth_ref;
static struct { int color, stencil; float depth; } px[H][W];
static void glDisable(GLenum e) { assert(e == GL_SCISSOR_TEST); scissor = 0; }
static void glEnable(GLenum e) { assert(e == GL_SCISSOR_TEST); scissor = 1; }
static void glScissor(int x, int y, int w, int h) { box[0] = x; box[1] = y; box[2] = w; box[3] = h; }
static void glColorMask(int r, int g, int b, int a) { assert(r && g && b && a); }
static void glClearColor(float r, float g, float b, float a) { (void)r; (void)g; (void)b; (void)a; }
static void glDepthMask(int on) { assert(on); }
static void glStencilMask(unsigned m) { assert(m == 0xFF); }
static void glClearDepthf(float z) { depth_ref = z; }
static void glClearStencil(int s) { stencil_ref = s; }
/* Framebuffer 1 is the pass (target_w x target_h), 2 the depth buffer's own. */
static GLuint bound = 1;
GLuint fbo_for(const gl_fbo_key *k, GLenum *status) { assert(k->depth_rb == depth_rb && !status); G.cur_fbo = bound = 2; return 2; }
void glBindFramebuffer(GLenum t, GLuint f) { assert(t == GL_FRAMEBUFFER && (f == 1 || f == 2)); bound = f; }
static void gl_check(const char *where) { (void)where; }
static void glClear(GLbitfield bits) {
    int x0 = scissor ? box[0] : 0, y0 = scissor ? box[1] : 0, x1 = scissor ? x0 + box[2] : W, y1 = scissor ? y0 + box[3] : H;
    if (bound == 1) { if (x1 > (int)G.target_w) x1 = (int)G.target_w; if (y1 > (int)G.target_h) y1 = (int)G.target_h; }
    int aspects = bits & (GL_DEPTH_BUFFER_BIT | GL_STENCIL_BUFFER_BIT);
    ++clears;
    if (x0 <= 0 && y0 <= 0 && x1 >= W && y1 >= H && (aspects == GL_DEPTH_BUFFER_BIT || aspects == GL_STENCIL_BUFFER_BIT)) ++whole_one_aspect;
    for (int y = y0; y < y1; ++y) for (int x = x0; x < x1; ++x) {
        if (bits & GL_COLOR_BUFFER_BIT) ++px[y][x].color;
        if (bits & GL_DEPTH_BUFFER_BIT) px[y][x].depth = depth_ref;
        if (bits & GL_STENCIL_BUFFER_BIT) px[y][x].stencil = stencil_ref;
    }
}
/* PRODUCTION */
static void all(int color, float depth, int stencil) {
    for (int y = 0; y < H; ++y) for (int x = 0; x < W; ++x)
        assert(px[y][x].color == color && px[y][x].depth == depth && px[y][x].stencil == stencil);
}
int main(void) {
    gl_tex z = { 7, W, H, 0, 0, 0, 0 };
    int32_t full[4] = { 0, 0, W, H }, part[4] = { 3, 2, 9, 8 };
    G.split_aspect_clear = 1; G.target_w = W; G.target_h = H; G.cur_fbo = 1;
    clear_rects(7, full, 1, 0, 1.0f, 0, 1, &z, 1); assert(clears == 1); all(1, 1.0f, 0);       /* one fast clear of everything */
    clear_rects(4, full, 1, 0, 0.0f, 0, 1, &z, 1); assert(clears == 1 && !z.stencil_late);     /* holds 0 already */
    clear_rects(4, full, 1, 0, 0.0f, 1, 1, &z, 1); assert(clears == 1 && z.stencil_late);      /* stencil alone waits */
    clear_rects(4, full, 1, 0, 0.0f, 0, 1, &z, 1); assert(clears == 1 && !z.stencil_late);     /* 1, then 0 again: nothing to write */
    clear_rects(4, full, 1, 0, 0.0f, 1, 1, &z, 1); stencil_late_write(&z); stencil_late_write(&z);
    assert(clears == 3); all(1, 1.0f, 1);                                                      /* needed: two halves, once */
    clear_rects(5, full, 1, 0, 0.0f, 1, 1, &z, 1); assert(clears == 4); all(2, 1.0f, 1);       /* colour is still cleared */
    clear_rects(4, part, 1, 0, 0.0f, 1, 1, &z, 1); assert(clears == 4);                        /* a part of the same value */
    clear_rects(3, full, 1, 0, 0.5f, 0, 1, &z, 1); assert(clears == 7); all(3, 0.5f, 1);       /* depth alone keeps the stencil */
    clear_rects(4, part, 1, 0, 0.0f, 0, 1, &z, 1); assert(clears == 8 && !z.stencil_rb);       /* a part of another value */
    assert(px[2][3].stencil == 0 && px[7][8].stencil == 0 && px[8][8].stencil == 1 && px[1][3].stencil == 1);
    clear_rects(4, full, 1, 0, 0.0f, 2, 1, &z, 1); clear_rects(4, part, 1, 0, 0.0f, 0, 1, &z, 1); /* a part over a waiting clear */
    assert(clears == 11 && !z.stencil_late && px[2][3].stencil == 0 && px[8][8].stencil == 2);
    clear_rects(4, full, 1, 0, 0.0f, 1, 1, &z, 1); clear_rects(6, full, 1, 0, 0.5f, 0, 1, &z, 1);
    assert(clears == 12 && !z.stencil_late); all(3, 0.5f, 0);                                  /* replaced by the clear of both */
    clear_rects(4, full, 1, 0, 0.0f, 1, 1, &z, 1); depth_rb = 8;
    clear_rects(4, full, 1, 0, 0.0f, 2, 1, &z, 1); assert(clears == 14 && z.stencil_rb == 8 && z.stencil_late); /* the multisampled twin is another store */
    z.stencil_late = 0;
    depth_rb = 0; clear_rects(4, full, 1, 0, 0.0f, 1, 1, &z, 1); assert(clears == 16 && !z.stencil_rb && !z.stencil_late);
    depth_rb = 7; z.height = H + 1; clear_rects(4, full, 1, 0, 0.0f, 1, 1, &z, 1);
    assert(clears == 18 && !z.stencil_rb && !z.stencil_late);                                  /* a taller depth buffer */
    z.height = H; assert(!whole_one_aspect);
    /* Any order of clears and uses gives the pixels of plain clears. */
    static struct { float depth; int stencil; } want[H][W]; uint32_t seed = 1;
    for (int y = 0; y < H; ++y) for (int x = 0; x < W; ++x) { want[y][x].depth = px[y][x].depth; want[y][x].stencil = px[y][x].stencil; }
    for (int step = 0; step < 40000; ++step) {
        if (step % 7 == 0) { int small = step >= 20000 && step % 3; G.target_w = small ? 6 : W; G.target_h = small ? 5 : H; } /* another colour target, the same depth buffer */
        assert(bound == 1 && G.cur_fbo == 1);
        seed = seed * 1103515245u + 12345u; uint32_t v = seed >> 8;
        if (v % 5 == 0) { /* PASS */(&z); if (v & 32) { z.stencil_rb = 0; px[3][3].stencil = want[3][3].stencil = 9; } } /* a draw */
        else {
            uint32_t bits = 2 + 2 * (v / 8 % 3), value = v / 32 % 3; const int32_t *box_of = v / 128 % 4 ? full : part; float depth = (float)(v / 1024 % 4);
            clear_rects(bits, box_of, 1, 0, depth, value, 1, &z, 1);
            for (int y = box_of[1]; y < box_of[3]; ++y) for (int x = box_of[0]; x < box_of[2]; ++x) {
                if (x >= (int)G.target_w || y >= (int)G.target_h) continue;
                if (bits & 2) want[y][x].depth = depth;
                if (bits & 4) want[y][x].stencil = (int)value;
            }
        }
        for (int y = 0; y < H; ++y) for (int x = 0; x < W; ++x) {
            assert(px[y][x].depth == want[y][x].depth);
            assert((z.stencil_late ? (int)z.stencil_wanted : px[y][x].stencil) == want[y][x].stencil);
            assert(!z.stencil_rb || px[y][x].stencil == (int)z.stencil_value);
        }
    }
    G.target_w = W; G.target_h = H;
    assert(!whole_one_aspect); clears = 0; z.stencil_late = 0;
    clear_rects(3, full, 1, 0, 0.25f, 0, 1, &z, 0); assert(clears == 1 && whole_one_aspect == 1); /* no stencil in this format */
    G.split_aspect_clear = 0; z.stencil_rb = 7; z.stencil_value = 1;
    clear_rects(4, full, 1, 0, 0.0f, 1, 1, &z, 1); assert(clears == 2 && !z.stencil_late);     /* debug.s2.aspectclear=plain */
    clear_rects(6, full, 1, 0, 0.0f, 1, 1, NULL, 0); assert(clears == 2);
    puts("PASS GLES clears: depth or stencil alone never clears a whole packed target at once, the same pixels are written, a stencil clear to the held value or before another clear is left out, a smaller colour target never cuts a put-off clear");
    return 0;
}
'''
write = 'stencil_late_pass' if 'static void stencil_late_pass(' in source else 'stencil_late_write'
production = ''.join(function(source, 'static void ' + name + '(') for name in dict.fromkeys(('stencil_late_write', write, 'clear_rects')))
compile_probe('gles-clears', harness.replace('/* PRODUCTION */', production).replace('/* PASS */', write), {})
for name, use in (('static void gl_draw(', 'if (zt_gl && d->dev->st.rs[52] && zt_gl->stencil_late && current_depth_rb() == zt_gl->rb) stencil_late_pass(zt_gl);'),
                  ('static int gl_blit(', 'current_depth_rb() == s->rb) stencil_late_pass(s);'), ('static int gl_blit(', 'stencil_late_write(s);'), ('static int gl_blit(', 'stencil_late_write(t);')):
    body = function(source, name)
    assert body.index(use) < body.index('apply_raster(d' if 'draw' in name else 'glBlitFramebuffer('), name
