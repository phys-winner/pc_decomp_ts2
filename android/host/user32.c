/* user32: window classes, one desktop of borderless top-level windows, the
 * per-thread message queues, PE string resources and the input state the
 * Android layer feeds (cursor position, key states). */
#define _GNU_SOURCE
#include "host.h"
#include "game_alert.h"
#include "sims2_pie_timing.h"
#include <wctype.h>
#include "input.h"
#include "tool_cancel.h"
#include "cursor_image.h"
#include "zip_files.h"
#ifdef VOID_HAS_CASTAWAY
#include "sims2_cs_drag.h"
#endif
#include "sims2_settings.h"
#include <strings.h>
#include <time.h>
#include <stdatomic.h>

#define U32 "user32.dll"

#define WM_NULL 0x0000
#define WM_CREATE 0x0001
#define WM_DESTROY 0x0002
#define WM_MOVE 0x0003
#define WM_SIZE 0x0005
#define WM_ACTIVATE 0x0006
#define WM_SETFOCUS 0x0007
#define WM_KILLFOCUS 0x0008
#define WM_PAINT 0x000F
#define WM_CLOSE 0x0010
#define WM_QUIT 0x0012
#define WM_ERASEBKGND 0x0014
#define WM_SHOWWINDOW 0x0018
#define WM_ACTIVATEAPP 0x001C
#define WM_SETCURSOR 0x0020
#define WM_GETMINMAXINFO 0x0024
#define WM_WINDOWPOSCHANGING 0x0046
#define WM_WINDOWPOSCHANGED 0x0047
#define WM_NCCREATE 0x0081
#define WM_NCDESTROY 0x0082
#define WM_NCCALCSIZE 0x0083
#define WM_NCACTIVATE 0x0086
#define WM_KEYDOWN 0x0100
#define WM_KEYUP 0x0101
#define WM_CHAR 0x0102
#define WM_SYSKEYDOWN 0x0104
#define WM_SYSKEYUP 0x0105
#define WM_SYSCHAR 0x0106
#define WM_SYSCOMMAND 0x0112

/* ------------------------------------------------------------- classes */
typedef struct {
    char name[128];
    uint32_t atom, wndproc, style, extra, instance, background;
    int unicode;
} wclass_t;
static wclass_t classes[64];
static int class_count;
static uint32_t next_atom = 0xC100;

typedef struct {
    uint32_t hwnd;
    wclass_t *cls;
    uint32_t wndproc, style, exstyle, instance, parent, id, userdata;
    int x, y, w, h;
    int visible, unicode, alive;
    uint32_t layout_size;
    int layout_size_valid;
    uint32_t thread;
    uint8_t extra[64];
    char title[256];
} window_t;
static window_t windows[32];
static int window_count;
static uint32_t main_window, focus_window, capture_window;
static pthread_mutex_t user_lock = PTHREAD_MUTEX_INITIALIZER;

static wclass_t *find_class(const char *name, uint32_t atom)
{
    for (int i = 0; i < class_count; ++i) {
        if (atom && classes[i].atom == atom) return &classes[i];
        if (name && !strcasecmp(classes[i].name, name)) return &classes[i];
    }
    return NULL;
}

static window_t *find_window(uint32_t hwnd)
{
    for (int i = 0; i < window_count; ++i) if (windows[i].alive && windows[i].hwnd == hwnd) return &windows[i];
    return NULL;
}

uint32_t void_window_main(void) { return main_window; }

void void_window_client_size(uint32_t hwnd, int *w, int *h)
{
    window_t *win = find_window(hwnd ? hwnd : main_window);
    *w = win ? win->w : 0;
    *h = win ? win->h : 0;
}

/* The guest string at va as UTF-8: a class atom (MAKEINTATOM) yields NULL. */
static char *class_name(uint32_t va, int wide, uint32_t *atom)
{
    *atom = 0;
    if (va < 0x10000u) { *atom = va; return NULL; }
    return wide ? void_wstr_utf8(va) : void_astr_utf8(va);
}

static uint32_t register_class(uint32_t wc, int ex, int wide)
{
    /* WNDCLASSA: style, lpfnWndProc, cbClsExtra, cbWndExtra, hInstance, hIcon,
     * hCursor, hbrBackground, lpszMenuName, lpszClassName. WNDCLASSEX has cbSize first. */
    uint32_t base = ex ? wc + 4 : wc;
    uint32_t atom;
    char *name = class_name(MEM32(base + 36), wide, &atom);
    pthread_mutex_lock(&user_lock);
    if (!name || find_class(name, 0) || class_count >= 64) {
        pthread_mutex_unlock(&user_lock);
        free(name);
        void_set_last_error(ERROR_CLASS_ALREADY_EXISTS_);
        return 0;
    }
    wclass_t *c = &classes[class_count++];
    snprintf(c->name, sizeof c->name, "%s", name);
    c->style = MEM32(base);
    c->wndproc = MEM32(base + 4);
    c->extra = MEM32(base + 12);
    c->instance = MEM32(base + 16);
    c->background = MEM32(base + 28);
    c->unicode = wide;
    c->atom = next_atom++;
    pthread_mutex_unlock(&user_lock);
    VLOG("[void] RegisterClass %s wndproc=%08X atom=%04X", name, c->wndproc, c->atom);
    free(name);
    return c->atom;
}

WINAPI_EXPORT(U32, RegisterClassA, 1) { return register_class(ARG(0), 0, 0); }
WINAPI_EXPORT(U32, RegisterClassW, 1) { return register_class(ARG(0), 0, 1); }
WINAPI_EXPORT(U32, RegisterClassExA, 1) { return register_class(ARG(0), 1, 0); }
WINAPI_EXPORT(U32, RegisterClassExW, 1) { return register_class(ARG(0), 1, 1); }

static uint32_t unregister_class(uint32_t name_va, int wide)
{
    uint32_t atom;
    char *name = class_name(name_va, wide, &atom);
    pthread_mutex_lock(&user_lock);
    wclass_t *c = find_class(name, atom);
    if (c) c->name[0] = 0, c->atom = 0;
    pthread_mutex_unlock(&user_lock);
    free(name);
    return c != NULL;
}

WINAPI_EXPORT(U32, UnregisterClassA, 2) { return unregister_class(ARG(0), 0); }
WINAPI_EXPORT(U32, UnregisterClassW, 2) { return unregister_class(ARG(0), 1); }

/* ------------------------------------------------------------ messages */
typedef struct {
    uint32_t hwnd, msg, wparam, lparam, time, x, y;
    unsigned posted; /* PostMessage/PostThreadMessage by the game */
#if defined(VOID_PETSTORIES) || defined(VOID_LIFESTORIES)
    unsigned drawing_serial;
#endif
#ifdef VOID_HAS_CASTAWAY
    unsigned host_mouse, point_serial, drag_serial, drag_phase;
#endif
} qmsg_t;
typedef struct queue {
    uint32_t thread;
    qmsg_t items[1024];
    int head, count;
    int release_slots, cancel_slot;
    unsigned reserved_buttons, refused_buttons;
#if defined(VOID_PETSTORIES) || defined(VOID_LIFESTORIES)
    unsigned drawing_owed;
    uint32_t drawing_point, drawing_keys;
    int drawing_check;
#endif
    int quit;
    uint32_t quit_code;
#ifdef VOID_HAS_CASTAWAY
    uint32_t mouse_keys;
    unsigned left_owed, drag_owed;
#endif
} queue_t;
static queue_t queues[32];
static int queue_count;
#ifdef VOID_HAS_CASTAWAY
static unsigned drag_capture;
static __thread struct { qmsg_t msg; uint32_t address, pump; int pending; } drag_receipt;
#endif
static uint32_t ui_scale_resize_size;
static __thread int ui_scale_resize_active;
static __thread int ui_scale_material_resize, ui_scale_reset_state; /* 0 no Reset yet, 1 only the size changed, 2 more */
int s2_ui_only_resize(void) { return ui_scale_resize_active; }
void s2_ui_device_reset(int dimensions_only)
{
    ui_scale_material_resize = ui_scale_resize_active && dimensions_only;
    ui_scale_reset_state = dimensions_only && ui_scale_reset_state != 2 ? 1 : 2;
}
/* A UI scale change is on its way to Reset / has reset the device and changed only the size. */
int s2_ui_reset_ahead(void) { return ui_scale_resize_active && !ui_scale_reset_state; }
int s2_ui_dimensions_reset(void) { return ui_scale_resize_active && ui_scale_reset_state == 1; }
int s2_stories_recent_pixel(int32_t lx, int32_t ly, int32_t *x, int32_t *y);
int s2_ui_take_material_resize(void)
{
    int pending = ui_scale_material_resize;
    ui_scale_material_resize = 0;
    return pending;
}

static __thread unsigned message_depth, touch_barrier_deferred, modal_message_depth;
static void timers_post_due(void);
static void timer_delivered(uint32_t hwnd, uint32_t id);

static queue_t *queue_for(uint32_t thread)
{
    for (int i = 0; i < queue_count; ++i) if (queues[i].thread == thread) return &queues[i];
    if (queue_count >= 32) return NULL;
    queues[queue_count].thread = thread;
    return &queues[queue_count++];
}

static int queue_post(uint32_t thread, uint32_t hwnd, uint32_t msg, uint32_t wp, uint32_t lp, unsigned input, int warp, unsigned posted)
{
    pthread_mutex_lock(&user_lock);
    queue_t *q = queue_for(thread);
    int limit = 1024;
#ifndef VOID_HAS_CASTAWAY
    (void)warp;
#else
    if (s2_is_castaway() && !warp) --limit; /* reserve one native warp feedback */
#endif
    /* Split left presses reserve both Cancel and Up, including double clicks.
     * Either can use its slot even when recenter feedback took the spare. */
    int skip = 0;
    if (q && input && msg == VOID_TOUCH_QUERY_MESSAGE && wp == VOID_TOOL_CANCEL_COOKIE && q->cancel_slot) {
        q->cancel_slot = 0;
        --q->release_slots;
        limit = 1024;
    } else if (q && input && msg >= 0x201 && msg <= 0x209) {
        unsigned bit = 1u << ((msg - 0x201) / 3);
        if ((msg - 0x201) % 3 == 1) {
            if (q->reserved_buttons & bit) {
                q->reserved_buttons &= ~bit;
                --q->release_slots;
                if (bit == 1) {
                    q->release_slots -= q->cancel_slot;
                    q->cancel_slot = 0;
                }
                limit = 1024;
            } else if (q->refused_buttons & bit) {
                q->refused_buttons &= ~bit;
                skip = 1;
            }
        } else if (!(q->reserved_buttons & bit)) {
            if (q->count + q->release_slots > limit - 2 - (bit == 1)) {
                q->refused_buttons |= bit;
                void_log("[touch-drop] User32 full; refused button pair %04X", msg);
                skip = 1;
            } else {
                q->reserved_buttons |= bit;
                q->release_slots += 1 + (bit == 1);
                if (bit == 1) q->cancel_slot = 1;
            }
        }
    }
    int accepted = q && !skip && q->count + q->release_slots < limit;
    if (accepted) {
        qmsg_t *m = &q->items[(q->head + q->count++) % 1024];
        *m = (qmsg_t){.hwnd = hwnd, .msg = msg, .wparam = wp, .lparam = lp, .time = void_tick_ms(), .posted = posted};
#ifdef VOID_HAS_CASTAWAY
        m->host_mouse = input && msg >= 0x0200u && msg <= 0x020Au;
#endif
        if (input && msg >= 0x0200u && msg <= 0x020Au) {
            int x = (int16_t)lp, y = (int16_t)(lp >> 16);
            m->x = x; m->y = y;
#ifdef VOID_HAS_CASTAWAY
            if (warp) {
                window_t *w = find_window(hwnd);
                if (w) m->lparam = (uint32_t)(uint16_t)(y - w->y) << 16 | (uint16_t)(x - w->x);
            }
#endif
        } else void_input_cursor(&m->x, &m->y);
    } else if (q && !skip) {
        void_log("[void] message queue of thread %u is full; dropped %04X", thread, msg);
    }
    pthread_mutex_unlock(&user_lock);
    void_wait_broadcast();
    return accepted;
}

static void queue_push(uint32_t thread, uint32_t hwnd, uint32_t msg, uint32_t wp, uint32_t lp)
{
    queue_post(thread, hwnd, msg, wp, lp, 0, 0, 0);
}

/* A second press of the same button within the double-click time (500 ms)
 * and rectangle (4x4, SM_CXDOUBLECLK) becomes WM_xBUTTONDBLCLK for a window
 * whose class has CS_DBLCLKS, as Windows posts it; the press after that
 * starts a new pair. The Load game list opens a save on a double click. */
