"""The Vulkan renderer's fixed numbers stay within what Vulkan guarantees on every device.

The renderer's own vertex-input code runs for many stream layouts: each binding number stays below 16.

Vulkan guarantees 16 vertex bindings (maxVertexInputBindings), numbers 0-15. The constant input once had
number 16: the Mali-G51 driver (Android 10, limit 16) wrote past an array on its stack and aborted the
game at the first fixed-function draw. The descriptor layout, uniform blocks, push constants, varyings,
colour attachments, sampler LOD bias and the caps the game sees are compared with the minimums of the
Vulkan specification's "Required Limits" table. --source FILE checks another s2r_vulkan.c (positive control)."""
import argparse
from pathlib import Path
import re
import struct
from audio_probe import compile_probe
from build_android import NDK

root = Path(__file__).resolve().parents[1]
args = argparse.ArgumentParser(description=__doc__)
args.add_argument('--source', type=Path, default=root / 'android/render/s2r_vulkan.c')
source = args.parse_args().source.read_text(encoding='utf-8')


def cut_text(text, begin, end):
    assert text.count(begin) == 1, (text.count(begin), begin)
    first = text.index(begin)
    return text[first:text.index(end, first)]


def cut(begin, end):
    return cut_text(source, begin, end)


key = cut('typedef struct vk_pipe_key {', 'typedef struct vk_pipe {')
draw = cut('    VkBuffer vbs[', '    VkPipeline pipe = pipeline_get(&k, vs, ps);')
fill = cut('    VkVertexInputBindingDescription binds[', '    VkPipelineInputAssemblyStateCreateInfo ia =')
bind = re.search(r'    for \(uint32_t b = 0; b < \d+; \+\+b\) \{\n        if \(!\(k\.bindings & .*?\n    \}\n', source, re.S).group()
state = re.search(r'    VkBuffer cur_vb\[\d+\];[^\n]*\n', source).group()
layout_code = cut('    VkDescriptorSetLayoutBinding binds[24];', '    VkDescriptorSetLayoutCreateInfo dci =')
bias_code = cut('    float bias;\n    memcpy(&bias, &ss[8], 4);', '    int32_t bias_q =')
ubo = cut('enum { UBO_CONST', '};') + '};'
internal = (root / 'android/render/s2r_internal.h').read_text(encoding='utf-8')
blocks = '\n'.join(re.search(r'typedef struct %s \{.*?\} %s;' % (n, n), internal, re.S).group() for n in ('s2r_ff_uniforms', 's2r_port_block'))
translate = (root / 'android/render/s2r_translate.c').read_text(encoding='utf-8')
varying = re.search(r'static int varying_location\(.*?\n\}\n', translate, re.S).group()
pushes = [int(n) for n in re.findall(r'VkPushConstantRange \w+ = \{[^}]*?, 0, (\d+) \};', source)]
assert len(pushes) == source.count('VkPushConstantRange '), 'a push constant range this check cannot read'
assert max(pushes) <= 128, ('maxPushConstantsSize is guaranteed for 128 bytes', pushes)
targets = [int(n) for n in re.findall(r'VkPipelineColorBlendAttachmentState cb\[(\d+)\]', source)]
assert targets and max(targets) <= 4, ('maxColorAttachments is guaranteed for 4', targets)
assert 'want.independentBlend = have.independentBlend;' in source and 'V.have.independentBlend ? k->xwmask' in source, \
    'write masks that differ between render targets need the independentBlend feature'
# what the game is told (D3DCAPS9): its vertex layouts and indices then fit maxVertexInputBindings (16),
# maxVertexInputBindingStride (2048), maxVertexInputAttributeOffset (2047), maxDrawIndexedIndexValue (2^24-1)
device = (root / 'android/host/d3d9_device.c').read_text(encoding='utf-8')
caps = bytes.fromhex(''.join(re.findall(r'"([0-9A-F]+)"', cut_text(device, 'pc_caps_hex[] =', ';'))))
index, streams, stride = struct.unpack_from('<III', caps, 184)
assert index <= 0xffffff and streams <= 16 and stride <= 2047, (index, streams, stride)

vertex_format = cut('static VkFormat vertex_format(', 'static VkBlendFactor blend_factor(')

