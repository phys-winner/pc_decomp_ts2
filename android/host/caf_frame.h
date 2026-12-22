/* Create-A-Family framing shared by Castaway, Pet Stories and Life Stories.
 * The CAF panes scale with the height and stay at their authored distance from
 * the LEFT edge, but Hor+ widens the scene around the screen centre, which puts
 * the Sim behind them. Move the authored 4:3 frame to the left edge too: it
 * spans k of the width, so its offset is (1-k) in NDC.
 * Only the on-screen view: head/hair/clothes thumbnails keep their framing.
 * The projection builders of the three games are the same code (CS 00F1A4D0,
 * PS 00EACF50, LS 00E3A250) and share the slot layout. aspect_off is the viewer
 * field that caches width/height (CS +0xF8, PS/LS +0xF4); width and height follow. */
#ifndef S2_CAF_FRAME_H
#define S2_CAF_FRAME_H
#include "host.h"
#include "sims2_settings.h"
#include <math.h>
#include <string.h>

static inline float s2_caf_frame_float(uint32_t at)
{
    uint32_t bits=MEM32(at); float value;
    memcpy(&value,&bits,4);
    return value;
}
static inline void s2_caf_frame_store(uint32_t at, float value)
{
    uint32_t bits;
    memcpy(&bits,&value,4);
    MEM32(at)=bits;
}
/* The caller has proved that a CAF editor is shown; k is (4/3)/aspect of the
 * Hor+ correction just applied to this slot. */
static inline void s2_caf_frame_shift(const char *game, uint32_t viewer, uint32_t slot, uint32_t aspect_off, float k)
{
    static unsigned notes;
    if (!(k > .2f && k < 1.f) ||
        !void_vm_readable(viewer+aspect_off,12) || !void_vm_readable(slot+0x74,64) ||
        !void_vm_writable(slot+0x74,64)) return;
    int physical_w,physical_h;
    s2_physical_size(&physical_w,&physical_h);
    uint32_t vw=MEM32(viewer+aspect_off+4),vh=MEM32(viewer+aspect_off+8);
    if (physical_w<=0 || physical_h<=0 || !vw || !vh || vw>16384 || vh>16384) return;
    float view=(float)vw/(float)vh,screen=(float)physical_w/(float)physical_h;
    int onscreen=fabsf(view/screen-1.f)<.02f && vh*3u>=(uint32_t)physical_h;
    float delta=onscreen ? k-1.f : 0.f;
    if (notes++<12) void_log("[cas-shift] %s view=%ux%u screen=%dx%d k=%.3f delta=%.3f",
                             game,vw,vh,physical_w,physical_h,k,delta);
    if (!onscreen) return;
    for (unsigned i=0;i<4;++i) {
        float x=s2_caf_frame_float(slot+0x74+4*i);
        float w=s2_caf_frame_float(slot+0x74+4*(12+i));
        if (!isfinite(x) || !isfinite(w)) return;
        s2_caf_frame_store(slot+0x74+4*i,x+delta*w);
    }
}
#endif