static uint32_t dblclk_translate(window_t *w, uint32_t msg, uint32_t lparam)
{
    static uint32_t last_msg, last_lparam;
    static double last_time;
    if (msg != 0x0201u && msg != 0x0204u && msg != 0x0207u) return msg;
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    double now = (double)ts.tv_sec + (double)ts.tv_nsec / 1e9;
    int dx = (int16_t)(lparam & 0xFFFF) - (int16_t)(last_lparam & 0xFFFF);
    int dy = (int16_t)(lparam >> 16) - (int16_t)(last_lparam >> 16);
    int pair = w->cls && (w->cls->style & 0x0008u) && last_msg == msg && now - last_time <= 0.5 &&
               dx >= -2 && dx <= 2 && dy >= -2 && dy <= 2;
    VLOG("[user32] button %04X at %d,%d: class style %08X%s", msg, (int16_t)(lparam & 0xFFFF),
         (int16_t)(lparam >> 16), w->cls ? w->cls->style : 0, pair ? " -> double click" : "");
    last_msg = pair ? 0 : msg;
    last_lparam = lparam;
    last_time = now;
    return pair ? msg + 2u : msg;
}

int void_post_input_click(uint32_t hwnd, uint32_t point, uint32_t keys, unsigned serial)
{
    pthread_mutex_lock(&user_lock);
    window_t *w = find_window(hwnd);
    queue_t *q = w ? queue_for(w->thread) : NULL;
    int limit = 1024;
#ifdef VOID_HAS_CASTAWAY
    if (s2_is_castaway()) --limit;
#endif
    int ok = q && q->count + q->release_slots <= limit - 3;
    if (ok) {
        unsigned down = serial ? 0x201 : dblclk_translate(w, 0x201, point);
        uint32_t tick = void_tick_ms();
        for (int i = 0; i < 3; ++i) {
            qmsg_t *m = &q->items[(q->head + q->count++) % 1024];
            *m = (qmsg_t){.hwnd = hwnd, .msg = i == 1 ? down : 0x200u + i,
                .wparam = keys | (i == 1), .lparam = point, .time = tick,
                .x = (int16_t)point, .y = (int16_t)(point >> 16)};
#ifdef VOID_HAS_CASTAWAY
            m->host_mouse = 1;
#endif
#if defined(VOID_PETSTORIES) || defined(VOID_LIFESTORIES)
            m->drawing_serial = serial;
#endif
        }
    }
    pthread_mutex_unlock(&user_lock);
    if (ok) void_wait_broadcast();
    else void_log("[touch-drop] User32 refused complete click %u", serial);
    return ok;
}

void void_post_message(uint32_t hwnd, uint32_t msg, uint32_t wparam, uint32_t lparam)
{
    window_t *w = find_window(hwnd ? hwnd : main_window);
    if (!w) return;
    msg = dblclk_translate(w, msg, lparam);
#ifdef VOID_HAS_CASTAWAY
    if (s2_is_castaway()) {
        queue_push(w->thread, w->hwnd, msg, wparam, lparam);
        return;
    }
#endif
    /* MSG.pt of a mouse message is where the button went down, not where the
     * cursor is when the backlog is posted (a later tap moved it already). */
    queue_post(w->thread, w->hwnd, msg, wparam, lparam, 1, 0, 0);
}

#ifdef VOID_HAS_CASTAWAY
int void_cs_post_input(uint32_t hwnd, uint32_t msg, uint32_t wp, uint32_t lp)
{
    window_t *w = find_window(hwnd);
    return w && queue_post(w->thread, hwnd, dblclk_translate(w, msg, lp), wp, lp, 1, 0, 0);
}

void void_cs_post_recenter(uint32_t hwnd, uint32_t wp, uint32_t point)
{
    window_t *w = find_window(hwnd);
    if (w && hwnd == main_window && capture_window == hwnd && focus_window == hwnd)
        queue_post(w->thread, hwnd, 0x0200u, wp, point, 1, 1, 0);
}

uint32_t void_cs_drag_window(unsigned id)
{
    window_t *w = find_window(main_window);
    return w && w->visible && w->wndproc == 0x0066FD40u && w->userdata && w->thread == void_thread_id() &&
        focus_window == w->hwnd && (!capture_window || (id && drag_capture == id && capture_window == w->hwnd)) ? w->hwnd : 0;
}

uint32_t void_cs_input_window(void) { return void_cs_drag_window(0); }

/* The same window while the game holds the mouse for the click `serial`: its down is out, its up is still queued. */
uint32_t void_cs_point_window(unsigned serial)
{
    pthread_mutex_lock(&user_lock);
    queue_t *q = queue_for(void_thread_id());
    int held = serial && q && q->left_owed == serial && !drag_capture;
    pthread_mutex_unlock(&user_lock);
    window_t *w = held ? find_window(main_window) : NULL;
    return w && capture_window == w->hwnd && w->visible && w->wndproc == 0x0066FD40u && w->userdata &&
        w->thread == void_thread_id() && focus_window == w->hwnd ? w->hwnd : 0;
}

uint32_t void_cs_text_window(uint32_t *userdata, int idle)
{
    window_t *w = find_window(main_window);
    /* Android owns focus while its EditText is open. Only the guest manager
     * supplies key focus for this operation; don't consult the HWND focus. */
    if (!w || !w->visible || w->wndproc != 0x0066FD40u || !w->userdata ||
        w->thread != void_thread_id() || !void_dispatch_find(w->wndproc) ||
        (capture_window && (idle || capture_window != w->hwnd))) return 0;
    *userdata = w->userdata;
    return w->hwnd;
}

int void_cs_drag_capture(unsigned id, uint32_t hwnd) { return drag_capture == id && capture_window == hwnd; }

int void_cs_drag_queue(unsigned id, uint32_t hwnd, int key, int phase, int x, int y)
{
    if (!id || hwnd != void_cs_drag_window(id)) return 0;
    window_t *w = find_window(hwnd);
    if (x < 0 || y < 0 || x >= w->w || y >= w->h || x > INT16_MAX || y > INT16_MAX) return 0;
    unsigned mk = key == 2 ? 2u : 0x10u;
    qmsg_t m = {.hwnd = hwnd, .msg = phase == CS_DRAG_MOVE ? 0x200 :
        (key == 2 ? 0x204u : 0x207u) + (phase == CS_DRAG_UP),
        .wparam = phase == CS_DRAG_UP ? 0 : mk, .lparam = (uint32_t)y << 16 | (uint32_t)x,
        .time = void_tick_ms(), .x = x + w->x, .y = y + w->y,
        .drag_serial = id, .drag_phase = (unsigned)phase};
    pthread_mutex_lock(&user_lock);
    queue_t *q = queue_for(w->thread);
    int ok = q && !q->count && !q->quit && !q->left_owed &&
        (phase == CS_DRAG_DOWN ? !q->mouse_keys && !q->drag_owed : q->drag_owed == id && q->mouse_keys == mk);
    if (ok) { q->items[q->head] = m; q->count = 1; }
    pthread_mutex_unlock(&user_lock);
    return ok;
}

void void_cs_drag_clear(unsigned id, unsigned mk)
{
    pthread_mutex_lock(&user_lock);
    queue_t *q = queue_for(void_thread_id());
    if (q && q->drag_owed == id) { q->drag_owed = 0; q->mouse_keys &= ~mk; }
    for (int i = 0; q && i < q->count; ++i) {
        if (q->items[(q->head + i) % 1024].drag_serial != id) continue;
        for (int k = i; k > 0; --k) q->items[(q->head + k) % 1024] = q->items[(q->head + k - 1) % 1024];
        q->head = (q->head + 1) % 1024;
        --q->count;
        break;
    }
    if (drag_capture == id) { capture_window = 0; drag_capture = 0; }
    pthread_mutex_unlock(&user_lock);
}

/* Owner-thread serial for actual fenced point packets, not guest replays. */
static _Atomic uint64_t cs_point_sequence;
uint64_t void_cs_point_sequence(void) { return atomic_load(&cs_point_sequence); }

int void_cs_queue_point(unsigned serial, int x, int y, int detents)
{
    if (!void_cs_input_window()) return 0;
    window_t *w = find_window(main_window);
    int sx = x + w->x, sy = y + w->y;
    int px = detents ? sx : x, py = detents ? sy : y;
    if (x < 0 || y < 0 || x >= w->w || y >= w->h || px != (int16_t)px || py != (int16_t)py) return 0;
    extern int s2_touch_cs_point_shift(unsigned serial);
    int shift = detents ? 0 : s2_touch_cs_point_shift(serial); /* MK_SHIFT | MK_CONTROL */
    qmsg_t move = {.hwnd = w->hwnd, .msg = 0x0200u, .wparam = (uint32_t)shift,
        .lparam = (uint32_t)(uint16_t)py << 16 | (uint16_t)px,
        .time = void_tick_ms(), .x = sx, .y = sy, .host_mouse = 1};
    qmsg_t first = {.hwnd = w->hwnd, .msg = detents ? 0x020Au : 0x0201u,
        .wparam = detents ? (uint32_t)(uint16_t)(120 * detents) << 16 : 1u | (uint32_t)shift,
        .lparam = (uint32_t)(uint16_t)py << 16 | (uint16_t)px,
        .time = void_tick_ms(), .x = sx, .y = sy, .point_serial = serial};
    qmsg_t up = first;
    up.msg = 0x0202u;
    up.wparam = (uint32_t)shift;
    pthread_mutex_lock(&user_lock);
    queue_t *q = queue_for(w->thread);
    /* A click with no preceding move leaves the hand tool on the old hover,
     * so a Sim mesh answers "no actions". Wheel ticks are not clicks. */
    int count = detents ? 1 : 3;
    int ok = q && !q->mouse_keys && q->count + q->release_slots <= 1023 - count;
    if (ok) {
        atomic_fetch_add(&cs_point_sequence, 1);
        /* Expand the just-dispatched FIFO marker, not the tail of a later
         * producer batch. Reserve the click packets before exposing them. */
        q->head = (q->head + 1024 - count) % 1024;
        if (!detents) {
            q->items[q->head] = move;
            q->items[(q->head + 1) % 1024] = first;
            q->items[(q->head + 2) % 1024] = up;
        } else q->items[q->head] = first;
        q->count += count;
    }
    pthread_mutex_unlock(&user_lock);
    return ok;
}
#endif

/* Check/queue geometry before acknowledging a live logical scale. */
int s2_ui_scale_resize(int scale)
{
    int width,height;s2_game_resolution(&width,&height);
    if(width<1||height<1||width>65535||height>65535)return 0;
    window_t *w=find_window(main_window);if(!w)return 0;
    if(w->w==width&&w->h==height){void_input_set_screen_size(width,height);return 1;}
    uint32_t size=((uint32_t)height<<16)|(uint32_t)width;
    pthread_mutex_lock(&user_lock);queue_t *q=queue_for(w->thread);int queued=0;
    for(int i=q?q->count-1:-1;i>=0;--i){
        qmsg_t *m=&q->items[(q->head+i)%1024];
        if(m->hwnd==w->hwnd&&m->msg==WM_SIZE&&!m->wparam){m->lparam=size;queued=1;break;}
    }
    if(!queued&&q&&q->count+q->release_slots<1024){
        qmsg_t *m=&q->items[(q->head+q->count++)%1024];
        *m=(qmsg_t){.hwnd=w->hwnd,.msg=WM_SIZE,.lparam=size,.time=void_tick_ms()};queued=1;
    }
    if(queued){w->w=width;w->h=height;ui_scale_resize_size=size;}
    pthread_mutex_unlock(&user_lock);
    if(!queued){void_log("[settings] live UI scale rejected: no resize queue space");return 0;}
    void_input_set_screen_size(width,height);void_wait_broadcast();
    void_log("[settings] UI scale %d%% -> game %dx%d (live)",scale,width,height);return 1;
}
void s2_ui_scale_requested(int scale)
{
    if(!find_window(main_window)){int w,h;s2_game_resolution(&w,&h);void_input_set_screen_size(w,h);return;}
    (void)s2_ui_scale_resize(scale);
}

static int matches(const qmsg_t *m, uint32_t hwnd, uint32_t lo, uint32_t hi)
{
    if (hwnd && hwnd != 0xFFFFFFFFu && m->hwnd != hwnd) return 0;
    if (hwnd == 0xFFFFFFFFu && m->hwnd) return 0;
    if (lo || hi) return m->msg >= lo && m->msg <= hi;
    return 1;
}

/* Windows returns posted messages before queued mouse and keyboard input (and before
 * WM_TIMER). A modal window of the game ends with a posted message and then reads its
 * result from the window: input that overtakes the message changes the result (a pie menu
 * picked an entry outside its list and crashed). Returns where the search starts. */
static int queue_first(const queue_t *q, uint32_t hwnd, uint32_t lo, uint32_t hi)
{
    for (int i = 0; i < q->count; ++i) {
        const qmsg_t *m = &q->items[(q->head + i) % 1024];
        int key = m->msg >= 0x100u && m->msg <= 0x109u;
        if (m->posted) {
            if (matches(m, hwnd, lo, hi)) return i;
        } else if (!m->posted && !key && !(m->msg >= 0x200u && m->msg <= 0x20Eu) && m->msg != 0x0113u &&
                   m->msg != VOID_TOUCH_QUERY_MESSAGE && matches(m, hwnd, lo, hi)) return 0;
    }
    return 0;
}

