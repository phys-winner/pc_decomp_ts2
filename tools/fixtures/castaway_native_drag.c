#include <assert.h>
#include <stdio.h>
#include <stdarg.h>
#include <stdint.h>
#include <string.h>
#include <stdatomic.h>
#include <time.h>

static _Alignas(16) unsigned char memory[0x01300000];
#ifndef __aarch64__
#define __aarch64__ 1 /* exercise the portable register/memory model on host */
#endif
#define VOID_GUEST_BASE ((uintptr_t)memory)
#define RECOMP_GENERATED_CODE
#define RECOMP_LOCAL_REGS
#include "recomp_types.h"
#undef eax
#undef ecx
#undef edx
#undef ebx
#undef esi
#undef edi
#undef esp
#undef ebp
#include "sims2_cs_drag.h"
#define VOID_HAS_CASTAWAY 1
#include "input.h"
/* user32.c SetCursorPos scales Castaway warps by the UI factor; 1.0 keeps the plain path here. */
static double s2_ui_factor(void) { return 1.0; }

recomp_machine_t g_m;
x87_window_t g_x87;
int g_fp_bias;
uint16_t g_fpu_sw, g_fpu_tw = 0xFFFF;
unsigned g_fpu_top_bias;
uint32_t g_icall_trace[ICALL_TRACE_SIZE], g_icall_from[ICALL_TRACE_SIZE], g_icall_trace_idx;
void (*recomp_yield_hook)(void);
#define pthread_mutex_t int
#define PTHREAD_MUTEX_INITIALIZER 0
static void pthread_mutex_lock(int *p) { assert(!*p); *p = 1; }
static void pthread_mutex_unlock(int *p) { assert(*p); *p = 0; }
static int user_lock;
static void void_wait_broadcast(void) {}
static uint64_t ns;
static uint32_t void_tick_ms(void) { return (uint32_t)(ns / 1000000u); }
static uint64_t void_monotonic_ns(void) { return ns; }
static uint32_t void_thread_id(void) { return 7; }
static int s2_is_castaway(void) { return 1; }
static int s2_is_stories(void) { return 1; }
static char rejection[1024];
static unsigned rejection_count;
static void void_log(const char *fmt, ...)
{
    if (!strstr(fmt, "rejected native")) return;
    va_list ap; va_start(ap, fmt);
    vsnprintf(rejection, sizeof rejection, fmt, ap); va_end(ap);
    ++rejection_count;
}
#define VLOG(...) ((void)0)
#define WINAPI_EXPORT(lib, name, count) static uint32_t name##_impl(void)
#define ARG(n) MEM32(g_esp+4+4*(n))
static void s2_touch_pump(void) {}
int s2_touch_cs_packet_start(unsigned s, int x, int y) { (void)s; (void)x; (void)y; assert(0); return 0; }
static void s2_touch_cs_invalidate(void) {}
static void s2_touch_cs_drop_marker(unsigned s) { (void)s; }
void s2_touch_cs_drop_point(unsigned s) { (void)s; assert(0); }
/* The adapter fixture contains no editors. CS text owner/focus behavior is
 * tested separately with the production text and owner implementation. */
void s2_cs_text_native_changed(void) {}
unsigned s2_touch_cs_text_click(uint32_t h, uint32_t m, uint32_t p)
{ (void)h; (void)m; (void)p; return 0; }
void s2_touch_cs_text_clicked(unsigned click) { (void)click; }
static int void_utf8_encode(uint32_t ch, char *p) { *p = (char)ch; return 1; }
uint32_t void_window_main(void);
void void_post_message(uint32_t hwnd, uint32_t msg, uint32_t wp, uint32_t lp);
#define WM_QUIT 0x12u
#define WM_PAINT 0x0Fu
#define S2_PIE_TIMING(stage, token) ((void)0)
static void s2_preview_input_pending(void) {}
int s2_touch_cs_point_shift(unsigned serial) { (void)serial; return 0; }
#define WM_SIZE 5u
#define WM_DESTROY 2u
#define WM_SHOWWINDOW 0x18u
static __thread int ui_scale_resize_active, ui_scale_reset_state;
static uint32_t ui_scale_resize_size;
static void s2_ui_resized(void) { assert(0); }
static void timer_delivered(uint32_t h, uint32_t id) { (void)h; (void)id; assert(0); }
void s2_touch_cs_point_barrier(unsigned s) { (void)s; assert(0); }
static void s2_touch_barrier(unsigned s) { (void)s; assert(0); }
static int s2_tool_cancel(void) { assert(0); return 0; }
static uint32_t void_call_guest(uint32_t va, int n, const uint32_t *p, int pops);
static int void_vm_readable(uint32_t a, uint32_t n) { return a && (uint64_t)a + n <= sizeof memory; }

/* Test edition's complete machine snapshot (includes the live x87 window). */
typedef struct { recomp_machine_t m; x87_window_t fpu; int bias; } void_regs;
static void void_regs_save(void_regs *r) { r->m = g_m; r->fpu = g_x87; r->bias = g_fp_bias; }
static void void_regs_load(const void_regs *r) { g_m = r->m; g_x87 = r->fpu; g_fp_bias = r->bias; }
static void (*void_dispatch_find(uint32_t))(void);
static uint32_t void_call_guest_this(uint32_t va, uint32_t self, int n, const uint32_t *args)
{
    uint32_t sp = g_esp, cur = g_cur_func;
    uint32_t bp = g_ebp, bx = g_ebx, si = g_esi, di = g_edi;
    void (*fn)(void) = void_dispatch_find(va);
    assert(fn);
    g_ecx = self;
    for (int i = n - 1; i >= 0; --i) PUSH32(g_esp, args[i]);
    PUSH32(g_esp, RECOMP_RETADDR);
    fn();
    assert(g_esp == sp && g_ebp == bp && g_ebx == bx && g_esi == si && g_edi == di);
    g_cur_func = cur;
    return g_eax;
}

