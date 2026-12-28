"""Exercise production Vulkan pass preservation and tile-safety dependencies on the host."""
from pathlib import Path
import sys
from audio_probe import compile_probe
from build_android import NDK
from check_virtual_query import function

ROOT = Path(__file__).resolve().parents[1]
source = (ROOT / 'android/render/s2r_vulkan.c').read_text(encoding='utf-8')


def typedef(name):
    start = source.index('typedef struct ' + name + ' {')
    return source[start:source.index('} ' + name + ';', start) + len('} ' + name + ';')]


prelude = r'''
#define VK_NO_PROTOTYPES
#include "vulkan_core.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef struct { int unused; } vk_mem;
'''
state = r'''
static int s2r_tilesafe;
static struct {
    VkDevice dev;
    struct { vk_rp_key key; VkRenderPass rp; } rps[64]; int rp_count;
    uint32_t serial;
    int pass_active, dyn_valid;
    vk_target pass;
    VkQueryPool qpool;
    VkPipeline cur_pipe;
    VkDescriptorSet cur_set;
    VkPipelineLayout filter_layout;
    vk_tex reload_img;
} V;
static struct { unsigned frame_passes, frame_loads; } stats, *s2r_dev = &stats;
static vk_query *open_query;
static vk_deferred retirement;
static vk_deferred *defer_new(void) { return &retirement; }
static VkAttachmentDescription descriptions[64][6];
static unsigned attachment_counts[64], created, last_pass;
static unsigned full_barriers, color_initializes, depth_initializes, clears, last_clear_count;
static vk_tex *resolve_target;
static unsigned rendering, resolves, source_ready, destination_ready, resolve_visible;
static VkCommandBuffer main_cb(void) { return (VkCommandBuffer)(uintptr_t)1; }
static void check(VkResult result, const char *what) { (void)what; assert(result == VK_SUCCESS); }
static VkResult vkCreateRenderPass(VkDevice d, const VkRenderPassCreateInfo *ci,
    const VkAllocationCallbacks *a, VkRenderPass *rp) {
    (void)d; (void)a;
    assert(created < 64 && ci->dependencyCount == 2);
    const VkSubpassDependency *in = &ci->pDependencies[0], *out = &ci->pDependencies[1];
    assert(in->srcStageMask & VK_PIPELINE_STAGE_EARLY_FRAGMENT_TESTS_BIT);
    assert(in->srcStageMask & VK_PIPELINE_STAGE_LATE_FRAGMENT_TESTS_BIT);
    assert(in->srcStageMask & VK_PIPELINE_STAGE_VERTEX_SHADER_BIT);
    assert(in->dstStageMask & VK_PIPELINE_STAGE_VERTEX_SHADER_BIT);
    assert(out->srcStageMask & VK_PIPELINE_STAGE_EARLY_FRAGMENT_TESTS_BIT);
    assert(out->dstStageMask & VK_PIPELINE_STAGE_LATE_FRAGMENT_TESTS_BIT);
    assert(out->dstStageMask & VK_PIPELINE_STAGE_VERTEX_SHADER_BIT);
    assert(out->dstStageMask & VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT);
    assert(out->dstStageMask & VK_PIPELINE_STAGE_TRANSFER_BIT);
    assert(out->srcAccessMask & VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT);
    assert(out->srcAccessMask & VK_ACCESS_DEPTH_STENCIL_ATTACHMENT_WRITE_BIT);
    assert(out->dstAccessMask & VK_ACCESS_SHADER_READ_BIT);
    assert(out->dstAccessMask & VK_ACCESS_TRANSFER_READ_BIT);
    assert(!in->dependencyFlags && !out->dependencyFlags);
    assert(!ci->pSubpasses[0].pResolveAttachments);
    attachment_counts[created] = ci->attachmentCount;
    memcpy(descriptions[created], ci->pAttachments, ci->attachmentCount * sizeof(VkAttachmentDescription));
    *rp = (VkRenderPass)(uintptr_t)++created;
    return VK_SUCCESS;
}
static void vkCmdPipelineBarrier(VkCommandBuffer cb, VkPipelineStageFlags src, VkPipelineStageFlags dst,
    VkDependencyFlags flags, uint32_t nm, const VkMemoryBarrier *m, uint32_t nb,
    const VkBufferMemoryBarrier *b, uint32_t ni, const VkImageMemoryBarrier *i) {
    (void)cb; (void)b;
    assert(!flags && !nb);
    if (nm) {
        assert(nm == 1 && !ni && src == VK_PIPELINE_STAGE_ALL_COMMANDS_BIT && dst == src);
        assert(m->srcAccessMask & VK_ACCESS_MEMORY_WRITE_BIT);
        assert(m->dstAccessMask & VK_ACCESS_MEMORY_READ_BIT);
        ++full_barriers;
    } else {
        assert(ni == 1 && i->subresourceRange.levelCount && i->subresourceRange.layerCount);
        if (!s2r_tilesafe && resolve_target) {
            if (i->image == resolve_target->ms_image) {
                assert(!rendering);
                assert(i->oldLayout == VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL);
                assert(i->newLayout == VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL);
                assert(src == VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT && dst == VK_PIPELINE_STAGE_TRANSFER_BIT);
                assert(i->srcAccessMask & VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT);
                assert(i->dstAccessMask & VK_ACCESS_TRANSFER_READ_BIT);
                source_ready = 1;
            } else if (i->image == resolve_target->image && i->newLayout == VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL) {
                assert(!rendering && i->oldLayout == resolve_target->layout);
                assert(dst == VK_PIPELINE_STAGE_TRANSFER_BIT && (i->dstAccessMask & VK_ACCESS_TRANSFER_WRITE_BIT));
                destination_ready = 1; resolve_visible = 0;
            } else if (i->image == resolve_target->image && i->oldLayout == VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL) {
                assert(!rendering && resolves && !destination_ready);
                assert(src == VK_PIPELINE_STAGE_TRANSFER_BIT && (i->srcAccessMask & VK_ACCESS_TRANSFER_WRITE_BIT));
                if (resolve_target->is_bb) {
                    assert(i->newLayout == VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL);
                    assert(dst == VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT);
                    assert(i->dstAccessMask & VK_ACCESS_COLOR_ATTACHMENT_READ_BIT);
                } else {
                    assert(i->newLayout == VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL);
                    assert(dst & VK_PIPELINE_STAGE_VERTEX_SHADER_BIT);
                    assert(dst & VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT);
                    assert(i->dstAccessMask & VK_ACCESS_SHADER_READ_BIT);
                }
                resolve_visible = 1;
            }
        }
        if (s2r_tilesafe) {
            assert(src == VK_PIPELINE_STAGE_ALL_COMMANDS_BIT && dst == src);
            assert(i->oldLayout != VK_IMAGE_LAYOUT_UNDEFINED || !i->srcAccessMask);
        }
    }
}
static void vkCmdClearColorImage(VkCommandBuffer cb, VkImage img, VkImageLayout layout,
    const VkClearColorValue *value, uint32_t n, const VkImageSubresourceRange *range) {
    (void)cb; (void)img;
    assert(layout == VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL && n == 1);
    assert(range->aspectMask == VK_IMAGE_ASPECT_COLOR_BIT && value->float32[0] == 0);
    ++color_initializes;
}
static void vkCmdClearDepthStencilImage(VkCommandBuffer cb, VkImage img, VkImageLayout layout,
    const VkClearDepthStencilValue *value, uint32_t n, const VkImageSubresourceRange *range) {
    (void)cb; (void)img;
    assert(layout == VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL && n == 1);
    assert(range->aspectMask & VK_IMAGE_ASPECT_DEPTH_BIT);
    assert(value->depth == 1 && value->stencil == 0);
    ++depth_initializes;
}
static VkFramebuffer framebuffer(const VkImageView *views, uint32_t n, uint32_t w, uint32_t h, VkRenderPass rp) {
    assert(views && n && w == 640 && h == 480 && rp);
    unsigned index = (unsigned)(uintptr_t)rp - 1;
    assert(index < created && n == attachment_counts[index]);
    if (descriptions[index][0].samples == VK_SAMPLE_COUNT_4_BIT) {
        assert(n == 2 && views[0] == (VkImageView)(uintptr_t)5 && views[1] == (VkImageView)(uintptr_t)6);
    }
    return (VkFramebuffer)(uintptr_t)1;
}
static int reload_copy(vk_tex *color) { assert(color); return 1; }
static VkPipeline reload_pipeline(VkFormat c, VkFormat d, uint32_t samples) {
    (void)c; (void)d; assert(samples > 1); return VK_NULL_HANDLE;
}
static VkDescriptorSet filter_set(const vk_tex *source_image) { (void)source_image; return VK_NULL_HANDLE; }
static void vkCmdBeginRenderPass(VkCommandBuffer cb, const VkRenderPassBeginInfo *bi, VkSubpassContents contents) {
    (void)cb; (void)contents;
    assert(!rendering); rendering = 1;
    last_pass = (unsigned)(uintptr_t)bi->renderPass - 1;
    assert(last_pass < created && bi->renderArea.extent.width == 640 && bi->renderArea.extent.height == 480);
}
#define LOGVK(...) ((void)0)
static void vkCmdResolveImage(VkCommandBuffer cb,VkImage src,VkImageLayout sl,VkImage dst,VkImageLayout dl,uint32_t n,const VkImageResolve *regions) {
    (void)cb;
    assert(!rendering && resolve_target && source_ready && destination_ready);
    assert(src == resolve_target->ms_image && dst == resolve_target->image && src != dst);
    assert(sl == VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL && dl == VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
    assert(n == 1 && regions->extent.width == 640 && regions->extent.height == 480 && regions->extent.depth == 1);
    assert(regions->srcSubresource.aspectMask == VK_IMAGE_ASPECT_COLOR_BIT);
    assert(regions->dstSubresource.aspectMask == VK_IMAGE_ASPECT_COLOR_BIT);
    assert(regions->srcSubresource.layerCount == 1 && regions->dstSubresource.layerCount == 1);
    ++resolves; source_ready = destination_ready = 0;
}
static void vkCmdEndRenderPass(VkCommandBuffer cb) { (void)cb; assert(rendering); rendering = 0; }
static void vkCmdEndQuery(VkCommandBuffer cb, VkQueryPool pool, uint32_t index) { (void)cb; (void)pool; (void)index; }
static void vkCmdClearAttachments(VkCommandBuffer cb, uint32_t n, const VkClearAttachment *a,
    uint32_t nr, const VkClearRect *r) {
    (void)cb; assert(n && a && nr == 1 && r->rect.extent.width == 640 && r->rect.extent.height == 480);
    ++clears; last_clear_count = n;
}
static void vkCmdBindPipeline(VkCommandBuffer c, VkPipelineBindPoint p, VkPipeline v) { (void)c; (void)p; (void)v; }
static void vkCmdBindDescriptorSets(VkCommandBuffer c, VkPipelineBindPoint p, VkPipelineLayout l,
    uint32_t first, uint32_t n, const VkDescriptorSet *sets, uint32_t no, const uint32_t *offsets) {
    (void)c; (void)p; (void)l; (void)first; (void)n; (void)sets; (void)no; (void)offsets;
}
static void vkCmdSetViewport(VkCommandBuffer c, uint32_t f, uint32_t n, const VkViewport *v) { (void)c; (void)f; (void)n; (void)v; }
static void vkCmdSetScissor(VkCommandBuffer c, uint32_t f, uint32_t n, const VkRect2D *r) { (void)c; (void)f; (void)n; (void)r; }
static void vkCmdPushConstants(VkCommandBuffer c, VkPipelineLayout l, VkShaderStageFlags f,
    uint32_t off, uint32_t size, const void *values) { (void)c; (void)l; (void)f; (void)off; (void)size; (void)values; }
static void vkCmdDraw(VkCommandBuffer c, uint32_t n, uint32_t instances, uint32_t first, uint32_t base) {
    (void)c; (void)n; (void)instances; (void)first; (void)base;
}
'''
checks = r'''
int main(void) {
    V.serial = 1;
    vk_tex color = {0}, depth = {0}, extra = {0};
    color.format = extra.format = VK_FORMAT_R8G8B8A8_UNORM;
    depth.format = VK_FORMAT_D24_UNORM_S8_UINT; depth.depth = depth.stencil = 1;
    color.levels = color.layers = depth.levels = depth.layers = extra.levels = extra.layers = 1;
    color.image = (VkImage)(uintptr_t)1; depth.image = (VkImage)(uintptr_t)2; extra.image = (VkImage)(uintptr_t)3;
    color.ms_image = (VkImage)(uintptr_t)4; color.ms_samples = 4;
    color.ms_view = (VkImageView)(uintptr_t)5; depth.ms_view = (VkImageView)(uintptr_t)6;
    color.width = 640; color.height = 480; resolve_target = &color;
    vk_target target = {0}; target.color = &color; target.depth = &depth; target.samples = 4;
    target.w = 640; target.h = 480;
    VkClearValue cc = {0}, dc = {0}; dc.depthStencil.depth = 0.25f; dc.depthStencil.stencil = 7;
    pass_begin(&target, 7, &cc, &dc);
    assert(attachment_counts[last_pass] == 2);
    assert(descriptions[last_pass][0].samples == VK_SAMPLE_COUNT_4_BIT);
    assert(descriptions[last_pass][1].samples == VK_SAMPLE_COUNT_4_BIT);
    assert(descriptions[last_pass][1].loadOp == VK_ATTACHMENT_LOAD_OP_CLEAR);
    assert(descriptions[last_pass][1].storeOp == VK_ATTACHMENT_STORE_OP_STORE);
    assert(descriptions[last_pass][1].stencilStoreOp == VK_ATTACHMENT_STORE_OP_STORE);
    pass_end();
    assert(resolves == 1 && resolve_visible && color.layout == VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL);
    assert(depth.ms_layout == VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL);
    for (unsigned split = 0; split < 3; ++split) {
        pass_begin(&target, 0, NULL, NULL);
        assert(descriptions[last_pass][1].loadOp == VK_ATTACHMENT_LOAD_OP_LOAD);
        assert(descriptions[last_pass][1].stencilLoadOp == VK_ATTACHMENT_LOAD_OP_LOAD);
        assert(descriptions[last_pass][1].initialLayout == VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL);
        pass_end();
        assert(resolves == split + 2 && resolve_visible && color.layout == VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL);
    }
    color.is_bb = 1;
    pass_begin(&target, 0, NULL, NULL); pass_end();
    assert(resolves == 5 && resolve_visible && color.layout == VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL);
    color.is_bb = 0;
    assert(!full_barriers);
    s2r_tilesafe = 1;
    target.samples = 1; target.extra[0] = &extra; target.xcount = 1;
    color.layout = depth.layout = VK_IMAGE_LAYOUT_UNDEFINED;
    pass_begin(&target, 7, &cc, &dc);
    assert(color_initializes == 2 && depth_initializes == 1);
    assert(clears == 1 && last_clear_count == 3);
    assert(attachment_counts[last_pass] == 3);
    for (unsigned a = 0; a < 3; ++a) {
        assert(descriptions[last_pass][a].loadOp == VK_ATTACHMENT_LOAD_OP_LOAD);
        assert(descriptions[last_pass][a].storeOp == VK_ATTACHMENT_STORE_OP_STORE);
        assert(descriptions[last_pass][a].initialLayout != VK_IMAGE_LAYOUT_UNDEFINED);
    }
    pass_end();
    assert(depth.ms_layout == VK_IMAGE_LAYOUT_UNDEFINED && full_barriers >= 2);
    assert(resolves == 5); /* single-sample diagnostic passes must not resolve */
    pass_begin(&target, 0, NULL, NULL);
    assert(color_initializes == 2 && depth_initializes == 1 && clears == 1);
    pass_end();
    puts("PASS production tile safety: early/late depth + vertex/fragment/transfer dependencies; MS depth LOAD/STORE across 3 splits; diagnostic initializes once then LOAD/STORE + explicit full clears and full barriers");
    puts("PASS two MS attachments; explicit resolve after pass with source/destination barriers and shader/backbuffer visibility");
    return 0;
}
'''

