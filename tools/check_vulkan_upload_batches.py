"""Replay interrupted atlas uploads against the Vulkan batch policy on the host."""
import argparse
from pathlib import Path

from audio_probe import compile_probe


root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--source', type=Path, default=root / 'android/render/s2r_vulkan.c')
source = parser.parse_args().source.read_text(encoding='utf-8')


def function(signature):
    start = source.index(signature)
    return source[start:source.index('\n}\n', start) + 2] + '\n'


upload = function('static void vk_image_upload(')
assert 'split_upload_batch(t);' in upload, 'interleaved atlas uploads can build an unbounded scene'
split = upload.index('split_upload_batch(t);')
assert upload.index('#undef SKIP_UPLOAD') < split < min(
    upload.index('ring_alloc('), upload.index('defer_new('), upload.index('cb_for(t)'))
assert 'V.upload_splits = 0;' in function('static void slot_begin(')
init = function('static int vk_init(')
start = init.index('V.limit_upload_splits =')
policy = init[start:init.index(';', start) + 1]

fixture = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

enum { VK_NULL_HANDLE = 0, S2R_VK_SYSTEM = 0, PRE = 1, MAIN = 2 };
typedef int VkCommandBuffer;
typedef struct { unsigned used; } vk_tex;
static struct {
    struct { unsigned vendorID, driverVersion; const char *deviceName; } props;
    unsigned serial, upload_splits;
    int limit_upload_splits, pass_active;
} V;
static unsigned submits, advances;
static int enabled(int kind, unsigned vendor, unsigned version, const char *gpu) {
    V.props.vendorID = vendor;
    V.props.driverVersion = version;
    V.props.deviceName = gpu;
    ''' + policy + r'''
    return V.limit_upload_splits;
}
static void pass_end(void) { V.pass_active = 0; }
static int pre_cb(void) { return PRE; }
static int main_cb(void) { return MAIN; }
static void slot_submit(int wait, int signal) {
    assert(!wait && !signal && V.pass_active && submits == advances);
    pass_end();
    ++submits;
    ++V.serial;
}
static void slot_next(void) {
    assert(!V.pass_active && submits == advances + 1);
    ++advances;
    V.upload_splits = 0;
}
''' + function('static VkCommandBuffer cb_for(') + function('static void split_upload_batch(') + r'''
int main(void) {
    const char *gpu = "Adreno (TM) 618";
    const unsigned version = 0x801f6000;
    vk_tex atlas = {0}, unused = {0};
    V.serial = 1;
    assert(enabled(0, 0x5143, version + 1, gpu));
    assert(enabled(0, 0x5143, version, "Adreno (TM) 610"));
    assert(!enabled(1, 0x5143, version, gpu));
    assert(!enabled(0, 0x13b5, version, gpu));
    assert(!enabled(0, 0x5143, version, "Adreno (TM) 540"));
    assert(!enabled(0, 0x5143, version, "Adreno (TM) 740"));
    atlas.used = V.serial;
    V.pass_active = 1;
    for (unsigned i = 0; i < 160; ++i) split_upload_batch(&atlas);
    assert(!submits && !V.upload_splits);
    assert(enabled(0, 0x5143, version, gpu));
    for (unsigned i = 1; i <= 140; ++i) {
        V.pass_active = 1;
        atlas.used = V.serial;
        split_upload_batch(&unused);
        assert(cb_for(&unused) == PRE && V.pass_active);
        split_upload_batch(&atlas);
        assert(submits == i / 64 && advances == submits);
        assert(cb_for(&atlas) == (i % 64 ? MAIN : PRE));
        assert(!V.pass_active);
        split_upload_batch(&atlas);
        assert(V.upload_splits == i % 64);
    }
    puts("PASS Vulkan atlas uploads split before staging on the affected Adreno driver only");
    return 0;
}
'''
compile_probe('vulkan-upload-batches', fixture, {})
