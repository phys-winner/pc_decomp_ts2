/* Explicit catalog descriptions and owner-thread cancellation of their native selection. */
#include "host.h"
#include "input.h"
#include "sims2_settings.h"
#include "stories_catalog.h"
#include "stories_rewards.h"
#include <stdatomic.h>
#include <pthread.h>

#ifdef VOID_ANDROID_APP
/* World transient labels project to display pixels; their windows use UI
 * units. Other labels and explicit product/goal cards supply logical points. */
static void_fn world_label_original;
static uint32_t world_label_updater;

static void world_label_point(void)
{
    double factor = s2_ui_factor();
    uint32_t point = void_vm_readable(g_esp, 8) ? MEM32(g_esp + 4) : 0;
    if (g_cur_func != world_label_updater || factor <= 1.0 || factor > 16.0 || !void_vm_readable(point, 8)) {
        world_label_original();
        return;
    }
    int32_t x = (int32_t)MEM32(point), y = (int32_t)MEM32(point + 4);
    MEM32(point) = (uint32_t)(int32_t)(x / factor);
    MEM32(point + 4) = (uint32_t)(int32_t)(y / factor);
    static int diagnostics = -1;
    static unsigned notes;
    static int32_t trace_x, trace_y;
    static uint32_t trace_label;
    if (diagnostics < 0) diagnostics = getenv("PORT_OPTION_TOUCH_DIAGNOSTICS") != NULL;
    if (diagnostics && (trace_label != g_ecx || trace_x != x || trace_y != y)) {
        trace_label = g_ecx; trace_x = x; trace_y = y;
        if (notes++ < 64) void_log("[world-hint] pixels=%d,%d ui=%d,%d factor=%.4f label=%08X",
            x, y, (int32_t)MEM32(point), (int32_t)MEM32(point + 4), factor, g_ecx);
    }
    /* Original offset, measured size, clamp and invalidation still apply.
     * SetPosition copies the point; restore the caller's stack afterwards. */
    world_label_original();
    MEM32(point) = (uint32_t)x;
    MEM32(point + 4) = (uint32_t)y;
}

/* Called on the input owner thread after the module's dispatch is ready.
 * Both updaters call SetPosition virtually. Re-registering that entry also
 * invalidates inline dispatch caches; no generated source or vtable changes. */
void s2_world_label_install(void)
{
    if (world_label_original) return;
    uint32_t target = s2_is_castaway() ? 0x00C90C30u : 0xA09360ABu;
    void_fn original = void_dispatch_find(target);
    if (!original || original == world_label_point) return;
    world_label_updater = s2_is_castaway() ? 0x00592B88u : 0xA05BD3D2u;
    world_label_original = original;
    void_dispatch_add(target, world_label_point);
    if (getenv("PORT_OPTION_TOUCH_DIAGNOSTICS"))
        void_log("[world-hint] route=%08X updater=%08X", target, world_label_updater);
}
#endif

static uint32_t explicit_catalog_popup;
static int preparing_catalog_popup;
static _Thread_local int preparing_reward_popup;
static _Thread_local uint32_t reward_manager, reward_target;
static struct { uint32_t thumbnail, product, cell; } base_reward_offer;

void s2_reward_track(uint32_t thumbnail)
{
    base_reward_offer.thumbnail = thumbnail;
    base_reward_offer.product = MEM32(thumbnail + 0x20);
    base_reward_offer.cell = MEM32(thumbnail + 0x24);
}


/* The native info action publishes a reward selection notification which
 * normally arms placement. Suppress only that message during an explicit
 * description request; ordinary clicks retain the original virtual handler. */
static void_fn reward_panel_original, reward_grid_original;
static _Thread_local uint32_t reward_grid_interface;
static void reward_grid_select(void)
{
    if (preparing_reward_popup && g_ecx == reward_grid_interface) { g_eax = 0; g_esp += 8; return; }
    reward_grid_original();
}
static void reward_panel_message(void)
{
    uint32_t message = void_vm_readable(g_esp, 12) ? MEM32(g_esp + 8) : 0;
    if (preparing_reward_popup && void_vm_readable(g_esp, 12) && g_ecx == reward_manager && MEM32(g_esp + 4) == reward_target &&
        void_vm_readable(message, 8) && MEM32(message) == 3 && MEM32(message + 4) == 0x8DACDCAFu) {
        g_eax = 1; g_esp += 12; return;
    }
    reward_panel_original();
}

static pthread_mutex_t catalog_lock = PTHREAD_MUTEX_INITIALIZER;
static struct catalog_snapshot {
    uint32_t thumbnail, manager, root, product, index, serial;
    unsigned context, epoch;
    int width, height;
} tracked_catalog;

