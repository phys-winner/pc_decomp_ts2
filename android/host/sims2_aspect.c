/* Hor+ for the shared scene-graph viewer (Base sub_A0A656F0, Castaway sub_00F1A4D0).
 *
 * Both builds treat the camera FOV at slot+0x3C as horizontal. The perspective
 * scales are x = cot(hfov/2) and y = aspect * cot(hfov/2), so a backbuffer
 * wider than 4:3 raises the Y scale and crops the top and bottom (vert-).
 * Multiplying the cotangent by (4/3)/aspect keeps the 4:3 vertical FOV and
 * widens the horizontal FOV. Orthographic slots (type 1, the 2D UI) are left
 * alone. The authored FOV is restored after the build: dolly and touch still
 * read slot+0x3C. Square and 4:3 targets, including shadow maps, are unchanged.
 */
#include "host.h"
#include "sims2_settings.h"
#include <math.h>
#include <stdlib.h>
#include <string.h>

static float bits_to_f(uint32_t bits)
{
    float value;
    memcpy(&value, &bits, 4);
    return value;
}

static uint32_t f_to_bits(float value)
{
    uint32_t bits;
    memcpy(&bits, &value, 4);
    return bits;
}

static void aspect_note(const char *game, float aspect, float k, float fov, float widened)
{
    static int buckets[12];
    static int count;
    int bucket = (int)(aspect * 20.f + 0.5f);
    for (int i = 0; i < count; ++i) if (buckets[i] == bucket) return;
    if (count == 12) return;
    buckets[count++] = bucket;
    void_log("[aspect] hor+ %s aspect=%.3f k=%.3f fov=%.3f -> %.3f",
             game, aspect, k, fov, widened);
}

/* aspect_off is the viewer field that caches display width/height
 * (Castaway +0xF8, Base +0xF4). The slot layout is the same in both. */
static int hor_plus_fov(uint32_t viewer, uint32_t slot, uint32_t aspect_off,
                        uint32_t *repl, float *aspect_out, float *k_out)
{
    if (!viewer || !slot || !void_vm_readable(slot, 0x40) || !void_vm_writable(slot + 0x3C, 4))
        return 0;
    if (!void_vm_readable(viewer + aspect_off, 4) || MEM32(slot) != 0) return 0;
    float width = bits_to_f(MEM32(slot + 0x10));
    float height = bits_to_f(MEM32(slot + 0x14));
    float pixel = bits_to_f(MEM32(slot + 0x30));
    float screen = bits_to_f(MEM32(viewer + aspect_off));
    /* usePixelAspectRatio defaults on. At pixel aspect 1 the off path matches. */
    if (!(height > 1e-6f) || !(pixel > 1e-6f) || !(width > 1e-6f)) return 0;
    float aspect = width / (pixel * height);
    if (MEM8(slot + 4) == 0) {
        if (!(screen > 0.2f && screen < 8.f)) return 0;
        aspect *= screen;
    }
    /* Wider than the 4:3 design only. Narrower targets keep their authored frustum. */
    if (!(aspect > (4.f / 3.f) * 1.01f && aspect < 8.f)) return 0;
    uint32_t fov_bits = MEM32(slot + 0x3C);
    double half = (double)bits_to_f(fov_bits) * 0.5;
    if (!(half > 0.02 && half < 1.4)) return 0;
    double tangent = tan(half);
    double k = (4.0 / 3.0) / (double)aspect;
    double widened_tan = tangent / k;
    if (!(tangent > 0.0) || !(widened_tan > 0.0) || widened_tan > 16.0) return 0;
    double widened = atan(widened_tan) * 2.0;
    if (!(widened > half * 2.0 && widened < 3.0)) return 0;
    uint32_t bits = f_to_bits((float)widened);
    if (bits == fov_bits) return 0;
    *repl = bits;
    *aspect_out = aspect;
    *k_out = (float)k;
    return 1;
}

/* The guest matrix is ROW-major, acting on column vectors. Camera forward
 * is Y: the builder swaps columns Y/Z at A0A65A52 / 00F1A8D6.
 * Thus perspective W is M[13]*Y (M[15] is zero), and optical-axis X is
 * M[1]/M[13]. The Sim need not be on that axis: project its observed focus
 * point, then add delta times the entire W row to X. The same cached
 * slot matrix feeds native projection/unprojection; FOV/pose/zoom stay intact. */
