"""Run the production pass-state log of both renderers: a frame alternates between its targets, and each distinct
state must be written once per session, never once per change (104,346 lines in a 25 minute session before)."""
from pathlib import Path
from audio_probe import compile_probe
from check_virtual_query import function

ROOT = Path(__file__).resolve().parents[1]
harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
static unsigned lines; static char text[256];
#define LOG(...) (++lines, (void)snprintf(text, sizeof text, __VA_ARGS__))
#define LOGGL LOG
#define LOGVK LOG
typedef struct { uint32_t ms_samples; int is_bb, screen_sized; } surface;
typedef struct { int is_backbuffer, screen_sized; } image;
typedef struct { uint32_t w, h, samples; surface *color, *depth; } vk_target;
/* PRODUCTION */
/* The state as bind_targets has it when it logs. */
static void pass(uint32_t tw, uint32_t th, uint32_t samples, int bb, int screen, uint32_t depth_ms)
{
/* PASS */
}
int main(void)
{
    /* the targets of one frame on a Legacy lot, in the order they alternate */
    static const uint32_t frame[][6] = { { 2400, 1080, 0, 1, 1, 0 }, { 64, 64, 0, 0, 0, 0 }, { 2400, 1080, 0, 0, 1, 0 }, { 1024, 1024, 0, 0, 0, 0 },
        { 2400, 1080, 4, 1, 1, 4 }, { 2400, 1080, 4, 1, 1, 0 }, { 2400, 1080, 2, 1, 1, 4 }, { 1080, 2400, 0, 1, 1, 0 } };
    enum { STATES = sizeof frame / sizeof frame[0] };
    for (unsigned i = 0; i < 1000; ++i) for (unsigned s = 0; s < STATES; ++s) {
        const uint32_t *f = frame[s]; char want[256];
        pass(f[0], f[1], f[2], (int)f[3], (int)f[4], f[5]);
        snprintf(want, sizeof want, "msaa pass %ux%u samples %u bb %u color_screen %u depth_ms %u", f[0], f[1], f[2], f[3], f[4], f[5]);
        if (!i && (lines != s + 1 || strcmp(text, want))) { printf("NAME: state %u: %u lines, \"%s\"\n", s, lines, text); return 1; }
    }
    if (lines != STATES) { printf("NAME: %u lines for %u states in 1000 frames\n", lines, (unsigned)STATES); return 1; }
    for (unsigned i = 0; i < 1000; ++i) pass(1 + i % 500, 7, 0, 0, 0, 0);
    if (lines <= STATES || lines > 64) { printf("NAME: %u lines after 500 more target sizes\n", lines); return 1; }
    printf("PASS NAME pass-state log: %u states alternating for 1000 frames give %u lines, 500 more sizes stop at %u\n", (unsigned)STATES, (unsigned)STATES, lines);
    return 0;
}
'''
gles = (ROOT / 'android/render/s2r_gles.c').read_text(encoding='utf-8')
vulkan = (ROOT / 'android/render/s2r_vulkan.c').read_text(encoding='utf-8')
name = 'static void log_msaa_pass('
bind = function(gles, 'static void bind_targets(')
at = bind.index('    {\n        int bb = one_color')
block = bind[at:bind.index('\n    }\n', at) + 7]
for label, helper, use in (
        ('GLES', function(gles, name) if name in gles else '', '''    image picture = { bb, screen }; struct { image *img; } c[1] = { { &picture } }; int one_color = 1;
    surface depth = { depth_ms, 0, 0 }, *zt = depth_ms ? &depth : NULL;
''' + block),
        ('Vulkan', function(vulkan, name), '''    surface color = { 0, bb, screen }, depth = { depth_ms, 0, 0 };
    vk_target t = { tw, th, samples, &color, depth_ms ? &depth : NULL };
    log_msaa_pass(&t);''')):
    compile_probe('msaa-log-' + label.lower(), harness.replace('/* PRODUCTION */', helper).replace('/* PASS */', use).replace('NAME', label), {}, ('/wd4456', '/wd4457', '/wd4459'))