void s2_catalog_track(uint32_t thumbnail)
{
    uint32_t manager = s2_touch_owner_manager();
    unsigned context = s2_touch_context();
    if ((context != S2_TOUCH_BUY && context != S2_TOUCH_BUILD) || !manager ||
        !void_vm_readable(manager, 0x48) || !void_vm_readable(thumbnail, 0x44) ||
        MEM32(thumbnail) != 0xA0E023D0u) return;
    uint32_t window = MEM32(thumbnail + 8), root = MEM32(manager + 0x44);
    if (!root || !void_vm_readable(window, 0x130) || MEM32(window + 4) != manager ||
        MEM32(window + 0x12C) != thumbnail) return;
    int width, height;
    void_input_screen_size(&width, &height);
    if (width <= 0 || height <= 0) return;
    pthread_mutex_lock(&catalog_lock);
    tracked_catalog.thumbnail = thumbnail; tracked_catalog.manager = manager; tracked_catalog.root = root;
    tracked_catalog.product = MEM32(thumbnail + 0x14); tracked_catalog.index = MEM32(thumbnail + 0x3C);
    tracked_catalog.context = context; tracked_catalog.epoch = s2_touch_layout_epoch();
    tracked_catalog.width = width; tracked_catalog.height = height;
    if (!++tracked_catalog.serial) ++tracked_catalog.serial;
    pthread_mutex_unlock(&catalog_lock);
}

uint32_t s2_catalog_clear_request(void)
{
    pthread_mutex_lock(&catalog_lock);
    uint32_t result = tracked_catalog.thumbnail ? tracked_catalog.serial : 0;
    pthread_mutex_unlock(&catalog_lock);
    return result;
}

static int catalog_mode(void)
{
    unsigned context = s2_touch_context() & ~S2_TOUCH_FOCUSED_TEXT;
    return context == S2_TOUCH_BUY || context == S2_TOUCH_BUILD;
}

static int product_popup(uint32_t popup)
{
    return popup >= 8 && void_vm_readable(popup - 8, 0x3A8) &&
        MEM32(popup - 8) == 0xA0DFCF28u && MEM32(popup) == 0xA0DFCFA8u;
}

/* Native popup geometry stays in UI units. Never detach an owned popup:
 * raising its ancestor branch preserves its lifetime and dismissal routing. */
static int popup_window(uint32_t w)
{
    return w && void_vm_readable(w, 0xEC) && void_vm_readable(MEM32(w), 0x15C);
}

/* Layout callbacks may replace the frame or any sibling in its child list. */
static int popup_child(uint32_t child, uint32_t parent)
{
    if (!popup_window(child) || !popup_window(parent) || MEM32(child + 0x58) != parent) return 0;
    uint32_t list = MEM32(parent + 0x54);
    uint32_t head = void_vm_readable(list, 4) ? MEM32(list) : 0;
    uint32_t node = void_vm_readable(head, 4) ? MEM32(head) : 0;
    for (unsigned n = 0; node && node != head && n < 512 && void_vm_readable(node, 12); ++n) {
        if (MEM32(node + 8) == child) return 1;
        node = MEM32(node);
    }
    return 0;
}

static _Thread_local struct {
    uint32_t object, frame, table;
    int active, invalid;
} fitting;

static int popup_fit_valid(void)
{
    return !fitting.invalid && void_vm_readable(fitting.object, 0x94) &&
        MEM32(fitting.object + 0x68) == fitting.frame && popup_window(fitting.frame) &&
        MEM32(fitting.frame) == fitting.table;
}

static uint32_t popup_vcall(uint32_t w, unsigned slot, unsigned n, const uint32_t *args)
{
    if (!void_vm_readable(w, 4) || !void_vm_readable(MEM32(w), slot + 4)) return 0;
    uint32_t table = MEM32(w), parent = 0;
    if (fitting.active) {
        if (!popup_fit_valid()) { fitting.invalid = 1; return 0; }
        if (w != fitting.object) {
            if (!popup_window(w)) { fitting.invalid = 1; return 0; }
            parent = MEM32(w + 0x58);
            if (parent && !popup_child(w, parent)) { fitting.invalid = 1; return 0; }
        }
    }
    uint32_t result = void_call_guest_this(MEM32(table + slot), w, n, args);
    if (fitting.active && (!popup_fit_valid() || !void_vm_readable(w, 4) || MEM32(w) != table ||
        (parent && !popup_child(w, parent)))) fitting.invalid = 1;
    return result;
}

/* Enumerate the actual child list: several popup subclasses use unnamed
 * labels or different IDs, and nested lifetime-want sections need reflow too. */