/* Remove the next matching message into out. Caller holds user_lock. */
static int queue_take(queue_t *q, uint32_t hwnd, uint32_t lo, uint32_t hi, int remove, qmsg_t *out)
{
    int cancel_ahead = 0;
    for (int i = queue_first(q, hwnd, lo, hi); i < q->count; ++i) {
        qmsg_t *m = &q->items[(q->head + i) % 1024];
        /* A mouse-only read must not release a tool past its pending Cancel. */
        if (m->msg == VOID_TOUCH_QUERY_MESSAGE && m->wparam == VOID_TOOL_CANCEL_COOKIE) cancel_ahead = 1;
        if (cancel_ahead && m->msg == 0x202) continue;
        if (!matches(m, hwnd, lo, hi)) continue;
#if defined(VOID_PETSTORIES) || defined(VOID_LIFESTORIES)
        if (m->drawing_serial && (i || !remove || q->drawing_check)) continue;
#endif
        *out = *m;
        /* A filtered read must not acknowledge input that it skipped. */
        if (i && m->msg == VOID_TOUCH_QUERY_MESSAGE && m->wparam == VOID_TOUCH_QUERY_COOKIE) out->lparam = 0;
#ifdef VOID_HAS_CASTAWAY
        /* A filtered/peek-only read cannot deliver half a point action. */
        if (m->point_serial && (i || !remove)) continue;
        if (m->drag_serial && (i || !remove || hwnd || lo || hi || !s2_cs_drag_pump())) continue;
        if (!m->drag_serial && s2_cs_drag_defer() && (m->host_mouse || m->point_serial ||
            (m->msg >= 0x100 && m->msg <= 0x109) ||
            (m->msg == VOID_TOUCH_QUERY_MESSAGE && m->wparam == VOID_TOOL_CANCEL_COOKIE))) continue;
        if (m->msg == VOID_TOUCH_QUERY_MESSAGE && m->wparam == VOID_CS_POINT_COOKIE && (i || !remove))
            out->lparam = 0;
        if (remove && m->host_mouse) q->mouse_keys = m->wparam & 0x13u;
#endif
        if (remove) {
            for (int k = i; k > 0; --k) q->items[(q->head + k) % 1024] = q->items[(q->head + k - 1) % 1024];
            q->head = (q->head + 1) % 1024;
            --q->count;
        }
        return 1;
    }
    if (q->quit && (!lo || (WM_QUIT >= lo && WM_QUIT <= hi))) {
        *out = (qmsg_t){.msg = WM_QUIT, .wparam = q->quit_code, .time = void_tick_ms()};
        if (remove) q->quit = 0;
        return 1;
    }
    return 0;
}

/* Validate tagged input before exposing it to the guest's pre-dispatch
 * filters. After down has been handed to that pump, its reserved up is
 * ordinary input for the same non-recycled HWND, even across a modal. */
static int queue_read(queue_t *q, uint32_t hwnd, uint32_t lo, uint32_t hi, int remove, qmsg_t *out)
{
    for (;;) {
        pthread_mutex_lock(&user_lock);
        int got = q && queue_take(q, hwnd, lo, hi, remove, out);
#if defined(VOID_PETSTORIES) || defined(VOID_LIFESTORIES)
        /* Never call the guest picker under user_lock. Nested pumps cannot
         * take the rest of the group while the owner validates its head. */
        if (got && out->drawing_serial) {
            unsigned id = out->drawing_serial;
            int up = out->msg == 0x202, press = out->msg == 0x201;
            int alive = find_window(out->hwnd) != NULL;
            int ok = alive && q->drawing_owed == id;
            uint32_t point = q->drawing_point, keys = q->drawing_keys;
            if (up) q->drawing_owed = 0;
            else {
                q->drawing_check = 1;
                pthread_mutex_unlock(&user_lock);
                ok = alive && message_depth == modal_message_depth &&
                    s2_controls_drawing_take(id, press, &point, &keys);
                if (!ok) s2_controls_drawing_drop(id);
                pthread_mutex_lock(&user_lock);
                q->drawing_check = 0;
                if (ok && press) {
                    q->drawing_owed = id;
                    q->drawing_point = point;
                    q->drawing_keys = keys;
                }
            }
            pthread_mutex_unlock(&user_lock);
            if (!ok) continue;
            out->lparam = point;
            out->x = (int16_t)point;
            out->y = (int16_t)(point >> 16);
            out->wparam = keys | (unsigned)press;
            return 1;
        }
#endif
        pthread_mutex_unlock(&user_lock);
#ifdef VOID_HAS_CASTAWAY
        if (got && out->drag_serial) {
            if (!s2_cs_drag_take(out->drag_serial, out->drag_phase, (int)out->x, (int)out->y)) {
                s2_cs_drag_dispatched(out->drag_serial);
                continue;
            }
            pthread_mutex_lock(&user_lock);
            q->drag_owed = out->drag_serial;
            q->mouse_keys = out->wparam;
            pthread_mutex_unlock(&user_lock);
        }
        if (got && out->point_serial) {
            int up = out->msg == 0x0202u;
            int alive = find_window(out->hwnd) != NULL;
            int ok = up ? q->left_owed == out->point_serial :
                alive && message_depth == modal_message_depth && s2_touch_cs_packet_start(out->point_serial, out->x, out->y);
            if (ok && (up || out->msg == 0x0201u)) {
                pthread_mutex_lock(&user_lock);
                if (up && ok) { q->left_owed = 0; q->mouse_keys &= ~1u; }
                else if (!up) { q->left_owed = out->point_serial; q->mouse_keys |= 1u; }
                pthread_mutex_unlock(&user_lock);
            }
            if (!ok || !alive) continue;
        }
#endif
        return got;
    }
}

static void store_msg(uint32_t va, const qmsg_t *m)
{
    MEM32(va + 0) = m->hwnd; MEM32(va + 4) = m->msg; MEM32(va + 8) = m->wparam;
    MEM32(va + 12) = m->lparam; MEM32(va + 16) = m->time; MEM32(va + 20) = m->x; MEM32(va + 24) = m->y;
#ifdef VOID_HAS_CASTAWAY
    if (m->drag_serial) {
        drag_receipt.msg = *m; drag_receipt.address = va; drag_receipt.pump = g_cur_func;
        drag_receipt.pending = 1;
    } else if (drag_receipt.address == va) {
        drag_receipt.pending = 0; drag_receipt.address = 0;
    }
#endif
}

/* The Android layer's input reaches the queue through this pump; the main
 * thread's also ends a closed fit's linger (sims2_settings.c). */
int void_is_main_guest_thread(void);
void s2_preview_tick(void);
void s2_preview_input_pending(void);
int s2_preview_pending(void);
static void pump_host_input(void)
{
#ifdef VOID_HAS_CASTAWAY
    if (s2_is_castaway()) {
        if (drag_receipt.pending && g_cur_func == drag_receipt.pump) {
            /* This pump reached its next message API without dispatching the
             * prior removed MSG (for example 00E719B1 consumed it). */
            drag_receipt.pending = 0;
            s2_cs_drag_dispatched(drag_receipt.msg.drag_serial);
        }
        s2_cs_drag_tick(0);
    }
#endif
    void_input_pump();
#ifdef VOID_HAS_CASTAWAY
    if (s2_is_castaway()) {
        s2_touch_cs_observe();
        /* The CS window manager can belong to a different guest thread.
         * Its layout adapter verifies that owner before entering the game. */
        s2_fit_tick();
    }
#endif
    if (void_is_main_guest_thread()) {
        s2_fit_tick();
        if (!s2_preview_pending()) return;
        /* Input has been posted above, but has not reached DispatchMessage
         * yet. Never put a synchronous thumbnail ahead of those messages. */
        pthread_mutex_lock(&user_lock);
        queue_t *q = queue_for(void_thread_id());
        int input_pending = 0;
        if (q) for (int i = 0; i < q->count; ++i) {
            uint32_t msg = q->items[(q->head + i) % 1024].msg;
            if ((msg >= 0x100 && msg <= 0x109) || (msg >= 0x200 && msg <= 0x20E) ||
                msg == VOID_TOUCH_QUERY_MESSAGE) {
                input_pending = 1;
                break;
            }
        }
        pthread_mutex_unlock(&user_lock);
        if (input_pending || void_input_active()) s2_preview_input_pending();
        s2_preview_tick();
    }
}

WINAPI_EXPORT(U32, PeekMessageA, 5)
{
    pump_host_input();
    uint32_t out = ARG(0), hwnd = ARG(1), lo = ARG(2), hi = ARG(3), flags = ARG(4);
    qmsg_t m;
#ifdef VOID_HAS_CASTAWAY
    if ((flags & 1u) && !hwnd && !lo && !hi && s2_cs_drag_pump()) s2_cs_drag_tick(1);
#endif
    pthread_mutex_lock(&user_lock);
    timers_post_due();
    queue_t *q = queue_for(void_thread_id());
    pthread_mutex_unlock(&user_lock);
    int got = queue_read(q, hwnd, lo, hi, (flags & 1u) != 0, &m);
    if (got) store_msg(out, &m);
    return (uint32_t)got;
}
WINAPI_EXPORT(U32, PeekMessageW, 5)
{
    pump_host_input();
    uint32_t out = ARG(0), hwnd = ARG(1), lo = ARG(2), hi = ARG(3), flags = ARG(4);
    qmsg_t m;
    pthread_mutex_lock(&user_lock);
    timers_post_due();
    queue_t *q = queue_for(void_thread_id());
    pthread_mutex_unlock(&user_lock);
    int got = queue_read(q, hwnd, lo, hi, (flags & 1u) != 0, &m);
    if (got) store_msg(out, &m);
    return (uint32_t)got;
}

static int queue_nonempty(void *arg)
{
    queue_t *q = (queue_t *)arg;
    return q->count > 0 || q->quit;
}

WINAPI_EXPORT(U32, GetMessageA, 4)
{
    uint32_t out = ARG(0), hwnd = ARG(1), lo = ARG(2), hi = ARG(3);
    for (;;) {
        pump_host_input();
        qmsg_t m;
        pthread_mutex_lock(&user_lock);
        timers_post_due();
        queue_t *q = queue_for(void_thread_id());
        pthread_mutex_unlock(&user_lock);
        if (queue_read(q, hwnd, lo, hi, 1, &m)) { store_msg(out, &m); return m.msg != WM_QUIT; }
        void_wait_extra_cond(0, NULL, 50, queue_nonempty, q);
    }
}

WINAPI_EXPORT(U32, GetQueueStatus, 1)
{
    pump_host_input();
    pthread_mutex_lock(&user_lock);
    queue_t *q = queue_for(void_thread_id());
    uint32_t bits = 0;
    if (q) for (int i = 0; i < q->count; ++i) {
        uint32_t msg = q->items[(q->head + i) % 1024].msg;
        if (msg >= 0x100 && msg <= 0x109) bits |= 0x0001;          /* QS_KEY */
        else if (msg >= 0x200 && msg <= 0x20E) bits |= 0x0006;     /* QS_MOUSE */
        else bits |= 0x0008;                                        /* QS_POSTMESSAGE */
    }
    pthread_mutex_unlock(&user_lock);
    return (bits << 16) | bits;
}

WINAPI_EXPORT(U32, MsgWaitForMultipleObjects, 5)
{
    uint32_t count = ARG(0), list = ARG(1), timeout = ARG(3);
    uint32_t handles[64];
    for (uint32_t i = 0; i < count && i < 63; ++i) handles[i] = MEM32(list + 4 * i);
    pump_host_input();
    pthread_mutex_lock(&user_lock);
    queue_t *q = queue_for(void_thread_id());
    pthread_mutex_unlock(&user_lock);
    return void_wait_extra_cond((int)count, handles, timeout, queue_nonempty, q);
}

WINAPI_EXPORT(U32, PostThreadMessageA, 4)
{
    queue_post(ARG(0), 0, ARG(1), ARG(2), ARG(3), 0, 0, 1);
    return 1;
}

WINAPI_EXPORT(U32, PostMessageA, 4)
{
    window_t *w = find_window(ARG(0));
    if (!w && ARG(0)) { void_set_last_error(1400u); return 0; }
    queue_post(w ? w->thread : void_thread_id(), ARG(0), ARG(1), ARG(2), ARG(3), 0, 0, 1);
    return 1;
}

WINAPI_EXPORT(U32, PostQuitMessage, 1)
{
    pthread_mutex_lock(&user_lock);
    queue_t *q = queue_for(void_thread_id());
    if (q) { q->quit = 1; q->quit_code = ARG(0); }
    pthread_mutex_unlock(&user_lock);
    void_log("[void] PostQuitMessage(%u) from %08X", ARG(0), g_cur_func);
    return 0;
}

/* Nested loading loops can dispatch a marker before the catalog callback returns. */
unsigned void_begin_modal_messages(void)
{
    unsigned previous = modal_message_depth;
    /* RunModal suspends the caller and has its own interactive dispatch loop. */
    modal_message_depth = message_depth;
    return previous;
}

void void_end_modal_messages(unsigned previous_depth)
{
    modal_message_depth = previous_depth;
}

static void message_returned(void)
{
    if (--message_depth == modal_message_depth && touch_barrier_deferred) {
        unsigned serial = touch_barrier_deferred;
        touch_barrier_deferred = 0;
        s2_touch_barrier(serial);
    }
}

