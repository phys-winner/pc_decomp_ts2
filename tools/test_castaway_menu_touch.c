/* The runner inserts the proposed C implementation between the mocks and tests. */
#include <assert.h>
double s2_ui_factor(void) { return 1.0; }
static void void_log(const char *format, ...);
#ifndef FIXTURE_PACKET
static void void_log(const char *format, ...) { (void)format; }
#endif
#include <math.h>
#include <stdint.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define VOID_HAS_CASTAWAY 1
#define S2_TOUCH_MODAL 1u
#define S2_TOUCH_OPTIONS 2u
#define S2_TOUCH_LOADING 16u
#define S2_TOUCH_TOWN 64u
#define S2_TOUCH_LIVE 128u
#define S2_TOUCH_BUY 256u
#define S2_TOUCH_BUILD 512u
#include "sims2_cs_drag.h"
#ifdef FIXTURE_PACKET
#include "input.h"
uint32_t void_window_main(void);
#endif

uint32_t s2_reward_thumbnail(uint32_t w,uint32_t m){(void)w;(void)m;return 0;}
int s2_reward_info(uint32_t t,uint32_t m){(void)t;(void)m;return 0;}
void s2_reward_track(uint32_t t){(void)t;}

int s2_cs_drag_busy(void) { return 0; }
void s2_cs_drag_interrupt(uint32_t manager) { (void)manager; }
/* This fixture has buttons/world windows, no editable text widgets. The
 * complete production text owner/session is exercised by check_castaway_text. */
int s2_touch_cs_text_editable(uint32_t window) { (void)window; return 0; }
static unsigned fill_cancel_calls;
#ifndef FIXTURE_PACKET
uint64_t void_input_generation(void) { return 1; }
int void_input_point_if_generation(int x,int y,int detents,uint64_t generation)
{ (void)x;(void)y;(void)detents;(void)generation;return 0; }
#endif
void s2_fill_cancel(void){++fill_cancel_calls;}
void s2_touch_cancel_text(void) {}
void s2_touch_text_pump(uint32_t manager) { (void)manager; }
void s2_touch_text_owner(unsigned kind, unsigned serial, uint32_t manager)
{ (void)kind; (void)serial; (void)manager; assert(0); }
void s2_cs_text_native_changed(void);
unsigned s2_touch_cs_text_click(uint32_t hwnd, uint32_t msg, uint32_t point);
void s2_touch_cs_text_clicked(unsigned click);
#ifdef FIXTURE_PACKET
uint32_t void_cs_text_window(uint32_t *userdata, int idle);
#else
uint32_t void_cs_text_window(uint32_t *userdata, int idle)
{ (void)userdata; (void)idle; return 0; }
#endif
#ifdef FIXTURE_PACKET
int s2_cs_drag_pump(void) { return 0; }
int s2_cs_drag_defer(void) { return 0; }
int s2_cs_drag_take(unsigned id, int phase, int x, int y)
{ (void)id; (void)phase; (void)x; (void)y; assert(0); return 0; }
void s2_cs_drag_dispatched(unsigned id) { (void)id; assert(0); }
int s2_cs_drag_owned_warp(int x, int y) { (void)x; (void)y; return 0; }
#else
uint32_t void_cs_drag_window(unsigned id) { (void)id; return 0; }
#endif
#define pthread_mutex_lock mock_lock
#define pthread_mutex_unlock mock_unlock
#define pthread_cond_broadcast mock_broadcast
static int pick_lock, pick_ready, broadcasts;
#ifdef FIXTURE_PACKET
static int user_lock;
#endif
static void mock_lock(int *lock) {
#ifdef FIXTURE_PACKET
    if (lock == &pick_lock) assert(!user_lock);
#endif
    assert(!*lock); *lock = 1;
}
static void mock_unlock(int *lock) { assert(*lock); *lock = 0; }
static void mock_broadcast(int *cond) { assert(cond == &pick_ready && pick_lock); ++broadcasts; }

static uint32_t mem[0x4000 / 4], rdata[0x120000 / 4], owner_cache;
static int no_guest;
static void *ptr(uint32_t addr)
{
    assert(!no_guest);
    if (addr == 0x014440ECu) return &owner_cache;
    if (addr >= 0x01195000u) {
        addr -= 0x01195000u;
        assert(addr < sizeof rdata);
        return (uint8_t *)rdata + addr;
    }
    assert(addr < sizeof mem);
    return (uint8_t *)mem + addr;
}
#define GPTR(a) ptr(a)
#define MEM32(a) (*(uint32_t *)ptr(a))
#define MEM8(a) (*(uint8_t *)ptr(a))
static int void_vm_readable(uint32_t a, uint32_t n)
{
    assert(!no_guest);
    return (a == 0x014440ECu && n <= 4) || (a >= 0x100 && (uint64_t)a + n <= sizeof mem) ||
        (a >= 0x01195000u && (uint64_t)a + n <= 0x01195000u + sizeof rdata);
}

enum { MANAGER = 0x100, ROOT = 0x300, BUTTON = 0x400, WINDOW = 0x500,
       OTHER = 0x600, INNER = 0x700, STACK = 0x1E00, LIST = 0x850, HEAD = 0x860 };