static void popup_widen_children(uint32_t window, int width, int delta, unsigned depth)
{
    if (depth > 6 || !popup_fit_valid() || !popup_window(window)) return;
    uint32_t list = MEM32(window + 0x54);
    uint32_t head = void_vm_readable(list, 4) ? MEM32(list) : 0;
    uint32_t node = void_vm_readable(head, 4) ? MEM32(head) : 0;
    uint32_t children[128]; unsigned count = 0;
    for (unsigned n = 0; node && node != head && n < 512 && void_vm_readable(node, 12); ++n) {
        uint32_t child = MEM32(node + 8);
        if (popup_window(child) && MEM32(child + 0x58) == window && count < 128) children[count++] = child;
        node = MEM32(node);
    }
    for (unsigned n = 0; n < count; ++n) {
        uint32_t child = children[n];
        if (!popup_fit_valid()) return;
        if (!popup_child(child, window)) continue;
        int cw = (int)popup_vcall(child, 0xC4, 0, NULL);
        int x = (int)popup_vcall(child, 0xCC, 0, NULL);
        if (!popup_fit_valid()) return;
        if (cw > width / 3 && x + cw >= width - 40) {
            uint32_t value = cw + delta;
            popup_vcall(child, 0xF0, 1, &value);
            if (!popup_fit_valid() || !popup_child(child, window)) return;
            popup_widen_children(child, cw, delta, depth + 1);
        } else if (x > width / 2 && x + cw >= width - 40) {
            uint32_t move[] = {(uint32_t)delta, 0};
            popup_vcall(child, 0x10C, 2, move);
        }
    }
}

static void popup_fit(uint32_t popup)
{
    if (popup < 8 || !void_vm_readable(popup - 8, 0x94)) return;
    uint32_t object = popup - 8, frame = MEM32(object + 0x68);
    if (!popup_window(frame)) return;
    fitting.object = object; fitting.frame = frame; fitting.table = MEM32(frame); fitting.invalid = 0;
    uint32_t manager = MEM32(frame + 4), root = frame;
    for (unsigned n = 0; n < 24 && popup_window(MEM32(root + 0x58)); ++n)
        root = MEM32(root + 0x58);
    if (root == frame || !void_vm_readable(manager, 0x3C)) return;
    /* A modal owns z order. Its own descriptions can still be fitted. */
    uint32_t modal = s2_is_castaway() ? MEM32(manager + 0x38) : s2_touch_modal_window();
    int in_modal = !modal;
    for (uint32_t w = frame, n = 0; popup_window(w) && n < 24; w = MEM32(w + 0x58), ++n)
        if (w == modal) in_modal = 1;
    if (!in_modal) return;
    int rw = (int)popup_vcall(root, 0xC4, 0, NULL), rh = (int)popup_vcall(root, 0xC8, 0, NULL);
    if (rw < 100 || rh < 100) return;
    int width = (int)popup_vcall(frame, 0xC4, 0, NULL);
    int height = (int)popup_vcall(frame, 0xC8, 0, NULL);
    int before = height;
    /* Native text measurement reads the child width on every update. Expand
     * only right-anchored fields; icon-sized children keep their own width. */
    for (unsigned pass = 0; height > rh - 12 && width < rw - 12 && pass < 4; ++pass) {
        int next = width + width / 2;
        if (next > rw - 12) next = rw - 12;
        popup_widen_children(frame, width, next - width, 0);
        uint32_t value = next;
        popup_vcall(frame, 0xF0, 1, &value);
        width = next;
        if (!popup_fit_valid()) return;
        if (!void_vm_readable(MEM32(object), 0x74)) break;
        popup_vcall(object, 0x68, 0, NULL);
        if (!popup_fit_valid()) return;
        height = (int)popup_vcall(frame, 0xC8, 0, NULL);
    }
    /* Global rect access is virtual in both engines. Translate, rather than
     * replacing parent pointers or bypassing invalidation. */
    uint32_t rect = popup_vcall(frame, 0xEC, 0, NULL);
    uint32_t bounds = popup_vcall(root, 0xEC, 0, NULL);
    if (!popup_fit_valid() || !void_vm_readable(rect, 16) || !void_vm_readable(bounds, 16)) return;
    int x = (int)MEM32(rect), y = (int)MEM32(rect + 4);
    int left = (int)MEM32(bounds) + 6, top = (int)MEM32(bounds + 4) + 6;
    int nx = x, ny = y;
    if (nx + width > left + rw - 12) nx = left + rw - 12 - width;
    if (ny + height > top + rh - 12) ny = top + rh - 12 - height;
    if (nx < left) nx = left;
    if (ny < top) ny = top;
    uint32_t anchor = MEM32(object + 0x60);
    if (popup_window(anchor)) {
        uint32_t ar = popup_vcall(anchor, 0xEC, 0, NULL);
        if (void_vm_readable(ar, 16)) {
            int al = (int)MEM32(ar), at = (int)MEM32(ar + 4);
            int ab = (int)MEM32(ar + 12), right = (int)MEM32(ar + 8);
            if (nx < right && nx + width > al && ny < ab && ny + height > at) {
                if (at - height - 8 >= top) ny = at - height - 8;
                else if (ab + 8 + height <= top + rh - 12) ny = ab + 8;
                else if (right + 8 + width <= left + rw - 12) nx = right + 8;
                else if (al - 8 - width >= left) nx = al - 8 - width;
            }
        }
    }
    uint32_t delta[] = {(uint32_t)(nx - x), (uint32_t)(ny - y)};
    if (nx != x || ny != y) popup_vcall(frame, 0x10C, 2, delta);
    if (!popup_fit_valid()) return;
    for (uint32_t w = frame, n = 0; w != root && popup_window(w) && n < 24; ++n) {
        uint32_t parent = MEM32(w + 0x58);
        uint32_t flag[] = {0x800, 1};
        unsigned off = s2_is_castaway() ? 0xD8 : 0xE8;
        int had = (MEM32(w + off) & 0x800) != 0;
        popup_vcall(w, 0x14C, 2, flag);
        popup_vcall(w, 0x70, 0, NULL);
        if (!had) { flag[1] = 0; popup_vcall(w, 0x14C, 2, flag); }
        if (!popup_fit_valid()) return;
        w = parent;
    }
    static unsigned logs;
    if (getenv("PORT_OPTION_TOUCH_DIAGNOSTICS") && logs++ < 80) void_log("[popup-fit] object=%08X vt=%08X frame=%08X parent=%08X root=%08X size=%d,%d before=%d viewport=%d,%d at=%d,%d",
        object, MEM32(object), frame, MEM32(frame + 0x58), root, width, height, before, rw, rh, nx, ny);
}