static uint32_t send_message_owned(uint32_t hwnd, uint32_t msg, uint32_t wparam, uint32_t lparam, unsigned drag, int observe_text)
{
    window_t *w = find_window(hwnd);
    if (!w || !w->wndproc) return 0;
    if (hwnd == main_window && msg == WM_SIZE && !wparam) {
        /* A nested fit can return to this layout before its WM_SIZE callback returns. */
        if (w->layout_size_valid && w->layout_size == lparam) return 0;
        w->layout_size = lparam;
        w->layout_size_valid = 1;
    }
    uint32_t args[4] = { hwnd, msg, wparam, lparam };
    int previous_resize = ui_scale_resize_active;
    ui_scale_resize_active = hwnd == main_window && msg == WM_SIZE && !wparam &&
        ui_scale_resize_size && ui_scale_resize_size == lparam;
    if (ui_scale_resize_active) { ui_scale_resize_size = 0; ui_scale_reset_state = 0; }
    ++message_depth;
    uint64_t resize_start = hwnd == main_window && msg == WM_SIZE ? void_monotonic_ns() : 0;
#ifdef VOID_HAS_CASTAWAY
    unsigned click = 0;
    if (hwnd == main_window && s2_is_castaway()) {
        if (msg == WM_SIZE || msg == WM_DESTROY || msg == WM_SHOWWINDOW) s2_cs_text_native_changed();
        if (observe_text && msg >= 0x0201u && msg <= 0x0203u)
            click = s2_touch_cs_text_click(hwnd, msg, lparam);
    }
    unsigned previous_drag = s2_cs_drag_wnd(drag);
#else
    (void)drag; (void)observe_text;
#endif
    uint32_t result = void_call_guest(w->wndproc, 4, args, 1);
#ifdef VOID_HAS_CASTAWAY
    s2_cs_drag_wnd(previous_drag);
    if (click) s2_touch_cs_text_clicked(click);
#endif
#ifdef VOID_HAS_CASTAWAY
    if (s2_is_castaway() && ui_scale_resize_active) {
        /* Windows invalidates the client area after a size change. Run the
         * paint only after the reset callback has unwound to its owner pump. */
        void_post_message(hwnd, WM_PAINT, 0, 0);
        void_log("[resize] Castaway live UI resize queued repaint");
    }
#endif
    ui_scale_resize_active = previous_resize;
    if (hwnd == main_window && msg == WM_SIZE) {
        void_log("[resize] %ux%u handled in %.0f ms", lparam & 0xFFFFu, lparam >> 16,
            (double)(void_monotonic_ns() - resize_start) / 1e6);
        s2_ui_resized();
    }
    message_returned();
    return result;
}

static uint32_t send_message(uint32_t hwnd, uint32_t msg, uint32_t wparam, uint32_t lparam)
{
    return send_message_owned(hwnd, msg, wparam, lparam, 0, 0);
}

uint32_t void_send_message(uint32_t hwnd, uint32_t msg, uint32_t wparam, uint32_t lparam)
{
    return send_message(hwnd ? hwnd : main_window, msg, wparam, lparam);
}

WINAPI_EXPORT(U32, SendMessageA, 4) { return send_message(ARG(0), ARG(1), ARG(2), ARG(3)); }
WINAPI_EXPORT(U32, SendMessageW, 4) { return send_message(ARG(0), ARG(1), ARG(2), ARG(3)); }

/* CS point packets stay idle (no vk_down). Shift is visible only while the
 * queued click is inside the guest window procedure. */
static int cs_shift_depth;

static uint32_t dispatch_message(uint32_t m)
{
    /* CAS is not in the deferred family queue: track its dispatched input too,
     * so its first updated UI frame precedes optional thumbnail work. */
    uint32_t input_msg = MEM32(m + 4);
#ifdef VOID_HAS_CASTAWAY
    if (input_msg == 0x0201u || input_msg == 0x0202u || input_msg == VOID_TOUCH_QUERY_MESSAGE)
        S2_PIE_TIMING("dispatch", input_msg);
#endif
    if ((input_msg >= 0x100u && input_msg <= 0x109u) ||
        (input_msg >= 0x200u && input_msg <= 0x20Eu) || input_msg == VOID_TOUCH_QUERY_MESSAGE)
        s2_preview_input_pending();
#ifdef VOID_HAS_CASTAWAY
    if (s2_is_castaway()) {
        if (drag_receipt.address == m) {
            /* Tombstone until User32 fills this same MSG again. Never
             * reinterpret a rejected/repeated owned MSG as a physical one. */
            if (!drag_receipt.pending) return 0;
            qmsg_t p = drag_receipt.msg;
            drag_receipt.pending = 0;
            uint32_t result = 0;
            if (drag_receipt.pump == g_cur_func && MEM32(m) == p.hwnd && MEM32(m + 4) == p.msg &&
                MEM32(m + 8) == p.wparam && MEM32(m + 12) == p.lparam && MEM32(m + 16) == p.time &&
                MEM32(m + 20) == p.x && MEM32(m + 24) == p.y && s2_cs_drag_dispatch_ok(p.drag_serial))
                result = send_message_owned(p.hwnd, p.msg, p.wparam, p.lparam, p.drag_serial, 0);
            s2_cs_drag_dispatched(p.drag_serial);
            return result;
        }
        if (MEM32(m + 4) == VOID_TOUCH_QUERY_MESSAGE && MEM32(m + 8) == VOID_CS_POINT_COOKIE) {
            if (message_depth == modal_message_depth) s2_touch_cs_point_barrier(MEM32(m + 12));
            return 0;
        }
    }
#endif
    if (MEM32(m + 4) == VOID_TOUCH_QUERY_MESSAGE && MEM32(m + 8) == VOID_TOUCH_QUERY_COOKIE) {
        touch_barrier_deferred = MEM32(m + 12);
        if (message_depth == modal_message_depth) {
            unsigned serial = touch_barrier_deferred;
            touch_barrier_deferred = 0;
            s2_touch_barrier(serial);
        }
        return 0;
    }
    if (MEM32(m + 4) == VOID_TOUCH_QUERY_MESSAGE && MEM32(m + 8) == VOID_TOOL_CANCEL_COOKIE) {
        if (!s2_tool_cancel()) {               /* no such call: the Escape key, as a window gets it */
            send_message(MEM32(m), 0x0100u, 0x1Bu, 0x00010001u);
            send_message(MEM32(m), 0x0101u, 0x1Bu, 0xC0010001u);
        }
        return 0;
    }
    if (MEM32(m + 4) == 0x0113u) {             /* WM_TIMER */
        pthread_mutex_lock(&user_lock);
        timer_delivered(MEM32(m), MEM32(m + 8));
        pthread_mutex_unlock(&user_lock);
        if (MEM32(m + 12)) {
            uint32_t args[4] = { MEM32(m), 0x0113u, MEM32(m + 8), void_tick_ms() };
            ++message_depth;
            void_call_guest(MEM32(m + 12), 4, args, 1);
            message_returned();
            return 0;
        }
    }
    if (!MEM32(m)) return 0;
#ifdef VOID_HAS_CASTAWAY
    if (s2_is_castaway() && message_depth == modal_message_depth) {
        uint32_t msg = MEM32(m + 4), wp = MEM32(m + 8);
        int shift = (msg == 0x0201u || msg == 0x0202u) && (wp & 4u);
        if (shift) ++cs_shift_depth;
        uint32_t result = send_message_owned(MEM32(m), msg, wp, MEM32(m + 12), 0, 1);
        if (shift) --cs_shift_depth;
        return result;
    }
#endif
    return send_message(MEM32(m), MEM32(m + 4), MEM32(m + 8), MEM32(m + 12));
}
WINAPI_EXPORT(U32, DispatchMessageA, 1) { return dispatch_message(ARG(0)); }
WINAPI_EXPORT(U32, DispatchMessageW, 1) { return dispatch_message(ARG(0)); }

WINAPI_EXPORT(U32, TranslateMessage, 1)
{
    uint32_t m = ARG(0), msg = MEM32(m + 4), vk = MEM32(m + 8);
    if (msg != WM_KEYDOWN && msg != WM_SYSKEYDOWN) return 0;
    uint32_t ch = void_input_vk_char(vk);
    if (!ch) return 0;
    window_t *w = find_window(MEM32(m));
    /* Posted, as in Windows: it must reach the window before a message that its key-down handler posts to end a dialog. */
    queue_post(w ? w->thread : void_thread_id(), MEM32(m), msg == WM_KEYDOWN ? WM_CHAR : WM_SYSCHAR, ch, MEM32(m + 12), 0, 0, 1);
    return 1;
}

WINAPI_EXPORT(U32, RegisterWindowMessageA, 1)
{
    static char names[64][128];
    static int count;
    char *name = void_astr_utf8(ARG(0));
    uint32_t id = 0;
    pthread_mutex_lock(&user_lock);
    for (int i = 0; i < count; ++i) if (!strcasecmp(names[i], name)) id = 0xC000u + (uint32_t)i;
    if (!id && count < 64) { snprintf(names[count], 128, "%s", name); id = 0xC000u + (uint32_t)count++; }
    pthread_mutex_unlock(&user_lock);
    free(name);
    return id;
}

/* ------------------------------------------------------------- windows */
static uint32_t def_window_proc(uint32_t hwnd, uint32_t msg, uint32_t wparam, uint32_t lparam)
{
    (void)wparam; (void)lparam;
    switch (msg) {
    case WM_NCCREATE: return 1;
    case WM_CLOSE: {
        uint32_t arg = hwnd;
        (void)arg;
        window_t *w = find_window(hwnd);
        if (w) {
            send_message(hwnd, WM_DESTROY, 0, 0);
            send_message(hwnd, WM_NCDESTROY, 0, 0);
            w->alive = 0;
        }
        return 0;
    }
    case WM_ERASEBKGND: return 1;
    case WM_SETCURSOR: return 1;
    case WM_NCACTIVATE: return 1;
    case WM_SYSCOMMAND: return 0;
    default: return 0;
    }
}

WINAPI_EXPORT(U32, DefWindowProcA, 4) { return def_window_proc(ARG(0), ARG(1), ARG(2), ARG(3)); }
WINAPI_EXPORT(U32, DefWindowProcW, 4) { return def_window_proc(ARG(0), ARG(1), ARG(2), ARG(3)); }

static void notify_geometry(window_t *w)
{
#if defined(VOID_PETSTORIES) || defined(VOID_LIFESTORIES)
    int whole = 1;
#elif defined(VOID_HAS_CASTAWAY)
    int whole = s2_is_castaway();
#else
    int whole = 0;
#endif
    if (whole && w->hwnd == main_window) {
        /* Stories subtracts a PC window margin even for this borderless
         * Android window. Publish the selected client extent consistently
         * to GetClientRect, zero-sized D3D presentation parameters and UI.
         * Castaway does the same, and the first start of a new profile asks for
         * 1024x768 in the middle of the desktop: the picture still fills the
         * screen, so taps outside that rectangle found no window and were lost. */
        int width, height; s2_game_resolution(&width, &height);
        if (w->w != width || w->h != height) {
            void_log("[stories-display] borderless client %dx%d -> %dx%d", w->w, w->h, width, height);
            w->w = width; w->h = height;
        }
        w->x = w->y = 0;
    }
    uint32_t pos = void_galloc(28);
    MEM32(pos) = w->hwnd; MEM32(pos + 8) = (uint32_t)w->x; MEM32(pos + 12) = (uint32_t)w->y;
    MEM32(pos + 16) = (uint32_t)w->w; MEM32(pos + 20) = (uint32_t)w->h;
    send_message(w->hwnd, WM_WINDOWPOSCHANGED, 0, pos);
    void_gfree(pos);
    send_message(w->hwnd, WM_SIZE, 0, ((uint32_t)(w->h & 0xFFFF) << 16) | (uint32_t)(w->w & 0xFFFF));
    send_message(w->hwnd, WM_MOVE, 0, ((uint32_t)(w->y & 0xFFFF) << 16) | (uint32_t)(w->x & 0xFFFF));
}

static void activate(window_t *w)
{
    if (focus_window == w->hwnd) return;
    focus_window = w->hwnd;
    send_message(w->hwnd, WM_ACTIVATEAPP, 1, 0);
    send_message(w->hwnd, WM_NCACTIVATE, 1, 0);
    send_message(w->hwnd, WM_ACTIVATE, 1, 0);       /* WA_ACTIVE */
    send_message(w->hwnd, WM_SETFOCUS, 0, 0);
}

