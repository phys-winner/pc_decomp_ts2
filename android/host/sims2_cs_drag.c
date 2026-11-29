/* Castaway only. The producer can offer coordinates/end, never a guest pointer
 * or callback. All native state below the mailbox belongs to the guest owner. */
#include "host.h"
#ifdef VOID_HAS_CASTAWAY
#include "input.h"
#include "sims2_cs_drag.h"
#include <stdatomic.h>

#define CS_DRAG_NS 250000000u
static pthread_mutex_t drag_lock = PTHREAD_MUTEX_INITIALIZER;
static unsigned next_drag;
static _Atomic unsigned drag_id, canceled_id;
static struct {
    struct cs_packet_world world;
    unsigned epoch;
    uint64_t physical, expires;
    int key, width, height, x, y, mx, my, dirty, end;
} request;
static struct {
    struct cs_packet_world world;
    uint32_t thread, tool, iface, deque, slot;
    uint32_t raw, object, event, router_event, route_frame, callback, end_stack;
    unsigned id, epoch, wnd, translator, phase, route, native_end;
    uint64_t physical, expires;
    int key, width, height, x, y, px, py;
    int sent, accepted, appended, ack, held, owned, widget_owned, abort, busy, body, warp, ending;
    int settling, cleaned;
} drag;

static unsigned mk(void) { return drag.key == 2 ? 2u : 0x10u; }
static uint32_t tool_vt(void) { return drag.key == 2 ? 0x011A55C0u : 0x011A5650u; }
static uint32_t tool_proc(void) { return drag.key == 2 ? 0x004C7274u : 0x004C6B63u; }
static int owner(void) { return drag.id && drag.thread == void_thread_id(); }
static int empty(void) { return MEM32(drag.deque) == MEM32(drag.deque + 0x10); }
static int active(void) { return MEM8(drag.tool + 0x29) != 0; }
static int attached(void) { return MEM32(drag.tool + 4) == drag.iface; }
static int capture_supported(void)
{
    return void_vm_readable(drag.world.manager + 0x1C8, 1) && MEM8(drag.world.manager + 0x1C8);
}
static int current(void)
{
    return !drag.abort && canceled_id != drag.id && void_input_cs_idle_generation() == drag.physical &&
        s2_cs_drag_same(&drag.world, drag.epoch, drag.owned ? drag.world.scene : 0, drag.id) &&
        capture_supported() &&
        (!drag.owned || (drag.widget_owned && active() && attached())) &&
        (drag.phase == CS_DRAG_DOWN || void_cs_drag_capture(drag.id, drag.world.hwnd) ||
         (drag.phase == CS_DRAG_UP && drag.accepted));
}

int s2_cs_drag_busy(void) { return atomic_load(&drag_id) != 0; }
int s2_cs_drag_defer(void) { return owner() && !drag.cleaned && (drag.busy || drag.body || drag.route); }
int s2_cs_drag_pump(void)
{
    return s2_is_castaway() && !s2_cs_drag_defer() &&
        (g_cur_func == 0x00405417u || g_cur_func == 0x00E71973u);
}

unsigned s2_cs_drag_begin(int key, int x, int y, unsigned epoch)
{
    if (!s2_is_castaway() || (key != 2 && key != 4)) return 0;
    pthread_mutex_lock(&drag_lock);
    unsigned id = 0;
    if (!drag_id && s2_cs_drag_world(&request.world, epoch)) {
        void_input_screen_size(&request.width, &request.height);
        request.physical = void_input_cs_idle_generation();
        if (request.physical && x >= 0 && y >= 0 && x < request.width && y < request.height) {
            if (!++next_drag) ++next_drag;
            request.epoch = epoch; request.key = key; request.x = x; request.y = y;
            request.mx = request.my = request.dirty = request.end = 0;
            request.expires = void_monotonic_ns() + CS_DRAG_NS;
            atomic_store(&canceled_id, 0);
            atomic_store(&drag_id, id = next_drag);
        }
    }
    pthread_mutex_unlock(&drag_lock);
    if (id) void_wait_broadcast();
    return id;
}

