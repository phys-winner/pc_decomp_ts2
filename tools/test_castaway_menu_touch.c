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
#include <string.h>
#include <time.h>

#define VOID_HAS_CASTAWAY 1
#define S2_TOUCH_MODAL 1u
#define S2_TOUCH_LOADING 16u
#define S2_TOUCH_TOWN 64u
#define S2_TOUCH_LIVE 128u
#define S2_TOUCH_BUY 256u
#define S2_TOUCH_BUILD 512u
#include "sims2_cs_drag.h"
#ifdef FIXTURE_PACKET
#include "input.h"
#endif
int s2_cs_drag_busy(void) { return 0; }
void s2_cs_drag_interrupt(uint32_t manager) { (void)manager; }
/* This fixture has buttons/world windows, no editable text widgets. The
 * complete production text owner/session is exercised by check_castaway_text. */
int s2_touch_cs_text_editable(uint32_t window) { (void)window; return 0; }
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
static void mock_lock(int *lock) { assert(!*lock); *lock = 1; }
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
static uint32_t chosen = BUTTON;
static unsigned host_context, modal_depth, modal_enters, modal_leaves;
static int pick_x, pick_y, pick_pending, pick_result;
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
static uint64_t void_input_cs_idle_generation(void) { return 1; }
static int void_input_cs_position(uint64_t gen, int w, int h, int x, int y)
{ (void)gen; (void)w; (void)h; (void)x; (void)y; return 0; }
static uint32_t void_cs_input_window(void) { return 0; }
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
#ifdef S2_CS_CAMERA_REVIEW
static int void_vm_writable(uint32_t a, uint32_t n) { return a < sizeof mem && void_vm_readable(a, n); }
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
    assert(va == 0x006CB8D4 && self == ROOT && n == 2 && args[0] == 11 && args[1] == 19);
    ++native_picks;
    if (in_pick) in_pick();
    g_eax = chosen; g_ecx = 0x55;
    return chosen;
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
static int input_lock, pump_lock;
static unsigned wire_count;
static struct { uint32_t msg, wparam, lparam; } wire[512];
static void s2_touch_pump(void) {}
static uint32_t void_window_main(void) { return 1; }
static void void_post_message(uint32_t hwnd, uint32_t msg, uint32_t wparam, uint32_t lparam)
{
    assert(hwnd == 1 && pump_lock && !input_lock && wire_count < 512);
    wire[wire_count].msg = msg;
    wire[wire_count].wparam = wparam;
    wire[wire_count++].lparam = lparam;
}
#define void_cs_post_input void_post_message
static void void_cs_post_recenter(uint32_t hwnd, uint32_t wp, uint32_t lp) { void_post_message(hwnd, 0x200, wp, lp); }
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
static int mock_wait(int *cond, int *lock, const struct timespec *ts)
{
    assert(cond == &pick_ready && lock == &pick_lock && *lock);
    assert(ts->tv_sec == 2 && ts->tv_nsec == 250000000);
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
    assert(!pick_lock && !pick_pending && pick_done == serial && pick_result == kind);
    assert(pick_point == (UINT64_C(19) << 32 | 11));
    cs_touch.waiting = 0;
}
static void pick(int kind, int calls)
{
    g_ecx = 44; g_esp = STACK; g_eax = 33;
    unsigned serial = queue();
    int count = native_picks, notifications = broadcasts;
    cs_touch_barrier(serial);
    consume(serial, kind);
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
static void void_log(const char *fmt, ...) { (void)fmt; }
static void s2_touch_pump(void) {}
uint32_t void_window_main(void);
void void_post_message(uint32_t hwnd, uint32_t msg, uint32_t wp, uint32_t lp);
/* INSERT POINT TRANSPORT HERE */
#include "fixtures/castaway_point_packets.h"
#endif

int main(void)
{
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
    MEM32(MANAGER + 0x30) = BUTTON; pick(0, 0); MEM32(MANAGER + 0x30) = 0;
    host_context = S2_TOUCH_LOADING; pick(0, 0); host_context = 0;
    MEM32(MANAGER + 0x17C) = 1; pick(0, 0); MEM32(MANAGER + 0x17C) = 0;
    in_pick = change_root; pick(0, 1); in_pick = NULL;
    pick(0, 0); MEM32(MANAGER + 0x40) = ROOT;

    unsigned old = queue();
    s2_touch_cs_invalidate(); consume(old, 0);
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