static uint32_t g_ecx, g_esp, g_eax, g_flags, thread_id = 7;
#ifdef FIXTURE_PACKET
static uint32_t g_cur_func;
#endif
static int castaway = 1, has_picker = 1, native_picks, width = 800, height = 600;
static uint32_t chosen = BUTTON, cover, under; /* under: what the picker finds while the window cover is hidden */
static unsigned host_context, modal_depth, modal_enters, modal_leaves;
static int pick_x, pick_y, pick_pending, pick_result;
static int pick_radius;
static _Atomic int cs_floor_touched;
static unsigned pie_pick_logs;
static unsigned pick_done, pick_serial;
static uint64_t pick_point;
static _Atomic unsigned cas_pan_epoch;
static unsigned s2_touch_context(void);
static unsigned s2_touch_layout_epoch(void) { return atomic_load(&cas_pan_epoch); }
static int s2_is_castaway(void) { return castaway; }
static uint32_t void_thread_id(void) { return thread_id; }
#ifndef FIXTURE_PACKET
static void void_input_screen_size(int *w, int *h) { *w = width; *h = height; }
static int16_t void_input_key_state(uint32_t vk) { (void)vk; return 0; }
void void_input_key(uint32_t vk, int down) { (void)vk; (void)down; }
#else
static int s2_is_stories(void) { return castaway; }
#endif
static uint64_t ns = 500000000, paused;
static uint64_t void_monotonic_ns(void) { return ns; }
static uint64_t void_audio_pause_state(void) { return paused; }
#ifdef FIXTURE_PACKET
static int cs_shift_depth;
static uint32_t packet_service, packet_view;
static uint32_t void_call_guest(uint32_t va, int n, const uint32_t *args, int pops)
{
    assert(!pick_lock && !no_guest && !pops && !n && !args && va == 0x0042CE9Fu);
    g_flags = 0x200;
    return packet_service;
}
#else
static int void_input_cs_point_barrier(unsigned serial) { (void)serial; return 0; }
static uint64_t void_input_cs_point_generation(uint32_t keys) { return !keys; }
static uint32_t void_input_cs_held_keys(void) { return 0; }
static int void_input_cs_position(uint64_t gen, int w, int h, int x, int y)
{ (void)gen; (void)w; (void)h; (void)x; (void)y; return 0; }
static uint32_t void_cs_input_window(void) { return 0; }
uint32_t void_cs_point_window(unsigned serial) { (void)serial; return 0; }
static int void_cs_queue_point(unsigned serial, int x, int y, int detents)
{ (void)serial; (void)x; (void)y; (void)detents; return 0; }
#ifndef S2_CS_CAMERA_REVIEW
static uint32_t void_call_guest(uint32_t va, int n, const uint32_t *args, int pops)
{ (void)va; (void)n; (void)args; (void)pops; assert(0); return 0; }
#endif
#endif
static unsigned void_begin_modal_messages(void) { ++modal_enters; return modal_depth++; }
static void void_end_modal_messages(unsigned old) { assert(modal_depth == old + 1); ++modal_leaves; modal_depth = old; }
static void dummy(void) {}
static int void_vm_writable(uint32_t a, uint32_t n) { return a < sizeof mem && void_vm_readable(a, n); }
#ifdef S2_CS_CAMERA_REVIEW
static uint32_t camera_thiscall(uint32_t, uint32_t, int, const uint32_t *);
static uint32_t void_call_guest(uint32_t, int, const uint32_t *, int);
static int camera_dispatch(uint32_t);
#ifdef FIXTURE_GRANT
static int fixture_route_grant(uint32_t);
#endif
#endif
static void (*void_dispatch_find(uint32_t address))(void)
{
    assert(!no_guest);
    if (address == 0x0066FD40u) return dummy; /* registered CS WndProc, checked by text/window preflight */
    if (address == 0x006C7F62u) return dummy; /* slot 0 of a lesson row, 0121E030 */
#ifdef S2_CS_CAMERA_REVIEW
    if (address != 0x006CB8D4) return camera_dispatch(address) ? dummy : NULL;
#endif
#ifdef FIXTURE_PACKET
    if (address == 0x0042CE9Fu || address == 0x00F00001u) return dummy;
#endif
    assert(address == 0x006CB8D4);
    return has_picker ? dummy : NULL;
}
static void (*in_pick)(void), (*in_init)(void), (*in_modal)(void), (*in_shutdown)(void);
typedef struct { uint32_t ecx, esp, eax, flags; } void_regs;
static void void_regs_save(void_regs *r) { *r = (void_regs){g_ecx, g_esp, g_eax, g_flags}; }
static void void_regs_load(const void_regs *r) { g_ecx = r->ecx; g_esp = r->esp; g_eax = r->eax; g_flags = r->flags; }
enum { EXIT_X = 131, EXIT_Y = 141 };
static uint32_t exit_hit;
static int exit_picks;
static uint32_t void_call_guest_this(uint32_t va, uint32_t self, int n, const uint32_t *args)
{
    assert(!no_guest && !pick_lock);
    g_flags = 0x8D5;
#ifdef S2_CS_CAMERA_REVIEW
    if (va != 0x006CB8D4) return camera_thiscall(va, self, n, args);
#endif
#ifdef FIXTURE_PACKET
    if (va == 0x00F00001u) { assert(self == packet_service && !n && !args); return packet_view; }
#endif
    if (va == 0x006CB8D4 && self == ROOT && n == 2 && args[0] == EXIT_X && args[1] == EXIT_Y) {
        ++exit_picks; g_eax = exit_hit; g_ecx = 0x55; return exit_hit;
    }
    assert(va == 0x006CB8D4 && self == ROOT && n == 2 && args[0] == 11 && args[1] == 19);
    ++native_picks;
    if (in_pick) in_pick();
    g_eax = cover && !(MEM32(cover + 0xD8) & 1) ? under : chosen; g_ecx = 0x55;
    return g_eax;
}

static void cs_touch_barrier(unsigned serial);
static unsigned marker;
static int accepted = 1, timed_out;
static void (*during_wait)(void);
#define CLOCK_REALTIME 0
#define CLOCK_MONOTONIC 1
#define clock_gettime mock_clock_gettime
#define pthread_cond_timedwait mock_wait
static int mock_clock_gettime(int clk, struct timespec *ts)
{
    assert(clk == CLOCK_REALTIME || clk == CLOCK_MONOTONIC);
    *ts = (struct timespec){1, 750000000};
    return 0;
}
#ifdef FIXTURE_GRANT
#define VOID_TOUCH_QUERY_MESSAGE 0x7FFF0001u
#define VOID_TOUCH_QUERY_COOKIE 0x53325451u
#define VOID_CS_POINT_COOKIE 0x43535054u
static int input_lock, pump_lock;
static unsigned wire_count;
static struct { uint32_t msg, wparam, lparam; } wire[512];
static void s2_touch_pump(void) {}
static uint32_t void_window_main(void) { return 1; }
static int void_post_input_click(uint32_t h,uint32_t p,uint32_t k,unsigned s){
    (void)h;(void)p;(void)k;(void)s;assert(0);return 0;
}
static int void_post_message(uint32_t hwnd, uint32_t msg, uint32_t wparam, uint32_t lparam)
{
    assert(hwnd == 1 && pump_lock && !input_lock && wire_count < 512);
    wire[wire_count].msg = msg;
    wire[wire_count].wparam = wparam;
    wire[wire_count++].lparam = lparam;
    return 1;
}
#define void_cs_post_input void_post_message
static void void_cs_post_recenter(uint32_t hwnd, uint32_t wp, uint32_t lp) { void_post_message(hwnd, 0x200, wp, lp); }
void s2_touch_cs_drop_point(unsigned serial);
void s2_touch_cs_drop_marker(unsigned serial);
/* INSERT INPUT FIFO HERE */
#endif
#ifndef FIXTURE_PACKET
static
#endif
int void_input_touch_barrier(unsigned serial)
{
    assert(pick_lock);
    marker = serial;
#ifdef FIXTURE_GRANT
    return accepted && fifo_touch_barrier(serial);
#else
    return accepted;
#endif
}
unsigned s2_touch_cs_world_context(void);
static int mock_wait(int *cond, int *lock, const struct timespec *ts)
{
    assert(cond == &pick_ready && lock == &pick_lock && *lock);
    /* 0.5 s; in Buy and Build mode 1 s: the last click and the lot's rebuild can be ahead in the queue. */
    assert(ts->tv_sec == 2 && ts->tv_nsec == (s2_touch_cs_world_context() & (S2_TOUCH_BUY | S2_TOUCH_BUILD) ? 750000000 : 250000000));
    if (timed_out) return 1;
    mock_unlock(lock);
    int producer = no_guest;
    no_guest = 0;
    if (during_wait) during_wait();
    cs_touch_barrier(marker);
    no_guest = producer;
    mock_lock(lock);
    return 0;
}