static int cas_center_enabled=-1;
static uint32_t cas_viewer, cas_slot, cas_aspect_off;
static unsigned cas_notes, cas_focus_notes[2];
static struct { uint32_t editor; float point[3]; } cas_focus[2];

/* Experimental C5 sample: authored CAS poses can send the camera position
 * here, not a rendered Sim/bone. Keep this path OFF unless explicitly opted in.
 * Observe before the authored camera adjustment; never write the controller. */
static void cas_focus_message(int cs)
{
    if (!void_vm_readable(g_esp,16) ||
        MEM32(g_esp+4)!=0xBB661105u) return;
    uint32_t data=MEM32(g_esp+12),editor=s2_cas_view_editor(cs);
    if (!editor || !data || !void_vm_readable(data,16)) return;
    float point[3];
    for (unsigned i=0;i<3;++i) {
        point[i]=bits_to_f(MEM32(data+4+4*i));
        if (!isfinite(point[i]) || fabsf(point[i])>100000.f) return;
    }
    cas_focus[cs].editor=editor;
    memcpy(cas_focus[cs].point,point,sizeof point);
    if (cas_focus_notes[cs]++<32) void_log("[cas-center] focus %s editor=%08X world=%.6f,%.6f,%.6f",
        cs?"cs":"base",editor,point[0],point[1],point[2]);
}

/* Inverse rigid transform, matching Base A019C6D0/A01A6AD0: translation
 * XYZ followed by quaternion XYZW. The viewer and slot each have one. */
static int cas_local_point(uint32_t transform, float point[3])
{
    if (!void_vm_readable(transform,28)) return 0;
    float t[7];
    for (unsigned i=0;i<7;++i) {
        t[i]=bits_to_f(MEM32(transform+4*i));
        if (!isfinite(t[i])) return 0;
    }
    float x=t[3],y=t[4],z=t[5],w=t[6];
    float norm=x*x+y*y+z*z+w*w;
    if (!(norm>.99f && norm<1.01f)) return 0;
    float a=point[0]-t[0],b=point[1]-t[1],c=point[2]-t[2];
    point[0]=(1.f-2.f*y*y-2.f*z*z)*a+2.f*(x*y+z*w)*b+2.f*(x*z-y*w)*c;
    point[1]=2.f*(x*y-z*w)*a+(1.f-2.f*x*x-2.f*z*z)*b+2.f*(y*z+x*w)*c;
    point[2]=2.f*(x*z+y*w)*a+2.f*(y*z-x*w)*b+(1.f-2.f*x*x-2.f*y*y)*c;
    return 1;
}

void s2_cas_center_enable(int enabled)
{
    cas_center_enabled=enabled != 0;
    cas_notes=0; cas_focus_notes[0]=cas_focus_notes[1]=0;
    /* Rebuild through the original cache accessor on the next render/pick. */
    if (s2_cas_view_editor(cas_aspect_off==0xF8) && cas_viewer && cas_slot &&
        void_vm_readable(cas_viewer+cas_aspect_off-12,4) &&
        MEM32(cas_viewer+cas_aspect_off-12)==cas_slot &&
        void_vm_writable(cas_slot+0xC8,1)) MEM8(cas_slot+0xC8)=1;
    void_log("[cas-center] switch=%d",cas_center_enabled);
}