static int clamp(int v, int lo, int hi) { return v < lo ? lo : v > hi ? hi : v; }
void s2_cs_drag_sample(unsigned id, int phase, int x, int y, int dx, int dy)
{
    pthread_mutex_lock(&drag_lock);
    if (id && id == drag_id) {
        if (phase == CS_DRAG_CANCEL) { request.end = phase; atomic_store(&canceled_id, id); }
        else if (phase == CS_DRAG_UP && !request.end) request.end = phase;
        else if (phase == CS_DRAG_MOVE && !request.end) {
            if (request.key == 2) {
                request.mx = clamp(x, 0, request.width - 1);
                request.my = clamp(y, 0, request.height - 1);
            } else {
                /* Bounded backlog. Each original orbit action uses one axis. */
                request.mx = clamp(request.mx + clamp(dx, -128, 128), -128, 128);
                request.my = clamp(request.my + clamp(dy, -128, 128), -128, 128);
            }
            request.dirty = 1;
        }
    }
    pthread_mutex_unlock(&drag_lock);
}

/* Original bound map lookup 0060A25C: this = router interface - 8,
 * ret 4, returns &node.tool (or zero). No guessed tree/pointer rebasing. */
static uint32_t binding(unsigned key)
{
    uint32_t p = void_call_guest_this(0x0060A25Cu, drag.world.router - 8, 1, &key);
    return p && void_vm_readable(p, 4) ? MEM32(p) : 0;
}

struct ref_abi { uint32_t vt, add, release; };
static const struct ref_abi refs[] = {
    {0x011D2300u, 0x01087F32u, 0x01087F3Au}, /* manager */
    {0x011BF478u, 0x005434F0u, 0x0060ADFDu}, /* router, adjusted by its thunks */
    {0x011B61D8u, 0x00596E7Au, 0x00596E9Bu}, /* scene + E8 */
    {0x011A55C0u, 0x005DC767u, 0x005DC77Eu}, /* pan, same ABI as orbit */
    {0x011A5650u, 0x005DC767u, 0x005DC77Eu},
    {0x0129D040u, 0x00CAEAF0u, 0x010538C0u}, /* tool holds this view as a raw pointer */
};
static int ref_ok(uint32_t p, const struct ref_abi *r)
{
    return p && void_vm_readable(p, 4) && MEM32(p) == r->vt &&
        void_vm_readable(r->vt, 12) && MEM32(r->vt + 4) == r->add && MEM32(r->vt + 8) == r->release &&
        void_dispatch_find(r->add) && void_dispatch_find(r->release);
}
static unsigned retained;
static uint32_t ref_object(unsigned i)
{
    switch (i) {
    case 0: return drag.world.manager;
    case 1: return drag.iface;
    case 2: return drag.world.view;
    case 3: return drag.world.router;
    default: return drag.tool;
    }
}
static const struct ref_abi *ref_method(unsigned i)
{
    const unsigned indices[] = {0, 2, 5, 1, drag.key == 2 ? 3 : 4};
    return &refs[indices[i]];
}

/* Nested original calls get private argument storage below the saved ESP.
 * No existing callback arguments, return word, or guest tool fields edited. */
static void end_tool(void)
{
    if (!drag.owned || (!active() && (drag.key == 2 ? !MEM8(drag.tool + 0x28) &&
        !MEM32(drag.tool + 0x30) && MEM32(drag.world.manager + 0x30) != drag.world.scene :
        !MEM32(drag.tool + 0x3C)))) return;
    if (attached() || (drag.key == 2 && !MEM32(drag.tool + 4))) {
        void_regs saved;
        void_regs_save(&saved);
        uint32_t pt = g_esp -= 8;
        MEM32(pt) = (uint32_t)drag.px; MEM32(pt + 4) = (uint32_t)drag.py;
        uint32_t args[] = {(uint32_t)drag.key, CS_DRAG_UP, pt, 0};
        drag.native_end = 1;
        void_call_guest_this(tool_proc(), drag.tool, 4, args);
        drag.native_end = 0;
        void_regs_load(&saved);
    }
}