/* These independent routes are outside this menu fixture. */
static unsigned posted;
#define S2_TOUCH_CAS 4u
#define S2_TOUCH_FOCUSED_TEXT 1024u
uint32_t s2_touch_cs_owner_manager(void);
unsigned s2_cs_tracked_mode(uint32_t owner){(void)owner;return 0;}
static int cs_qa_trace_enabled(void){return 0;}
#ifndef FIXTURE_PACKET
static int void_input_active(void){return 0;}
#ifndef FIXTURE_GRANT
__attribute__((unused)) static uint32_t void_window_main(void){return 1;}
__attribute__((unused)) static void void_cs_post_input(uint32_t h,uint32_t m,uint32_t w,uint32_t l)
{(void)h;(void)m;(void)w;(void)l;++posted;}
#endif
#endif
static uint32_t touch_open_pie(uint32_t m,uint32_t r){(void)m;(void)r;return 0;}
static int touch_pie_pick(uint32_t p,uint32_t m,int *x,int *y,int s)
{(void)p;(void)m;(void)x;(void)y;(void)s;assert(0);return 0;}
static int touch_pie_outside(uint32_t p,uint32_t r,int *x,int *y)
{(void)p;(void)r;(void)x;(void)y;assert(0);return 0;}

/* Host state the Legacy half of the drawer exit reads. */
static uint32_t legacy_mouse_hit;
static uint32_t s2_touch_owner_manager(void) { return MANAGER; }
static uint32_t s2_ui_mouse_pick(uint32_t root, int x, int y)
{ assert(root == ROOT && x == EXIT_X && y == EXIT_Y); return legacy_mouse_hit; }
static int touch_ui_button(uint32_t window) { return (MEM32(window + 0xE8) & 3) == 3; }
static void touch_window_center(uint32_t window, double factor, int *x, int *y);
static uint64_t fixture_tool;
static uint64_t s2_touch_tool_token(void) { return fixture_tool; }
static int s2_touch_tool(void) { return (int)(uint32_t)fixture_tool; }
/* INSERT PROPOSED CODE HERE */

static unsigned s2_touch_context(void) { return host_context | (s2_touch_cs_modal_active() ? S2_TOUCH_MODAL : 0); }
static uint32_t init_result = 0xABCD0001;
void sub_00708A93_lifted(void)
{
    assert(!pick_lock && g_ecx == MANAGER + 4 && g_esp == STACK);
    if (in_init) in_init();
    g_eax = init_result; g_esp = STACK + 4;
}
void sub_00708B5B_lifted(void)
{
    assert(!pick_lock && g_esp == STACK);
    if (in_shutdown) in_shutdown();
    g_eax = 0x33333333; g_esp += 4;
}
void sub_00709813_lifted(void)
{
    assert(!pick_lock && g_ecx == MANAGER && g_esp == STACK && modal_depth);
    uint32_t previous = MEM32(MANAGER + 0x38);
    MEM32(MANAGER + 0x38) = MEM32(g_esp + 4);
    ++MEM32(MANAGER + 0x17C);
    in_modal();
    --MEM32(MANAGER + 0x17C);
    MEM32(MANAGER + 0x38) = previous;
    g_eax = 0x87654321; g_esp = STACK + 8;
}