static void popup_fit_preserved(uint32_t popup)
{
    if (fitting.active) return;
    void_regs saved; void_regs_save(&saved);
    fitting.active = 1;
    popup_fit(popup);
    fitting.active = 0;
    void_regs_load(&saved);
}

void sub_A07495DA_lifted(void);
void sub_A07495DA(void)
{
    /* Rewards need the original popup even when the selection is still locked. */
    if (catalog_mode() && !s2_touch_rewards() && product_popup(g_ecx) && explicit_catalog_popup != g_ecx) {
        g_eax = 0;
        g_esp += 4;
        return;
    }
    uint32_t popup = g_ecx;
    sub_A07495DA_lifted();
    popup_fit_preserved(popup);
}

#ifdef VOID_HAS_CASTAWAY
/* Castaway shows the product card on every tap of a catalog entry; it then covers
 * the middle of the lot and takes the placement tap. As in the base game, only a
 * hold on the entry opens it. The Show method is shared by all popup classes. */
#define CS_CARD_VT 0x011B94A8u
#define CS_CARD_POPUP_VT 0x011B9448u
int s2_touch_cs_card_scope(uint32_t manager, uint32_t root, uint32_t button);
static uint32_t reward_proc(uint32_t window, uint32_t vt, unsigned member);
static pthread_mutex_t cs_card_lock = PTHREAD_MUTEX_INITIALIZER;
static struct cs_card_snapshot {
    uint32_t button, window, manager, root, catalog, index, product, thumbnail;
    unsigned epoch, serial;
    int width, height;
} cs_card_target;

static int cs_card_live(struct cs_card_snapshot request)
{
    if(!request.button||!s2_cs_catalog_mode()||
       !s2_touch_cs_card_scope(request.manager,request.root,request.button)||s2_touch_cs_modal_active()||
       s2_touch_layout_epoch()!=request.epoch)return 0;
    int width,height;void_input_screen_size(&width,&height);
    if(width!=request.width||height!=request.height)return 0;
    s2_catalog_scope target={0};
    return s2_catalog_target(s2_catalog_binding_current(),request.button,request.manager,request.root,&target)&&
        target.window==request.window&&target.catalog==request.catalog&&target.index==request.index&&
        target.product==request.product&&target.thumbnail==request.thumbnail;
}

/* Snapshot a concrete cell on the owner thread; JNI never reads guest memory. */
void s2_cs_card_track(uint32_t button, uint32_t manager, uint32_t root, unsigned epoch)
{
    struct cs_card_snapshot next = {0};
    if (void_vm_readable(button, 0xDC) && MEM32(button) == 0x011CB600u &&
        MEM32(button + 4) == manager && MEM32(button + 0x10) == 3) {
        next.button = button; next.window = MEM32(button + 0x58);
        next.manager = manager; next.root = root; next.epoch = epoch;
        void_input_screen_size(&next.width, &next.height);
        s2_catalog_scope target={0};
        if(s2_catalog_target(s2_catalog_binding_current(),button,manager,root,&target)){
            next.catalog=target.catalog;next.thumbnail=target.thumbnail;next.index=target.index;next.product=target.product;
        }
        if (!cs_card_live(next)) next.button = 0;
    }
    pthread_mutex_lock(&cs_card_lock);
    next.serial = cs_card_target.serial + 1;
    if (!next.serial) ++next.serial;
    cs_card_target = next;
    pthread_mutex_unlock(&cs_card_lock);
}

/* A rejected preparation must not leave a timer which can fire after mode exit.
 * This is the same native clock pause that Show/Hide call at popup+30. */