names = ('static VkImageAspectFlags aspect_of(',
         'static void layout_info(', 'static void tilesafe_barrier(', 'static void barrier(',
         'static void transition(', 'static void tilesafe_initialize(', 'static VkRenderPass render_pass(',
         'static VkRenderPass compat_pass(', 'static void resolve_ms_color(', 'static void pass_end(void)\n{', 'static void pass_begin(')
bodies = '\n'.join(function(source, name) for name in names)
format_helper = next(line for line in source.splitlines() if line.startswith('static int format_has_stencil('))
include = NDK / 'toolchains/llvm/prebuilt/windows-x86_64/sysroot/usr/include/vulkan'
headers = {p.name: p.read_text(encoding='utf-8') for p in include.glob('*.h')}
(ROOT / 'build/tests/tile-safety/vk_video').mkdir(parents=True, exist_ok=True)
headers.update({'vk_video/' + p.name: p.read_text(encoding='utf-8') for p in (include.parent / 'vk_video').glob('*.h')})
prefix = prelude + '\n'.join(typedef(n) for n in ('vk_tex', 'vk_rp_key', 'vk_target', 'vk_query', 'vk_deferred')) + state + format_helper
compile_probe('tile-safety', prefix + bodies + checks, headers, extra_flags=('/wd4204',))
if '--negative-controls' in sys.argv:
    mutants = {
        'early-depth': bodies.replace('VK_PIPELINE_STAGE_EARLY_FRAGMENT_TESTS_BIT |', ''),
        'depth-store': bodies.replace('at[n].storeOp = VK_ATTACHMENT_STORE_OP_STORE;\n        at[n].stencilLoadOp = stencil',
                                     'at[n].storeOp = VK_ATTACHMENT_STORE_OP_DONT_CARE;\n        at[n].stencilLoadOp = stencil'),
        'split-reclear': bodies.replace('k.dinit = t->depth->ms_layout;',
                                       'k.dinit = VK_IMAGE_LAYOUT_UNDEFINED;'),
        'resolve-inside-pass': bodies.replace('    vkCmdEndRenderPass(main_cb());', ''),
        'resolve-wrong-image': bodies.replace('VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, c->image,',
                                             'VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, c->ms_image,'),
        'resolve-no-destination-barrier': bodies.replace('    transition(cb, c, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);', ''),
        'resolve-no-visibility': bodies.replace('    transition(cb, c, c->is_bb ? VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL : VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL);', ''),
    }
    for label, mutant in mutants.items():
        assert mutant != bodies
        try:
            compile_probe('tile-safety', prefix + mutant + checks, headers, extra_flags=('/wd4204',))
        except AssertionError as error:
            assert 'Assertion failed:' in str(error), str(error)
            print('PASS negative control rejects ' + label)
        else:
            raise AssertionError('Fixture accepted ' + label)
    # Leave the generated fixture and executable in their passing form.
    compile_probe('tile-safety', prefix + bodies + checks, headers, extra_flags=('/wd4204',))

