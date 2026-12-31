"""Exercise production index-buffer creation against the bundled PanVK scan gate.

No device or Vulkan runtime required. Defaults to checking the current tree;
--root selects a temporary tree with build/crash-panvk/fix.patch applied.
Uses tools/zig_build.py for memory-limited host compilation.
"""
import argparse
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile

import zig_build

ROOT = Path(__file__).resolve().parents[1]


def function(source, name):
    match = re.search(r'^static [^\n]*\b' + name + r'\([^\n]*\)\n\{', source, re.M)
    if not match:
        raise ValueError('missing production function: ' + name)
    end = source.index('\n}', match.start()) + 2
    return source[match.start():end]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--cc', default='zig cc')
    args = parser.parse_args()
    memory_check = Path(__file__).with_name('check_buffer_memory.py')
    result = subprocess.run([sys.executable, '-B', str(memory_check),
                             '--root', str(args.root), '--cc', args.cc], check=False)
    if result.returncode:
        return result.returncode
    source = (args.root / 'android/render/s2r_vulkan.c').read_text(encoding='utf-8')
    ndk = Path(os.environ.get('ANDROID_NDK',
        str(Path(os.environ['LOCALAPPDATA']) / 'Android/Sdk/ndk/27.2.12479018')))
    headers = ndk / 'toolchains/llvm/prebuilt/windows-x86_64/sysroot/usr/include'
    if not (headers / 'vulkan/vulkan.h').is_file():
        raise SystemExit('Set ANDROID_NDK to an NDK containing Vulkan headers')

    types = []
    for name in ('vk_mem', 'vk_buf_version', 'vk_buf', 'vk_ring'):
        start = source.index('typedef struct ' + name + ' {')
        end = source.index('} ' + name + ';', start) + len('} ' + name + ';')
        types.append(source[start:end])
    bodies = []
    if 'static VkBufferUsageFlags buffer_usage(' in source:
        bodies.append(function(source, 'buffer_usage'))
    bodies += [function(source, name) for name in
               ('ring_create', 'buf_version_new', 'vk_buffer_create')]
    # Keep the actual UP ring initialization, including its flags, under test.
    stream = re.search(r'ring_create\(&V\.stream,[^\n]+?\)', source)
    if not stream:
        raise SystemExit('missing UP stream ring initialization')

    harness = r'''
#define VK_NO_PROTOTYPES 1
#undef NDEBUG
#include <vulkan/vulkan.h>
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
/* TYPES */
enum { S2R_VK_SYSTEM, S2R_VK_TURNIP, S2R_VK_PANVK };
typedef struct { uint32_t size; int index; } s2r_buffer;
typedef struct { int unused; } s2r_device;
static struct { int driver; VkDevice dev; vk_buf *multi; vk_ring stream; } V;
static VkBufferUsageFlags captured_usage;
static unsigned next_handle;
static uint8_t mapped[16];
static VkResult vkCreateBuffer(VkDevice dev, const VkBufferCreateInfo *ci,
                              const VkAllocationCallbacks *a, VkBuffer *out) {
    (void)dev; (void)a;
    captured_usage = ci->usage;
    *out = (VkBuffer)(uintptr_t)++next_handle;
    return VK_SUCCESS;
}
static void vkDestroyBuffer(VkDevice dev, VkBuffer b, const VkAllocationCallbacks *a) {
    (void)dev; (void)b; (void)a;
}
static void vkGetBufferMemoryRequirements(VkDevice dev, VkBuffer b, VkMemoryRequirements *r) {
    (void)dev; (void)b; memset(r, 0, sizeof *r); r->size = 4096; r->alignment = 4;
}
static int mem_alloc(const VkMemoryRequirements *r, VkMemoryPropertyFlags f, int linear, vk_mem *out) {
    (void)r; (void)f; (void)linear; memset(out, 0, sizeof *out); out->map = mapped; return 1;
}
static VkResult vkBindBufferMemory(VkDevice dev, VkBuffer b, VkDeviceMemory m, VkDeviceSize off) {
    (void)dev; (void)b; (void)m; (void)off; return VK_SUCCESS;
}
static VkResult check(VkResult r, const char *what) {
    (void)what; assert(r == VK_SUCCESS); return r;
}
#define VK_OK(call) check((call), #call)
#define unusable(what) abort()
/* PRODUCTION */
/* Equivalent to the bundled driver's CmdBindIndexBuffer2/cpu_index_range
 * eligibility checks on a v7 kbase device. Do not dereference the deliberately
 * unmapped report address: fail with a useful diagnostic before that read. */
static int cpu_scan(VkBufferUsageFlags usage, uint64_t size, unsigned first,
                    unsigned count, unsigned index_size) {
    const VkBufferUsageFlags gpu_writes = VK_BUFFER_USAGE_TRANSFER_DST_BIT |
        VK_BUFFER_USAGE_STORAGE_TEXEL_BUFFER_BIT | VK_BUFFER_USAGE_STORAGE_BUFFER_BIT |
        VK_BUFFER_USAGE_TRANSFORM_FEEDBACK_BUFFER_BIT_EXT |
        VK_BUFFER_USAGE_TRANSFORM_FEEDBACK_COUNTER_BUFFER_BIT_EXT |
        VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT;
    return !(usage & gpu_writes) && ((uint64_t)first + count) * index_size <= size;
}
static int verify(VkBufferUsageFlags original, const char *path) {
    VkBufferUsageFlags expected = original;
    if (V.driver == S2R_VK_PANVK && (original & VK_BUFFER_USAGE_INDEX_BUFFER_BIT))
        expected |= VK_BUFFER_USAGE_TRANSFER_DST_BIT;
    if (captured_usage != expected) {
        fprintf(stderr, "FAIL %s driver=%d: usage=0x%x expected=0x%x\n",
                path, V.driver, captured_usage, expected);
        return 0;
    }
    if (V.driver == S2R_VK_PANVK && (original & VK_BUFFER_USAGE_INDEX_BUFFER_BIT)) {
        for (unsigned sz=1; sz<=4; sz*=2) {
            if (cpu_scan(captured_usage, 4096, 236, 6, sz)) {
                fprintf(stderr, "FAIL %s: driver would CPU-read an unmapped GPU address\n", path);
                return 0;
            }
        }
    }
    return 1;
}
int main(void) {
    int ok = 1;
    /* Confirm the negative control matches the fault class at 0x6000001d8. */
    assert(UINT64_C(0x600000000) + 236 * 2 == UINT64_C(0x6000001d8));
    assert(cpu_scan(VK_BUFFER_USAGE_INDEX_BUFFER_BIT, 4096, 236, 6, 2));
    for (V.driver=0; V.driver<=2; ++V.driver) {
        for (int index=0; index<=1; ++index) {
            s2r_buffer hb = {4096, index};
            vk_buf *b = vk_buffer_create(NULL, &hb);
            assert(b);
            VkBufferUsageFlags original = index ? VK_BUFFER_USAGE_INDEX_BUFFER_BIT : VK_BUFFER_USAGE_VERTEX_BUFFER_BIT;
            ok &= verify(original, "D3D buffer");
            while (b->count < 16) {
                assert(buf_version_new(b) >= 0);
                ok &= verify(original, "renamed buffer");
            }
            assert(buf_version_new(b) == -1);
            V.multi = NULL; free(b);
        }
        assert(/* STREAM */);
        ok &= verify(VK_BUFFER_USAGE_VERTEX_BUFFER_BIT | VK_BUFFER_USAGE_INDEX_BUFFER_BIT, "UP stream");
        vk_ring r;
        assert(ring_create(&r, 8192, 1024, VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT, 0));
        ok &= verify(VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT, "uniform ring");
        assert(ring_create(&r, 8192, 1024, VK_BUFFER_USAGE_TRANSFER_SRC_BIT, 0));
        ok &= verify(VK_BUFFER_USAGE_TRANSFER_SRC_BIT, "staging ring");
    }
    if (!ok) return 1;
    puts("PASS: PanVK CPU scan disabled for D3D index buffers, all 16 versions and UP stream; other drivers/uses unchanged");
    return 0;
}
'''
    harness = harness.replace('/* TYPES */', '\n'.join(types))
    harness = harness.replace('/* PRODUCTION */', '\n'.join(bodies))
    harness = harness.replace('/* STREAM */', stream.group())
    with tempfile.TemporaryDirectory(prefix='sims2-panvk-check-') as name:
        scratch = Path(name)
        fixture = scratch / 'check.c'
        fixture.write_text(harness, encoding='utf-8')
        exe = scratch / ('check.exe' if os.name == 'nt' else 'check')
        # -idirafter keeps host libc headers ahead of the NDK's Android libc.
        zig_build.run([*shlex.split(args.cc), '-std=c11', '-O1', '-Wall', '-Wextra',
                       '-Werror', '-Wno-missing-field-initializers', '-idirafter', str(headers),
                       str(fixture), '-o', str(exe)], check=True)
        return subprocess.run([str(exe)], check=False).returncode


if __name__ == '__main__':
    raise SystemExit(main())
