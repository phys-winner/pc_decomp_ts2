"""Fault-inject production Vulkan allocation and rename paths without a GPU."""
import argparse
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

from check_panvk_crash import function
import zig_build


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    ap.add_argument('--cc', default='zig cc')
    ap.add_argument('--case', choices=('all', 'mapping', 'rename'), default='all')
    args = ap.parse_args()
    source = (args.root / 'android/render/s2r_vulkan.c').read_text(encoding='utf-8')
    types = []
    for name in ('vk_mem', 'vk_block', 'vk_buf_version', 'vk_buf'):
        start = source.index('typedef struct ' + name + ' {')
        end = source.index('} ' + name + ';', start) + len('} ' + name + ';')
        types.append(source[start:end])
    bodies = '\n'.join(function(source, name) for name in
        ('find_type', 'block_free_insert', 'block_take', 'mem_alloc', 'buf_free_version'))
    harness = r'''
#define VK_NO_PROTOTYPES 1
#undef NDEBUG
#include <vulkan/vulkan.h>
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define LOGVK(...) ((void)0)
/* TYPES */
static struct {
    VkDevice dev; VkPhysicalDeviceMemoryProperties memprops;
    vk_block *blocks; int block_count, block_cap; uint64_t gpu_bytes;
    uint32_t completed;
} V;
static unsigned allocated, freed, mapped, selected;
static uint32_t waited;
static VkResult alloc_result, map_result;
static uint8_t bytes[128];
static void check(VkResult r, const char *what) { (void)r; (void)what; }
static VkResult vkAllocateMemory(VkDevice d, const VkMemoryAllocateInfo *a,
        const VkAllocationCallbacks *c, VkDeviceMemory *out) {
    (void)d; (void)c; ++allocated; selected = a->memoryTypeIndex;
    *out = (VkDeviceMemory)(uintptr_t)allocated; return alloc_result;
}
static VkResult vkMapMemory(VkDevice d, VkDeviceMemory m, VkDeviceSize o,
        VkDeviceSize s, VkMemoryMapFlags f, void **out) {
    (void)d; (void)m; (void)o; (void)s; (void)f; ++mapped;
    if (map_result == VK_SUCCESS) *out = bytes;
    return map_result;
}
static void vkFreeMemory(VkDevice d, VkDeviceMemory m, const VkAllocationCallbacks *a) {
    (void)d; (void)m; (void)a; ++freed;
}
static void poll_completed(void) {}
static int buf_version_new(vk_buf *b) { (void)b; return -1; }
static void wait_serial(uint32_t s) { waited = s; V.completed = s; }
/* PRODUCTION */
#define H VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT
#define C VK_MEMORY_PROPERTY_HOST_COHERENT_BIT
#define D VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT
static void reset(void) {
    for (int i=0; i<V.block_count; ++i) {
        free(V.blocks[i].free_off); free(V.blocks[i].free_size);
    }
    free(V.blocks); memset(&V, 0, sizeof V);
    allocated = freed = mapped = selected = 0;
    alloc_result = map_result = VK_SUCCESS;
    V.memprops.memoryTypeCount = 4;
    V.memprops.memoryTypes[0].propertyFlags = D;
    V.memprops.memoryTypes[1].propertyFlags = H; /* must never satisfy H|C */
    V.memprops.memoryTypes[2].propertyFlags = H|C;
    V.memprops.memoryTypes[3].propertyFlags = H|C|D;
}
static void allocation_tests(void) {
    VkMemoryRequirements req = {16, 16, 15}; vk_mem a, b;
    reset(); assert(mem_alloc(&req, H|C|D, 1, &a)); assert(selected == 3 && a.map);
    assert(mem_alloc(&req, H|C|D, 1, &b));
    assert(allocated == 1 && mapped == 1 && b.map == a.map + 16);
    req.memoryTypeBits = 7; /* no combined D|H|C type: drop only D */
    reset(); assert(mem_alloc(&req, H|C|D, 1, &a)); assert(selected == 2 && a.map);
    req.memoryTypeBits = 3; /* D-only and noncoherent H: fail, no weak fallback */
    reset(); assert(!mem_alloc(&req, H|C|D, 1, &a)); assert(!allocated && !a.map);
    req.memoryTypeBits = 15;
    reset(); alloc_result = VK_ERROR_OUT_OF_DEVICE_MEMORY;
    assert(!mem_alloc(&req, H|C|D, 1, &a));
    assert(allocated == 1 && selected == 3 && !mapped && !V.block_count && !V.gpu_bytes);
    reset(); alloc_result = VK_ERROR_OUT_OF_HOST_MEMORY;
    assert(!mem_alloc(&req, H|C, 1, &a)); assert(allocated == 1 && !mapped);
    /* A full pool allocates the same type; it cannot spill to a weaker heap. */
    reset(); assert(mem_alloc(&req, H|C, 1, &a)); V.blocks[0].free_count = 0;
    alloc_result = VK_ERROR_OUT_OF_DEVICE_MEMORY;
    assert(!mem_alloc(&req, H|C, 1, &b)); assert(selected == 2 && allocated == 2);
    alloc_result = VK_SUCCESS; assert(mem_alloc(&req, H|C, 1, &b));
    assert(selected == 2 && b.map && V.block_count == 2);
    /* Dedicated (>8 MiB) uses identical property constraints. */
    reset(); req.size = (9u << 20); assert(mem_alloc(&req, H|C|D, 1, &a));
    assert(selected == 3 && V.blocks[a.block].dedicated && a.map);
    /* Image-only D memory need not be host visible and is never mapped. */
    reset(); assert(mem_alloc(&req, D, 0, &a)); assert(!a.map && !mapped && selected == 0);
    reset();
}
static void mapping_tests(void) {
    VkMemoryRequirements req = {16, 16, 15}; vk_mem a;
    for (int dedicated=0; dedicated<2; ++dedicated) {
        reset(); if (dedicated) req.size = (9u << 20);
        map_result = VK_ERROR_MEMORY_MAP_FAILED;
        assert(!mem_alloc(&req, H|C|D, 1, &a));
        assert(freed == 1 && mapped == 1 && !V.block_count && !V.gpu_bytes && !a.map);
        map_result = VK_SUCCESS;
        assert(mem_alloc(&req, H|C|D, 1, &a));
        assert(a.map && allocated == 2 && V.block_count == 1);
    }
    reset();
}
static void rename_tests(void) {
    reset(); vk_buf b = {0}; b.count = 1; b.cur = 0; b.v[0].used = 42;
    assert(buf_free_version(&b) == 0); assert(waited == 42 && V.completed == 42);
    b.count = 2; b.v[1].used = 70; waited = 0;
    assert(buf_free_version(&b) == 1 && waited == 70);
    V.completed = 70; waited = 0;
    assert(buf_free_version(&b) == 1 && waited == 0);
    /* All 16 versions busy: preserve the existing oldest-other wait policy. */
    b.count = 16; b.cur = 3; V.completed = 0;
    for (int i=0; i<16; ++i) b.v[i].used = 100 + (uint32_t)i;
    assert(buf_free_version(&b) == 0 && waited == 100);
}
int main(int argc, char **argv) {
    (void)vkFreeMemory; /* Also compile against the pre-fix allocator. */
    allocation_tests();
    if (argc < 2 || strcmp(argv[1], "rename")) mapping_tests();
    if (argc < 2 || strcmp(argv[1], "mapping")) rename_tests();
    puts("PASS: required host/coherent flags, pools, dedicated/OOM, map failure cleanup, rename failure waits");
    return 0;
}
'''.replace('/* TYPES */', '\n'.join(types)).replace('/* PRODUCTION */', bodies)
    ndk = Path(os.environ.get('ANDROID_NDK',
        str(Path(__import__('os').environ.get('LOCALAPPDATA', str(Path.home() / 'AppData/Local'))) / 'Android/Sdk/ndk/27.2.12479018')))
    headers = ndk / 'toolchains/llvm/prebuilt/windows-x86_64/sysroot/usr/include'
    with tempfile.TemporaryDirectory(prefix='sims2-memory-check-') as name:
        scratch = Path(name)
        fixture = scratch / 'check.c'
        fixture.write_text(harness, encoding='utf-8')
        exe = scratch / ('check.exe' if os.name == 'nt' else 'check')
        zig_build.run([*shlex.split(args.cc), '-std=c11', '-O1', '-Wall', '-Wextra',
            '-Werror', '-Wno-missing-field-initializers', '-idirafter', str(headers),
            str(fixture), '-o', str(exe)], check=True)
        return subprocess.run([str(exe), args.case], check=False).returncode


if __name__ == '__main__':
    raise SystemExit(main())