/* ADAPTER */
/* TRANSPORT */
/* DECLS */
#define eax l_eax
#define ecx l_ecx
#define edx l_edx
#define ebx l_ebx
#define esp l_esp
#define esi l_esi
#define edi l_edi
#define ebp l_ebp
/* LIFTED */
#undef eax
#undef ecx
#undef edx
#undef ebx
#undef esi
#undef edi
#undef esp
#undef ebp

static void unexpected(uint32_t va) { fprintf(stderr, "unexpected native boundary %08X\n", va); abort(); }
void void_lift_trap(uint32_t va, const char *reason) { fprintf(stderr, "%s\n", reason); unexpected(va); }
/* COLD STUBS */

enum { M = 0x2000, W = 0x4000, S = W+0xE8, R = 0x6000, T = 0x8000,
       V = 0x9000, VVT = 0x9200, C = 0xA000, CVT = 0xA200,
       Q = 0xB000, N = 0xB100, BLOCK = 0xC000, MAP = 0xC100,
       RAW = 0xD000, OBJECT = 0xD080, EVENT = 0xD100, MSG = 0xD200,
       X = 0xE000, XN = 0xB180, HIT = 0xE100, HITVT = 0xE200,
       STK = 0x1F000, TLS = 0x1F800, HWND = 0x10010 };
static struct cs_packet_world world;
static unsigned epoch, key, raw_block, modal_msg, bad_root, bad_view, frames;
static unsigned warm_hover_calls,warm_hover_queue;
static unsigned picks, stops, pans, rotates, rotate_end, starts, show, warp;
static int addrefs[5], exact_refs;
static unsigned plain_hit, plain_picks, plain_calls[7], prior_result;
static int fixtures_quiet(void) { return !bad_root; }
int s2_cs_drag_world(struct cs_packet_world *out, unsigned e)
{
    if (e != epoch || !fixtures_quiet()) return 0;
    *out = world; return 1;
}
int s2_cs_drag_same(const struct cs_packet_world *w, unsigned e, uint32_t capture, unsigned id)
{
    return e == epoch && fixtures_quiet() && !bad_view && !memcmp(w, &world, sizeof world) &&
        MEM32(M+0x30) == capture && void_cs_drag_window(id) == HWND;
}
int s2_cs_drag_view_same(const struct cs_packet_world *w) { return w->view == V && !bad_view; }
int s2_cs_drag_hit(const struct cs_packet_world *w, int x, int y)
{ assert(w->scene == W && x == 100 && y == 90); return fixtures_quiet(); }

static unsigned arg(int i) { return MEM32(g_esp + 4 + 4*i); }
static void ret(unsigned n) { assert(MEM32(g_esp) == RECOMP_RETADDR); g_esp += 4 + 4*n; }
static void stub_false(void) { SET_LO8(g_eax, 0); ret(0); }
static void do_add(void)
{
    if (g_ecx == X) { ++exact_refs; ret(0); return; }
    int i = g_ecx == M ? 0 : g_ecx == R+8 ? 1 : g_ecx == S ? 2 : g_ecx == V ? 4 : 3;
    assert(i != 3 || g_ecx == T); ++addrefs[i]; ret(0);
}
static void do_release(void)
{
    if (g_ecx == X) { assert(exact_refs > 0); --exact_refs; ret(0); return; }
    int i = g_ecx == M ? 0 : g_ecx == R+8 ? 1 : g_ecx == S ? 2 : g_ecx == V ? 4 : 3;
    assert(i != 3 || g_ecx == T); assert(addrefs[i] > 0); --addrefs[i]; ret(0);
}
void sub_004526A9(void) { uint32_t o = MEM32(arg(0)); MEM32(g_ecx) = o; assert(o == T || o == X); if (o == X) ++exact_refs; else ++addrefs[3]; ret(1); }
void sub_0060A2D4(void) { ret(0); } /* no widget selection change unless the test requests it */
void sub_00609BE9(void) { g_eax = 0; ret(0); }
void sub_00E12170(void) { memcpy(GPTR(arg(0)), GPTR(arg(1)), 16); ret(0); }
void sub_004C70D1(void) { assert(g_ecx == T); ++picks; ret(2); }
void sub_004C688F(void) { assert(g_ecx == T); MEM32(T+0x30) = W; ret(2); }
void sub_004C6589(void) { assert(g_ecx == T); MEM32(T+0x38) = W; ret(1); }
void sub_004E30E6(void) { MEM32(g_ecx) = arg(0); ret(1); }
void sub_005BFBBF(void) { MEM32(g_ecx+4) = 0; ret(0); }
void sub_004C5E0A(void) { ret(4); }
void sub_00772BD3(void) { g_eax = 0; ret(0); }
void sub_00B85012(void) { MEM32(g_ecx) = arg(0); ret(1); }
void sub_0043D585(void) { g_eax = g_ecx; ret(0); }
void sub_0042CE5E(void) { ret(0); }
static void widget(void) { assert(g_ecx == S); g_eax = W; ret(0); }
static void manager(void) { assert(g_ecx == W); g_eax = M; ret(0); }
static void fixture_capture(uint32_t widget)
{
    if (MEM32(M+0x30) == widget) return;
    MEM32(M+0x30) = widget;
    s2_cs_drag_widget_capture(M, widget);
}
static void capture_widget(void) { assert(g_ecx == M); fixture_capture(arg(0)); ret(1); }
static void release_widget(void)
{
    assert(g_ecx == M && arg(0) == W);
    if (s2_cs_drag_widget_release(M, W) && MEM32(M+0x30) == W) fixture_capture(0);
    ret(1);
}
void sub_004C62B4_lifted(void) { assert(0); }
static void cursor(void) { assert(g_ecx == S); ret(2); }
static void scene_state(void) { assert(g_ecx == S); MEM8(S+0x88) = (uint8_t)arg(0); ret(1); }
static void show_cursor(void) { assert(g_ecx == M); show += arg(0) ? 1 : -1; ret(1); }
static void warp_cursor(void)
{
    assert(g_ecx == M);
    uint32_t xy[] = {arg(0)+30,arg(1)+40};
    uint32_t old = g_cur_func;
    g_cur_func = 0x007073D5;
    PUSH32(g_esp, xy[1]); PUSH32(g_esp, xy[0]); PUSH32(g_esp, RECOMP_RETADDR);
    assert(SetCursorPos_impl()); ret(2);
    g_cur_func = old; ++warp; ret(2);
}
static void camera(void) { assert(g_ecx == V); g_eax = C; ret(0); }
static void camera_if(void) { assert(g_ecx == C+4 && arg(0) == 0xEAF75329u); MEM32(arg(1)) = C; SET_LO8(g_eax, 1); ret(2); }
static void camera_cmd(void)
{
    assert(g_ecx == C+4 && !arg(1));
    switch (arg(0)) {
    case 0x9B66110A: if (MEM32(arg(2)+4) || MEM32(arg(2)+8)) ++pans; else ++stops; break;
    case 0xBC17E41C: assert(MEM32(arg(2)+4) || MEM32(arg(2)+8)); ++rotates; break;
    case 0x9C17E418: ++starts; break;
    case 0xCBC63AAB: ++rotate_end; break;
    default: unexpected(arg(0));
    }
    ret(3);
}
static void noarg(void) { ret(0); }
static void ornament(void) { g_eax = W; ret(0); }
static void no_parent(void) { g_eax = 0; ret(0); }