gles = (ROOT / 'android/render/s2r_gles.c').read_text(encoding='utf-8')
assert 'glInvalidateFramebuffer(' not in gles
target_body = function(gles, 'static void bind_targets(')
assert target_body.index('tilesafe_target(&k)') < target_body.index('fbo_for(&k')
for body in (function(gles, 'static int gl_blit('), function(gles, 'static void gl_fill('),
             function(gles, 'static void gl_image_upload('), function(gles, 'static void gl_image_destroy('),
             function(gles, 'static GLuint run_filters('), function(gles, 'static void gl_present(')):
    assert 's2r_tilesafe' in body and 'glFinish()' in body
assert 's2r_tilesafe ? 0 : (uint32_t)s2r_msaa_samples()' in gles
assert 's2r_tilesafe ? 0 : (uint32_t)s2r_msaa_samples()' in source
assert 'debug.sims2.tilesafe' in (ROOT / 'android/render/s2r_core.c').read_text(encoding='utf-8')
print('PASS GLES diagnostic boundaries, no attachment invalidation, and MSAA bypass in both backends')

gl_fixture = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef unsigned GLuint, GLenum;
typedef int GLint, GLsizei;
typedef struct { int render_target, depth_stencil, has_stencil; } s2r_image;
typedef struct { int depth; GLuint rb, name; GLenum target; uint32_t levels; } gl_tex;
#define DRAW_GL(label, call) do { call; } while (0)
#define DRAW_GL_RET(label, call) (call)
#define GL_FRAMEBUFFER 1
#define GL_SCISSOR_TEST 2
#define GL_TRUE 1
#define GL_DEPTH_STENCIL_ATTACHMENT 3
#define GL_DEPTH_ATTACHMENT 4
#define GL_RENDERBUFFER 5
#define GL_NONE 0
#define GL_DEPTH_BUFFER_BIT 16
#define GL_STENCIL_BUFFER_BIT 32
#define GL_COLOR_BUFFER_BIT 64
#define GL_TEXTURE_3D 6
#define GL_TEXTURE_2D 7
#define GL_TEXTURE_CUBE_MAP 8
#define GL_TEXTURE_CUBE_MAP_POSITIVE_X 10
#define GL_COLOR_ATTACHMENT0 20
static int s2r_tilesafe, scissor = 1, color_mask, depth_mask, stencil_mask;
static unsigned clear_count, finish_count, color_attachments, depth_attachments;
static GLuint bound;
/* FRAMEBUFFER KEY */
static struct { GLuint cur_fbo; int raster_valid; struct { gl_fbo_key key; GLuint fbo; } fbos[4]; int fbo_count; } G;
static void glGenFramebuffers(int n, GLuint *name) { assert(n == 1); *name = 1; }
static void glBindFramebuffer(GLenum target, GLuint name) { assert(target == GL_FRAMEBUFFER); bound = name; }
static void glDeleteFramebuffers(int n, const GLuint *name) { assert(n == 1 && *name == 1 && !bound); }
static void glDisable(GLenum state) { assert(state == GL_SCISSOR_TEST); scissor = 0; }
static void glColorMask(int r, int g, int b, int a) { assert(r && g && b && a); color_mask = 1; }
static void glDepthMask(int enable) { depth_mask = enable; }
static void glStencilMask(unsigned mask) { stencil_mask = mask == 255; }
static void glClearColor(float r, float g, float b, float a) { assert(r == 0 && g == 0 && b == 0 && a == 0); }
static void glClearDepthf(float d) { assert(d == 1); }
static void glClearStencil(int s) { assert(!s); }
static void glDrawBuffers(int n, const GLenum *p) { assert(n == 1 && *p == GL_NONE); }
static void glReadBuffer(GLenum b) { assert(b == GL_NONE); }
static void glFramebufferRenderbuffer(GLenum target, GLenum attachment, GLenum rbtarget, GLuint rb) {
    assert(target == GL_FRAMEBUFFER && (attachment == GL_DEPTH_ATTACHMENT || attachment == GL_DEPTH_STENCIL_ATTACHMENT));
    assert(rbtarget == GL_RENDERBUFFER && rb); ++depth_attachments;
}
static void glFramebufferTexture2D(GLenum f, GLenum a, GLenum t, GLuint name, GLint level) {
    assert(f == GL_FRAMEBUFFER && a == GL_COLOR_ATTACHMENT0 && t >= GL_TEXTURE_CUBE_MAP_POSITIVE_X && t < GL_TEXTURE_CUBE_MAP_POSITIVE_X + 6);
    assert(name && level >= 0 && level < 3); ++color_attachments;
}
static void glClear(unsigned bits) {
    assert(bound && !scissor && color_mask && depth_mask && stencil_mask);
    assert(bits == GL_COLOR_BUFFER_BIT || bits == (GL_DEPTH_BUFFER_BIT | GL_STENCIL_BUFFER_BIT)); ++clear_count;
}
static void glFinish(void) { ++finish_count; }
/* INITIALIZE */
int main(void) {
    s2r_image image = {1, 0, 0}; gl_tex tex = {0, 0, 2, GL_TEXTURE_CUBE_MAP, 3};
    tilesafe_initialize(&image, &tex); assert(!clear_count && !finish_count);
    s2r_tilesafe = 1; tilesafe_initialize(&image, &tex);
    assert(clear_count == 18 && color_attachments == 18 && finish_count == 2 && G.cur_fbo == (GLuint)-1 && !G.raster_valid);
    image.render_target = 0; image.depth_stencil = image.has_stencil = tex.depth = 1; tex.rb = 4;
    tilesafe_initialize(&image, &tex); assert(clear_count == 19 && depth_attachments == 1 && finish_count == 4);
    image.depth_stencil = 0; tilesafe_initialize(&image, &tex); assert(clear_count == 19);
    gl_fbo_key key = {0}; key.color[0] = 50;
    G.cur_fbo = 7; G.fbo_count = 1; G.fbos[0].fbo = 7; G.fbos[0].key = key;
    tilesafe_target(&key); assert(finish_count == 4); /* repeated draw, same pass */
    key.color[0] = 51; tilesafe_target(&key); assert(finish_count == 5); /* cache miss */
    G.fbos[0].key.color[0] = 52; tilesafe_target(&key); assert(finish_count == 6); /* same GLuint, different attachments */
    s2r_tilesafe = 0; tilesafe_target(&key); assert(finish_count == 6);
    puts("PASS production GLES diagnostic initialization and pass boundaries: scissor/masks reset; cube/mip/depth initialized; ordinary textures preserved; cache miss and reused FBO name synchronize before lookup, repeated draw does not");
    return 0;
}
'''
start = gles.index('typedef struct gl_fbo_key {')
gl_key = gles[start:gles.index('} gl_fbo_key;', start) + len('} gl_fbo_key;')]
init_body = function(gles, 'static void tilesafe_initialize(')
boundary_body = function(gles, 'static void tilesafe_target(')
gl_fixture = gl_fixture.replace('/* FRAMEBUFFER KEY */', gl_key)
compile_probe('tile-safety-gles', gl_fixture.replace('/* INITIALIZE */', init_body + boundary_body), {})
if '--negative-controls' in sys.argv:
    bad_boundary = boundary_body.replace('    glFinish();', '    (void)key;')
    assert bad_boundary != boundary_body
    try:
        compile_probe('tile-safety-gles', gl_fixture.replace('/* INITIALIZE */', init_body + bad_boundary), {})
    except AssertionError as error:
        assert 'Assertion failed:' in str(error), str(error)
        print('PASS negative control rejects missing GLES pass-boundary synchronization')
    else:
        raise AssertionError('Fixture accepted missing GLES pass-boundary synchronization')
    compile_probe('tile-safety-gles', gl_fixture.replace('/* INITIALIZE */', init_body + boundary_body), {})