static void settle_router(int detaching)
{
    void_regs saved;
    void_regs_save(&saved);
    void_cs_drag_clear(drag.id, mk());
    /* The tag is still on the front (or the replace/pop hook retired it).
     * Remove it using the original deque operation, never guest index writes. */
    if (drag.slot && !empty() && MEM32(drag.deque) == drag.slot) {
        drag.slot = 0;
        void_call_guest_this(0x00609E40u, drag.deque, 0, NULL);
    }
    if (drag.held && (MEM32(drag.world.router + 0x2C) & (unsigned)drag.key)) {
        uint32_t event = g_esp -= 16;
        MEM32(event) = 0; MEM32(event + 4) = (uint32_t)drag.px;
        MEM32(event + 8) = (uint32_t)drag.py; MEM32(event + 12) = 0;
        uint32_t args[] = {(uint32_t)drag.key, event};
        /* 0060B452 clears the old router held bit and reselects normally.
         * The checked enqueue site omits only a duplicate type-5 record. */
        drag.native_end = detaching ? 3 : 2;
        void_call_guest_this(0x0060B452u, drag.world.router - 8, 2, args);
        drag.native_end = 0;
    }
    void_regs_load(&saved);
}

static void retire(void)
{
    drag.abort = 1;
    if (drag.body || drag.settling || drag.cleaned) return;
    drag.settling = 1;
    settle_router(0);
    end_tool();
    void_regs saved;
    void_regs_save(&saved);
    if (drag.owned && drag.widget_owned && MEM32(drag.world.manager + 0x30) == drag.world.scene) {
        uint32_t scene = drag.world.scene;
        void_call_guest_this(0x00709024u, drag.world.manager, 1, &scene);
    }
    drag.owned = drag.widget_owned = drag.held = 0;
    drag.cleaned = 1;
    drag.settling = 0;
    void_regs_load(&saved);
}

static void finish(void)
{
    retire();
    /* A nested modal can interrupt the dispatch or the original lookup.
     * Settle debt now but keep a canceled scope on those live C frames, so
     * resuming cannot run a stale phase as untagged native input. */
    if (drag.busy || drag.body || drag.route || !drag.cleaned) return;
    drag.busy = 1;
    void_regs saved;
    void_regs_save(&saved);
    while (retained) {
        unsigned i = --retained;
        void_call_guest_this(ref_method(i)->release, ref_object(i), 0, NULL);
    }
    void_regs_load(&saved);
    memset(&drag, 0, sizeof drag);
    pthread_mutex_lock(&drag_lock);
    atomic_store(&drag_id, 0);
    pthread_mutex_unlock(&drag_lock);
}

static int prepare(void)
{
    if (!s2_cs_drag_same(&drag.world, drag.epoch, 0, drag.id) || !drag.world.router ||
        !capture_supported() ||
        !void_vm_readable(drag.world.router, 0x54) || !empty() || MEM32(drag.world.router + 0x2C) ||
        void_input_cs_idle_generation() != drag.physical || !s2_cs_drag_hit(&drag.world, drag.x, drag.y) ||
        !void_dispatch_find(0x0060A25Cu) || !void_dispatch_find(0x00609E40u) ||
        !void_dispatch_find(0x0060B452u) || !void_dispatch_find(0x00709024u) || !void_dispatch_find(tool_proc())) return 0;
    void_regs saved;
    void_regs_save(&saved);
    drag.tool = binding(0x80000000u | (unsigned)drag.key);
    int ok = !binding((unsigned)drag.key) && drag.tool && void_vm_readable(drag.tool, 0x40) &&
        MEM32(drag.tool) == tool_vt() && attached() && !active() && MEM32(drag.tool + 0x1C) == drag.world.view &&
        (drag.key == 2 ? !MEM8(drag.tool + 0x28) && !MEM32(drag.tool + 0x30) :
            !MEM8(drag.tool + 0x34) && !MEM32(drag.tool + 0x38) && !MEM32(drag.tool + 0x3C));
    for (unsigned i = 0; i < 5 && ok; ++i) ok = ref_ok(ref_object(i), ref_method(i));
    if (ok) for (; retained < 5; ++retained)
        void_call_guest_this(ref_method(retained)->add, ref_object(retained), 0, NULL);
    void_regs_load(&saved);
    return ok;
}