static void cs_card_cancel_timer(uint32_t catalog)
{
    if (!void_vm_readable(catalog, 0x190) || MEM32(catalog) != 0x011BEB68u) return;
    uint32_t adapter = MEM32(catalog + 0x18C), object = adapter >= 0x90 ? adapter - 0x90 : 0;
    if (object && void_vm_readable(object, 0x298) && MEM32(object) == CS_CARD_VT &&
        MEM32(object + 8) == CS_CARD_POPUP_VT && MEM32(adapter) == 0x011B9524u)
        void_call_guest_this(0x00E427A6u, object + 0x38, 0, NULL);
}

static int cs_shared_card_guard(void *scope)
{
    const struct cs_card_snapshot *request=scope;
    pthread_mutex_lock(&cs_card_lock);
    int current=request->serial==cs_card_target.serial;
    pthread_mutex_unlock(&cs_card_lock);
    return current&&cs_card_live(*request);
}
int s2_cs_catalog_info(uint32_t button)
{
    if(preparing_catalog_popup||s2_catalog_preparing())return 0;
    pthread_mutex_lock(&cs_card_lock);
    struct cs_card_snapshot request=cs_card_target;
    pthread_mutex_unlock(&cs_card_lock);
    if(request.button!=button||!cs_shared_card_guard(&request))return 0;
    const s2_catalog_binding *binding=s2_catalog_binding_current();
    s2_catalog_scope target={0};
    return s2_catalog_target(binding,button,request.manager,request.root,&target)&&
        s2_catalog_info_shared(binding,&target,cs_shared_card_guard,&request);
}

void sub_005AF7F1_lifted(void);
void sub_005AF7F1(void)
{
    uint32_t popup = g_ecx;
    if (popup >= 8 && void_vm_readable(popup - 8, 0x298) && MEM32(popup - 8) == CS_CARD_VT &&
        MEM32(popup) == CS_CARD_POPUP_VT && (s2_cs_catalog_mode() || preparing_catalog_popup || s2_catalog_preparing())) {
        int show = explicit_catalog_popup == popup || s2_catalog_explicit(popup);
        static unsigned logs;
        if (getenv("PORT_OPTION_TOUCH_DIAGNOSTICS") && logs++ < 16) void_log("[cs-catalog] card %s popup=%08X", show ? "opened by hold" : "kept closed", popup);
        if (!show) {
            g_eax = 0;
            g_esp += 4;
            return;
        }
    }
    sub_005AF7F1_lifted();
    popup_fit_preserved(popup);
}
#endif

/* Rewards thumbnails have their own delegate and indices; a catalog hold must
 * never synthesize their click. All these walks run on the UI owner thread. */
static uint32_t reward_proc(uint32_t window, uint32_t vt, unsigned member)
{
    int cs = s2_is_castaway();
    unsigned offsets[] = {cs ? 0x11C : 0x12C, cs ? 0xEC : 0x12C};
    for (unsigned i = 0; i < 2; ++i) {
        uint32_t proc = void_vm_readable(window + offsets[i], 4) ? MEM32(window + offsets[i]) : 0;
        if (proc && void_vm_readable(proc, member + 4) && MEM32(proc) == vt && MEM32(proc + member) == window) return proc;
    }
    uint32_t head = MEM32(window + (cs ? 0x98 : 0xA0));
    uint32_t node = void_vm_readable(head, 4) ? MEM32(head) : 0;
    for (unsigned n = 0; node && node != head && n < 64 && void_vm_readable(node, 12); ++n) {
        uint32_t proc = MEM32(node + 8);
        if (proc && void_vm_readable(proc, member + 4) && MEM32(proc) == vt && MEM32(proc + member) == window) return proc;
        node = MEM32(node);
    }
    return 0;
}

uint32_t s2_reward_thumbnail(uint32_t window, uint32_t manager)
{
    if(s2_is_castaway()){if(!void_vm_readable(manager,0x44))return 0;s2_reward_scope s={0};return s2_rewards_target(window,manager,MEM32(manager+0x40),&s)?s.thumbnail:0;}
    uint32_t vt = 0xA0DE6D98u;
    for (unsigned d = 0; popup_window(window) && MEM32(window + 4) == manager && d < 8; ++d) {
        uint32_t proc = reward_proc(window, vt, 0x0C);
        if (proc && void_vm_readable(proc, 0x28)) return proc;
        window = MEM32(window + 0x58);
    }
    return 0;
}