static void_regs work_result;
static uint8_t work_frame[20];
static unsigned feedback_callbacks;
void sub_004C6B63_lifted(void)
{
    uint32_t sp = g_esp;
    int type = arg(1), point = arg(2);
    if (type == 3 && !point) { assert(MEM8(T+0x34)); ++feedback_callbacks; }
    sub_004C6B63_fixture_body();
    if (type == 3 && point && drag.warp) {
        assert(MEM8(T+0x34) == 1);
        void_regs_save(&work_result);
        memcpy(work_frame, GPTR(sp), sizeof work_frame);
    }
}

/* Wrapper entry/exit as actually reached from RECOMP_ICALL in 0060A36F. */
static void tool_entry(void)
{
    if (arg(1) == 4) prior_result = arg(3) & 255u;
    if (drag.exact && drag.route) assert(plain_calls[arg(1)] > 0);
    uint32_t sp = g_esp, bp = g_ebp, bx = g_ebx, si = g_esi, di = g_edi;
    uint32_t type = arg(1), p = arg(2), x = MEM32(p), y = MEM32(p+4);
    int tagged = drag.callback == sp;
    assert(MEM32(sp) == RECOMP_RETADDR && arg(0) == key && g_ecx == T);
    ++frames;
    if (key == 2) sub_004C7274(); else sub_004C6B63();
    assert(g_esp == sp+20 && g_ebp == bp && g_ebx == bx && g_esi == si && g_edi == di);
    assert((g_eax & 255u) == !(plain_hit && type == 4) && MEM32(p) == x && MEM32(p+4) == y);
    if (type == 3 && key == 4 && tagged) {
        void_regs after;
        void_regs_save(&after);
        assert(!MEM8(T+0x34) && !memcmp(work_frame, GPTR(sp), sizeof work_frame));
        assert(!memcmp(&work_result.m, &after.m, sizeof g_m) &&
               !memcmp(&work_result.fpu, &after.fpu, sizeof g_x87) && work_result.bias == after.bias);
    }
}
/* Only world picking and entity interfaces are boundaries; the selection
 * callback and its inherited point/argument adapter execute lifted code. */
static void plain_pick(void)
{
    assert(g_ecx == S && arg(0) == 100 && arg(1) == 90 && !arg(2) && !arg(4));
    ++plain_picks; g_eax = plain_hit ? HIT : 0; ret(5);
}
static void plain_query(void)
{
    assert(g_ecx == HIT && arg(0) == 0x1A34F3F4u);
    MEM32(arg(1)) = HIT; SET_LO8(g_eax, 1); ret(2);
}
static void plain_entity(void) { assert(g_ecx == HIT); g_eax = 0; ret(0); }
static void plain_entry(void)
{
    assert(g_ecx == X && arg(0) == 2 && arg(1) >= 3 && arg(1) <= 5 && !arg(3));
    ++plain_calls[arg(1)]; sub_005DC6D8();
}
static void (*void_dispatch_find(uint32_t va))(void)
{
    switch(va) {
    case 0x004C7274: case 0x004C6B63: return tool_entry;
    case 0x005DC6D8: return plain_entry;
    case 0x004BFE90: return sub_004BFE90;
    case 0x005DC876: return sub_005DC876;
    case 0x010000D0: return plain_pick;
    case 0x010000E0: return plain_query;
    case 0x010000F0: return plain_entity;
    case 0x0060A25C: return sub_0060A25C;
    case 0x00609E40: return sub_00609E40;
    case 0x0060B452: return sub_0060B452;
    case 0x0060B48F: return sub_0060B48F;
    case 0x0060B176: return sub_0060B176;
    case 0x01087F32: case 0x005434F0: case 0x00596E7A: case 0x005DC767: case 0x00CAEAF0: return do_add;
    case 0x01087F3A: case 0x0060ADFD: case 0x00596E9B: case 0x005DC77E: case 0x010538C0: return do_release;
    case 0x00BD95E8: return stub_false;
    case 0x00709024: return release_widget;
    case 0x01000000: return widget;
    case 0x01000010: return manager;
    case 0x01000020: return capture_widget;
    case 0x01000030: return cursor;
    case 0x01000040: return scene_state;
    case 0x01000050: return show_cursor;
    case 0x01000060: return warp_cursor;
    case 0x01000070: return camera;
    case 0x01000080: return camera_if;
    case 0x01000090: return camera_cmd;
    case 0x010000A0: return noarg;
    case 0x010000B0: return ornament;
    case 0x010000C0: return no_parent;
    default: unexpected(va); return NULL;
    }
}
recomp_func_t void_resolve(uint32_t va) { return void_dispatch_find(va); }