static void touch_window_center(uint32_t window, double factor, int *x, int *y) { s2_pie_center(window, factor, x, y); }
static unsigned drawer_context;
unsigned s2_cs_controls_context(uint32_t manager, uint32_t root)
{ assert(manager == MANAGER && root == ROOT && !pick_lock); return drawer_context; }
static unsigned queue(void)
{
    assert(!pick_lock && !cs_touch.waiting);
    pick_x = 11; pick_y = 19;
    cs_touch.waiting = pick_pending = 1;
    void_input_screen_size(&cs_touch.width, &cs_touch.height);
    return ++pick_serial;
}
static void consume(unsigned serial, int kind)
{
    if(kind==1 && cs_touch.modal && cs_walk_button(chosen))kind|=65536;
    if(pick_result!=kind)fprintf(stderr,"consume serial=%u expected=%d result=%d chosen=%x modal=%p\n",serial,kind,pick_result,chosen,(void*)cs_touch.modal);
    assert(!pick_lock && !pick_pending && pick_done == serial && pick_result == kind);
    assert(pick_point == (UINT64_C(19) << 32 | 11));
    cs_touch.waiting = 0;
}
static void pick(int kind, int calls)
{
    g_ecx = 44; g_esp = STACK; g_eax = 33;
    unsigned serial = queue();
    /* Catalog plates get a second mouse hit beneath their broad hit. */
    if (calls && chosen && MEM32(chosen) == 0x011CC370u) ++calls;
    int count = native_picks, notifications = broadcasts;
    cs_touch_barrier(serial);
    consume(serial, kind);
    if(native_picks != count + calls || broadcasts != notifications + 1) fprintf(stderr,"pick serial=%u kind=%d chosen=%x calls=%d expected=%d notifications=%d expected=%d context=%u thread=%u\n",serial,kind,chosen,native_picks-count,calls,broadcasts-notifications,1,host_context,thread_id);
    assert(native_picks == count + calls && broadcasts == notifications + 1);
    assert(g_ecx == 44 && g_esp == STACK && g_eax == 33);
}
static void init(void)
{
    g_esp = STACK; g_ecx = MANAGER + 4;
    sub_00708A93();
    assert(g_eax == init_result && g_esp == STACK + 4);
}
static void shutdown(uint32_t manager)
{
    g_esp = STACK; g_ecx = manager + 4;
    sub_00708B5B();
    assert(g_eax == 0x33333333 && g_esp == STACK + 4);
}
static void modal(uint32_t window)
{
    g_esp = STACK; g_ecx = MANAGER; MEM32(STACK + 4) = window;
    sub_00709813();
    assert(g_eax == 0x87654321 && g_esp == STACK + 8);
}
static void inner_modal(void)
{
    assert(modal_depth == 2 && s2_touch_context() == S2_TOUCH_MODAL);
    pick(0, 1); /* hit in the outer dialog */
    MEM32(BUTTON + 0x58) = INNER;
    pick(1, 1);
    MEM32(BUTTON + 0x58) = WINDOW;
}
static unsigned entry_serial, exit_serial;
static void outer_modal(void)
{
    assert(modal_depth == 1 && s2_touch_context() == S2_TOUCH_MODAL);
    consume(entry_serial, 0);
    MEM32(BUTTON + 0x58) = ROOT;
    pick(0, 1);
    MEM32(BUTTON + 0x58) = WINDOW;
    pick(1, 1);
    in_modal = inner_modal;
    modal(INNER);
    assert(modal_depth == 1 && s2_touch_context() == S2_TOUCH_MODAL);
    pick(1, 1);
    exit_serial = queue();
}
static void teardown_modal(void) { shutdown(MANAGER); }
static unsigned fits, unfits, flyouts;
static uint32_t flyout, fit_seen;
/* The rule itself (s2_ui_flyout) is tested by check_stories_modal.py. */
int s2_cs_modal_panel(uint32_t manager, uint32_t root, uint32_t window)
{ assert(manager == MANAGER && root == ROOT); if (window != flyout) return 0; ++flyouts; return 1; }
void s2_cs_modal_fit(int enter, uint32_t window)
{
    if (!enter) { ++unfits; return; }
    ++fits; fit_seen = s2_touch_cs_owner_manager();
    assert(window != flyout);
}
static void flyout_modal(void) { assert(modal_depth == 1 && cs_touch.modal->window == WINDOW); }
static void dialog_modal(void) { assert(modal_depth == 2 && !s2_touch_cs_owner_manager()); }
static void dialog_over_modal(void)
{
    assert(modal_depth == 1 && !s2_touch_cs_owner_manager()); /* no layout tick while it is open */
    in_modal = dialog_modal; modal(INNER);
    assert(modal_depth == 1 && !s2_touch_cs_owner_manager());
}
/* The wall-view flyout keeps the enlarged HUD; dialogs, also one over the flyout, get the full layout first. */
static void flyout_tests(void)
{
    void_input_screen_size(&cs_touch.width, &cs_touch.height);
    fits = unfits = flyouts = 0;
    flyout = WINDOW; in_modal = flyout_modal; modal(WINDOW); assert(flyouts == 1 && !fits && !unfits);
    in_modal = dialog_over_modal; modal(WINDOW); assert(flyouts == 2 && fits == 1 && unfits == 1 && fit_seen == MANAGER);
    in_modal = flyout_modal; flyout = 0; modal(WINDOW); assert(fits == 2 && unfits == 2);
    /* over a dialog nothing changes: its layout is the full one already */
    in_modal = dialog_over_modal; modal(WINDOW); assert(fits == 3 && unfits == 3);
}
static void expect_cleared(void) { assert(!cs_touch.manager && !cs_touch.root && !cs_touch.thread && !cs_touch.modal); }
static void observe_concrete_root_during_init(void)
{
    assert(cs_touch.manager == MANAGER && !cs_touch.root);
    s2_touch_cs_observe();
    assert(cs_touch.root == ROOT && cs_touch.thread == thread_id);
    pick(1, 1);
}
static void change_root(void) { MEM32(MANAGER + 0x40) = ROOT + 4; }
static void teardown_pick(void) { shutdown(MANAGER); }

#ifdef S2_CS_CAMERA_REVIEW
#include "fixtures/castaway_camera_review.h"
#endif
#ifdef FIXTURE_PACKET
#include <stdarg.h>
typedef int pthread_mutex_t;
#define PTHREAD_MUTEX_INITIALIZER 0
#define VLOG(...) ((void)0)
#define WM_QUIT 0x0012u
#define WINAPI_EXPORT(dll, name, n) static uint32_t name##_impl(void)
#define ARG(n) MEM32(g_esp + 4 + 4 * (n))
static uint32_t void_tick_ms(void) { return (uint32_t)(ns / 1000000u); }
static size_t void_utf8_encode(uint32_t c, char *s) { *s = (char)c; return 1; }
static void void_wait_broadcast(void) {}
static unsigned point_refusals;
static void void_log(const char *fmt, ...) {
    if (strstr(fmt, "point marker")) ++point_refusals;
}
static void s2_touch_pump(void) {}
uint32_t void_window_main(void);
void void_post_message(uint32_t hwnd, uint32_t msg, uint32_t wp, uint32_t lp);
/* INSERT POINT TRANSPORT HERE */
#include "fixtures/castaway_point_packets.h"
#endif