/* Require an enabled, visible chain attached to the current manager root. */
static int reward_live(uint32_t thumbnail, uint32_t manager, uint32_t root)
{
    int cs = s2_is_castaway();
    if (!cs && s2_touch_owner_manager() != manager) return 0;
#ifdef VOID_HAS_CASTAWAY
    if (cs && s2_touch_cs_owner_manager() != manager) return 0;
#endif
    if (!void_vm_readable(manager, 0x48) || MEM32(manager + (cs ? 0x40 : 0x44)) != root ||
        MEM32(manager + (cs ? 0x30 : 0x34)) || (cs ? MEM32(manager + 0x38) : s2_touch_modal_window()) ||
        !void_vm_readable(thumbnail, 0x28)) return 0;
    uint32_t window = MEM32(thumbnail + 0x0C);
    if (s2_reward_thumbnail(window, manager) != thumbnail) return 0;
    for (unsigned n = 0; popup_window(window) && MEM32(window + 4) == manager && n < 32; ++n) {
        if ((MEM32(window + (cs ? 0xD8 : 0xE8)) & 3) != 3) return 0;
        if (window == root) return 1;
        uint32_t parent = MEM32(window + 0x58);
        if (!popup_child(window, parent)) return 0;
        window = parent;
    }
    return 0;
}

static uint32_t reward_catalog(uint32_t thumbnail, uint32_t manager)
{
    int cs = s2_is_castaway();
    if (!void_vm_readable(manager, 0x48)) return 0;
    if (!reward_live(thumbnail, manager, MEM32(manager + (cs ? 0x40 : 0x44)))) return 0;
    if (!void_vm_readable(thumbnail, 0x28) || MEM32(thumbnail) != (cs ? 0x011A6C00u : 0xA0DE6D98u)) return 0;
    uint32_t window = MEM32(thumbnail + 0x0C), catalog = 0;
    if (s2_reward_thumbnail(window, manager) != thumbnail) return 0;
    for (uint32_t w = window, d = 0; popup_window(w) && MEM32(w + 4) == manager && d < 16; ++d) {
        catalog = reward_proc(w, cs ? 0x011A6FC8u : 0xA0DE6C64u, 0x54);
        if (catalog) break;
        w = MEM32(w + 0x58);
    }
    if (!catalog || !void_vm_readable(catalog, 0x184)) return 0;
    uint32_t product = MEM32(thumbnail + 0x20), cell = MEM32(thumbnail + 0x24);
    if (!cs && (base_reward_offer.thumbnail != thumbnail || base_reward_offer.product != product ||
        base_reward_offer.cell != cell)) return 0;
    uint32_t items = MEM32(catalog + 0x10), count = MEM32(catalog + 0x24);
    uint32_t start = MEM32(catalog + (cs ? 0x160 : 0x164));
    uint32_t end = MEM32(catalog + (cs ? 0x164 : 0x168));
    if (count > 512 || cell >= count || !void_vm_readable(items, count * 8) ||
        MEM32(items + cell * 8) != window || MEM32(items + cell * 8 + 4) != thumbnail ||
        end < start || (end - start) % 4 || end - start > 4000000 || product >= (end - start) / 4) return 0;
    uint32_t entry = start + product * 4;
    if (!void_vm_readable(entry, 4) || !void_vm_readable(MEM32(entry), 4) ||
        !void_vm_readable(MEM32(MEM32(entry)), 0x54)) return 0;
    return catalog;
}