void s2_cs_drag_tick(int offer)
{
    if (!s2_cs_drag_busy() || (drag.id && !owner()) || drag.busy || drag.body || drag.route || drag.settling) return;
    int end, fresh = !drag.id;
    pthread_mutex_lock(&drag_lock);
    if (fresh) {
        if (!offer && !request.end && void_monotonic_ns() < request.expires) {
            pthread_mutex_unlock(&drag_lock); return;
        }
        if (request.end || void_monotonic_ns() >= request.expires) {
            atomic_store(&drag_id, 0); pthread_mutex_unlock(&drag_lock); return;
        }
        drag.id = drag_id; drag.thread = void_thread_id(); drag.world = request.world;
        drag.epoch = request.epoch; drag.physical = request.physical; drag.expires = request.expires;
        drag.width = request.width; drag.height = request.height; drag.key = request.key;
        drag.px = drag.x = request.x; drag.py = drag.y = request.y;
        drag.deque = drag.world.router - 8 + 0x3C; drag.iface = drag.world.scene + 0xE8;
        drag.phase = CS_DRAG_DOWN;
    }
    end = request.end;
    pthread_mutex_unlock(&drag_lock);
    if (fresh) {
        drag.busy = 1;
        int ok = prepare();
        drag.busy = 0;
        if (!ok) drag.abort = 1;
    }
    if (end == CS_DRAG_CANCEL || !current() || (drag.phase && void_monotonic_ns() >= drag.expires)) {
        finish(); return;
    }
    if (end && drag.phase == CS_DRAG_DOWN && !drag.owned) { finish(); return; }
    if (!offer || drag.sent) return;
    int x = drag.px, y = drag.py;
    if (!drag.phase) {
        if (!empty()) return;
        pthread_mutex_lock(&drag_lock);
        if (request.end) drag.phase = CS_DRAG_UP;
        else if (request.dirty) {
            drag.phase = CS_DRAG_MOVE;
            if (drag.key == 2) { x = request.mx; y = request.my; request.dirty = 0; }
            else {
                x = drag.x; y = drag.y;
                if (abs(request.mx) >= abs(request.my)) {
                    x = clamp(x + request.mx, 0, drag.width - 1); request.mx = 0;
                } else { y = clamp(y + request.my, 0, drag.height - 1); request.my = 0; }
                request.dirty = request.mx || request.my;
                if (x == drag.x && y == drag.y) drag.phase = 0;
            }
        }
        pthread_mutex_unlock(&drag_lock);
        if (!drag.phase) return;
        drag.px = x; drag.py = y;
        drag.expires = void_monotonic_ns() + CS_DRAG_NS;
    }
    if (end && !drag.owned) { finish(); return; }
    if (void_cs_drag_queue(drag.id, drag.world.hwnd, drag.key, (int)drag.phase, x, y)) drag.sent = 1;
    else if (drag.phase == CS_DRAG_UP) finish(); /* no dependency on queue space for cleanup */
}

void s2_cs_drag_interrupt(uint32_t manager)
{
    if (owner() && drag.world.manager == manager) {
        /* During preflight/ref setup no native action or receipt exists. A
         * modal invalidates it but must not tear down partially pinned refs. */
        if (drag.busy && !drag.accepted && !drag.route) drag.abort = 1;
        else finish();
    }
}

int s2_cs_drag_take(unsigned id, int phase, int sx, int sy)
{
    return owner() && drag.id == id && drag.sent && drag.phase == (unsigned)phase &&
        !drag.accepted && current() && void_input_cs_position(drag.physical, drag.width, drag.height, sx, sy);
}
int s2_cs_drag_dispatch_ok(unsigned id)
{
    if (!owner() || drag.id != id || !drag.sent || drag.accepted) return 0;
    if (!current()) { finish(); return 0; }
    drag.accepted = drag.busy = 1;
    return 1;
}
void s2_cs_drag_dispatched(unsigned id)
{
    if (!owner() || drag.id != id) return;
    drag.busy = 0;
    if (!drag.accepted || !drag.appended || drag.abort) { finish(); return; }
    if (drag.ack) s2_cs_drag_route_done(drag.phase, 0);
}

/* Stack scopes for synchronous original dispatch only. The FIFO receipt
 * (not any of these scopes) is used when the frame-side drain runs. */