static uint32_t create_window(uint32_t exstyle, uint32_t class_va, uint32_t title_va, uint32_t style,
    int x, int y, int cx, int cy, uint32_t parent, uint32_t menu, uint32_t instance, uint32_t param, int wide)
{
    uint32_t atom;
    char *name = class_name(class_va, wide, &atom);
    char *title = wide ? void_wstr_utf8(title_va) : void_astr_utf8(title_va);
    pthread_mutex_lock(&user_lock);
    wclass_t *c = find_class(name, atom);
    if (!c || window_count >= 32) {
        pthread_mutex_unlock(&user_lock);
        void_log("[void] CreateWindowEx: unknown class %s", name ? name : "(atom)");
        free(name); free(title);
        void_set_last_error(1407u);    /* ERROR_CANNOT_FIND_WND_CLASS */
        return 0;
    }
    window_t *w = &windows[window_count];
    memset(w, 0, sizeof *w);
    w->hwnd = 0x00010010u + 0x10u * (uint32_t)window_count++;
    w->cls = c;
    w->wndproc = c->wndproc;
    w->style = style;
    w->exstyle = exstyle;
    w->instance = instance;
    w->parent = parent;
    w->id = menu;
    int sw, sh;
    void_input_screen_size(&sw, &sh);
    w->x = x == (int)0x80000000 ? 0 : x;
    w->y = y == (int)0x80000000 ? 0 : y;
    w->w = cx == (int)0x80000000 ? sw : cx;
    w->h = cy == (int)0x80000000 ? sh : cy;
    w->unicode = wide;
    w->alive = 1;
    w->thread = void_thread_id();
    snprintf(w->title, sizeof w->title, "%s", title ? title : "");
    if (!parent && !main_window) main_window = w->hwnd;
    pthread_mutex_unlock(&user_lock);
    void_log("[void] CreateWindowEx class=%s title=\"%s\" style=%08X ex=%08X %dx%d at %d,%d -> %08X",
        c->name, w->title, style, exstyle, w->w, w->h, w->x, w->y, w->hwnd);
    free(name); free(title);
    /* CREATESTRUCT for WM_NCCREATE/WM_CREATE. */
    uint32_t cs = void_galloc(48);
    MEM32(cs + 0) = param; MEM32(cs + 4) = instance; MEM32(cs + 8) = menu; MEM32(cs + 12) = parent;
    MEM32(cs + 16) = (uint32_t)w->h; MEM32(cs + 20) = (uint32_t)w->w;
    MEM32(cs + 24) = (uint32_t)w->y; MEM32(cs + 28) = (uint32_t)w->x;
    MEM32(cs + 32) = style; MEM32(cs + 36) = title_va; MEM32(cs + 40) = class_va; MEM32(cs + 44) = exstyle;
    uint32_t hwnd = w->hwnd;
    uint32_t minmax = void_galloc(40);
    send_message(hwnd, WM_GETMINMAXINFO, 0, minmax);
    void_gfree(minmax);
    if (!send_message(hwnd, WM_NCCREATE, 0, cs)) {
        void_log("[void] WM_NCCREATE rejected window %08X", hwnd);
        void_gfree(cs);
        w->alive = 0;
        return 0;
    }
    send_message(hwnd, WM_NCCALCSIZE, 0, 0);
    if (send_message(hwnd, WM_CREATE, 0, cs) == 0xFFFFFFFFu) {
        void_log("[void] WM_CREATE rejected window %08X", hwnd);
        void_gfree(cs);
        w->alive = 0;
        return 0;
    }
    void_gfree(cs);
    notify_geometry(w);
    if (style & 0x10000000u) {           /* WS_VISIBLE */
        w->visible = 1;
        send_message(hwnd, WM_SHOWWINDOW, 1, 0);
        activate(w);
    }
    return hwnd;
}

WINAPI_EXPORT(U32, CreateWindowExA, 12)
{
    return create_window(ARG(0), ARG(1), ARG(2), ARG(3), (int)ARG(4), (int)ARG(5), (int)ARG(6), (int)ARG(7),
        ARG(8), ARG(9), ARG(10), ARG(11), 0);
}

WINAPI_EXPORT(U32, CreateWindowExW, 12)
{
    return create_window(ARG(0), ARG(1), ARG(2), ARG(3), (int)ARG(4), (int)ARG(5), (int)ARG(6), (int)ARG(7),
        ARG(8), ARG(9), ARG(10), ARG(11), 1);
}

WINAPI_EXPORT(U32, DestroyWindow, 1)
{
    window_t *w = find_window(ARG(0));
    if (!w) { void_set_last_error(1400u); return 0; }
    send_message(w->hwnd, WM_DESTROY, 0, 0);
    send_message(w->hwnd, WM_NCDESTROY, 0, 0);
    w->alive = 0;
#ifdef VOID_HAS_CASTAWAY
    if (s2_is_castaway() && capture_window == w->hwnd) { capture_window = 0; drag_capture = 0; }
#endif
    if (focus_window == w->hwnd) focus_window = 0;
    if (main_window == w->hwnd) main_window = 0;
    return 1;
}

WINAPI_EXPORT(U32, ShowWindow, 2)
{
    window_t *w = find_window(ARG(0));
    if (!w) return 0;
    int was = w->visible;
    uint32_t cmd = ARG(1);
    int show = cmd != 0;                 /* SW_HIDE */
    VLOG("[void] ShowWindow(%08X, %u)", w->hwnd, cmd);
    if (show && !was) {
        w->visible = 1;
        send_message(w->hwnd, WM_SHOWWINDOW, 1, 0);
        notify_geometry(w);
        activate(w);
    } else if (!show && was) {
        w->visible = 0;
        send_message(w->hwnd, WM_SHOWWINDOW, 0, 0);
    }
    return (uint32_t)was;
}

WINAPI_EXPORT(U32, UpdateWindow, 1)
{
    window_t *w = find_window(ARG(0));
    if (!w) return 0;
    send_message(w->hwnd, WM_PAINT, 0, 0);
    return 1;
}

WINAPI_EXPORT(U32, SetWindowPos, 7)
{
    window_t *w = find_window(ARG(0));
    if (!w) return 0;
    uint32_t flags = ARG(6);
    if (!(flags & 0x0002u)) { w->x = (int)ARG(2); w->y = (int)ARG(3); }   /* SWP_NOMOVE */
    if (!(flags & 0x0001u)) { w->w = (int)ARG(4); w->h = (int)ARG(5); }   /* SWP_NOSIZE */
    if (flags & 0x0040u) w->visible = 1;                                  /* SWP_SHOWWINDOW */
    if (flags & 0x0080u) w->visible = 0;                                  /* SWP_HIDEWINDOW */
    VLOG("[void] SetWindowPos(%08X) -> %dx%d at %d,%d flags %X", w->hwnd, w->w, w->h, w->x, w->y, flags);
    notify_geometry(w);
    return 1;
}

WINAPI_EXPORT(U32, MoveWindow, 6)
{
    window_t *w = find_window(ARG(0));
    if (!w) return 0;
    w->x = (int)ARG(1); w->y = (int)ARG(2); w->w = (int)ARG(3); w->h = (int)ARG(4);
    VLOG("[void] MoveWindow(%08X) -> %dx%d at %d,%d (caller %08X)", w->hwnd, w->w, w->h, w->x, w->y, g_cur_func);
    notify_geometry(w);
    return 1;
}

WINAPI_EXPORT(U32, AdjustWindowRectEx, 4)
{
    /* Windows here are borderless: the client rectangle is the window. */
    return 1;
}
WINAPI_EXPORT(U32, AdjustWindowRect, 3) { return 1; }

static uint32_t store_rect(uint32_t out, int l, int t, int r, int b)
{
    MEM32(out) = (uint32_t)l; MEM32(out + 4) = (uint32_t)t; MEM32(out + 8) = (uint32_t)r; MEM32(out + 12) = (uint32_t)b;
    return 1;
}

WINAPI_EXPORT(U32, GetClientRect, 2)
{
    window_t *w = find_window(ARG(0));
    if (!w) { void_set_last_error(1400u); return 0; }
    return store_rect(ARG(1), 0, 0, w->w, w->h);
}

WINAPI_EXPORT(U32, GetWindowRect, 2)
{
    window_t *w = find_window(ARG(0));
    if (!w) { void_set_last_error(1400u); return 0; }
    return store_rect(ARG(1), w->x, w->y, w->x + w->w, w->y + w->h);
}

WINAPI_EXPORT(U32, ClientToScreen, 2)
{
    window_t *w = find_window(ARG(0));
    if (!w) return 0;
    MEM32(ARG(1)) += (uint32_t)w->x;
    MEM32(ARG(1) + 4) += (uint32_t)w->y;
    return 1;
}

WINAPI_EXPORT(U32, ScreenToClient, 2)
{
    window_t *w = find_window(ARG(0));
    if (!w) return 0;
    MEM32(ARG(1)) -= (uint32_t)w->x;
    MEM32(ARG(1) + 4) -= (uint32_t)w->y;
    return 1;
}

WINAPI_EXPORT(U32, GetWindowLongA, 2)
{
    window_t *w = find_window(ARG(0));
    if (!w) { void_set_last_error(1400u); return 0; }
    int32_t index = (int32_t)ARG(1);
    switch (index) {
    case -4: return w->wndproc;
    case -6: return w->instance;
    case -8: return w->parent;
    case -12: return w->id;
    case -16: return w->style | (w->visible ? 0x10000000u : 0);
    case -20: return w->exstyle;
    case -21: return w->userdata;
    default:
        if (index >= 0 && index + 4 <= 64) { uint32_t v; memcpy(&v, w->extra + index, 4); return v; }
        return 0;
    }
}

static uint32_t set_window_long(void)
{
    window_t *w = find_window(ARG(0));
    if (!w) { void_set_last_error(1400u); return 0; }
    int32_t index = (int32_t)ARG(1);
    uint32_t value = ARG(2), old = 0;
    switch (index) {
    case -4: old = w->wndproc; w->wndproc = value; break;
    case -16: old = w->style; w->style = value; break;
    case -20: old = w->exstyle; w->exstyle = value; break;
    case -21: old = w->userdata; w->userdata = value; break;
    case -12: old = w->id; w->id = value; break;
    default:
        if (index >= 0 && index + 4 <= 64) { memcpy(&old, w->extra + index, 4); memcpy(w->extra + index, &value, 4); }
        break;
    }
#ifdef VOID_HAS_CASTAWAY
    if (old != value && w->hwnd == main_window && (index == -4 || index == -21) && s2_is_castaway())
        s2_cs_text_native_changed();
#endif
    return old;
}

WINAPI_EXPORT(U32, SetWindowLongA, 3) { return set_window_long(); }
WINAPI_EXPORT(U32, SetWindowLongW, 3) { return set_window_long(); }

WINAPI_EXPORT(U32, SetWindowTextW, 2)
{
    window_t *w = find_window(ARG(0));
    char *t = void_wstr_utf8(ARG(1));
    if (w && t) snprintf(w->title, sizeof w->title, "%s", t);
    VLOG("[void] SetWindowTextW: %s", t ? t : "");
    free(t);
    return w != NULL;
}

WINAPI_EXPORT(U32, SetWindowTextA, 2)
{
    window_t *w = find_window(ARG(0));
    char *t = void_astr_utf8(ARG(1));
    if (w && t) snprintf(w->title, sizeof w->title, "%s", t);
    free(t);
    return w != NULL;
}

WINAPI_EXPORT(U32, GetForegroundWindow, 0) { return focus_window ? focus_window : main_window; }
WINAPI_EXPORT(U32, GetActiveWindow, 0) { return focus_window ? focus_window : main_window; }
WINAPI_EXPORT(U32, GetFocus, 0) { return focus_window; }
WINAPI_EXPORT(U32, SetForegroundWindow, 1) { return 1; }
WINAPI_EXPORT(U32, SetFocus, 1) { uint32_t old = focus_window; focus_window = ARG(0); return old; }
WINAPI_EXPORT(U32, GetMenu, 1) { return 0; }
WINAPI_EXPORT(U32, IsWindow, 1) { return find_window(ARG(0)) != NULL; }
WINAPI_EXPORT(U32, IsWindowVisible, 1) { window_t *w = find_window(ARG(0)); return w && w->visible; }
WINAPI_EXPORT(U32, IsIconic, 1) { return 0; }
WINAPI_EXPORT(U32, GetDesktopWindow, 0) { return 0x00010000u; }

/* ------------------------------------------------------------- metrics */
WINAPI_EXPORT(U32, GetSystemMetrics, 1)
{
    int sw, sh;
    void_input_screen_size(&sw, &sh);
    switch (ARG(0)) {
    case 0: case 16: case 78: return (uint32_t)sw;    /* SM_CXSCREEN, SM_CXFULLSCREEN, SM_CXVIRTUALSCREEN */
    case 1: case 17: case 79: return (uint32_t)sh;
    case 2: case 3: return 17;                        /* scroll bars */
    case 4: return 23;                                /* SM_CYCAPTION */
    case 5: case 6: return 1;                         /* borders */
    case 7: case 8: return 3;                         /* dialog frame */
    case 11: case 12: return 32;                      /* icon */
    case 13: case 14: return 32;                      /* cursor */
    case 19: return 1;                                /* SM_MOUSEPRESENT */
    case 23: return 0;                                /* SM_SWAPBUTTON */
    case 32: case 33: return 4;                       /* frame */
    case 36: case 37: return 4;                       /* double click */
    case 68: case 69: return 4;                       /* SM_CXDRAG, SM_CYDRAG */
    case 43: return 3;                                /* SM_CMOUSEBUTTONS */
    case 75: return 1;                                /* SM_MOUSEWHEELPRESENT */
    case 76: case 77: return 0;                       /* virtual screen origin */
    case 80: return 1;                                /* SM_CMONITORS */
    case 81: return 1;                                /* SM_SAMEDISPLAYFORMAT */
    case 0x1000: return 0;                            /* SM_REMOTESESSION */
    default: return 0;
    }
}