struct shared_reward_guard {unsigned context,epoch;int width,height;};
static int shared_reward_current(void *p){struct shared_reward_guard *s=p;int w,h;void_input_screen_size(&w,&h);return s2_touch_context()==s->context&&s2_touch_layout_epoch()==s->epoch&&w==s->width&&h==s->height;}
int s2_reward_info(uint32_t thumbnail, uint32_t manager)
{
    if(s2_is_castaway()){
        if(!void_vm_readable(thumbnail,0x28)||!void_vm_readable(manager,0x44))return 0;
        s2_reward_scope s={0};struct shared_reward_guard guard={.context=s2_touch_context(),.epoch=s2_touch_layout_epoch()};
        void_input_screen_size(&guard.width,&guard.height);
        return s2_rewards_target(MEM32(thumbnail+0x0C),manager,MEM32(manager+0x40),&s)&&s.thumbnail==thumbnail&&s2_rewards_info(&s,shared_reward_current,&guard);
    }

    if (preparing_reward_popup) return 0;
    int cs = s2_is_castaway();
    uint32_t catalog = reward_catalog(thumbnail, manager);
    if (!catalog) return 0;
    uint32_t product = MEM32(thumbnail + 0x20), cell = MEM32(thumbnail + 0x24);
    uint32_t entry = MEM32(catalog + (cs ? 0x160 : 0x164)) + product * 4;
    uint32_t product_object = MEM32(entry);
    uint32_t root = MEM32(manager + (cs ? 0x40 : 0x44));
    unsigned context = s2_touch_context(), epoch = s2_touch_layout_epoch();
    int width, height; void_input_screen_size(&width, &height);
    uint32_t args[] = {product, cell, 0};
    /* Match the original notification helper exactly: owner->GetParent(),
     * target->GetManager(), manager->SendMessage(). Intercept before native
     * window routing, including derived/protected delegate call paths. */
    uint32_t owner = MEM32(catalog + 0x54);
    if (!popup_window(owner)) return 0;
    uint32_t target = popup_vcall(owner, 0x2C, 0, NULL);
    if (!target || !void_vm_readable(target, 4) || !void_vm_readable(MEM32(target), 0x1C)) return 0;
    uint32_t proc = popup_vcall(target, 0x18, 0, NULL);
    if (!proc || !void_vm_readable(proc, 4) || !void_vm_readable(MEM32(proc), 0x38)) return 0;
    uint32_t handler = MEM32(MEM32(proc) + 0x34);
    reward_grid_interface = catalog + (cs ? 0x158 : 0x160);
    if (!void_vm_readable(MEM32(reward_grid_interface), 0x1C)) return 0;
    uint32_t select = MEM32(MEM32(reward_grid_interface) + 0x18);
    if (!reward_panel_original) {
        reward_panel_original = void_dispatch_find(handler);
        reward_grid_original = void_dispatch_find(select);
        if (!reward_panel_original || !reward_grid_original) { reward_panel_original = NULL; return 0; }
        void_dispatch_add(handler, reward_panel_message);
        void_dispatch_add(select, reward_grid_select);
        if (getenv("PORT_OPTION_TOUCH_DIAGNOSTICS")) void_log("[reward-hold] routes panel=%08X grid=%08X", handler, select);
    } else if (void_dispatch_find(handler) != reward_panel_message ||
        void_dispatch_find(select) != reward_grid_select) return 0;
    if (!reward_live(thumbnail, manager, root) || reward_catalog(thumbnail, manager) != catalog ||
        s2_touch_context() != context || s2_touch_layout_epoch() != epoch || MEM32(catalog + 0x54) != owner ||
        !void_vm_readable(entry, 4) || MEM32(entry) != product_object || !void_vm_readable(product_object, 4)) return 0;
    reward_manager = proc; reward_target = target;
    preparing_reward_popup = 1;
    void_call_guest_this(cs ? 0x004DBE9Au : 0xA066AFBCu, catalog, cs ? 3 : 2, args);
    preparing_reward_popup = 0;
    int after_width, after_height; void_input_screen_size(&after_width, &after_height);
    if (!reward_live(thumbnail, manager, root) || reward_catalog(thumbnail, manager) != catalog || s2_touch_context() != context ||
        s2_touch_layout_epoch() != epoch || after_width != width || after_height != height ||
        !void_vm_readable(catalog, 0x184) || MEM32(catalog + 0x54) != owner ||
        MEM32(thumbnail + 0x20) != product || MEM32(thumbnail + 0x24) != cell ||
        !void_vm_readable(entry, 4) || MEM32(entry) != product_object) return 0;
    uint32_t adapter = MEM32(catalog + 0x180), object = adapter >= 0x90 ? adapter - 0x90 : 0;
    if (!object || !void_vm_readable(object, 0x94) ||
        MEM32(object) != (cs ? 0x011B94A8u : 0xA0DFCF28u) || !popup_window(MEM32(object + 0x68))) return 0;
    uint32_t previous = explicit_catalog_popup;
    explicit_catalog_popup = object + 8;
    void_call_guest_this(cs ? 0x005AF7F1u : 0xA07495DAu, object + 8, 0, NULL);
    explicit_catalog_popup = previous;
    if (getenv("PORT_OPTION_TOUCH_DIAGNOSTICS")) void_log("[reward-hold] game=%s thumbnail=%08X product=%u cell=%u popup=%08X", cs ? "cs" : "base", thumbnail, product, cell, object);
    return 1;
}

static uint32_t thumbnail_catalog(uint32_t thumbnail, int require_selected)
{
    uint32_t manager = s2_touch_owner_manager();
    if (!manager || !void_vm_readable(manager, 0x48) || MEM32(manager + 0x34) ||
        !catalog_mode() || !void_vm_readable(thumbnail, 0x44) ||
        MEM32(thumbnail) != 0xA0E023D0u || (require_selected && !MEM8(thumbnail + 50))) return 0;
    uint32_t window = MEM32(thumbnail + 8);
    if (!void_vm_readable(window, 0x130) || MEM32(window) != 0xA0E54498u ||
        MEM32(window + 4) != manager || MEM32(window + 0xF8) != 0xA0E54754u ||
        MEM32(window + 0x12C) != thumbnail || (MEM32(window + 0xE8) & 3) != 3) return 0;
    uint32_t parent = MEM32(window + 0x58);
    if (!void_vm_readable(parent, 0x130) || MEM32(parent) != 0xA0DE3704u ||
        MEM32(parent + 4) != manager || MEM32(parent + 0xF8) != 0xA0DE39C0u ||
        (MEM32(parent + 0xE8) & 3) != 3) return 0;
    uint32_t catalog = MEM32(parent + 0x12C);
    if (!void_vm_readable(catalog, 0x19C) || MEM32(catalog) != 0xA0DF7438u ||
        MEM32(catalog + 0x54) != parent || MEM32(catalog + 0x160) != 0xA0DF751Cu) return 0;
    uint32_t items = MEM32(catalog + 0x10), count = MEM32(catalog + 0x24), slot = count;
    if (!count || count > 512 || !void_vm_readable(items, count * 8)) return 0;
    for (uint32_t n = 0; n < count; ++n)
        if (MEM32(items + n * 8) == window && MEM32(items + n * 8 + 4) == thumbnail) { slot = n; break; }
    if (slot == count) return 0;
    uint32_t index = MEM32(thumbnail + 0x3C);
    /* Info is independent of selection: a fresh hold has never clicked the cell.
     * Clearing placement selection still requires the exact selected tree entry. */
    if (require_selected) {
        if (MEM32(catalog + 0xA4) != 1) return 0;
        uint32_t head = MEM32(catalog + 0xA0);
        if (!void_vm_readable(head, 4)) return 0;
        uint32_t selected = MEM32(head);
        if (selected == head || !void_vm_readable(selected, 0x14) || MEM32(selected + 0x10) != index) return 0;
    }
    uint32_t products = MEM32(catalog + 0x16C), end = MEM32(catalog + 0x170), product = MEM32(thumbnail + 0x14);
    if (!product || end < products || (end - products) % 4 || end - products > 4000000 ||
        index >= (end - products) / 4 || !void_vm_readable(products + index * 4, 4) ||
        MEM32(products + index * 4) != product) return 0;
    return catalog;
}