unsigned s2_cs_drag_wnd(unsigned id)
{
    unsigned prev = drag.wnd;
    if (owner()) drag.wnd = id;
    return prev;
}
static unsigned message(void)
{
    if (drag.phase == CS_DRAG_MOVE) return 0x200;
    return (drag.key == 2 ? 0x204u : 0x207u) + (drag.phase == CS_DRAG_UP);
}
uint32_t s2_cs_drag_translator(unsigned msg)
{
    if (!owner()) return 0;
    unsigned prev = drag.translator;
    drag.translator = drag.wnd == drag.id && msg == message() ? drag.id : 0;
    return prev;
}
int s2_cs_drag_translate_ok(unsigned msg)
{
    return !owner() || drag.wnd != drag.id || (msg == message() && current());
}
unsigned s2_cs_drag_os_capture(uint32_t hwnd)
{
    return owner() && drag.translator == drag.id && drag.phase == CS_DRAG_DOWN && hwnd == drag.world.hwnd &&
        g_cur_func == (drag.key == 2 ? 0x0066E060u : 0x0066DFA0u) ? drag.id : 0;
}
int s2_cs_drag_owned_warp(int x, int y)
{
    if (!owner() || !drag.warp) return 0;
    /* Never overwrite a fresher physical cursor, nor enqueue another move. */
    void_input_cs_position(drag.physical, drag.width, drag.height,
        clamp(x, 0, drag.width - 1), clamp(y, 0, drag.height - 1));
    return 1;
}
uint32_t s2_cs_drag_raw(uint32_t payload)
{
    if (!owner()) return 0;
    uint32_t prev = drag.raw;
    drag.raw = drag.translator == drag.id ? payload : 0;
    return prev;
}
int s2_cs_drag_post(uint32_t payload, uint32_t object, uint32_t target, uint32_t *previous)
{
    *previous = 0;
    if (!owner()) return 1;
    *previous = drag.object;
    drag.object = 0;
    if (!drag.raw || payload != drag.raw) return 1;
    /* 00E537C3 snapshots listeners and dispatches this *same* object at
     * 00E53865 synchronously. Do not offer to a different/unknown server. */
    if (target != 0x00E537C3u || MEM32(object) != 0x011C53DCu || !current() ||
        (drag.phase == CS_DRAG_DOWN && !void_cs_drag_capture(drag.id, drag.world.hwnd))) return 0;
    drag.object = object;
    return 1;
}
int s2_cs_drag_manager(uint32_t object, uint32_t manager, uint32_t event, uint32_t *previous)
{
    *previous = 0;
    if (!owner()) return 1;
    *previous = drag.event;
    drag.event = 0;
    if (!drag.object || object != drag.object) return 1;
    unsigned type = drag.phase == CS_DRAG_MOVE ? 0xDu :
        (drag.key == 2 ? 8u : 9u) + (drag.phase == CS_DRAG_UP ? 3u : 0u);
    if (manager != drag.world.manager || drag.appended || MEM32(event) != type || !current()) return 0;
    drag.event = event;
    return 1;
}
int s2_cs_drag_router(uint32_t scene, uint32_t router, uint32_t event, uint32_t *previous)
{
    *previous = 0;
    if (!owner()) return 1;
    *previous = drag.router_event;
    drag.router_event = 0;
    if (!drag.event || event != drag.event) return 1;
    if (scene != drag.world.scene || router != drag.world.router || !current() || drag.appended || !empty() ||
        MEM32(router + 0x2C) != (drag.phase == CS_DRAG_DOWN ? 0u : (unsigned)drag.key)) return 0;
    drag.router_event = event;
    return 1;
}
void s2_cs_drag_restore(unsigned scope, uint32_t previous)
{
    if (!owner()) return;
    switch (scope) {
    case 0: drag.translator = previous; break;
    case 1: drag.raw = previous; break;
    case 2: drag.object = previous; break;
    case 3: drag.event = previous; break;
    case 4: drag.router_event = previous; break;
    }
}

