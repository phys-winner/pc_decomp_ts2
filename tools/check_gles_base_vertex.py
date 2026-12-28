"""Check that the GLES renderer never depends on the driver's base-vertex draws, whatever the GPU is called."""
from audio_probe import CLANG, compile_probe
from build_android import ROOT
from check_virtual_query import function

PRELUDE = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef struct { uint32_t shadow, size; } d3d_buffer;
typedef struct { void *streams[16]; uint32_t stream_offset[16], stream_stride[16], stream_freq[16]; } state;
typedef struct { state st; } d3d_device;
typedef struct { d3d_device *dev; } s2r_device;
typedef struct { int indexed; const void *up_indices, *up_vertices; int32_t base_vertex; uint32_t instances, count, start; } s2r_draw;
typedef struct { int name; } gl_ring;
static struct { int base_vertex_attrib; gl_ring stream; } G;
static uint8_t store[64], ring[64];
#define GPTR(a) (store + (a) - 1)
static uint32_t ring_put(gl_ring *r, const void *data, uint32_t size) { (void)r; memcpy(ring, data, size); return 16; }
'''
CHECKS = r'''
int main(void)
{
    static d3d_device dev; static int stream;
    s2r_device d = { &dev };
    s2r_draw draw = { .indexed = 1, .base_vertex = 257, .count = 3, .start = 1 };
    dev.st.streams[0] = &stream; dev.st.stream_stride[0] = 32;
    G.base_vertex_attrib = 1;
    assert(vertex_shift(&d, &draw) == 257);
    draw.base_vertex = -2;                          /* before the store: stays with the draw */
    assert(vertex_shift(&d, &draw) == 0);
    dev.st.stream_offset[0] = 64;                   /* inside the store again */
    assert(vertex_shift(&d, &draw) == -2);
    dev.st.streams[1] = &stream; dev.st.stream_stride[1] = 64; dev.st.stream_freq[1] = 0x80000001u;
    draw.instances = 4;                             /* per-instance data does not move with the base vertex */
    assert(vertex_shift(&d, &draw) == -2);
    draw.instances = 0; dev.st.stream_freq[1] = 0;
    assert(vertex_shift(&d, &draw) == 0);
    draw.up_vertices = store;
    assert(vertex_shift(&d, &draw) == 0);
    draw.up_vertices = 0; draw.base_vertex = 5; G.base_vertex_attrib = 0;
    assert(vertex_shift(&d, &draw) == 0);
    const uint16_t narrow[4] = { 9, 2, 3, 65535 };
    memcpy(store, narrow, sizeof narrow);
    d3d_buffer ib = { 1, sizeof narrow };
    assert(rebased_indices(&ib, 0, &draw, -2) == 16);
    assert(((uint16_t *)ring)[0] == 0 && ((uint16_t *)ring)[1] == 1 && ((uint16_t *)ring)[2] == 65533);
    const uint32_t wide[4] = { 9, 2, 3, 70000 };
    memcpy(store, wide, sizeof wide);
    ib.size = sizeof wide;
    assert(rebased_indices(&ib, 1, &draw, -2) == 16);
    assert(((uint32_t *)ring)[0] == 0 && ((uint32_t *)ring)[2] == 69998);
    draw.start = 2;                                 /* past the end of the buffer */
    assert(rebased_indices(&ib, 1, &draw, -2) == UINT32_MAX);
    draw.start = 0; ib.shadow = 0;
    assert(rebased_indices(&ib, 1, &draw, -2) == UINT32_MAX);
    puts("PASS GLES base vertices: attribute offsets, negative bases, instance streams, rebased 16/32-bit indices, no GPU names");
    return 0;
}
'''


def main():
    source = (ROOT / 'android/render/s2r_gles.c').read_text(encoding='utf-8')
    start = source.index('/* Base vertices always go into the attribute offsets.')
    policy = source[start:source.index('GLint align = 256;', start)]
    assert 'GL_RENDERER' not in policy and 'getenv' not in policy, 'the base-vertex path depends on a GPU name or a setting again'
    assert 'strcmp(choice, "draw") || G.gles_minor < 2' in policy
    compile_probe('gles-base-vertex', PRELUDE + function(source, 'static int32_t vertex_shift(')
                  + function(source, 'static uint32_t rebased_indices(') + CHECKS, {}, compiler_override=CLANG)


if __name__ == '__main__':
    main()