int s2_catalog_clear_owner(uint32_t serial)
{
    pthread_mutex_lock(&catalog_lock);
    struct catalog_snapshot request = tracked_catalog;
    if (serial == tracked_catalog.serial) tracked_catalog.thumbnail = 0;
    pthread_mutex_unlock(&catalog_lock);
    if (!serial || serial != request.serial || !request.thumbnail || s2_touch_owner_manager() != request.manager ||
        !void_vm_readable(request.manager, 0x48) || MEM32(request.manager + 0x44) != request.root ||
        s2_touch_context() != request.context || s2_touch_layout_epoch() != request.epoch) return 0;
    int width, height;
    void_input_screen_size(&width, &height);
    if (width != request.width || height != request.height) return 0;
    uint32_t catalog = thumbnail_catalog(request.thumbnail, 1);
    if (!catalog || MEM32(request.thumbnail + 0x14) != request.product ||
        MEM32(request.thumbnail + 0x3C) != request.index) return 0;
    /* Original ClearSelection empties its selected tree and refreshes every thumbnail. */
    void_call_guest_this(0xA07486C3u, catalog, 0, NULL);
    return 1;
}

static uint32_t catalog_popup(uint32_t catalog)
{
    /* A07522C6 stores Popup+90 at catalog+18C; thumbnail+10 is its button interface. */
    uint32_t adapter = MEM32(catalog + 0x18C), popup = adapter >= 0x88 ? adapter - 0x88 : 0;
    if (!product_popup(popup) || MEM32(adapter) != 0xA0DFD000u ||
        !MEM32(popup - 8 + 0x68) || MEM32(popup - 8 + 0x60) != MEM32(catalog + 0x54)) return 0;
    return popup;
}

int s2_catalog_info(uint32_t thumbnail)
{
    if (preparing_catalog_popup) return 0;
    uint32_t catalog = thumbnail_catalog(thumbnail, 0);
    if (!catalog) return 0;
    uint32_t product = MEM32(thumbnail + 0x14), index = MEM32(thumbnail + 0x3C);
    uint32_t popup = catalog_popup(catalog);
    if (MEM32(catalog + 0x18C) && !popup) return 0;
    if (!popup || MEM32(popup - 8 + 0x3A4) != product) {
        uint32_t manager = s2_touch_owner_manager(), root = MEM32(manager + 0x44);
        unsigned context = s2_touch_context(), epoch = s2_touch_layout_epoch();
        int width, height, after_width, after_height;
        void_input_screen_size(&width, &height);
        if (!root || width <= 0 || height <= 0) return 0;
        /* Auto-selected Build entries have no popup until this original info action. */
        preparing_catalog_popup = 1;
        void_call_guest_this(0xA07522C6u, catalog, 1, &index);
        preparing_catalog_popup = 0;
        void_input_screen_size(&after_width, &after_height);
        if (s2_touch_owner_manager() != manager || !void_vm_readable(manager, 0x48) ||
            MEM32(manager + 0x44) != root || s2_touch_context() != context ||
            s2_touch_layout_epoch() != epoch || after_width != width || after_height != height ||
            thumbnail_catalog(thumbnail, 0) != catalog || MEM32(thumbnail + 0x14) != product ||
            MEM32(thumbnail + 0x3C) != index) return 0;
        popup = catalog_popup(catalog);
        if (!popup || MEM32(popup - 8 + 0x3A4) != product) return 0;
    }
    uint32_t previous = explicit_catalog_popup;
    explicit_catalog_popup = popup;
    void_call_guest_this(0xA07495DAu, popup, 0, NULL);
    explicit_catalog_popup = previous;
    return 1;
}