/* Back with the "..." drawer open. HIDDEN and SHOWN are two HUDs with the same buttons. */
enum { HIDDEN = 0x3000, SHOWN = 0x3100, DECOY = 0x3200, EXIT = 0x3300, NODES = 0x3400, LISTS = 0x3500 };
static void drawer_children(uint32_t parent, unsigned slot, uint32_t first, uint32_t second)
{
    uint32_t head = NODES + slot * 0x30, a = head + 0x10, b = head + 0x20;
    MEM32(parent + 0x54) = LISTS + slot * 4; MEM32(LISTS + slot * 4) = head;
    MEM32(head) = first ? a : head;
    MEM32(a) = second ? b : head; MEM32(a + 8) = first;
    MEM32(b) = head; MEM32(b + 8) = second;
}
static int near_ok;
static int drawer_pick(int radius, unsigned context)
{
    drawer_context = context; pick_radius = radius; exit_picks = 0;
    unsigned serial = queue();
    g_ecx = 44; g_esp = STACK; g_eax = 33;
    cs_touch_barrier(serial);
    assert(!pick_lock && !pick_pending && pick_done == serial && g_ecx == 44 && g_esp == STACK && g_eax == 33);
    assert(pick_point == (pick_result == TOUCH_DRAWER_EXIT || near_ok ? (uint64_t)EXIT_Y << 32 | EXIT_X : UINT64_C(19) << 32 | 11));
    cs_touch.waiting = 0; pick_radius = 0; drawer_context = 0;
    return pick_result;
}
static void drawer_tests(void)
{
    const uint32_t windows[] = {HIDDEN, SHOWN, DECOY, EXIT};
    for (unsigned n = 0; n < 4; ++n) {
        uint32_t w = windows[n];
        MEM32(w) = n < 2 ? CS_ROOT_VT : 0x011CB600u; MEM32(w + 4) = MANAGER; MEM32(w + 0xD8) = MEM32(w + 0xE8) = 3;
        MEM32(w + 0x58) = n < 2 ? ROOT : n == 2 ? HIDDEN : SHOWN;
        MEM32(w + 0x24) = 101; MEM32(w + 0x28) = 111; MEM32(w + 0x2C) = 161; MEM32(w + 0x30) = 171;
    }
    MEM32(0x011CB600u + 0x2C) = 0x005B335Cu;
    MEM32(HIDDEN + 0xD8) = MEM32(HIDDEN + 0xE8) = 2; /* not visible: its button still says it is */
    drawer_children(ROOT, 0, HIDDEN, SHOWN); drawer_children(HIDDEN, 1, DECOY, 0);
    drawer_children(SHOWN, 2, EXIT, 0); drawer_children(DECOY, 3, 0, 0); drawer_children(EXIT, 4, 0, 0);
    chosen = 0; exit_hit = EXIT;
    /* A finger on a time button, which is no enlarged target itself: a neighbour within reach must not take the tap.
     * Without a button under the finger the neighbour does. */
    MEM32(BUTTON) = CS_BUTTON_VT; MEM32(BUTTON + 4) = MANAGER; MEM32(BUTTON + 0x58) = SHOWN; MEM32(BUTTON + 0xD8) = 3;
    MEM32(BUTTON + 0x24) = 1; MEM32(BUTTON + 0x28) = 9; MEM32(BUTTON + 0x2C) = 21; MEM32(BUTTON + 0x30) = 29;
    const uint32_t root_flags = MEM32(ROOT + 0xD8); MEM32(ROOT + 0xD8) = 3;
    const uint32_t root_right = MEM32(ROOT + 0x2C), root_bottom = MEM32(ROOT + 0x30); MEM32(ROOT + 0x2C) = 800; MEM32(ROOT + 0x30) = 600;
    MEM32(BUTTON + 0x10) = 0x57E01CC1u; MEM32(EXIT + 0x10) = 0x27D97B2Du;
    drawer_children(SHOWN, 2, EXIT, BUTTON); MEM32(BUTTON + 0x54) = 0;
    chosen = BUTTON; assert(drawer_pick(-400, S2_TOUCH_LIVE) == 1 && !exit_picks && pick_x == 11 && pick_y == 19);
    MEM32(BUTTON + 0x24) = 13; chosen = SHOWN;
    near_ok = 1; assert(drawer_pick(-400, S2_TOUCH_LIVE) == 1 && exit_picks == 1); near_ok = 0;
    /* "Go Down a Floor" of the main panel: the touch is noted, a hover changes nothing, any other button clears it. */
    MEM32(BUTTON + 0x24) = 1; chosen = BUTTON; MEM32(SHOWN + 0x10) = 0xF15C6B85u;
    MEM32(BUTTON + 0x10) = 0x2001; drawer_pick(-48, S2_TOUCH_LIVE); assert(cs_floor_touched);
    MEM32(BUTTON + 0x10) = 0x2002; drawer_pick(0, S2_TOUCH_LIVE); assert(cs_floor_touched);
    drawer_pick(-48, S2_TOUCH_LIVE); assert(!cs_floor_touched);
    MEM32(BUTTON + 0x10) = 0x2000; MEM32(SHOWN + 0x10) = 0x4BDEFFABu; drawer_pick(-48, S2_TOUCH_LIVE); assert(!cs_floor_touched);
    MEM32(SHOWN + 0x10) = 0; MEM32(BUTTON + 0x10) = 0; MEM32(BUTTON + 0x58) = ROOT; MEM32(BUTTON + 0x54) = 0;
    drawer_children(SHOWN, 2, EXIT, 0); chosen = 0; MEM32(ROOT + 0xD8) = root_flags; MEM32(ROOT + 0x2C) = root_right; MEM32(ROOT + 0x30) = root_bottom;
    const struct { unsigned mode; uint32_t id; } modes[] = {
        {S2_TOUCH_LIVE, 0x37D97B25u}, {S2_TOUCH_BUY, 0x67D97B2Au}, {S2_TOUCH_BUILD, 0x77D97B28u}};
    for (unsigned n = 0; n < 3; ++n) {
        MEM32(EXIT + 0x10) = MEM32(DECOY + 0x10) = modes[n].id;
        unsigned open = S2_TOUCH_OPTIONS | modes[n].mode;
        assert(drawer_pick(-1, open) == TOUCH_DRAWER_EXIT && exit_picks == 1);
        assert(drawer_pick(-2, open) == TOUCH_DRAWER_EXIT);
        assert(!drawer_pick(-48, open) && !drawer_pick(0, open));            /* a finger, a hover */
        assert(!drawer_pick(-1, modes[n].mode));                            /* the drawer is closed */
        assert(!drawer_pick(-1, S2_TOUCH_OPTIONS) && !exit_picks);          /* the map: Escape */
        assert(!drawer_pick(-1, S2_TOUCH_OPTIONS | modes[(n + 1) % 3].mode)); /* another mode's button */
        exit_hit = OTHER; assert(!drawer_pick(-1, open) && exit_picks); exit_hit = EXIT; /* covered */
        MEM32(EXIT + 0xD8) = 1; assert(!drawer_pick(-1, open)); MEM32(EXIT + 0xD8) = 3; /* disabled */
        MEM32(SHOWN + 0xD8) = 2; assert(!drawer_pick(-1, open) && !exit_picks); MEM32(SHOWN + 0xD8) = 3;
        MEM32(EXIT + 0x24) = MEM32(EXIT + 0x2C) = 9000; assert(!drawer_pick(-1, open));
        MEM32(EXIT + 0x24) = 101; MEM32(EXIT + 0x2C) = 161;
    }
    /* Create-a-Sim: the household's tab, one of two ids; its "..." is no way back. */
    const uint32_t tabs[] = {0xCCB70000u, 0xCCB70003u, 0xCCB70001u, 0xCCB70002u};
    for (unsigned n = 0; n < 4; ++n) {
        MEM32(EXIT + 0x10) = MEM32(DECOY + 0x10) = tabs[n];
        atomic_store(&cs_caf_context, S2_TOUCH_CAS);
        assert(drawer_pick(-1, S2_TOUCH_OPTIONS) == (n < 2 ? TOUCH_DRAWER_EXIT : 0));
        assert(!drawer_pick(-1, 0) && !drawer_pick(0, S2_TOUCH_OPTIONS)); /* closed; a hover */
        /* The controls context knows only the lot's panel. Here the neighborhood's panel A200 tells. */
        MEM32(HIDDEN + 0xD8) = 3; MEM32(DECOY + 0x10) = 0xA200;
        assert(drawer_pick(-1, 0) == (n < 2 ? TOUCH_DRAWER_EXIT : 0) && !drawer_pick(0, 0) && !drawer_pick(-48, 0));
        MEM32(DECOY + 0xD8) = 2; assert(!drawer_pick(-1, 0)); MEM32(DECOY + 0xD8) = 3;
        MEM32(HIDDEN + 0xD8) = 2; assert(!drawer_pick(-1, 0)); MEM32(DECOY + 0x10) = tabs[n];
        atomic_store(&cs_caf_context, 0);
        assert(!drawer_pick(-1, S2_TOUCH_OPTIONS));
    }
    /* Legacy: the town and Create-a-Sim, flags at +E8, its manager keeps the root at +44 and the capture at +34.
     * Its context has the Options bit only while a page is open; the visible panel A200 tells that the drawer or a page is. */
    const unsigned town = S2_TOUCH_TOWN;
    int x = 7, y = 8;
    uint32_t root = MEM32(MANAGER + 0x44), capture = MEM32(MANAGER + 0x34);
    MEM32(MANAGER + 0x44) = ROOT; MEM32(MANAGER + 0x34) = 0;
    MEM32(HIDDEN + 0xE8) = 3; MEM32(DECOY + 0x10) = 0xA200; MEM32(EXIT + 0x10) = 0x2BF08BECu;
    legacy_mouse_hit = EXIT; host_context = S2_TOUCH_CAS;
    for (unsigned n = 0; n < 4; ++n) {
        MEM32(EXIT + 0x10) = tabs[n]; x = 7; y = 8;
        assert(touch_drawer_exit(S2_TOUCH_CAS, MANAGER, ROOT, &x, &y) == (n < 2 ? EXIT : 0) && x == (n < 2 ? EXIT_X : 7));
        MEM32(HIDDEN + 0xE8) = 2; assert(!touch_drawer_exit(S2_TOUCH_CAS, MANAGER, ROOT, &x, &y)); MEM32(HIDDEN + 0xE8) = 3; /* closed */
    }
    assert(!touch_drawer_exit(town, MANAGER, ROOT, &x, &y));
    MEM32(EXIT + 0x10) = 0x2BF08BECu; assert(!touch_drawer_exit(S2_TOUCH_CAS, MANAGER, ROOT, &x, &y));
    /* A text field behind the drawer keeps the focus: the family's name has it when the screen opens. */
    host_context = S2_TOUCH_CAS | S2_TOUCH_FOCUSED_TEXT; MEM32(EXIT + 0x10) = tabs[0];
    assert(touch_drawer_exit(host_context, MANAGER, ROOT, &x, &y) == EXIT && x == EXIT_X && y == EXIT_Y);
    MEM32(HIDDEN + 0xE8) = 2; assert(!touch_drawer_exit(host_context, MANAGER, ROOT, &x, &y)); MEM32(HIDDEN + 0xE8) = 3;
    host_context = town | S2_TOUCH_FOCUSED_TEXT; MEM32(EXIT + 0x10) = 0x2BF08BECu;
    assert(touch_drawer_exit(host_context, MANAGER, ROOT, &x, &y) == EXIT);
    /* A page is open: the icons A240 are hidden and the context has the Options bit. */
    host_context = town | S2_TOUCH_OPTIONS; x = 7;
    assert(touch_drawer_exit(host_context, MANAGER, ROOT, &x, &y) == EXIT && x == EXIT_X);
    MEM32(HIDDEN + 0xE8) = 2; assert(!touch_drawer_exit(host_context, MANAGER, ROOT, &x, &y)); MEM32(HIDDEN + 0xE8) = 3;
    host_context = S2_TOUCH_CAS | S2_TOUCH_OPTIONS; MEM32(EXIT + 0x10) = tabs[0]; x = 7;
    assert(touch_drawer_exit(host_context, MANAGER, ROOT, &x, &y) == EXIT && x == EXIT_X);
    MEM32(EXIT + 0x10) = 0x2BF08BECu;
    host_context = town;
    assert(touch_drawer_exit(town, MANAGER, ROOT, &x, &y) == EXIT && x == EXIT_X && y == EXIT_Y);
    x = 7; y = 8;
    MEM32(HIDDEN + 0xE8) = 2; assert(!touch_drawer_exit(town, MANAGER, ROOT, &x, &y)); MEM32(HIDDEN + 0xE8) = 3; /* closed */
    MEM32(DECOY + 0xE8) = 2; assert(!touch_drawer_exit(town, MANAGER, ROOT, &x, &y)); MEM32(DECOY + 0xE8) = 3;
    MEM32(MANAGER + 0x34) = OTHER; assert(!touch_drawer_exit(town, MANAGER, ROOT, &x, &y)); MEM32(MANAGER + 0x34) = 0;
    legacy_mouse_hit = OTHER; assert(!touch_drawer_exit(town, MANAGER, ROOT, &x, &y)); legacy_mouse_hit = EXIT;
    MEM32(SHOWN + 0xE8) = 2; assert(!touch_drawer_exit(town, MANAGER, ROOT, &x, &y)); MEM32(SHOWN + 0xE8) = 3;
    const unsigned other[] = {0, S2_TOUCH_OPTIONS, S2_TOUCH_LIVE, S2_TOUCH_LIVE | S2_TOUCH_OPTIONS, town | S2_TOUCH_MODAL,
        town | S2_TOUCH_OPTIONS | S2_TOUCH_LOADING, town | S2_TOUCH_MODAL | S2_TOUCH_FOCUSED_TEXT};
    for (unsigned n = 0; n < 7; ++n) {
        host_context = other[n]; assert(!touch_drawer_exit(other[n], MANAGER, ROOT, &x, &y));
    }
    assert(x == 7 && y == 8);
    host_context = 0; MEM32(MANAGER + 0x44) = root; MEM32(MANAGER + 0x34) = capture;
    MEM32(ROOT + 0x54) = LIST; chosen = BUTTON;
}