int s2_cs_drag_append(uint32_t deque, uint32_t record)
{
    if (!owner() || deque != drag.deque || !drag.router_event) return 1;
    if (drag.phase == CS_DRAG_DOWN) drag.held = 1; /* original 0060B4A0 already ran */
    if (!empty() || drag.appended || MEM32(record) != drag.phase || MEM32(record + 4) != (unsigned)drag.key) {
        drag.abort = 1;
        return 0;
    }
    drag.slot = MEM32(deque);
    drag.appended = 1;
    return 1;
}
void s2_cs_drag_replace(uint32_t deque)
{
    if (!owner() || deque != drag.deque || !drag.slot) return;
    /* A same-block singleton or the last record of a previous block. */
    uint32_t tail = MEM32(deque + 0x10), first = MEM32(deque + 0x14);
    if (tail == first) tail = MEM32(MEM32(deque + 0x1C) - 4) + 0x80;
    if (tail - 16 == drag.slot) { drag.slot = 0; drag.abort = 1; }
}
unsigned s2_cs_drag_pop(uint32_t deque)
{
    if (!owner() || deque != drag.deque || !drag.slot || drag.slot != MEM32(deque)) return 0;
    drag.slot = 0;
    return drag.phase;
}
int s2_cs_drag_route(unsigned phase, uint32_t router, uint32_t frame, unsigned *previous)
{
    *previous = 0;
    if (!owner()) return 1;
    *previous = drag.route;
    drag.route = 0;
    if (!phase) return 1;
    if (router != drag.world.router - 8 || !current() || drag.phase != phase) { drag.abort = 1; return 0; }
    drag.route = phase;
    drag.route_frame = frame;
    return 1;
}
void s2_cs_drag_route_done(unsigned phase, unsigned previous)
{
    if (!owner()) return;
    drag.route = previous;
    if (!phase) return;
    if (!drag.ack) { drag.abort = 1; return; }
    if (drag.busy) return; /* possible native drain re-entry during dispatch */
    if (phase == CS_DRAG_UP) drag.abort = 1;
    if (drag.abort) return; /* cleanup at the next safe pump boundary */
    drag.phase = drag.sent = drag.accepted = drag.appended = drag.ack = 0;
}

/* Permit only the original high-bit leg of the exact popped record. An
 * unexpected new exact-key binding is handled as a rejected owned packet,
 * never called with the synthetic down/move. Unowned events are unchanged. */
int s2_cs_drag_callback(uint32_t target, uint32_t tool, uint32_t args, uint32_t frame, int high)
{
    if (!owner() || !drag.route || drag.route_frame != frame) return 1;
    if (!high || drag.abort || tool != drag.tool || target != tool_proc() ||
        MEM32(args) != (unsigned)drag.key || MEM32(args + 4) != drag.route || MEM8(args + 12)) {
        drag.abort = 1; return 0;
    }
    drag.callback = args - 4; /* ordinary RECOMP_ICALL pushes DEAD0000 here */
    return 1;
}
int s2_cs_drag_no_pick(uint32_t tool, uint32_t frame)
{
    return owner() && drag.tool == tool && drag.end_stack && drag.end_stack == frame + 4;
}
int s2_cs_drag_pan_detached(uint32_t tool, uint32_t frame)
{
    return s2_cs_drag_no_pick(tool, frame) && !MEM32(tool + 4);
}
int s2_cs_drag_pan_stopped(uint32_t tool, uint32_t frame)
{
    /* Native de-selection can already have sent stop/restored the cursor
     * while leaving +28 sticky and manager capture outstanding. */
    return s2_cs_drag_no_pick(tool, frame) && (!MEM8(tool + 0x29) || !MEM32(tool + 4));
}
int s2_cs_drag_router_end(uint32_t router, unsigned key)
{
    return owner() && drag.native_end >= 2 && router + 8 == drag.world.router && key == (unsigned)drag.key;
}
int s2_cs_drag_no_reselect(uint32_t router)
{
    return owner() && drag.native_end >= 2 && router + 8 == drag.world.router &&
        (drag.native_end == 3 || MEM32(router + 0x24) != drag.world.scene ||
         !s2_cs_drag_view_same(&drag.world) || (drag.owned && !active()));
}
int s2_cs_drag_skip_camera(uint32_t tool)
{
    return owner() && drag.owned && drag.tool == tool &&
        (MEM32(tool + 0x1C) != drag.world.view || !s2_cs_drag_view_same(&drag.world));
}
void s2_cs_drag_widget_capture(uint32_t manager, uint32_t widget)
{
    if (!owner() || manager != drag.world.manager) return;
    if (drag.body && drag.route == CS_DRAG_DOWN && !drag.abort && widget == drag.world.scene)
        drag.widget_owned = 1;
    else if (drag.widget_owned && widget != drag.world.scene) {
        drag.widget_owned = 0;
        if (!drag.ending) drag.abort = 1;
    }
}
int s2_cs_drag_widget_release(uint32_t manager, uint32_t widget)
{
    /* A different native captor may have since acquired the same widget. */
    return !owner() || !drag.ending || drag.widget_owned || manager != drag.world.manager || widget != drag.world.scene;
}