harness = r'''
#define VK_NO_PROTOTYPES
#include "vulkan_core.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef struct { uint16_t stream, offset; uint8_t type; } d3d_vertex_element;
typedef struct { int unused; } d3d_buffer;
typedef struct { void *backend; } s2r_buffer;
typedef struct { struct { VkBuffer buf; uint32_t used; } v[1]; int cur; uint32_t size; } vk_buf;
typedef struct { uint32_t inputs; } vk_module;
typedef struct { d3d_buffer *streams[16]; uint32_t stream_freq[16], stream_stride[16], stream_offset[16]; } d3d_state;
typedef struct { const void *vs; const void *up_vertices; uint32_t up_stride, up_vertex_bytes, instances; } draw_info;
KEY
BLOCKS
UBO
VARYING
static struct { VkPhysicalDeviceProperties props; uint32_t serial, vtype_float; VkBuffer default_vb; struct { VkBuffer buf; } stream; STATE } V;
static PFN_vkCmdBindVertexBuffers2EXT vk_bind_vertex_buffers2;
static d3d_vertex_element layout[16];
static uint32_t present, bound;
static VkBuffer bound_buffer[64];
static void fail(const char *what, uint32_t n) { printf("FAIL %s: binding %u, a driver need only allow 0-15\n", what, n); exit(1); }
static const d3d_vertex_element *s2r_input_element(void *d, const void *vs, uint32_t loc) { return present & (1u << loc) ? &layout[loc] : NULL; }
static d3d_buffer *s2r_unused;
static s2r_buffer *s2r_buffer_of(d3d_buffer *b) { return (s2r_buffer *)b; }
static uint64_t draw_vertex_end(d3d_state *st, draw_info *draw) { return 100; }
static void vkCmdBindVertexBuffers(VkCommandBuffer cb, uint32_t first, uint32_t n, const VkBuffer *b, const VkDeviceSize *o)
{ if (first >= 16) fail("vkCmdBindVertexBuffers", first); bound |= 1u << first; bound_buffer[first] = *b; }
VERTEX_FORMAT
static void one_draw(uint32_t inputs, d3d_state *st, draw_info *draw)
{
    vk_module module = { inputs }, *vs = &module; void *d = NULL; VkCommandBuffer cb = NULL;
    vk_pipe_key k; memset(&k, 0, sizeof k);
    VkBuffer up_buffer = V.stream.buf;
    uint32_t up_vb = 0; uint64_t vertex_end = 0;
DRAW
    const vk_pipe_key *key = &k;
    {
        const vk_pipe_key *k = key;
FILL
        uint32_t described = 0;
        for (uint32_t i = 0; i < vi.vertexBindingDescriptionCount; ++i) {
            if (binds[i].binding >= 16) fail("vertex binding description", binds[i].binding);
            described |= 1u << binds[i].binding;
        }
        for (uint32_t i = 0; i < vi.vertexAttributeDescriptionCount; ++i) {
            uint32_t loc = attrs[i].location, b = attrs[i].binding;
            if (b >= 16) fail("vertex attribute", b);
            if (!(described & (1u << b))) fail("attribute without a description", b);
            int stream = (present & (1u << loc)) != 0;
            if (stream && b != layout[loc].stream) fail("stream moved", b);
            if (!stream && (vbs[b] != V.default_vb || attrs[i].format != VK_FORMAT_R32G32B32A32_SFLOAT)) fail("constant input reads a stream", b);
            if (stream && vbs[b] == V.default_vb) fail("stream reads the constant", b);
            for (uint32_t j = 0; j < vi.vertexBindingDescriptionCount; ++j)
                if (!stream && binds[j].binding == b && (binds[j].stride || binds[j].inputRate)) fail("constant input is stepped", b);
        }
    }
    bound = 0; memset(V.cur_vb, 0, sizeof V.cur_vb);
BIND
    if (bound != k.bindings) fail("binding not bound", k.bindings ^ bound);
}
static void at_most(const char *what, uint32_t value, uint32_t guaranteed)
{ if (value > guaranteed) { printf("FAIL %s: %u, guaranteed %u\n", what, value, guaranteed); exit(1); } }
static float lod_bias(float asked)
{
    uint32_t ss[16] = { 0 }; memcpy(&ss[8], &asked, 4);
BIAS
    return bias;
}
static void fixed_numbers(void)
{
LAYOUT
    uint32_t uniforms = 0, stage_uniforms[2] = { 0 }, stage_samplers[2] = { 0 }, samplers = 0;
    static const VkShaderStageFlags stages[2] = { VK_SHADER_STAGE_VERTEX_BIT, VK_SHADER_STAGE_FRAGMENT_BIT };
    for (uint32_t i = 0; i < 24; ++i) {
        int uniform = binds[i].descriptorType == VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC;
        uniforms += uniform; samplers += !uniform;
        for (int s = 0; s < 2; ++s) if (binds[i].stageFlags & stages[s]) { stage_uniforms[s] += uniform; stage_samplers[s] += !uniform; }
    }
    at_most("maxDescriptorSetUniformBuffersDynamic", uniforms, 8);
    at_most("maxDescriptorSetSamplers", samplers, 96);
    for (int s = 0; s < 2; ++s) {
        at_most("maxPerStageDescriptorUniformBuffers", stage_uniforms[s], 12);
        at_most("maxPerStageDescriptorSamplers and SampledImages", stage_samplers[s], 16);
    }
    at_most("maxUniformBufferRange", UBO_CONST, 16384);
    at_most("maxUniformBufferRange", UBO_FF, 16384);
    at_most("maxUniformBufferRange", UBO_PORT, 16384);
    for (unsigned usage = 0; usage < 14; ++usage) for (unsigned index = 0; index < 16; ++index)
        at_most("maxVertexOutputComponents and maxFragmentInputComponents", 4u * ((uint32_t)varying_location(usage, index) + 1u), 64);
    static const float limits[3] = { 2.0f, 15.0f, 255.0f }, asked[6] = { 0.0f, 1.5f, -1.5f, 7.0f, -7.0f, 15.9f };
    for (int l = 0; l < 3; ++l) for (int a = 0; a < 6; ++a) {
        V.props.limits.maxSamplerLodBias = limits[l];
        float got = lod_bias(asked[a]), size = got < 0 ? -got : got, want = asked[a] < 0 ? -asked[a] : asked[a];
        if (size > limits[l] || (want <= limits[l] && got != asked[a])) {
            printf("FAIL maxSamplerLodBias %g: asked %g, got %g\n", limits[l], asked[a], got); exit(1);
        }
    }
    puts("PASS fixed numbers: descriptors, uniform blocks, varyings, sampler LOD bias within the guaranteed limits");
}
int main(void)
{
    fixed_numbers();
    static vk_buf buffers[16]; static s2r_buffer wraps[16];
    static d3d_state st; static draw_info draw;
    V.default_vb = (VkBuffer)(uintptr_t)0x9999; V.vtype_float = ~0u;
    for (uint32_t s = 0; s < 16; ++s) {
        buffers[s].v[0].buf = (VkBuffer)(uintptr_t)(0x100 + s); buffers[s].size = 1u << 20;
        wraps[s].backend = &buffers[s]; st.streams[s] = (d3d_buffer *)&wraps[s]; st.stream_stride[s] = 32;
    }
    uint32_t cases = 0, seed = 1;
    for (uint32_t run = 0; run < 200000; ++run) {
        #define RANDOM (seed = seed * 1664525u + 1013904223u, seed >> 12)
        uint32_t inputs = run ? RANDOM & 0xffffu : 0xffffu;
        present = run < 2 ? 0x7fffu : RANDOM & 0xffffu;             /* 15 streams and one constant */
        for (uint32_t loc = 0; loc < 16; ++loc) {
            layout[loc].stream = run < 2 ? (uint16_t)(run ? 15 - loc : loc) : (uint16_t)(run & 1 ? RANDOM & 15u : RANDOM & 1u);
            layout[loc].type = 3; layout[loc].offset = 0;
        }
        one_draw(inputs, &st, &draw); ++cases;
    }
    printf("PASS vertex bindings: %u layouts, every binding number below 16, the constant input on a free one\n", cases);
    return 0;
}
'''
for name, text in (('KEY', key), ('STATE', state), ('VERTEX_FORMAT', vertex_format), ('BLOCKS', blocks), ('UBO', ubo), ('VARYING', varying), ('BIAS', bias_code), ('LAYOUT', layout_code), ('DRAW', draw), ('FILL', fill), ('BIND', bind)):
    assert harness.count(name) >= 1, name
    harness = re.sub(r'\b%s\b' % name, lambda m: text, harness, count=1)

include = NDK / 'toolchains/llvm/prebuilt/windows-x86_64/sysroot/usr/include/vulkan'
headers = {p.name: p.read_text(encoding='utf-8') for p in include.glob('*.h')}
headers.update({'vk_video/' + p.name: p.read_text(encoding='utf-8') for p in (include.parent / 'vk_video').glob('*.h')})
(root / 'build/tests/vulkan-limits/vk_video').mkdir(parents=True, exist_ok=True)
# the renderer's lines as they are, in a harness that uses only some of their variables
compile_probe('vulkan-limits', harness, headers, ('/wd4100', '/wd4101', '/wd4189', '/wd4505', '/wd4706', '/wd4456', '/wd4244', '/wd4267', '/wd4057', '/wd4201', '/wd4127', '/wd4305'))