static void reset(unsigned k)
{
    assert(!s2_cs_drag_busy());
    memset(memory, 0, sizeof memory);
    memset(&g_m, 0, sizeof g_m); g_dispatch_gen = epoch+1;
    g_cur_func = 0x00E71973; g_fs_base = TLS; MEM32(TLS) = 0xFFFFFFFF;
    g_esp = STK; g_stp = g_stbuf+X87_CENTRE; g_fpu_cw = 0x27F;
    ++epoch; ns += 1000000; key = k;
    rejection[0] = 0; rejection_count = 0;
    assert(!exact_refs);
    plain_hit = plain_picks = prior_result = 0; memset(plain_calls, 0, sizeof plain_calls);
    raw_block = modal_msg = bad_root = bad_view = frames = picks = stops = pans = 0;
    warm_hover_calls=warm_hover_queue=0;
    rotates = rotate_end = starts = show = warp = feedback_callbacks = 0;
    for (unsigned i = 0; i < 5; ++i) assert(!addrefs[i]);
    world = (struct cs_packet_world){.manager=M, .scene=W, .router=R+8, .root=0x1100, .hwnd=HWND, .view=V};
    windows[0] = (window_t){.hwnd=HWND, .alive=1, .visible=1, .thread=7, .w=1280, .h=720,
                            .x=30, .y=40, .wndproc=0x0066FD40, .userdata=0x100};
    window_count = 1; main_window = focus_window = HWND; capture_window = drag_capture = 0;
    memset(queues, 0, sizeof queues); queue_count = 0; pending_count = 0; pending_releases = 0; pending_cancel = 0;
    memset(mouse_buttons, 0, sizeof mouse_buttons);
    memset(vk_down, 0, sizeof vk_down);
    MEM32(M) = refs[0].vt; MEM32(R+8) = refs[1].vt; MEM32(S) = refs[2].vt;
    MEM8(M+0x1C8) = 1; MEM32(R+0x24) = W;
    MEM32(T) = refs[k == 2 ? 3 : 4].vt; MEM32(T+4) = S; MEM32(T+0x1C) = V;
    for (unsigned i = 0; i < sizeof refs/sizeof *refs; ++i) {
        MEM32(refs[i].vt+4) = refs[i].add; MEM32(refs[i].vt+8) = refs[i].release;
    }
    uint32_t vt = MEM32(T); MEM32(vt+0x38) = 0x00BD95E8; MEM32(vt+0x20) = k == 2 ? 0x004C7274 : 0x004C6B63;
    MEM32(W) = 0x011B6290; MEM32(W+4) = M;
    MEM32(MEM32(S)+0x3C) = 0x01000000; MEM32(MEM32(W)+0x18) = 0x01000010;
    MEM32(MEM32(M)+0x78) = 0x01000020; MEM32(MEM32(M)+0x7C) = 0x00709024;
    MEM32(MEM32(S)+0x48) = 0x01000030; MEM32(MEM32(S)+0xA8) = 0x01000040;
    MEM32(MEM32(M)+0x80) = 0x01000050; MEM32(MEM32(M)+0x90) = 0x01000060;
    MEM32(V) = refs[5].vt; MEM32(MEM32(V)+0x94) = 0x01000070;
    MEM32(C+4) = CVT; MEM32(CVT) = 0x01000080; MEM32(CVT+0x10) = 0x01000090;
    MEM32(MEM32(W)+8) = 0x010000A0; MEM32(MEM32(W)+0xC) = 0x010000B0;
    MEM32(MEM32(W)+0x2C) = 0x010000C0;
    MEM32(R+0x10) = Q; MEM32(Q+4) = N; MEM32(N+0x10) = 0x80000000u|key; MEM32(N+0x14) = T;
    MEM32(R+0x3C) = MEM32(R+0x4C) = MEM32(R+0x40) = MEM32(R+0x50) = BLOCK;
    MEM32(R+0x44) = MEM32(R+0x54) = BLOCK+128;
    MEM32(R+0x48) = MEM32(R+0x58) = MAP; MEM32(MAP) = BLOCK;
    MEM32(OBJECT) = 0x011C53DC;
    MEM32(0x011A53FC) = 0x3E800000; /* pinned pan displacement coefficient */
}