/* -------------------------------------------------------- cursor & keys */
WINAPI_EXPORT(U32, GetCursorPos, 1)
{
    uint32_t x, y;
    void_input_cursor(&x, &y);
    MEM32(ARG(0)) = x;
    MEM32(ARG(0) + 4) = y;
    return 1;
}

WINAPI_EXPORT(U32, SetCursorPos, 2)
{
#ifdef VOID_HAS_CASTAWAY
    /* The lifted ICALL at 0070743C pushes RECOMP_RETADDR, so identify the
     * native manager by its preserved caller identity, not a guest return PC.
     * Only a held physical MMB on the captured main window needs feedback. */
    if (s2_is_castaway() && g_cur_func == 0x007073D5u && s2_cs_drag_owned_warp((int)ARG(0), (int)ARG(1))) return 1;
    if (s2_is_castaway() && g_cur_func == 0x007073D5u && capture_window == main_window &&
        focus_window == main_window && main_window) {
        window_t *w = find_window(main_window);
        if (w && w->thread == void_thread_id()) {
            void_input_cs_recenter(w->hwnd, (int)ARG(0), (int)ARG(1));
            return 1;
        }
    }
    /* CS restores the cursor to its stored mouse point, which 00708CC1 made
     * logical (finger px / UI factor). Taken as pixels it moved the cursor
     * toward the top-left and the next polled move put the Live hover and
     * Go Here target there (item 10). Restore the physical pixel. */
    if (s2_is_castaway() && s2_ui_factor() > 1.0) {
        double f = s2_ui_factor();
        int x = (int)((int32_t)ARG(0) * f + 0.5), y = (int)((int32_t)ARG(1) * f + 0.5);
        static unsigned warp_logs;
        if (warp_logs++ < 40)
            void_log("[cs-warp] func=%08X in=%d,%d out=%d,%d factor=%.4f", g_cur_func, (int32_t)ARG(0), (int32_t)ARG(1), x, y, f);
        void_input_set_cursor(x, y);
        return 1;
    }
#endif
#if defined(VOID_PETSTORIES) || defined(VOID_LIFESTORIES)
    {   /* The game restores its stored, logical mouse point: give the finger pixel back (CS item 10). */
        int32_t x, y;
        if (s2_stories_recent_pixel((int32_t)ARG(0), (int32_t)ARG(1), &x, &y)) {
            void_input_set_cursor(x, y);
            return 1;
        }
    }
#endif
    void_input_set_cursor((int)ARG(0), (int)ARG(1));
    return 1;
}

/* Shared by the game thread and the optional Android hardware-pointer view.
 * Registry is bounded, handles never alias freed slots, all art stays local. */
static pthread_mutex_t cursor_lock = PTHREAD_MUTEX_INITIALIZER;
static struct { uint32_t handle; s2_cursor_image *image; } cursor_images[256];
static uint32_t cursor_selected, cursor_serial=1, cursor_revision=1;
static uint64_t cursor_started;
static size_t cursor_bytes;
static int cursor_count;
static uint32_t cursor_load_file(const char *windows)
{
    char *path=windows?void_path_to_host(windows):NULL;
    if(!path)return 0;
    FILE *file=fopen(path,"rb");
    const zm_entry *zip=!file?s2_zip_find(path):NULL;
    struct stat st; uint64_t size=0;
    if(file){if(!fstat(fileno(file),&st)&&st.st_size>0)size=(uint64_t)st.st_size;}
    else if(zip)size=zip->size;
    uint8_t *bytes=size&&size<=8*1024*1024?malloc((size_t)size):NULL;
    int read=bytes&&(file?fread(bytes,1,(size_t)size,file)==size:s2_zip_read(zip,bytes,(size_t)size,0)==(long long)size);
    if(file)fclose(file);free(path);
    s2_cursor_image *image=read?cursor_image_decode(bytes,(size_t)size):NULL;free(bytes);
    if(!image)return 0;
    size_t bytes_used=0;for(unsigned n=0;n<image->frames;n++)bytes_used+=(size_t)image->frame[n].w*image->frame[n].h*4;
    uint32_t handle=0;
    pthread_mutex_lock(&cursor_lock);
    for(unsigned n=0;cursor_bytes+bytes_used<=16*1024*1024&&n<256;n++)if(!cursor_images[n].handle){
        if(cursor_serial<0xFFFFFFu){handle=0x71000000u|cursor_serial++;cursor_images[n].handle=handle;cursor_images[n].image=image;cursor_bytes+=bytes_used;}
        break;
    }
    pthread_mutex_unlock(&cursor_lock);
    if(!handle)cursor_image_free(image);
    return handle;
}
static int cursor_destroy(uint32_t handle)
{
    pthread_mutex_lock(&cursor_lock);
    for(unsigned n=0;n<256;n++)if(cursor_images[n].handle==handle&&handle){
        if(cursor_selected==handle){cursor_selected=0;++cursor_revision;}
        s2_cursor_image *image=cursor_images[n].image;
        for(unsigned f=0;f<image->frames;f++)cursor_bytes-=(size_t)image->frame[f].w*image->frame[f].h*4;
        cursor_image_free(image);cursor_images[n].image=NULL;cursor_images[n].handle=0;break;
    }
    pthread_mutex_unlock(&cursor_lock);return 1;
}
#if defined(VOID_ANDROID_APP) || defined(VOID_PETSTORIES) || defined(VOID_LIFESTORIES)
#include <jni.h>
/* Header: serial,width,height,hotspot x/y,cursor x/y,screen width/height.
 * Pixels follow only when the image/animation frame changed. No guest calls. */
jintArray s2_cursor_sample_jni(JNIEnv *env,jint previous)
{
    uint32_t x,y;int w,h;void_input_cursor(&x,&y);void_input_screen_size(&w,&h);
    pthread_mutex_lock(&cursor_lock);
    s2_cursor_image *image=NULL;
    for(unsigned n=0;n<256;n++)if(cursor_images[n].handle==cursor_selected&&cursor_selected){image=cursor_images[n].image;break;}
    jintArray result=NULL;
    if(cursor_count<0||!cursor_selected){
        /* A hidden native cursor is different from an unavailable asset:
         * Android must hide its pointer too, and the controller ring stays off. */
        result=(*env)->NewIntArray(env,9);
        if(result){jint hidden[]={0,-1,-1,0,0,x,y,w,h};(*env)->SetIntArrayRegion(env,result,0,9,hidden);}
    }else if(image){
        unsigned step=cursor_image_step(image,void_monotonic_ns()-cursor_started);
        s2_cursor_frame *frame=image->frame+image->sequence[step];
        uint32_t serial=cursor_revision*257u+step;
        int pixels=(uint32_t)previous==serial?0:(int)(frame->w*frame->h);
        result=(*env)->NewIntArray(env,9+pixels);
        if(result){
            jint header[]={serial,frame->w,frame->h,frame->x,frame->y,x,y,w,h};
            (*env)->SetIntArrayRegion(env,result,0,9,header);
            if(pixels)(*env)->SetIntArrayRegion(env,result,9,pixels,(const jint *)frame->pixels);
        }
    }
    pthread_mutex_unlock(&cursor_lock);return result;
}
JNIEXPORT jintArray JNICALL Java_org_sims2_port_GameInput_nativeCursorFrame(JNIEnv *env,jclass cls,jint previous)
{ (void)cls;return s2_cursor_sample_jni(env,previous); }
#endif
WINAPI_EXPORT(U32, ShowCursor, 1)
{
    pthread_mutex_lock(&cursor_lock);
    cursor_count += ARG(0) ? 1 : -1;
    uint32_t result=(uint32_t)cursor_count;
    pthread_mutex_unlock(&cursor_lock);
    return result;
}

WINAPI_EXPORT(U32, ClipCursor, 1) { return 1; }
WINAPI_EXPORT(U32, SetCursor, 1)
{
    pthread_mutex_lock(&cursor_lock);
    uint32_t before=cursor_selected;
    if(before!=ARG(0)){cursor_selected=ARG(0);cursor_started=void_monotonic_ns();++cursor_revision;}
    pthread_mutex_unlock(&cursor_lock);return before;
}
WINAPI_EXPORT(U32, GetKeyState, 1)
{
    uint32_t vk = ARG(0) & 0xFFu;
    if ((vk == 0x10 || vk == 0xA0 || vk == 0xA1) && cs_shift_depth) return 0xFFFF8000u;
#ifdef VOID_HAS_CASTAWAY
    uint32_t mk = vk == 1 ? 1u : vk == 2 ? 2u : vk == 4 ? 0x10u : 0;
    if (mk && s2_is_castaway()) {
        pthread_mutex_lock(&user_lock);
        queue_t *q = queue_for(void_thread_id());
        uint32_t down = q && (q->mouse_keys & mk);
        pthread_mutex_unlock(&user_lock);
        return down ? 0xFFFF8000u : 0;
    }
#endif
    return (uint32_t)(int32_t)void_input_key_state(vk);
}
WINAPI_EXPORT(U32, GetAsyncKeyState, 1)
{
    uint32_t vk = ARG(0) & 0xFFu;
    if ((vk == 0x10 || vk == 0xA0 || vk == 0xA1) && cs_shift_depth) return 0xFFFF8000u;
    return (uint32_t)(int32_t)void_input_key_state(vk);
}
WINAPI_EXPORT(U32, LoadCursorA, 2) { return 0x00020001u + (ARG(1) & 0xFFu); }
WINAPI_EXPORT(U32, LoadCursorW, 2) { return 0x00020001u + (ARG(1) & 0xFFu); }
WINAPI_EXPORT(U32, LoadIconW, 2) { return 0x00030001u + (ARG(1) & 0xFFu); }
WINAPI_EXPORT(U32, LoadIconA, 2) { return 0x00030001u + (ARG(1) & 0xFFu); }

/* ---------------------------------------------------------- resources */
/* Find a resource data entry: type / name (ids only) / first language. */
uint32_t void_resource_find(uint32_t module, uint32_t type, uint32_t name, uint32_t *size)
{
    if (!module) module = void_module_exe_base();
    uint32_t nt = module + MEM32(module + 0x3C);
    uint32_t rva = MEM32(nt + 0x78 + 8 * 2);
    if (!rva) return 0;
    uint32_t root = module + rva;
    uint32_t ids[2] = { type, name };
    uint32_t dir = root;
    for (int level = 0; level < 3; ++level) {
        uint32_t named = MEM16(dir + 12), idcount = MEM16(dir + 14);
        uint32_t entry = dir + 16, found = 0;
        for (uint32_t i = 0; i < named + idcount; ++i, entry += 8) {
            uint32_t id = MEM32(entry), offset = MEM32(entry + 4);
            if (level == 2 || (!(id & 0x80000000u) && id == ids[level])) { found = offset; break; }
        }
        if (!found) return 0;
        if (found & 0x80000000u) dir = root + (found & 0x7FFFFFFFu);
        else {
            uint32_t data = root + found;
            if (size) *size = MEM32(data + 4);
            return module + MEM32(data);
        }
    }
    return 0;
}

WINAPI_EXPORT(U32, LoadStringW, 4)
{
    uint32_t module = ARG(0), id = ARG(1), buffer = ARG(2), cap = ARG(3);
    uint32_t size = 0;
    uint32_t block = void_resource_find(module, 6u, id / 16u + 1u, &size);
    if (!block) { if (cap) MEM16(buffer) = 0; return 0; }
    uint32_t p = block;
    for (uint32_t i = 0; i < (id & 15u); ++i) p += 2u + 2u * MEM16(p);
    uint32_t len = MEM16(p);
    if (!cap) { MEM32(buffer) = p + 2; return len; }   /* read-only pointer form */
    uint32_t n = len < cap - 1 ? len : cap - 1;
    memcpy(GPTR(buffer), GPTR(p + 2), 2 * n);
    MEM16(buffer + 2 * n) = 0;
    return n;
}

WINAPI_EXPORT(U32, LoadStringA, 4)
{
    uint32_t module = ARG(0), id = ARG(1), buffer = ARG(2), cap = ARG(3);
    uint32_t size = 0;
    uint32_t block = void_resource_find(module, 6u, id / 16u + 1u, &size);
    if (!block || !cap) { if (cap) MEM8(buffer) = 0; return 0; }
    uint32_t p = block;
    for (uint32_t i = 0; i < (id & 15u); ++i) p += 2u + 2u * MEM16(p);
    uint32_t len = MEM16(p), n = len < cap - 1 ? len : cap - 1;
    for (uint32_t i = 0; i < n; ++i) {
        uint8_t b;
        void_u16_to_cp1252(MEM16(p + 2 + 2 * i), &b);
        MEM8(buffer + i) = b;
    }
    MEM8(buffer + n) = 0;
    return n;
}

