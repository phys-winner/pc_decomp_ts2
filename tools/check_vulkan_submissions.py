"""Host fixtures for data handed to the native renderers and Vulkan submissions."""
from pathlib import Path

from audio_probe import compile_probe
from build_android import NDK


root = Path(__file__).resolve().parents[1]
vk = (root / 'android/render/s2r_vulkan.c').read_text(encoding='utf-8')
dev = (root / 'android/host/d3d9_device.c').read_text(encoding='utf-8')
header = (root / 'android/host/d3d9_internal.h').read_text(encoding='utf-8')
draw = (root / 'android/render/s2r_draw.c').read_text(encoding='utf-8')
queue = (root / 'android/host/d3d9_thread.c').read_text(encoding='utf-8')
resources = (root / 'android/host/d3d9_resource.c').read_text(encoding='utf-8')


def cut(source, begin, end):
    a = source.index(begin)
    return source[a:source.index(end, a)]


def function(source, begin):
    return cut(source, begin, '\n}') + '\n}\n'


read = function(vk, 'static int vk_image_read(')
assert read.index('vkCmdCopyImageToBuffer(') < read.index('VK_ACCESS_HOST_READ_BIT') < read.index(
    'VK_PIPELINE_STAGE_HOST_BIT') < read.index('flush_wait()') < read.index('memcpy(')
assert 'transition(main_cb(), t->color, k.cfinal)' in vk
assert 'transition(main_cb(), t->depth, k.dfinal)' in vk
assert 'if (!data) return;' in function(vk, 'static void pipeline_cache_save(')
assert 'if (pdata && fread(' in vk