static void with_exact(void)
{
    MEM32(N+8) = XN; MEM32(XN+0x10) = 2; MEM32(XN+0x14) = X;
    MEM32(X) = CS_EXACT_VT; MEM32(X+4) = S;
    MEM32(CS_EXACT_VT+4) = 0x005DC767; MEM32(CS_EXACT_VT+8) = 0x005DC77E;
    MEM32(CS_EXACT_VT+0x20) = CS_EXACT_PROC; MEM32(CS_EXACT_VT+0x38) = 0x00BD95E8;
    MEM32(CS_EXACT_VT+0x44) = 0x004BFE90; MEM32(CS_EXACT_VT+0x74) = 0x005DC876;
    MEM32(MEM32(S)+0x5C) = 0x010000D0;
    MEM32(HIT) = HITVT; MEM32(HITVT) = 0x010000E0; MEM32(HITVT+0x1E0) = 0x010000F0;
}

static void native_router(int phase, int x, int y)
{
    MEM32(EVENT+4) = x; MEM32(EVENT+8) = y;
    if (phase == 3) {
        uint32_t args[] = {3,(uint32_t)x,(uint32_t)y};
        void_call_guest_this(0x0060B176, R, 3, args);
    } else {
        uint32_t args[] = {key, EVENT};
        void_call_guest_this(phase == 4 ? 0x0060B48F : 0x0060B452, R, 2, args);
    }
}

/* Model the proved synchronous, exact-pointer bridge. Native prefix and
 * listener arbitration are tested on original bytes by the Unicorn probe. */
