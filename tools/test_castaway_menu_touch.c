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
static int pick_radius;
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

/* These independent routes are outside this menu fixture. */
#define S2_TOUCH_CAS 4u
#define S2_TOUCH_FOCUSED_TEXT 1024u
uint32_t s2_touch_cs_owner_manager(void);
unsigned s2_cs_tracked_mode(uint32_t owner){(void)owner;return 0;}
static int cs_qa_trace_enabled(void){return 0;}
#ifndef FIXTURE_PACKET
static int void_input_active(void){return 0;}
#ifndef FIXTURE_GRANT
static uint32_t void_window_main(void){return 1;}
static void void_cs_post_input(uint32_t h,uint32_t m,uint32_t w,uint32_t l)
{(void)h;(void)m;(void)w;(void)l;assert(0);}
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
static int drawer_pick(int radius, unsigned context)
{
    drawer_context = context; pick_radius = radius; exit_picks = 0;
    unsigned serial = queue();
    g_ecx = 44; g_esp = STACK; g_eax = 33;
    cs_touch_barrier(serial);
    assert(!pick_lock && !pick_pending && pick_done == serial && g_ecx == 44 && g_esp == STACK && g_eax == 33);
    assert(pick_point == (pick_result == TOUCH_DRAWER_EXIT ? (uint64_t)EXIT_Y << 32 | EXIT_X : UINT64_C(19) << 32 | 11));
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
    /* Legacy: the town only, flags at +E8, its manager keeps the root at +44 and the capture at +34.
     * Its context has no Options bit, the visible panel tells that the drawer is open. */
    const unsigned town = S2_TOUCH_TOWN;
    int x = 7, y = 8;
    uint32_t root = MEM32(MANAGER + 0x44), capture = MEM32(MANAGER + 0x34);
    MEM32(MANAGER + 0x44) = ROOT; MEM32(MANAGER + 0x34) = 0;
    MEM32(HIDDEN + 0xE8) = 3; MEM32(DECOY + 0x10) = 0xA240; MEM32(EXIT + 0x10) = 0x2BF08BECu;
    legacy_mouse_hit = EXIT; host_context = town;
    assert(touch_drawer_exit(town, MANAGER, ROOT, &x, &y) == EXIT && x == EXIT_X && y == EXIT_Y);
    x = 7; y = 8;
    MEM32(HIDDEN + 0xE8) = 2; assert(!touch_drawer_exit(town, MANAGER, ROOT, &x, &y)); MEM32(HIDDEN + 0xE8) = 3; /* closed */
    MEM32(DECOY + 0xE8) = 2; assert(!touch_drawer_exit(town, MANAGER, ROOT, &x, &y)); MEM32(DECOY + 0xE8) = 3;
    MEM32(MANAGER + 0x34) = OTHER; assert(!touch_drawer_exit(town, MANAGER, ROOT, &x, &y)); MEM32(MANAGER + 0x34) = 0;
    legacy_mouse_hit = OTHER; assert(!touch_drawer_exit(town, MANAGER, ROOT, &x, &y)); legacy_mouse_hit = EXIT;
    MEM32(SHOWN + 0xE8) = 2; assert(!touch_drawer_exit(town, MANAGER, ROOT, &x, &y)); MEM32(SHOWN + 0xE8) = 3;
    const unsigned other[] = {0, S2_TOUCH_OPTIONS, S2_TOUCH_LIVE, town | S2_TOUCH_OPTIONS, town | S2_TOUCH_MODAL,
        town | S2_TOUCH_LOADING, town | S2_TOUCH_FOCUSED_TEXT};
    for (unsigned n = 0; n < 7; ++n) {
        host_context = other[n]; assert(!touch_drawer_exit(other[n], MANAGER, ROOT, &x, &y));
    }
    assert(x == 7 && y == 8);
    host_context = 0; MEM32(MANAGER + 0x44) = root; MEM32(MANAGER + 0x34) = capture;
    MEM32(ROOT + 0x54) = LIST; chosen = BUTTON;
}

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