void sub_004C7274_lifted(void);
void sub_004C6B63_lifted(void);
void sub_004C6518_lifted(void);
void sub_004C62B4_lifted(void);
static void callback(void (*native)(void), int orbit)
{
    uint32_t sp = g_esp;
    if (!owner() || g_ecx != drag.tool || !void_vm_readable(sp, 20) || MEM32(sp) != RECOMP_RETADDR) {
        native(); return;
    }
    unsigned type = MEM32(sp + 8), key = MEM32(sp + 4);
    int tagged = drag.callback == sp;
    if (tagged) drag.callback = 0;
    int end = (type == 5 || type == 6) && drag.owned;
    if (type == 3 && drag.owned && !tagged) {
        /* Unowned hover/reconciliation can share the held key. Never let
         * it work the owned tool or spend its orbit latch. */
        g_esp += 20;
        g_eax = (g_eax & ~255u) | 1u;
        return;
    }
    if (tagged && (!current() || !attached() || (type == 4 ? active() : !drag.owned) ||
        (orbit && (type == 3 || type == 4) && MEM8(drag.tool + 0x34)))) {
        drag.abort = 1; g_esp += 20; g_eax &= ~255u; return;
    }
    int old_body = drag.body, old_warp = drag.warp, old_ending = drag.ending;
    uint32_t old_end = drag.end_stack;
    drag.body = 1;
    drag.warp = orbit && tagged && type == 3;
    drag.end_stack = end && !orbit ? sp : 0;
    drag.ending = end;
    native();
    drag.ending = old_ending;
    drag.end_stack = old_end;
    drag.warp = old_warp;
    if (tagged) {
        int ok = g_esp == sp + 20 && (g_eax & 255u);
        if (type == 4 && active()) drag.owned = 1; /* resource debt even if capture failed */
        if (type == 4) ok = ok && drag.owned && drag.widget_owned && MEM32(drag.world.manager + 0x30) == drag.world.scene &&
            (!orbit || MEM32(drag.tool + 0x3C) == 1);
        if (type == 3 && orbit) {
            if (ok && attached() && MEM8(drag.tool + 0x34) == 1) {
                void_regs saved;
                void_regs_save(&saved);
                /* The exact original type-3 skip tests latch before point or
                 * active. Call the body (not an untagged working wrapper). */
                uint32_t args[] = {key, 3, 0, 0};
                g_esp = sp; /* below even the popped original callback frame */
                for (int i = 3; i >= 0; --i) PUSH32(g_esp, args[i]);
                PUSH32(g_esp, RECOMP_RETADDR);
                g_ecx = drag.tool;
                native();
                ok = g_esp == sp && (g_eax & 255u) && !MEM8(drag.tool + 0x34);
                void_regs_load(&saved);
            } else ok = 0;
        }
        if (type == 5) ok = ok && !active() && (!orbit || !MEM32(drag.tool + 0x3C));
        drag.ack = ok;
    }
    drag.body = old_body;
}
void sub_004C7274(void) { callback(sub_004C7274_lifted, 0); }
void sub_004C6B63(void) { callback(sub_004C6B63_lifted, 1); }
static void before_attachment_change(void)
{
    /* Pan detach does not run native release. Attach (both tools) can
     * replace the attached scene AND raw view. Settle on the old owner. */
    if (!owner() || g_ecx != drag.tool) return;
    drag.abort = 1;
    if (drag.owned && !drag.body && !drag.busy) {
        drag.busy = drag.settling = 1;
        settle_router(1);
        end_tool();
        drag.settling = drag.busy = 0;
    }
}
void sub_004C6518(void) { before_attachment_change(); sub_004C6518_lifted(); }
void sub_004C62B4(void) { before_attachment_change(); sub_004C62B4_lifted(); }
#endif