int main(void)
{
    assert(!cs_tool_menu_queue(-1,S2_TOUCH_BUILD,0,0));
    assert(!cs_tool_menu_queue(5,S2_TOUCH_BUILD,0,0));
    assert(!cs_tool_menu_queue(9,S2_TOUCH_BUILD,0,0));
#ifdef FIXTURE_PACKET
    void_input_set_screen_size(width, height);
#endif
    MEM32(MANAGER) = CS_MANAGER_VT; MEM32(MANAGER + 4) = CS_MANAGER_INIT_VT;
    MEM32(MANAGER + 0x2C) = 1; MEM32(MANAGER + 0x40) = ROOT;
    MEM32(ROOT) = CS_ROOT_VT; MEM32(ROOT + 4) = MANAGER;
    MEM32(ROOT + 0x54) = LIST; MEM32(LIST) = HEAD; MEM32(HEAD) = HEAD;
    MEM32(CS_ROOT_VT + 0xC0) = CS_MOUSE_PICK;
    MEM32(CS_ROOT_VT + 0x2C) = MEM32(CS_BUTTON_VT + 0x2C) = 0x005B335C;
    for (uint32_t w = BUTTON; w <= INNER; w += 0x100) {
        MEM32(w) = w == BUTTON ? CS_BUTTON_VT : CS_ROOT_VT;
        MEM32(w + 4) = MANAGER; MEM32(w + 0x58) = ROOT; MEM32(w + 0xD8) = 3;
    }
    castaway = 0; init(); expect_cleared();
    castaway = 1; init_result &= ~0xFFu; init(); expect_cleared();
    init_result |= 1;
    /* Actual main-menu root, while the lifted init continuation is still live. */
    MEM32(ROOT) = 0x011CC088u;
    MEM32(0x011CC088u + 0xC0) = CS_MOUSE_PICK;
    MEM32(0x011CC088u + 0x2C) = 0x005B335C;
    in_init = observe_concrete_root_during_init; init(); in_init = NULL;
    assert(cs_touch.root == ROOT); pick(1, 1);
    /* A nearby table with the same relevant methods is still not an allowed root. */
    MEM32(ROOT) = 0x011CC08Cu;
    MEM32(0x011CC08Cu + 0xC0) = CS_MOUSE_PICK;
    MEM32(0x011CC08Cu + 0x2C) = 0x005B335C;
    init(); expect_cleared();
    MEM32(ROOT) = CS_ROOT_VT;
    in_init = teardown_pick; init(); expect_cleared(); in_init = NULL;
    init(); assert(cs_touch.root == ROOT && cs_touch.thread == thread_id);
    uint64_t point = 0;
    assert(cs_touch_query(11, 19, &point) == 1 && point == (UINT64_C(19) << 32 | 11));
    assert(cs_touch_query(-1, 19, NULL) == 0);
    accepted = 0; assert(cs_touch_query(11, 19, NULL) == 0); accepted = 1;
    timed_out = 1; assert(cs_touch_query(11, 19, NULL) == 0); timed_out = 0;
    int calls = native_picks;
    cs_touch_barrier(marker); assert(native_picks == calls);
    during_wait = s2_touch_cs_invalidate;
    assert(cs_touch_query(11, 19, NULL) == 0 && native_picks == calls);
    during_wait = NULL;
    drawer_tests();
    pick(1, 1);
    chosen = 0; pick(0, 1);
    chosen = ROOT; pick(0, 1);
    chosen = OTHER; pick(0, 1);
    /* Live island-menu buttons use the original 006D3918 window interface. */
    chosen = BUTTON; MEM32(BUTTON) = 0x011CB600u;
    MEM32(0x011CB600u + 0x2C) = 0x005B335Cu; pick(1, 1);
    MEM32(BUTTON + 0xD8) = 1; pick(0, 1); MEM32(BUTTON + 0xD8) = 3;
    MEM32(BUTTON + 4) = OTHER; pick(0, 1); MEM32(BUTTON + 4) = MANAGER;
    MEM32(0x011CB604u + 0x2C) = 0x005B335Cu;
    MEM32(BUTTON) = 0x011CB604u; pick(0, 1);
    MEM32(BUTTON) = CS_BUTTON_VT;
    /* "Learn to Play" rows (0121E030): enabled windows with a heap pointer at +E8, Legacy's
     * flag offset. Its bit 0x200000 (seen live: 08300750) must not decide about the tap. */
    MEM32(BUTTON) = 0x0121E030u; MEM32(0x0121E030u) = 0x006C7F62u;
    MEM32(0x0121E030u + 0x2C) = 0x005B335Cu;
    static const uint32_t row_data[] = {0x09573458u, 0x08300750u, 0x083018D0u, 0x082F7670u};
    for (unsigned i = 0; i < 4; ++i) {
        MEM32(BUTTON + 0x10) = i; MEM32(BUTTON + 0xD8) = 0xC907u; MEM32(BUTTON + 0xE8) = row_data[i];
        pick(1, 1);
        assert(cs_self_click(BUTTON, MANAGER, ROOT));
        assert(!i || cs_plain_target(BUTTON, MANAGER, ROOT));
        MEM32(BUTTON + 0xD8) = 0x20C907u; /* the real winflag_ignoremouse */
        assert(!cs_button_hit(BUTTON, MANAGER, ROOT, 0) && !cs_self_click(BUTTON, MANAGER, ROOT) && !cs_plain_target(BUTTON, MANAGER, ROOT));
    }
    MEM32(BUTTON) = CS_BUTTON_VT; MEM32(BUTTON + 0x10) = 0; MEM32(BUTTON + 0xD8) = 3;
    MEM32(BUTTON + 0xE8) = 0x00200781u; pick(1, 1); assert(cs_walk_button(BUTTON));
    MEM32(BUTTON + 0xE8) = 0;
    /* Right-panel tab strip: +E8 is the address of its second table, 011CB990, and that address has the bit 0x1000.
     * It is no capture flag: nothing may be posted before the player's own press. */
    MEM32(BUTTON) = 0x011CB9E0u; MEM32(0x011CB9E0u + 0x2C) = 0x005B335Cu;
    MEM32(BUTTON + 0x10) = 0xE000u; MEM32(BUTTON + 0xD8) = 0xC903u; MEM32(BUTTON + 0xE8) = 0x011CB990u;
    posted = 0; pick(1, 1); assert(!posted && cs_tab_armed);
    cs_tab_log(); assert(!cs_tab_armed);
    MEM32(BUTTON) = CS_BUTTON_VT; MEM32(BUTTON + 0x10) = 0; MEM32(BUTTON + 0xD8) = 3; MEM32(BUTTON + 0xE8) = 0;
    /* Actual pie rows are generic windows; their labels are not buttons. */
    MEM32(WINDOW) = 0x011B4A10u;
    MEM32(0x011B4A10u + 0x2C) = 0x005B335Cu;
    MEM32(INNER) = 0x011CC088u; MEM32(INNER + 0x58) = WINDOW;
    MEM32(BUTTON) = 0x011CC628u; MEM32(BUTTON + 0x58) = INNER;
    MEM32(0x011CC628u + 0x2C) = 0x005B335Cu;
    chosen = BUTTON; pick(1, 1);
    assert(!cs_button_hit(BUTTON, MANAGER, ROOT, OTHER));
    assert(cs_button_hit(BUTTON, MANAGER, ROOT, WINDOW));
    MEM32(INNER + 0x58) = ROOT; pick(0, 1); MEM32(INNER + 0x58) = WINDOW;
    MEM32(WINDOW + 0xD8) = 1; pick(0, 1); MEM32(WINDOW + 0xD8) = 3;
    MEM32(WINDOW + 4) = OTHER; pick(0, 1); MEM32(WINDOW + 4) = MANAGER;
    MEM32(0x011B4A10u + 0x2C) = 0; pick(0, 1);
    MEM32(0x011B4A10u + 0x2C) = 0x005B335Cu;
    MEM32(INNER + 0x58) = INNER; pick(0, 1); MEM32(INNER + 0x58) = WINDOW;
    MEM32(BUTTON) = 0x011CC370u; MEM32(0x011CC370u + 0x2C) = 0x005B335Cu; pick(1, 1);
    /* A nested or unrelated generic window cannot grant pie permission. */
    MEM32(BUTTON + 0x58) = WINDOW; MEM32(WINDOW + 0x58) = INNER;
    MEM32(INNER + 0x58) = ROOT; pick(0, 1);
    MEM32(WINDOW) = CS_ROOT_VT; MEM32(WINDOW + 0x58) = ROOT;
    MEM32(INNER) = CS_ROOT_VT; MEM32(INNER + 0x58) = ROOT;
    MEM32(BUTTON) = CS_BUTTON_VT; MEM32(BUTTON + 0x58) = ROOT;
    chosen = BUTTON; MEM32(BUTTON + 0xD8) = 1; pick(0, 1); MEM32(BUTTON + 0xD8) = 3;
    MEM32(BUTTON + 0x58) = OTHER; MEM32(OTHER) = CS_SCENE_VT; pick(0, 1); MEM32(BUTTON + 0x58) = ROOT;
    thread_id++; pick(0, 0); thread_id--;
    has_picker = 0; pick(0, 0); has_picker = 1;
    /* A prior released UI press still owns original capture. Keep its FIFO
     * marker pending, then resume only after the original update drops capture. */
    MEM32(MANAGER + 0x30) = BUTTON;
    unsigned release_serial=queue();int release_calls=native_picks;
    cs_touch_barrier(release_serial);
    assert(pick_pending&&cs_touch.waiting&&cs_pick_deferred==release_serial&&native_picks==release_calls);
    MEM32(MANAGER + 0x30) = 0;cs_touch_barrier(release_serial);consume(release_serial,1);
    assert(!cs_pick_deferred);
    MEM32(MANAGER + 0x30) = BUTTON;release_serial=queue();cs_touch_barrier(release_serial);
    s2_touch_cs_drop_marker(release_serial);consume(release_serial,0);
    MEM32(MANAGER + 0x30) = 0;cs_touch_barrier(release_serial);assert(native_picks==release_calls+1);
    host_context = S2_TOUCH_LOADING; pick(0, 0); host_context = 0;
    MEM32(MANAGER + 0x17C) = 1; pick(0, 0); MEM32(MANAGER + 0x17C) = 0;
    in_pick = change_root; pick(0, 1); in_pick = NULL;
    pick(0, 0); MEM32(MANAGER + 0x40) = ROOT;

    unsigned old = queue();
    unsigned old_fill_cancels=fill_cancel_calls;
    s2_touch_cs_invalidate(); assert(fill_cancel_calls>old_fill_cancels); consume(old, 0);
    unsigned current = queue();
    cs_touch_barrier(old); assert(pick_pending && pick_done == old);
    s2_touch_cs_drop_marker(old); assert(pick_pending);
    s2_touch_cs_drop_marker(current); consume(current, 0);
    current = queue();
#ifdef FIXTURE_PACKET
    ++screen_w;
#else
    ++width;
#endif
    cs_touch_barrier(current); consume(current, 0);

    flyout_tests(); modal_enters = modal_leaves = 0;
    entry_serial = queue();
    in_modal = outer_modal; modal(WINDOW);
    consume(exit_serial, 0);
    assert(!cs_touch.modal && !s2_touch_context() && !modal_depth && modal_enters == 2 && modal_leaves == 2);
    in_modal = teardown_modal; modal(WINDOW); expect_cleared();
    assert(!s2_touch_context() && modal_enters == 3 && modal_leaves == 3);
    init(); current = queue(); shutdown(OTHER); assert(pick_pending && cs_touch.root == ROOT);
    in_shutdown = expect_cleared;
    shutdown(MANAGER); consume(current, 0);
    init(); in_pick = teardown_pick; pick(0, 1); expect_cleared(); in_pick = NULL;
    puts("CS menu-touch fixture passed");
#ifdef S2_CS_CAMERA_REVIEW
    camera_tests();
#endif
#ifdef FIXTURE_PACKET
    packet_tests();
#endif
}