/* --------------------------------------------------------- message boxes */
static uint32_t message_box(uint32_t text_va, uint32_t caption_va, uint32_t type, int wide)
{
    char *text = wide ? void_wstr_utf8(text_va) : void_astr_utf8(text_va);
    char *caption = wide ? void_wstr_utf8(caption_va) : void_astr_utf8(caption_va);
    void_log("[void] MessageBox [%s] type=%08X from %08X", s2_profile_game_name(), type, g_cur_func);
    if (caption) s2_log_alert("MessageBox caption", caption);
    if (text) s2_log_alert("MessageBox text", text);
    void_log_flush();
#ifdef VOID_ANDROID_APP
    if ((caption && *caption) || (text && *text))
        s2_android_game_alert(caption ? caption : "", text ? text : "", 0);
#endif
    if (s2_is_castaway() && (type & 0xF0u) == 0x10u) {
        void_dump_state("Castaway error MessageBox");
    }
    free(text); free(caption);
    /* Keep the existing guest replies independent of UI acknowledgement. */
    switch (type & 0xFu) {
    case 1: return 1;      /* MB_OKCANCEL -> IDOK */
    case 2: return 3;      /* MB_ABORTRETRYIGNORE -> IDABORT */
    case 3: case 4: return 6;   /* YESNO(CANCEL) -> IDYES */
    case 5: return 2;      /* MB_RETRYCANCEL -> IDCANCEL */
    default: return 1;
    }
}

WINAPI_EXPORT(U32, MessageBoxA, 4) { return message_box(ARG(1), ARG(2), ARG(3), 0); }
WINAPI_EXPORT(U32, MessageBoxW, 4) { return message_box(ARG(1), ARG(2), ARG(3), 1); }

WINAPI_EXPORT(U32, DrawTextA, 5)
{
    char *text = void_astr_utf8(ARG(1));
    VLOG("[void] DrawTextA(%08X, \"%s\")", ARG(0), text ? text : "");
    free(text);
    return 16;
}

WINAPI_EXPORT(U32, GetDC, 1) { return 0x00040001u; }
WINAPI_EXPORT(U32, ReleaseDC, 2) { return 1; }
WINAPI_EXPORT(U32, InvalidateRect, 3) { return 1; }
WINAPI_EXPORT(U32, ValidateRect, 2) { return 1; }

/* ------------------------------------------------- Sims 2 additions */
/* Timers: WM_TIMER is posted to the owner's queue when due (one pending per
 * timer, as Windows coalesces them); a TIMERPROC rides in lParam and
 * DispatchMessage calls it. */
typedef struct { uint32_t hwnd, id, elapse, proc, thread; uint64_t due; int alive, pending; } timer_t_;
static timer_t_ timers[64];
static uint32_t next_timer_id = 0x7F00;

static void timers_post_due(void)
{
    uint64_t now = void_monotonic_ns() / 1000000ull;
    for (int i = 0; i < 64; ++i) {
        timer_t_ *t = &timers[i];
        if (!t->alive || t->pending || now < t->due) continue;
        queue_t *q = queue_for(t->thread);
        if (!q || q->count + q->release_slots >= 1024) continue;
        t->pending = 1;
        t->due = now + (t->elapse ? t->elapse : 1);
        /* The caller holds user_lock (queue_push would take it again). */
        qmsg_t *m = &q->items[(q->head + q->count++) % 1024];
        m->hwnd = t->hwnd; m->msg = 0x0113u; m->wparam = t->id; m->lparam = t->proc;
        m->time = void_tick_ms();
        void_input_cursor(&m->x, &m->y);
    }
}

static void timer_delivered(uint32_t hwnd, uint32_t id)
{
    for (int i = 0; i < 64; ++i)
        if (timers[i].alive && timers[i].hwnd == hwnd && timers[i].id == id) timers[i].pending = 0;
}

WINAPI_EXPORT(U32, SetTimer, 4)
{
    uint32_t hwnd = ARG(0), id = ARG(1), elapse = ARG(2), proc = ARG(3);
    if (elapse < 10) elapse = 10;           /* USER_TIMER_MINIMUM */
    pthread_mutex_lock(&user_lock);
    timer_t_ *slot = NULL;
    for (int i = 0; i < 64; ++i)
        if (timers[i].alive && timers[i].hwnd == hwnd && hwnd && timers[i].id == id) { slot = &timers[i]; break; }
    for (int i = 0; i < 64 && !slot; ++i) if (!timers[i].alive) slot = &timers[i];
    uint32_t result = 0;
    if (slot) {
        if (!hwnd) id = next_timer_id++;
        window_t *w = find_window(hwnd);
        slot->hwnd = hwnd; slot->id = id; slot->elapse = elapse; slot->proc = proc;
        slot->thread = w ? w->thread : void_thread_id();
        slot->due = void_monotonic_ns() / 1000000ull + elapse;
        slot->alive = 1; slot->pending = 0;
        result = hwnd ? 1u : id;
        if (hwnd && id) result = id;
    }
    pthread_mutex_unlock(&user_lock);
    VLOG("[user32] SetTimer(%08X, %u, %u ms, proc %08X) = %u", hwnd, id, elapse, proc, result);
    return result;
}
WINAPI_EXPORT(U32, KillTimer, 2)
{
    pthread_mutex_lock(&user_lock);
    uint32_t found = 0;
    for (int i = 0; i < 64; ++i)
        if (timers[i].alive && timers[i].hwnd == ARG(0) && timers[i].id == ARG(1)) { timers[i].alive = 0; found = 1; }
    pthread_mutex_unlock(&user_lock);
    return found;
}

WINAPI_EXPORT(U32, WaitMessage, 0)
{
    for (;;) {
        pump_host_input();
        pthread_mutex_lock(&user_lock);
        timers_post_due();
        queue_t *q = queue_for(void_thread_id());
        int ready = q && (q->count > 0 || q->quit);
        pthread_mutex_unlock(&user_lock);
        if (ready) return 1;
        void_wait_extra_cond(0, NULL, 10, queue_nonempty, q);
    }
}

WINAPI_EXPORT(U32, SetCapture, 1)
{
    uint32_t old = capture_window;
    capture_window = ARG(0);
#ifdef VOID_HAS_CASTAWAY
    drag_capture = s2_is_castaway() ? s2_cs_drag_os_capture(capture_window) : 0;
#endif
    return old;
}
WINAPI_EXPORT(U32, ReleaseCapture, 0)
{
    capture_window = 0;
#ifdef VOID_HAS_CASTAWAY
    drag_capture = 0;
#endif
    return 1;
}
WINAPI_EXPORT(U32, GetCapture, 0) { return capture_window; }
WINAPI_EXPORT(U32, SetActiveWindow, 1) { uint32_t old = focus_window ? focus_window : main_window; return old; }
WINAPI_EXPORT(U32, IsZoomed, 1) { return 0; }
WINAPI_EXPORT(U32, GetAncestor, 2) { return ARG(0); }
WINAPI_EXPORT(U32, GetWindowThreadProcessId, 2)
{
    window_t *w = find_window(ARG(0));
    if (ARG(1)) MEM32(ARG(1)) = 0x100;
    return w ? w->thread : void_thread_id();
}
WINAPI_EXPORT(U32, GetKeyboardLayout, 1) { return 0x04090409u; }

/* WINDOWPLACEMENT: length, flags, showCmd, ptMin, ptMax, rcNormal. */
WINAPI_EXPORT(U32, GetWindowPlacement, 2)
{
    window_t *w = find_window(ARG(0));
    uint32_t out = ARG(1);
    if (!w) return 0;
    MEM32(out + 4) = 0;
    MEM32(out + 8) = 1;                      /* SW_SHOWNORMAL */
    MEM32(out + 12) = MEM32(out + 16) = 0xFFFFFFFFu;
    MEM32(out + 20) = MEM32(out + 24) = 0xFFFFFFFFu;
    MEM32(out + 28) = (uint32_t)w->x; MEM32(out + 32) = (uint32_t)w->y;
    MEM32(out + 36) = (uint32_t)(w->x + w->w); MEM32(out + 40) = (uint32_t)(w->y + w->h);
    return 1;
}

/* WNDCLASSA of a registered class. */
WINAPI_EXPORT(U32, GetClassInfoA, 3)
{
    uint32_t atom;
    char *name = class_name(ARG(1), 0, &atom);
    pthread_mutex_lock(&user_lock);
    wclass_t *c = find_class(name, atom);
    if (c) {
        uint32_t wc = ARG(2);
        memset(GPTR(wc), 0, 40);
        MEM32(wc) = c->style; MEM32(wc + 4) = c->wndproc; MEM32(wc + 12) = c->extra;
        MEM32(wc + 16) = c->instance; MEM32(wc + 28) = c->background; MEM32(wc + 36) = ARG(1);
    }
    pthread_mutex_unlock(&user_lock);
    free(name);
    if (!c) { void_set_last_error(1411u); return 0; }   /* ERROR_CLASS_DOES_NOT_EXIST */
    return c->atom;
}

/* Rectangles. */
WINAPI_EXPORT(U32, IntersectRect, 3)
{
    int32_t l = (int32_t)MEM32(ARG(1)), t = (int32_t)MEM32(ARG(1) + 4), r = (int32_t)MEM32(ARG(1) + 8), b = (int32_t)MEM32(ARG(1) + 12);
    int32_t l2 = (int32_t)MEM32(ARG(2)), t2 = (int32_t)MEM32(ARG(2) + 4), r2 = (int32_t)MEM32(ARG(2) + 8), b2 = (int32_t)MEM32(ARG(2) + 12);
    int32_t L = l > l2 ? l : l2, T = t > t2 ? t : t2, R = r < r2 ? r : r2, B = b < b2 ? b : b2;
    if (L >= R || T >= B) { L = T = R = B = 0; }
    MEM32(ARG(0)) = (uint32_t)L; MEM32(ARG(0) + 4) = (uint32_t)T; MEM32(ARG(0) + 8) = (uint32_t)R; MEM32(ARG(0) + 12) = (uint32_t)B;
    return R > L && B > T;
}
WINAPI_EXPORT(U32, OffsetRect, 3)
{
    MEM32(ARG(0)) += ARG(1); MEM32(ARG(0) + 8) += ARG(1);
    MEM32(ARG(0) + 4) += ARG(2); MEM32(ARG(0) + 12) += ARG(2);
    return 1;
}
WINAPI_EXPORT(U32, FillRect, 3) { return 1; }

/* Monitors: one, the size of the main window's surface. */
static void screen_size(int *w, int *h)
{
    void_window_client_size(0, w, h);
    if (*w <= 0 || *h <= 0) { *w = 1280; *h = 720; }
}
WINAPI_EXPORT(U32, MonitorFromPoint, 3) { return 0x00060001u; }
WINAPI_EXPORT(U32, MonitorFromWindow, 2) { return 0x00060001u; }
WINAPI_EXPORT(U32, GetMonitorInfoA, 2)
{
    uint32_t out = ARG(1);
    int w, h;
    screen_size(&w, &h);
    uint32_t size = MEM32(out);
    MEM32(out + 4) = 0; MEM32(out + 8) = 0; MEM32(out + 12) = (uint32_t)w; MEM32(out + 16) = (uint32_t)h;
    MEM32(out + 20) = 0; MEM32(out + 24) = 0; MEM32(out + 28) = (uint32_t)w; MEM32(out + 32) = (uint32_t)h;
    MEM32(out + 36) = 1;                     /* MONITORINFOF_PRIMARY */
    if (size >= 72) void_utf8_to_ga("\\\\.\\DISPLAY1", out + 40, 32);
    return 1;
}

/* DEVMODEA (156 bytes): dmBitsPerPel +104, dmPelsWidth +108, dmPelsHeight +112,
 * dmDisplayFlags +116, dmDisplayFrequency +120, dmFields +40. */
static const uint16_t display_modes[][2] = {
    {640, 480}, {800, 600}, {1024, 768}, {1280, 720}, {1280, 800}, {1280, 1024}, {1366, 768}, {1600, 900}, {1920, 1080},
};
WINAPI_EXPORT(U32, EnumDisplaySettingsA, 3)
{
    uint32_t mode = ARG(1), out = ARG(2);
    int w, h;
    screen_size(&w, &h);
    if (mode != 0xFFFFFFFFu && mode != 0xFFFFFFFEu) {
        if (mode >= sizeof display_modes / sizeof display_modes[0]) return 0;
        w = display_modes[mode][0];
        h = display_modes[mode][1];
    }
    uint16_t size = MEM16(out + 36);
    memset(GPTR(out), 0, size >= 156 ? 156 : 124);
    void_utf8_to_ga("Android", out, 32);
    MEM16(out + 36) = size ? size : 156;
    MEM32(out + 40) = 0x00040000u | 0x00080000u | 0x00100000u | 0x00400000u;
    MEM32(out + 104) = 32;
    MEM32(out + 108) = (uint32_t)w;
    MEM32(out + 112) = (uint32_t)h;
    MEM32(out + 120) = 60;
    return 1;
}

/* SystemParametersInfoA: the work area is the whole surface; other queries
 * read zero, and settings changes are accepted. */