static uint32_t void_call_guest(uint32_t va, int n, const uint32_t *p, int pops)
{
    assert(va == 0x0066FD40 && n == 4 && pops && p[0] == HWND);
    if(p[1]==0x200 && !p[2] && drag.phase==CS_DRAG_DOWN && !drag.sent && !drag.accepted){
        assert(drag.busy && retained==5 && !drag.wnd && !drag.translator && !drag.event);
        assert(!capture_window && !MEM32(M+0x30) && !MEM32(R+0x34));
        ++warm_hover_calls;
        if(warm_hover_queue)native_router(3,p[3]&0xFFFF,p[3]>>16);
        return 0;
    }
    unsigned msg = p[1], phase = msg == 0x200 ? 3 : (msg == 0x204 || msg == 0x207 ? 4 : 5);
    unsigned trans = s2_cs_drag_translator(msg);
    if (msg == modal_msg) {
        s2_cs_drag_interrupt(M);
        assert(!MEM8(T+0x29) && !MEM32(R+0x34) && !s2_cs_drag_translate_ok(msg));
    }
    if (msg != raw_block && s2_cs_drag_translate_ok(msg)) {
        if (phase == 4) {
            g_cur_func = key == 2 ? 0x0066E060 : 0x0066DFA0;
            PUSH32(g_esp, HWND); PUSH32(g_esp, RECOMP_RETADDR);
            assert(!SetCapture_impl()); ret(1);
        } else if (phase == 5) assert(ReleaseCapture_impl());
        MEM32(EVENT) = phase == 3 ? 0xD : (key == 2 ? 8 : 9) + (phase == 5 ? 3 : 0);
        uint32_t r = s2_cs_drag_raw(RAW), b, e, q;
        if (s2_cs_drag_post(RAW, OBJECT, 0x00E537C3, &b)) {
            if (s2_cs_drag_manager(OBJECT, M, EVENT, &e)) {
                if (s2_cs_drag_router(W, R+8, EVENT, &q)) native_router(phase, p[3]&0xFFFF, p[3]>>16);
                s2_cs_drag_restore(4,q);
            }
            s2_cs_drag_restore(3,e);
        }
        s2_cs_drag_restore(2,b);
        s2_cs_drag_restore(1,r);
    }
    s2_cs_drag_restore(0,trans);
    g_cur_func = 0x00E71973;
    return 0x1234;
}
static void dispatch_win32(qmsg_t m)
{
    store_msg(MSG, &m);
    assert(drag_receipt.address == MSG && drag_receipt.msg.drag_serial == m.drag_serial);
    assert(dispatch_message(MSG) == 0x1234);
    assert(!drag_receipt.pending && dispatch_message(MSG) == 0); /* no second WndProc */
}
static void (*const keep_unused)(void) = noarg;
static void drain(void)
{
    g_ecx = R; uint32_t sp = g_esp;
    PUSH32(g_esp, RECOMP_RETADDR);
    sub_0060A6FF();
    assert(g_esp == sp && MEM32(TLS) == 0xFFFFFFFF);
    assert(MEM32(R+0x3C) == MEM32(R+0x4C));
    g_cur_func = 0x00E71973;
}
static qmsg_t take(unsigned phase)
{
    queue_t *q = queue_for(7); qmsg_t m;
    s2_cs_drag_tick(1);
    assert(!queue_read(q, 0, 0, 0, 0, &m));
    assert(queue_read(q, 0, 0, 0, 1, &m));
    assert(m.drag_phase == phase);
    return m;
}
static unsigned begin(void)
{
    if (key == 2) MEM8(T+0x28) = 0xC1; /* observed inactive native history */
    unsigned id = s2_cs_drag_begin(key, 100, 90, epoch);
    assert(id);
    dispatch_win32(take(4));
    assert(!MEM8(T+0x29) && capture_window == HWND && drag.slot);
    drain();
    assert(MEM8(T+0x29) && MEM32(M+0x30) == W && MEM32(R+0x34) == key && drag.owned && !drag.phase);
    return id;
}
static void clear_check(uint32_t captured)
{
    s2_cs_drag_tick(0);
    assert(!s2_cs_drag_busy() && !capture_window && !drag_capture && !queue_for(7)->drag_owed && !queue_for(7)->mouse_keys);
    assert(!MEM8(T+0x29) && (key != 2 || !MEM32(T+0x30)) && MEM32(M+0x30) == captured && !MEM32(R+0x34));
    for (unsigned i = 0; i < 5; ++i) assert(!addrefs[i]);
    assert(!exact_refs);
    if (key == 4) assert(!MEM32(T+0x3C) && !MEM32(T+0x38) && !MEM8(S+0x88) && show == 0);
}
int main(void)
{
    /* Exercise every tool/ref gate independently, before guest ownership.
     * The old happy-path fixture could not distinguish any of these failures. */
    for (unsigned k = 2; k <= 4; k += 2) for (int cause = 0; cause < 12; ++cause) {
        reset(k);
        const char *reason;
        if (cause == 0) { MEM32(N+0x10) = k; reason = "exact-binding"; }
        else if (cause == 1) { MEM32(N+0x14) = 0; reason = "missing-high-binding"; }
        else if (cause == 2) { MEM32(N+0x14) = sizeof memory - 4; reason = "tool-readable"; }
        else if (cause == 3) { MEM32(T) = 0; reason = "tool-vtable"; }
        else if (cause == 4) { MEM32(T+4) = 0; reason = "attachment"; }
        else if (cause == 5) { MEM8(T+0x29) = 1; reason = "active"; }
        else if (cause == 6) { MEM32(T+0x1C) = 0; reason = "view"; }
        else if (cause == 7) { if (k == 2) MEM32(T+0x30) = W; else MEM32(T+0x3C) = 1; reason = "tool-state"; }
        else if (cause == 8) { MEM32(MEM32(M)+4) = 0; reason = "reference"; }
        else if (cause == 9) { MEM32(S) = 0; reason = "reference"; }
        else if (cause == 10) { MEM32(V) = 0; reason = "reference"; }
        else { MEM32(MEM32(T)+8) = 0; reason = "reference"; }
        assert(s2_cs_drag_begin(k,100,90,epoch));
        s2_cs_drag_tick(1);
        assert(!s2_cs_drag_busy() && rejection_count == 1 && strstr(rejection, reason));
        assert(!retained && !frames && !capture_window && !MEM32(M+0x30));
        for (unsigned i = 0; i < 5; ++i) assert(!addrefs[i]);
        s2_cs_drag_tick(1); assert(rejection_count == 1);
    }
    /* CS ctor leaves +34 untouched; +38 caches a resource across gestures.
     * Neither is active ownership. Retain the +3C negative case above. */
    reset(4); MEM8(T+0x34) = 32; MEM32(T+0x38) = W;
    unsigned cached_orbit = s2_cs_drag_begin(4,100,90,epoch);
    s2_cs_drag_tick(1);
    assert(cached_orbit && !rejection_count && retained == 5 && drag.sent);
    s2_cs_drag_sample(cached_orbit, CS_DRAG_CANCEL,0,0,0,0);
    s2_cs_drag_tick(0);
    assert(!s2_cs_drag_busy() && !retained && !MEM8(T+0x29));
    assert(MEM8(T+0x34) == 32 && MEM32(T+0x38) == W);
    for (unsigned i = 0; i < 5; ++i) assert(!addrefs[i]);
    /* Dirty ctor bytes must survive DOWN, then the original skip branch
     * consumes them before the first actual orbit MOVE. */
    for (unsigned latch = 1; latch <= 184; latch += 183) {
        reset(4); MEM8(T+0x34) = (uint8_t)latch;
        unsigned dirty_orbit = begin();
        assert(MEM8(T+0x34) == latch && drag.owned);
        s2_cs_drag_sample(dirty_orbit, 3, 100,90,12,9);
        dispatch_win32(take(3)); drain();
        assert(rotates == 1 && warp == 1 && feedback_callbacks == 2 && !MEM8(T+0x34));
        s2_cs_drag_sample(dirty_orbit,5,0,0,0,0);
        dispatch_win32(take(5)); drain(); clear_check(0);
        assert(starts == 1 && rotate_end == 1);
    }
    /* A cold scene's ordinary MOVE must drain before any owned press. */
    reset(2);warm_hover_queue=1;
    unsigned cold=s2_cs_drag_begin(2,100,90,epoch);s2_cs_drag_tick(1);
    assert(cold && warm_hover_calls==1 && retained==5 && !drag.sent && !empty());
    s2_cs_drag_tick(1);assert(warm_hover_calls==1 && !drag.sent);
    drain();dispatch_win32(take(4));drain();
    assert(drag.owned && !drag.phase && warm_hover_calls==1);
    s2_cs_drag_sample(cold,CS_DRAG_UP,0,0,0,0);dispatch_win32(take(5));drain();clear_check(0);
    /* Warm-up never replays a press after cancellation, release or stale state. */
    for(int cause=0;cause<6;++cause){
        reset(2);warm_hover_queue=1;
        unsigned pending_down=s2_cs_drag_begin(2,100,90,epoch);s2_cs_drag_tick(1);
        assert(pending_down && retained==5 && !drag.sent && !empty());
        if(cause==0)s2_cs_drag_sample(pending_down,CS_DRAG_CANCEL,0,0,0,0);
        else if(cause==1)s2_cs_drag_sample(pending_down,CS_DRAG_UP,0,0,0,0);
        else if(cause==2)++epoch;
        else if(cause==3)ns+=CS_DRAG_NS;
        else if(cause==4)void_input_mouse_button(1,1);
        else MEM32(M+0x30)=Q;
        s2_cs_drag_tick(0);
        assert(!s2_cs_drag_busy() && !retained && !frames && !capture_window && !MEM8(T+0x29));
        for(unsigned i=0;i<5;++i)assert(!addrefs[i]);
        if(cause==4){void_input_pump();qmsg_t physical_press;assert(queue_read(queue_for(7),0,0,0,1,&physical_press)&&physical_press.host_mouse&&physical_press.msg==0x204);}
        else {s2_cs_drag_tick(1);assert(!queue_for(7)->count);}
        drain();assert(!frames);
    }
    /* Both map entries: actual plain DOWN returns false on ground, then
     * actual pan owns the press; MOVE and UP reach both in router order. */
    reset(2); with_exact(); unsigned both = begin();
    assert(!prior_result && plain_calls[4] == 1 && plain_picks == 1 && !exact_refs);
    assert(MEM32(X+0x14) == 100 && MEM32(X+0x18) == 90);
    s2_cs_drag_sample(both, 3, 125, 90, 0, 0); dispatch_win32(take(3)); drain();
    assert(pans == 1 && plain_calls[3] == 1 && plain_picks == 1 && !exact_refs);
    s2_cs_drag_sample(both, 5, 0, 0, 0, 0); dispatch_win32(take(5)); drain();
    assert(drag.sent == 1 && drag.accepted == 1 && drag.appended == 1 && drag.ack == 1);
    clear_check(0);
    assert(plain_calls[5] == 1 && plain_picks == 1 && stops == 1 && !picks);
    /* Original consumed-press result is forwarded unchanged: high pan never
     * arms or captures. Non-DOWN plain callback does not pick or capture. */
    reset(2); with_exact(); plain_hit = 1;
    assert(s2_cs_drag_begin(2, 100, 90, epoch)); dispatch_win32(take(4)); drain();
    assert(prior_result == 1 && plain_calls[4] == 1 && plain_picks == 1 && !drag.owned && !MEM8(T+0x29));
    clear_check(0); assert(!pans && !picks && !exact_refs);
    /* Unknown class, shared base callback with foreign derived body, stale
     * attachment, active plain tool, missing high entry; orbit is key 4. */
    for (unsigned k = 2; k <= 4; k += 2) for (int cause = 0; cause < 6; ++cause) {
        reset(k); with_exact(); MEM32(XN+0x10) = k;
        if (cause == 0) MEM32(X) = 0;
        if (cause == 1) MEM32(CS_EXACT_VT+0x44) = 0;
        if (cause == 2) MEM32(X+4) = 0;
        if (cause == 3) MEM8(X+0x10) = 1;
        if (cause == 4) MEM32(N+0x14) = 0;
        if (cause == 5 && k == 2) continue; /* known pair tested above */
        assert(s2_cs_drag_begin(k, 100, 90, epoch)); s2_cs_drag_tick(1);
        assert(!s2_cs_drag_busy() && rejection_count == 1 && !frames && !retained && !exact_refs);
        assert(strstr(rejection, "exactvt=") && strstr(rejection, "exactproc="));
        if (cause == 4 && k == 2) assert(strstr(rejection, "exactvt=011A48F0 exactproc=005DC6D8"));
        assert(strstr(rejection, cause == 4 && k == 2 ? "missing-high-binding" : "exact-binding"));
        assert(!plain_picks && !plain_calls[4] && !capture_window && !MEM32(M+0x30));
    }
    /* A replacement after preflight must reject before any router ref/call.
     * Also cover a replacement after native DOWN, settling only owned pan. */
    for (int held = 0; held <= 1; ++held) for (int changed = 0; changed < 4; ++changed) {
        reset(2); with_exact(); unsigned id;
        if (held) { id = begin(); s2_cs_drag_sample(id, 3, 125, 90, 0, 0); dispatch_win32(take(3)); }
        else { id = s2_cs_drag_begin(2, 100, 90, epoch); dispatch_win32(take(4)); }
        if (changed == 0) MEM32(X) = 0;
        if (changed == 1) MEM32(XN+0x14) = T;
        if (changed == 2) MEM32(N+0x14) = HIT;
        if (changed == 3) MEM32(N+8) = 0;
        drain(); clear_check(0);
        assert(!pans && !exact_refs && plain_calls[4] == (unsigned)held && !plain_calls[3]);
    }
    (void)keep_unused;
    /* A native hover may still be queued when the Android drag crosses slop.
     * The owner drains it normally. The producer's handle stays valid. */
    reset(2);
    native_router(3, 100, 90);
    assert(MEM32(R+0x3C) != MEM32(R+0x4C));
    unsigned delayed = s2_cs_drag_begin(2, 100, 90, epoch);
    assert(delayed);
    s2_cs_drag_tick(1);
    assert(s2_cs_drag_busy() && !drag.sent && !retained);
    drain();
    dispatch_win32(take(4)); drain();
    assert(drag.owned);
    s2_cs_drag_sample(delayed, CS_DRAG_MOVE, 120, 90, 0, 0);
    s2_cs_drag_sample(delayed, CS_DRAG_UP, 0, 0, 0, 0);
    dispatch_win32(take(3)); drain();
    assert(pans == 1 && !picks);
    dispatch_win32(take(5)); drain(); clear_check(0);
    assert(!picks && stops == 1);
    for (int dx = 8; dx <= 9; ++dx) {
        reset(2); unsigned id = begin();
        s2_cs_drag_sample(id, 3, 100+dx, 90, 0, 0);
        dispatch_win32(take(3)); drain();
        assert(MEM8(T+0x28) == (dx == 9) && pans == (dx == 9));
        unsigned old = stops;
        s2_cs_drag_sample(id, 5, 0, 0, 0, 0);
        dispatch_win32(take(5)); drain(); clear_check(0);
        assert(!picks && stops == old + (dx == 9) && !MEM8(T+0x28) && frames == 3);
    }
    reset(2); native_router(4, 100, 90); drain(); native_router(3,108,90); drain();
    native_router(5,108,90); drain(); assert(picks == 1 && !MEM32(M+0x30));
    reset(4); unsigned id = begin();
    s2_cs_drag_sample(id, 3, 100, 90, 12, 9);
    dispatch_win32(take(3)); drain(); dispatch_win32(take(3)); drain();
    assert(rotates == 2 && warp == 2 && feedback_callbacks == 2 && pending_count == 0 && !MEM8(T+0x34));
    s2_cs_drag_sample(id, 5, 0, 0, 0, 0); dispatch_win32(take(5)); drain(); clear_check(0);
    assert(starts == 1 && rotate_end == 1 && frames == 4);
    for (unsigned k = 2; k <= 4; k += 2) for (int cause = 0; cause < 10; ++cause) {
        reset(k); if (k == 2) with_exact(); id = begin();
        if (cause == 0) { /* raw up veto */
            raw_block = k == 2 ? 0x205 : 0x208;
            s2_cs_drag_sample(id, 5, 0, 0, 0, 0); dispatch_win32(take(5));
        } else if (cause == 1) { /* modal capture transfer before callback */
            fixture_capture(Q); s2_cs_drag_interrupt(M);
        } else if (cause == 2) { /* popped/move hasn't reached tool when root changes */
            s2_cs_drag_sample(id, 3, 120, 90, 20, 0);
            dispatch_win32(take(3)); bad_root = 1; drain();
        } else if (cause == 3) { /* coalescing identical owned -> unowned replacement */
            s2_cs_drag_sample(id, 3, 120, 90, 20, 0);
            dispatch_win32(take(3)); uint32_t slot = drag.slot;
            native_router(3, 120, 90);
            assert(drag.abort && !drag.slot && MEM32(R+0x3C) == slot);
            clear_check(0);
            drain(); /* unrelated replacement survives; inactive tool can't move */
        } else if (cause == 4) { /* physical press delivered after stale cleanup */
            void_input_mouse_button(1, 1); s2_cs_drag_tick(0); void_input_pump(); qmsg_t m;
            assert(queue_read(queue_for(7), 0, 0, 0, 1, &m) && m.msg == 0x204 && m.host_mouse);
            assert(!MEM8(T+0x29) && !capture_window && queue_for(7)->mouse_keys == 2);
            void_input_mouse_button(1, 0); void_input_pump(); assert(queue_read(queue_for(7),0,0,0,1,&m));
        } else if (cause == 5) { /* no Win32 queue space for up */
            queue_for(7)->count = 1023;
            s2_cs_drag_sample(id, 5, 0, 0, 0, 0); s2_cs_drag_tick(1);
            assert(queue_for(7)->count == 1023); queue_for(7)->count = 0;
        } else if (cause == 6) { /* pre-DispatchMessage filter consumed the working MSG */
            s2_cs_drag_sample(id, 3, 120, 90, 20, 0); (void)take(3);
            s2_cs_drag_dispatched(id);
        } else if (cause == 8) { /* native transfer away/back is not our capture */
            fixture_capture(Q); fixture_capture(W);
        } else if (cause == 9) { /* original detach completes orbit, pan needs pre-detach help */
            g_ecx = T; PUSH32(g_esp, RECOMP_RETADDR);
            if (k == 2) sub_004C6518(); else sub_004C6B53();
            assert(g_esp == STK && !MEM32(T+4) && !MEM8(T+0x29));
        } else { /* explicit ACTION_CANCEL with a pending owned move */
            s2_cs_drag_sample(id, 3, 120, 90, 20, 0); dispatch_win32(take(3));
            s2_cs_drag_sample(id, 6, 0, 0, 0, 0);
        }
        clear_check(cause == 1 ? Q : cause == 8 ? W : 0);
        assert(!picks && !pans && !rotates && (k != 4 || rotate_end == 1));
    }
    reset(2); id = begin();
    s2_cs_drag_sample(id, 3, 109,90,0,0); store_msg(MSG, &(qmsg_t){0});
    qmsg_t wrong_pump = take(3); store_msg(MSG, &wrong_pump);
    g_cur_func = 0x00405417;
    assert(dispatch_message(MSG) == 0 && dispatch_message(MSG) == 0);
    g_cur_func = 0x00E71973; clear_check(0); assert(!pans && !picks);
    reset(2); id = begin(); modal_msg = 0x200;
    s2_cs_drag_sample(id, 3, 109,90,0,0); dispatch_win32(take(3));
    clear_check(0); assert(!pans && !picks && !stops);
    reset(2); id = begin();
    s2_cs_drag_sample(id, 3, 109,90,0,0); dispatch_win32(take(3)); drain();
    assert(pans == 1 && !stops);
    bad_view = 1; clear_check(0);
    assert(!stops && !picks && !MEM8(T+0x28)); /* no stop on the selected replacement */
    reset(4); id = begin(); bad_view = 1; clear_check(0); assert(!rotate_end);
    reset(2);
    id = s2_cs_drag_begin(2,100,90,epoch); assert(id);
    queue_for(7)->count = 1023; s2_cs_drag_tick(1);
    assert(!drag.sent && !MEM8(T+0x29)); ns += CS_DRAG_NS; s2_cs_drag_tick(0); clear_check(0);
    puts("Castaway native drag: production ledger/transport and lifted selection/pan/orbit bodies PASS");
}