fixture = r'''
#define VK_NO_PROTOTYPES
#include "vulkan_core.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <setjmp.h>

typedef struct { uint32_t size, format; void *shadow; } d3d_buffer;
typedef struct { uint16_t stream, offset; uint8_t type, method, usage, usage_index; } d3d_vertex_element;
typedef struct { int count; d3d_vertex_element elements[2]; } d3d_decl;
typedef struct {
    void *indices, *streams[16], *decl, *vs, *ps;
    uint32_t stream_freq[16], stream_stride[16], stream_offset[16];
} d3d_state;
#define GPTR(x) (x)
#define GVA(x) (x)
#define void_vm_readable(p, n) ((p) && (n) <= 64)
static int scan, logged, committed;
#define draw_scan_enabled() scan
#define void_log(...) (++logged)
''' + function(header, 'static inline uint32_t d3d_instance_divisor(') + function(header, 'static inline uint32_t d3d_fit_primitives(') + \
    function(dev, 'static uint32_t vertex_count_for(') + cut(dev, '/* A draw for the render thread:', 'static void run_draw(') + \
    function(dev, 'static void draw_scan(') + function(dev, 'static int draw_bounds(') + r'''
typedef struct { d3d_state st; int rt[1],backbuffer; } d3d_device;
static struct { int content; } scene_start;
static union { draw_args a; uint8_t bytes[512]; } command;
#define d3d_buffer_flush(b) ((void)0)
#define d3d_rt_sync_state(d) ((void)0)
#define d3d_rt_begin(fn,size) (assert((size)<=sizeof command),command.bytes)
#define d3d_rt_commit() (++committed)
#define s2_font_batch() 0
#define s2_ui_drawing() 0
static int scaled;
#define s2_ui_scaled_draw() scaled
#define s2_ui_factor() 1
#define legacy_canvas_batch(d) 0
#define scene_start_picture(d,t) 0
#define ui_filter_candidate(d) 0
#define ui_indexed_rect(d,b,s,l,r) ((void)(l))
#define ui_quad_rect(...) ((void)0)
#define s2_touch_camera_projection(p) ((void)0)
''' + function(dev, 'static void record_draw(') + r'''
#define s2r_input_element(d,v,loc) (&((d3d_decl *)st->decl)->elements[loc])
#define s2r_draw_skip(...) ((void)0)
static unsigned sent;
static void arrays(d3d_state *st, uint32_t start, uint32_t vertex_count, uint32_t mask) {
    struct shader { unsigned input_mask; } vs = {mask};
    struct { struct shader *vs; unsigned count,instances; } draw = {&vs, vertex_count,0};
    unsigned prims = vertex_count / 3, type = 4;
    int indexed = 0, up_vertices = 0;
''' + cut(draw, '    if (!indexed && !up_vertices) {', '    const uint32_t *rs = st->rs;') + r'''
    assert(prims * 3 == draw.count);
    sent = draw.count;
}
static void draws(void) {
    uint16_t ix[] = {99, 2, 4, 3};
    uint32_t wide[] = {0, 1, 2};
    uint8_t up[64] = {0};
    d3d_buffer index = {sizeof ix, 101, ix}, stream = {36}, stale = {4};
    d3d_decl decl = {2, {{0, 4, 1}, {1, 0, 1}}};
    d3d_device dev = {0};
    d3d_state *st = &dev.st;
    st->indices = &index; st->streams[0] = &stream; st->stream_stride[0] = 12; st->decl = &decl;
    st->streams[1] = &stale; st->stream_stride[1] = 8;
    assert(!vertex_count_for(4, UINT32_MAX) && vertex_count_for(4, 2) == 6);
    for (unsigned type=1; type<=6; ++type) for (unsigned n=1;n<32;++n) {
        unsigned fit=d3d_fit_primitives(type,n);
        assert((!fit || vertex_count_for(type,fit)<=n) && vertex_count_for(type,fit+1)>n);
    }
#define DRAW(n,base,first) record_draw(&dev,4,0,n,n/3,1,(uint32_t)(base),first,0,3,NULL,0,NULL,0)
    index.shadow = (void *)(uintptr_t)1; /* any normal scan faults */
    DRAW(3,-2,1); assert(committed==1 && !logged);
    arrays(st,0,3,1); assert(sent==3); /* stale unused stream */
    index.shadow = ix; scan = 1;
    DRAW(3,-2,1); assert(committed==2 && logged==1);
    stream.size = 35; decl.count = 1;
    arrays(st,0,3,1); assert(sent==3);
    DRAW(3,-2,1); assert(committed==3 && logged==2); /* missing final byte */
    stream.size=36;
    DRAW(3,0,0); assert(committed==4 && logged==3); /* one bad index */
    DRAW(6,-2,1); assert(committed==5 && command.a.vertex_count==3 && command.a.prim_count==1);
    DRAW(3,0,UINT32_MAX); assert(committed==5);
    arrays(st,0,6,1); assert(sent==3);
    index.shadow=wide; index.size=sizeof wide; index.format=102; wide[2]=UINT32_MAX;
    DRAW(3,0,0); assert(committed==6);
    record_draw(&dev,4,0,3,1,1,0,0,0,3,up,8,wide,1);
    assert(committed==7 && command.a.up_vertex_bytes==24 && command.a.up_index_bytes==12);
    record_draw(&dev,4,0,3,1,0,0,0,0,0,up,8,NULL,0);
    assert(committed==8 && command.a.up_vertex_bytes==24); /* declaration wider than stride */
    record_draw(&dev,4,0,3,1,1,0,0,1,UINT32_MAX,up,8,wide,1);
    record_draw(&dev,4,0,3,1,1,0,0,0,3,up,32,wide,1);
    record_draw(&dev,4,0,3,1,1,0,0,0,3,up,8,NULL,1);
    record_draw(&dev,4,0,UINT32_MAX,1,1,0,0,0,3,up,8,wide,1);
    assert(committed==8);
    logged=0; wide[2]=2; decl.count=2; stale.size=16;
    st->stream_freq[0]=0x40000004; st->stream_freq[1]=0x80000002;
    DRAW(3,0,0); assert(committed==9 && !logged);
    st->stream_freq[1]=0x80000001;
    DRAW(3,0,0); assert(committed==10 && logged==1);
}
''' + function(vk, 'static void scale_plane(') + r'''
static void depth(void) {
    uint32_t z[4]={1,2,3,4}, out[16];
    uint8_t stencil[4]={1,2,3,4}, s[16];
    scale_plane((uint8_t *)out,4,4,(uint8_t *)z,2,2,4);
    scale_plane(s,4,4,stencil,2,2,1);
    for (unsigned i=0;i<16;++i) assert(s[i]==z[(i/8)*2+i%4/2] && out[i]==s[i]);
    scale_plane(stencil,2,2,s,4,4,1);
    for (unsigned i=0;i<4;++i) assert(stencil[i]==z[i]);
}
''' + ''.join(cut(vk, 'typedef struct '+t+' {', '} '+t+';') + '} '+t+';\n'
              for t in ('vk_mem', 'vk_buf_version', 'vk_buf', 'vk_ring')) + r'''
static struct { uint32_t serial, completed; vk_ring uniforms, stream, staging; VkFormatFeatureFlags optimal[2]; VkDeviceSize cur_vb_off[16], cur_vb_size[16]; } V;
static uint64_t ring_bytes[3];
static void wait_serial(uint32_t s) {
    if (s > V.completed) V.completed = s;
    if (s == V.serial) ++V.serial;
}
#define unusable(what) abort()
#define LOGVK(...) ((void)0)
#define S2R_WRITE_DISCARD 1
#define S2R_WRITE_PLAIN 2
typedef struct { void *backend; uint8_t *mirror; } s2r_buffer;
typedef void s2r_device;
static int buf_free_version(vk_buf *b) { (void)b; return 1; }
#define malloc(size) NULL
''' + function(vk, 'static void vk_buffer_write(') + function(vk, 'static uint32_t ring_alloc(') + r'''
static void lifetime(void) {
    uint8_t data[] = "abcdef";
    vk_buf buf = {0};
    s2r_buffer hb = {&buf, NULL};
    buf.size = 6; buf.v[0].mem.map = data; buf.v[0].used = 3;
    V.serial = 4;
    vk_buffer_write(NULL, &hb, 2, 2, "XY", S2R_WRITE_PLAIN);
    assert(V.completed == 3 && !buf.cur && !memcmp(data,"abXYef",6));
    struct inputs { int vs, ps, up_vertices, up_indices; } in = {1,1,1,1}, *draw = &in;
    V.uniforms.chunk = 64; V.uniforms.chunks = 2; V.uniforms.mem.map = data;
    V.stream = V.uniforms;
    uint32_t allocation_serial = V.serial, offs[4] = {0};
    offs[0] = ring_alloc(&V.uniforms, 32, 16);
    offs[1] = ring_alloc(&V.uniforms, 16, 16);
    offs[3] = ring_alloc(&V.uniforms, 16, 16);
    VkBuffer up_buffer = V.stream.buf;
    uint32_t up_vb = ring_alloc(&V.stream, 48, 16);
    V.stream.chunk_serial[1] = V.serial;
    uint32_t up_ib = ring_alloc(&V.stream, 32, 4);
''' + cut(vk, '    if (allocation_serial != V.serial)', '    /* ---- pipeline key') + r'''
    assert(V.serial == 5 && V.uniforms.chunk_serial[0] == 5);
    assert(V.stream.chunk_serial[0] == 5 && V.stream.chunk_serial[1] == 5);
    ring_alloc(&V.stream, 48, 16);
    assert(V.completed == 5);
}
typedef struct { VkBuffer buffer; vk_mem mem; } vk_deferred;
static vk_deferred release_record;
static uint8_t large[128];
static int ring_create(vk_ring *r, uint32_t size, uint32_t chunk, unsigned usage, unsigned slack) {
    assert(size==76 && chunk==size && !slack);
    assert(usage==(VK_BUFFER_USAGE_VERTEX_BUFFER_BIT|VK_BUFFER_USAGE_INDEX_BUFFER_BIT));
    r->buf=(VkBuffer)(uintptr_t)23; r->mem.map=large; return 1;
}
#define defer_new() (&release_record)
typedef struct {
    const void *up_vertices,*up_indices;
    uint32_t up_vertex_bytes, up_index_bytes, count, start, indexed, instances, min_index, num_vertices;
    int32_t base_vertex;
} s2r_draw;
''' + function(vk, 'static uint64_t draw_vertex_end(') + r'''
static void oversized(void) {
    uint8_t vertices[65]={1}, indices[8]={2};
    s2r_draw packet = {vertices,indices,65,8}, *draw=&packet;
''' + cut(vk, '    uint32_t up_vb = 0, up_ib = 0;', '    /* Crossing a chunk boundary') + r'''
    assert(up_vb==0 && up_ib==68 && up_buffer==release_record.buffer && release_record.mem.map==large);
    assert(!memcmp(large,vertices,65) && !memcmp(large+68,indices,8));
    draw->up_vertices=NULL; draw->indexed=1; draw->min_index=5; draw->num_vertices=3; draw->base_vertex=-4;
    assert(draw_vertex_end(draw)==4);
}
static unsigned first_bit(unsigned m) { unsigned i=0; while (!(m & (1u<<i))) ++i; return i; }
static unsigned issued;
static void check_instance(unsigned batch) {
    assert(batch==1 && V.cur_vb_off[1]==12*(issued/2) && V.cur_vb_off[2]==4*(issued/3));
    ++issued;
}
#define vkCmdBindVertexBuffers(...) ((void)0)
#define vkCmdDrawIndexed(cb,count,batch,start,base,first) ((void)(base),check_instance(batch))
#define vkCmdDraw(...) abort()
static void divisors(void) {
    s2r_draw packet = {0}, *draw=&packet;
    d3d_state state = {0}, *st=&state;
    d3d_buffer left={36},right={8};
    struct { unsigned instanced,stride[16]; } k={6,{0,12,4}};
    VkDeviceSize vb_offsets[16]={0};
    st->stream_freq[1]=0x80000002; st->stream_freq[2]=0x80000003;
    st->streams[1]=&left; st->streams[2]=&right;
    draw->indexed=1; draw->instances=6;
''' + cut(vk, '    uint32_t instances = draw->instances ?', '    if (V.pass.color) ++V.pass.color->write_serial;').replace('__builtin_ctz', 'first_bit') + r'''
    assert(issued==6);
}
static void descriptors(void) {
    enum { UBO_CONST=5120, UBO_FF=128, UBO_PORT=256 };
    VkDescriptorSet set = VK_NULL_HANDLE;
    VkSampler samplers[24] = {0};
    struct view { VkImageView view; } texture = {0}, *views[24];
    for (unsigned i=0;i<24;i++) views[i] = &texture;
''' + cut(vk, '        VkDescriptorBufferInfo bufs[4]', '        vkUpdateDescriptorSets(') + r'''
    assert(n == 24);
    for (unsigned i = 0; i < n; ++i) {
        assert(w[i].dstBinding == i && w[i].descriptorCount == 1);
        if (i < 4) assert(w[i].pBufferInfo == &bufs[i]);
        else assert(w[i].pImageInfo == &imgs[i]);
    }
}
''' + cut(vk, 'typedef struct vk_tex {', '} vk_tex;') + r'''} vk_tex;
enum { S2R_TEX_3D = 2 };
typedef struct { vk_tex *backend; unsigned gpu; } s2r_image;
static unsigned blits, barriers;
#define cb_for(t) VK_NULL_HANDLE
#define transition(cb,t,to) ((t)->layout = (to))
static void check_barrier(unsigned src, unsigned dst, unsigned n, const VkImageMemoryBarrier *b) {
    assert(src == VK_PIPELINE_STAGE_TRANSFER_BIT);
    for (unsigned i=0; i<n; ++i) assert(b[i].subresourceRange.layerCount == 6);
    if (n == 1) {
        assert(dst == VK_PIPELINE_STAGE_TRANSFER_BIT);
        assert(b->oldLayout == VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL && b->newLayout == VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL);
        assert(b->subresourceRange.baseMipLevel == blits && b->subresourceRange.levelCount == 1);
        assert(b->srcAccessMask == VK_ACCESS_TRANSFER_WRITE_BIT && b->dstAccessMask == VK_ACCESS_TRANSFER_READ_BIT);
    } else {
        assert(n == 2 && dst == (VK_PIPELINE_STAGE_VERTEX_SHADER_BIT | VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT));
        assert(b[0].subresourceRange.levelCount == 3 && b[1].subresourceRange.baseMipLevel == 3);
        assert(b[0].oldLayout == VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL && b[1].oldLayout == VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
        assert(b[0].newLayout == VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL && b[1].newLayout == b[0].newLayout);
    }
    ++barriers;
}
static void check_blit(const VkImageBlit *b, VkFilter filter) {
    assert(filter == VK_FILTER_NEAREST && barriers == blits + 1);
    assert(b->srcSubresource.mipLevel == blits && b->dstSubresource.mipLevel == blits + 1);
    assert(b->srcSubresource.layerCount == 6 && b->dstSubresource.layerCount == 6);
    assert(b->dstOffsets[1].x == (4 >> blits) && b->dstOffsets[1].y == (4 >> blits));
    ++blits;
}
#define vkCmdPipelineBarrier(cb,src,dst,flags,nm,m,nb,b,n,i) ((void)(cb),check_barrier(src,dst,n,i))
#define vkCmdBlitImage(cb,s,sl,d,dl,n,b,f) check_blit(b,f)
''' + function(vk, 'static void vk_image_mips(') + r'''
static void mips(void) {
    vk_tex t = {0};
    s2r_image img = {&t, 1};
    t.image = (VkImage)(uintptr_t)1; t.layers = 6; t.levels = 4; t.width = t.height = 9;
    V.optimal[1] = VK_FORMAT_FEATURE_BLIT_SRC_BIT;
    vk_image_mips(NULL,&img);
    assert(t.base_only && !barriers && !blits);
    V.optimal[1] |= VK_FORMAT_FEATURE_BLIT_DST_BIT;
    vk_image_mips(NULL,&img);
    assert(!t.base_only && barriers == 4 && blits == 3 && t.layout == VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL);
}
static jmp_buf failed;
#define void_fatal(...) longjmp(failed,1)
#define BIG_BYTES 16
#undef malloc
static int drains, tries, recover;
#define d3d_rt_finish() (++drains)
#define malloc(n) (++tries==2 && recover ? (void *)&size : NULL)
static void queue_oom(int retry) {
    drains=tries=0; recover=retry;
    uint32_t size = 1024;
    void *open_big;
    if (setjmp(failed)) { assert(!retry && drains==1 && tries==2); return; }
''' + cut(queue, '    if (size > BIG_BYTES) {', '        if (void_mem_diag_enabled && open_big)') + r'''
    }
    assert(retry && open_big && drains==1 && tries==2);
}
#define SKIP_UPLOAD(reason) return 0
static int region(uint32_t x, uint32_t y, uint32_t w, uint32_t h, uint32_t lw, uint32_t lh, int block) {
    struct fmt { int block_bytes; } fmt = {block};
    struct texture { struct fmt *fmt; } tex = {&fmt}, *t = &tex;
    int data = 1;
''' + cut(resources, '    if (!data || x >= lw', '    uint32_t row =').replace('return;', 'return 0;') + r'''
    return 1;
}
int main(void) {
    draws(); lifetime(); oversized(); divisors(); descriptors(); queue_oom(0); queue_oom(1); mips(); depth();
    assert(region(4,4,2,3,6,7,1) && !region(2,4,4,3,6,7,1));
    assert(!region(0,0,2,4,6,7,1) && !region(UINT32_MAX,0,2,4,6,7,0));
    puts("PASS draw and block bounds, queue and mirror OOM, ring flush lifetime, descriptor writes, cube mip barriers");
    return 0;
}
'''

include = NDK / 'toolchains/llvm/prebuilt/windows-x86_64/sysroot/usr/include'
headers = {p.name: p.read_text(encoding='utf-8') for p in (include / 'vulkan').glob('*.h')}
headers.update({'vk_video/' + p.name: p.read_text(encoding='utf-8') for p in (include / 'vk_video').glob('*.h')})
(root / 'build/tests/vulkan-submissions/vk_video').mkdir(parents=True, exist_ok=True)
compile_probe('vulkan-submissions', fixture, headers, extra_flags=('/wd4204',))