WINAPI_EXPORT(U32, SystemParametersInfoA, 4)
{
    uint32_t action = ARG(0), param = ARG(2);
    int w, h;
    switch (action) {
    case 0x0030:                             /* SPI_GETWORKAREA */
        screen_size(&w, &h);
        MEM32(param) = 0; MEM32(param + 4) = 0; MEM32(param + 8) = (uint32_t)w; MEM32(param + 12) = (uint32_t)h;
        return 1;
    case 0x0068:                             /* SPI_GETWHEELSCROLLLINES */
        if (param) MEM32(param) = 3;
        return 1;
    case 0x0003: case 0x0010: case 0x0036: case 0x0070: case 0x003A: case 0x0034:
        if (param) MEM32(param) = 0;
        return 1;
    default:
        if (param && (action & 0xFF) < 0x80 && !(action & 1)) MEM32(param) = 0;
        return 1;
    }
}

/* Clipboard: always empty, writes accepted. */
WINAPI_EXPORT(U32, OpenClipboard, 1) { return 1; }
WINAPI_EXPORT(U32, CloseClipboard, 0) { return 1; }
WINAPI_EXPORT(U32, EmptyClipboard, 0) { return 1; }
WINAPI_EXPORT(U32, SetClipboardData, 2) { return ARG(1); }
WINAPI_EXPORT(U32, GetClipboardData, 1) { return 0; }
WINAPI_EXPORT(U32, IsClipboardFormatAvailable, 1) { return 0; }
WINAPI_EXPORT(U32, SetClipboardViewer, 1) { return 0; }
WINAPI_EXPORT(U32, ChangeClipboardChain, 2) { return 1; }

/* Other icon/bitmap handles remain opaque; file cursors have decoded images. */
static uint32_t next_cursor = 0x00070001u;
static uint32_t cursor_guest_file(uint32_t name,int wide)
{
    char *text=wide?void_wstr_utf8(name):void_astr_utf8(name);
    uint32_t handle=cursor_load_file(text);free(text);return handle;
}
WINAPI_EXPORT(U32, LoadImageA, 6) { return ARG(2)==2&&(ARG(5)&0x10)?cursor_guest_file(ARG(1),0):next_cursor++; }
WINAPI_EXPORT(U32, LoadImageW, 6) { return ARG(2)==2&&(ARG(5)&0x10)?cursor_guest_file(ARG(1),1):next_cursor++; }
WINAPI_EXPORT(U32, CreateCursor, 7) { return next_cursor++; }
WINAPI_EXPORT(U32, LoadCursorFromFileA, 1) { return cursor_guest_file(ARG(0),0); }
WINAPI_EXPORT(U32, LoadCursorFromFileW, 1) { return cursor_guest_file(ARG(0),1); }
WINAPI_EXPORT(U32, CreateIconIndirect, 1) { return next_cursor++; }
WINAPI_EXPORT(U32, DestroyCursor, 1) { return cursor_destroy(ARG(0)); }
WINAPI_EXPORT(U32, DestroyIcon, 1) { return cursor_destroy(ARG(0)); }
WINAPI_EXPORT(U32, GetIconInfo, 2)
{
    memset(GPTR(ARG(1)), 0, 20);
    MEM32(ARG(1)) = 0;                       /* fIcon = FALSE: a cursor */
    return 1;
}
WINAPI_EXPORT(U32, GetCursorInfo, 1)
{
    uint32_t out = ARG(0);
    uint32_t x, y;
    void_input_cursor(&x, &y);
    pthread_mutex_lock(&cursor_lock);
    MEM32(out + 4) = cursor_count>=0 && cursor_selected ? 1 : 0;
    MEM32(out + 8) = cursor_selected;
    pthread_mutex_unlock(&cursor_lock);
    MEM32(out + 12) = (uint32_t)x;
    MEM32(out + 16) = (uint32_t)y;
    return 1;
}

/* Painting. */
WINAPI_EXPORT(U32, BeginPaint, 2)
{
    uint32_t ps = ARG(1);
    memset(GPTR(ps), 0, 64);
    MEM32(ps) = 0x00040001u;
    window_t *w = find_window(ARG(0));
    if (w) { MEM32(ps + 16) = (uint32_t)w->w; MEM32(ps + 20) = (uint32_t)w->h; }
    return 0x00040001u;
}
WINAPI_EXPORT(U32, EndPaint, 2) { return 1; }
WINAPI_EXPORT(U32, GetSysColor, 1)
{
    switch (ARG(0)) {
    case 5: return 0xFFFFFFu;                /* COLOR_WINDOW */
    case 8: case 18: return 0;               /* text */
    default: return 0xC0C0C0u;
    }
}
WINAPI_EXPORT(U32, GetSysColorBrush, 1) { return 0x00080000u + (ARG(0) & 0xFFu); }

/* Character case in place (code page 1252). */
static uint32_t char_case_buff(int upper)
{
    uint32_t s = ARG(0), n = ARG(1);
    for (uint32_t i = 0; i < n; ++i) {
        uint16_t c = void_cp1252_to_u16(MEM8(s + i));
        c = (uint16_t)(upper ? towupper(c) : towlower(c));
        uint8_t b;
        if (void_u16_to_cp1252(c, &b)) MEM8(s + i) = b;
    }
    return n;
}
WINAPI_EXPORT(U32, CharUpperBuffA, 2) { return char_case_buff(1); }
WINAPI_EXPORT(U32, CharLowerBuffA, 2) { return char_case_buff(0); }

/* wsprintfA(buffer, format, ...): cdecl, the varargs on the guest stack.
 * %[-][0][width][.prec][l|h]{d,i,u,x,X,c,s,S} and %%. Output is capped at
 * 1024 characters, as on Windows. */
static uint32_t wsprintf_core(uint32_t out, uint32_t format, uint32_t args, int wide)
{
    char buffer[1025];
    size_t n = 0;
    uint32_t p = format;
    for (;;) {
        uint32_t c = wide ? MEM16(p) : MEM8(p);
        p += wide ? 2 : 1;
        if (!c) break;
        if (c != '%') {
            char utf8[8];
            size_t len = void_utf8_encode(wide ? c : void_cp1252_to_u16((uint8_t)c), utf8);
            for (size_t k = 0; k < len && n < 1024; ++k) buffer[n++] = utf8[k];
            continue;
        }
        char spec[32] = "%";
        size_t s = 1;
        uint32_t f;
        for (;;) {
            f = wide ? MEM16(p) : MEM8(p);
            if (f == '-' || f == '0' || f == '#' || (f >= '1' && f <= '9') || f == '.') {
                if (s < 24) spec[s++] = (char)f;
                p += wide ? 2 : 1;
                continue;
            }
            break;
        }
        int is_long = 0, is_short = 0;
        while (f == 'l' || f == 'h') {
            if (f == 'l') is_long = 1; else is_short = 1;
            p += wide ? 2 : 1;
            f = wide ? MEM16(p) : MEM8(p);
        }
        p += wide ? 2 : 1;
        char piece[1100];
        piece[0] = 0;
        switch (f) {
        case '%': snprintf(piece, sizeof piece, "%%"); break;
        case 'd': case 'i': spec[s++] = 'd'; spec[s] = 0; snprintf(piece, sizeof piece, spec, (int32_t)MEM32(args)); args += 4; break;
        case 'u': spec[s++] = 'u'; spec[s] = 0; snprintf(piece, sizeof piece, spec, MEM32(args)); args += 4; break;
        case 'x': case 'X': spec[s++] = (char)f; spec[s] = 0; snprintf(piece, sizeof piece, spec, MEM32(args)); args += 4; break;
        case 'c': {
            uint32_t ch = MEM32(args);
            args += 4;
            piece[void_utf8_encode(wide ? (ch & 0xFFFFu) : void_cp1252_to_u16((uint8_t)ch), piece)] = 0;
            break;
        }
        case 's': case 'S': {
            int str_wide = (f == 'S') ? !wide : (is_long ? 1 : is_short ? 0 : wide);
            uint32_t va = MEM32(args);
            args += 4;
            char *text = va ? (str_wide ? void_wstr_utf8(va) : void_astr_utf8(va)) : strdup("(null)");
            spec[s++] = 's';
            spec[s] = 0;
            snprintf(piece, sizeof piece, spec, text ? text : "");
            free(text);
            break;
        }
        default: break;
        }
        (void)is_long;
        for (size_t k = 0; piece[k] && n < 1024; ++k) buffer[n++] = piece[k];
    }
    buffer[n] = 0;
    return wide ? void_utf8_to_gw(buffer, out, 1025) : void_utf8_to_ga(buffer, out, 1025);
}
CDECL_EXPORT(U32, wsprintfA) { return wsprintf_core(ARG(0), ARG(1), g_esp + 12, 0); }
CDECL_EXPORT(U32, wsprintfW) { return wsprintf_core(ARG(0), ARG(1), g_esp + 12, 1); }
WINAPI_EXPORT(U32, wvsprintfA, 3) { return wsprintf_core(ARG(0), ARG(1), ARG(2), 0); }

/* Multiple-monitor API (the game resolves it with GetProcAddress, multimon.h
 * style, and fills its monitorName configuration variable from
 * EnumDisplayDevicesA): one adapter with one monitor. */
#define MONITOR_HANDLE 0x00060001u
WINAPI_EXPORT(U32, MonitorFromRect, 2) { return MONITOR_HANDLE; }
/* EnumDisplayMonitors(hdc, clip, MONITORENUMPROC, data): BOOL CALLBACK(HMONITOR, HDC, LPRECT, LPARAM). */
WINAPI_EXPORT(U32, EnumDisplayMonitors, 4)
{
    int w, h;
    screen_size(&w, &h);
    uint32_t rect = void_galloc(16);
    MEM32(rect) = 0; MEM32(rect + 4) = 0; MEM32(rect + 8) = (uint32_t)w; MEM32(rect + 12) = (uint32_t)h;
    uint32_t args[4] = { MONITOR_HANDLE, ARG(0), rect, ARG(3) };
    void_call_guest(ARG(2), 4, args, 1);
    void_gfree(rect);
    return 1;
}
/* DISPLAY_DEVICE: cb, DeviceName[32], DeviceString[128], StateFlags, DeviceID[128], DeviceKey[128]. */
static uint32_t enum_display_devices(int wide)
{
    char *device = ARG(0) ? (wide ? void_wstr_utf8(ARG(0)) : void_astr_utf8(ARG(0))) : NULL;
    uint32_t index = ARG(1), out = ARG(2), unit = wide ? 2u : 1u;
    const char *name, *description, *id, *key;
    uint32_t flags;
    if (!device || !*device) {
        if (index > 0) { free(device); return 0; }
        name = "\\\\.\\DISPLAY1";
        description = "Mali-G76 (Android)";
        flags = 0x1u | 0x4u;                 /* ATTACHED_TO_DESKTOP | PRIMARY_DEVICE */
        id = "PCI\\VEN_10DE&DEV_2882&SUBSYS_51611462&REV_A1";
        key = "\\Registry\\Machine\\System\\CurrentControlSet\\Control\\Video\\{00000000-0000-0000-0000-000000000000}\\0000";
    } else {
        if (index > 0) { free(device); return 0; }
        name = "\\\\.\\DISPLAY1\\Monitor0";
        description = "Android Display";
        flags = 0x1u | 0x2u;                 /* DISPLAY_DEVICE_ACTIVE | ATTACHED */
        id = "MONITOR\\ANDROID\\{4d36e96e-e325-11ce-bfc1-08002be10318}\\0000";
        key = "\\Registry\\Machine\\System\\CurrentControlSet\\Control\\Class\\{4d36e96e-e325-11ce-bfc1-08002be10318}\\0000";
    }
    free(device);
    uint32_t size = MEM32(out);
    memset(GPTR(out + 4), 0, size > 4 ? size - 4 : 0);
    if (wide) {
        void_utf8_to_gw(name, out + 4, 32);
        void_utf8_to_gw(description, out + 4 + 32 * unit, 128);
    } else {
        void_utf8_to_ga(name, out + 4, 32);
        void_utf8_to_ga(description, out + 4 + 32, 128);
    }
    MEM32(out + 4 + 160 * unit) = flags;
    if (size >= 4 + 160 * unit + 4 + 128 * unit) {
        if (wide) void_utf8_to_gw(id, out + 8 + 160 * unit, 128); else void_utf8_to_ga(id, out + 8 + 160, 128);
    }
    if (size >= 4 + 160 * unit + 4 + 256 * unit) {
        if (wide) void_utf8_to_gw(key, out + 8 + 288 * unit, 128); else void_utf8_to_ga(key, out + 8 + 288, 128);
    }
    return 1;
}
WINAPI_EXPORT(U32, EnumDisplayDevicesA, 4) { return enum_display_devices(0); }
WINAPI_EXPORT(U32, EnumDisplayDevicesW, 4) { return enum_display_devices(1); }
WINAPI_EXPORT(U32, GetMonitorInfoW, 2)
{
    uint32_t out = ARG(1);
    int w, h;
    screen_size(&w, &h);
    uint32_t size = MEM32(out);
    MEM32(out + 4) = 0; MEM32(out + 8) = 0; MEM32(out + 12) = (uint32_t)w; MEM32(out + 16) = (uint32_t)h;
    MEM32(out + 20) = 0; MEM32(out + 24) = 0; MEM32(out + 28) = (uint32_t)w; MEM32(out + 32) = (uint32_t)h;
    MEM32(out + 36) = 1;
    if (size >= 104) void_utf8_to_gw("\\\\.\\DISPLAY1", out + 40, 32);
    return 1;
}