static void cas_center(uint32_t viewer, uint32_t slot, uint32_t aspect_off, const char *game)
{
    if (cas_center_enabled<0) {
        const char *option=getenv("PORT_OPTION_CAS_CENTER");
        cas_center_enabled=option && !strcmp(option,"1");
    }
    /* Experimental target is unverified: the shipping default is OFF. */
    if (!cas_center_enabled) return;
    int cs=aspect_off==0xF8;
    if (!s2_cas_view_editor(cs)) {cas_focus[cs].editor=0;return;}
    float fraction; int width,height;
    int gap_ready=s2_cas_view_center(cs,&fraction,&width,&height);
    static unsigned gates[2];
    if (gates[cs]++<8 && void_vm_readable(slot,8))
        void_log("[cas-center] gate %s gap=%d type=%u explicit-aspect=%u context=%X",
            game,gap_ready,MEM32(slot),MEM8(slot+4),s2_touch_context());
    if (!gap_ready ||
        !void_vm_readable(slot,0xCC) || MEM32(slot)!=0 || MEM8(slot+4)!=0 ||
        !void_vm_readable(viewer+aspect_off,12)) return;
    /* A centered gap is an explicit neutral layout, retaining authored framing. */
    if (fabsf(fraction-.5f)<1e-6f) return;
    static unsigned candidates;
    if (candidates++<16) void_log("[cas-center] candidate %s viewer=%08X size=%ux%u viewport=%.3f,%.3f,%.3f,%.3f first=%08X slot=%08X",
        game,viewer,MEM32(viewer+aspect_off+4),MEM32(viewer+aspect_off+8),
        bits_to_f(MEM32(slot+8)),bits_to_f(MEM32(slot+12)),
        bits_to_f(MEM32(slot+16)),bits_to_f(MEM32(slot+20)),MEM32(viewer+aspect_off-12),slot);
    /* Main on-screen slot only: not square shadow maps, portraits or
     * off-screen thumbnail viewers, even while the CAS context is active. */
    int physical_w,physical_h;s2_physical_size(&physical_w,&physical_h);
    /* A fitted 16:9 root may round to 1067x600. Gate the actual screen too. */
    if (physical_h>0 && (int64_t)physical_w*9 <= (int64_t)physical_h*16) return;
    uint32_t vw=MEM32(viewer+aspect_off+4),vh=MEM32(viewer+aspect_off+8);
    if (!((vw==(uint32_t)width && vh==(uint32_t)height) ||
          (vw==(uint32_t)physical_w && vh==(uint32_t)physical_h)) ||
        MEM32(viewer+aspect_off-12)!=slot ||
        fabsf(bits_to_f(MEM32(slot+8)))>1e-5f ||
        fabsf(bits_to_f(MEM32(slot+12)))>1e-5f ||
        fabsf(bits_to_f(MEM32(slot+16))-1.f)>1e-5f ||
        fabsf(bits_to_f(MEM32(slot+20))-1.f)>1e-5f ||
        !void_vm_writable(slot+0x74,64)) return;
    cas_viewer=viewer; cas_slot=slot; cas_aspect_off=aspect_off;
    float m[16]; for (unsigned i=0;i<16;++i) m[i]=bits_to_f(MEM32(slot+0x74+4*i));
    if (!isfinite(m[1]) || fabsf(m[13]-1.f)>1e-5f || fabsf(m[15])>1e-5f) return;
    if (cas_focus[cs].editor!=s2_cas_view_editor(cs)) return;
    float point[3];memcpy(point,cas_focus[cs].point,sizeof point);
    if (!cas_focus[cs].editor || !cas_local_point(viewer+0x44,point) ||
        !cas_local_point(slot+0x58,point)) return;
    float clip_w=m[12]*point[0]+m[13]*point[1]+m[14]*point[2]+m[15];
    if (!(clip_w>.01f)) return;
    float aim=(m[0]*point[0]+m[1]*point[1]+m[2]*point[2]+m[3])/clip_w;
    float target=2.f*fraction-1.f, delta=target-aim;
    if (!isfinite(delta) || fabsf(delta)>1.f) return;
    if (cas_center_enabled) for (unsigned i=0;i<4;++i)
        MEM32(slot+0x74+4*i)=f_to_bits(m[i]+delta*m[12+i]);
    if (cas_notes++<24) {
        void_log("[cas-center] %s on=%d root=%dx%d gap=%.6f axis=%.6f delta=%.6f slot=%08X",
            game,cas_center_enabled,width,height,fraction,(aim+1.f)*.5f,delta,slot);
        void_log("[cas-center] matrix x=[%.6f %.6f %.6f %.6f] w=[%.6f %.6f %.6f %.6f]",
            m[0],m[1],m[2],m[3],m[12],m[13],m[14],m[15]);
    }
}

static int cas_horplus_enabled(int cs)
{
    const char *option=getenv("PORT_OPTION_CAS_HORPLUS");
    if (option && option[0]=='0' && !option[1]) return 0;
    if (option && option[0]=='1' && !option[1]) return 1;
    return cs;
}

/* The widest authored CS CAS panel (hair) ends near x=1480 on the
 * 2400x1080 target (scaled by height). Center the free area to its right; the layout helper's
 * left/right interval describes the moved-pane layout, not this default. */
static void cs_cas_shift(uint32_t slot)
{
    static unsigned notes;
    if (!s2_cas_view_editor(1) || !void_vm_readable(slot+0x74,64) ||
        !void_vm_writable(slot+0x74,64)) return;
    float fraction; int width,height;
    if (!s2_cas_view_center(1,&fraction,&width,&height) ||
        !(fraction>0.55f && fraction<0.95f)) {
        int physical_w,physical_h;
        s2_physical_size(&physical_w,&physical_h);
        if (physical_w<=0 || physical_h<=0) return;
        /* Original panes scale with the height: the widest ends at 1480 px
         * of a 1080 px tall view. Keep the framing when the free area is small. */
        float pane_right=1480.f/1080.f*(float)physical_h;
        if ((float)physical_w-pane_right < .3f*(float)physical_w) return;
        fraction=(pane_right+(float)physical_w)/(2.f*(float)physical_w);
    }
    float aim=-0.16f; /* authored Sim centre: ~1010px / 2400, Hor+ screenshot */
    float delta=(2.f*fraction-1.f)-aim;
    if (!isfinite(delta)) return;
    if (delta>0.8f) delta=0.8f;
    if (delta< -0.8f) delta=-0.8f;
    for (unsigned i=0;i<4;++i) {
        float x=bits_to_f(MEM32(slot+0x74+4*i));
        float w=bits_to_f(MEM32(slot+0x74+4*(12+i)));
        if (!isfinite(x) || !isfinite(w)) return;
        MEM32(slot+0x74+4*i)=f_to_bits(x+delta*w);
    }
    if (notes++<8) void_log("[cas-shift] cs fraction=%.3f delta=%.3f",fraction,delta);
}

static void call_hor_plus(void (*lifted)(void), uint32_t aspect_off, const char *game, int cas)
{
    if (cas && !cas_horplus_enabled(aspect_off==0xF8)) { lifted(); return; }
    uint32_t viewer = g_ecx;
    uint32_t slot = void_vm_readable(g_esp, 8) ? MEM32(g_esp + 4) : 0;
    uint32_t repl = 0, orig = 0;
    float aspect = 0.f, k = 0.f;
    int apply = slot && hor_plus_fov(viewer, slot, aspect_off, &repl, &aspect, &k);
    if (apply) {
        orig = MEM32(slot + 0x3C);
        MEM32(slot + 0x3C) = repl;
        aspect_note(game, aspect, k, bits_to_f(orig), bits_to_f(repl));
    }
    lifted();
    if (apply && void_vm_writable(slot + 0x3C, 4)) MEM32(slot + 0x3C) = orig;
    if (slot) {
        cas_center(viewer,slot,aspect_off,game);
#ifdef VOID_HAS_CASTAWAY
        if (aspect_off==0xF8 && cas && cas_horplus_enabled(1)) cs_cas_shift(slot);
#endif
    }
}

void sub_A0A656F0_lifted(void);
void sub_A0A656F0(void)
{
    call_hor_plus(sub_A0A656F0_lifted, 0xF4, "base", !!(s2_touch_context() & S2_TOUCH_CAS));
}

#ifdef VOID_HAS_CASTAWAY
void sub_00F1A4D0_lifted(void);
void sub_00F1A4D0(void)
{
    static unsigned cas_reports;
    uint32_t editor=s2_cas_view_editor(1);
    if (editor && cas_reports++<4) void_log("[cas-horplus] cs editor=%08X active=1",editor);
    call_hor_plus(sub_00F1A4D0_lifted, 0xF8, "cs", editor != 0);
}
#endif

void sub_A035EC70_lifted(void);
void sub_A035EC70(void)
{
    cas_focus_message(0);
    sub_A035EC70_lifted();
}
/* The notification interface enters this adjusting thunk. Its lifted tail
 * contains the handler inline, so observing only EC70 misses those calls. */
void sub_A035EC55_lifted(void);
void sub_A035EC55(void)
{
    cas_focus_message(0);
    sub_A035EC55_lifted();
}
#ifdef VOID_HAS_CASTAWAY
void sub_009D9640_lifted(void);
void sub_009D9640(void)
{
    cas_focus_message(1);
    sub_009D9640_lifted();
}
#endif
