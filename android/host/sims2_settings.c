/* The port's own settings, shown natively in the game's Graphics/Performance
 * Options panel (tools/build_overlay.py adds the radio groups):
 *
 *   s2UIScale         100..300 %  independent UI layout/drawing transform,
 *                                 fitted to the currently visible panels
 *   s2FrameRateLimit  0 (off), 30 and this display's refresh rates
 *   s2RenderScale     50/75/100 %   of the screen's own pixels, for the
 *                                 backbuffer the game draws into
 *   s2RenderMSAA      0/2/4      scene sample count, independent of the UI
 *   s2MinimalGraphics 0, 1        the game's own graphics options at their
 *                                 lowest, for devices short of memory.
 *                                 PORT_OPTION_MINIMAL_GRAPHICS=1 asks for
 *                                 it once, before the player has a snapshot
 *
 * They live in the game's user property set like every other option
 * (Config/userProps.xml, saved by the game): read from the file before the
 * game starts, then followed live through cGZPropertySetString::SetProperty
 * (0xA01BF515, a native override: tools/build_android.py NATIVE_OVERRIDES),
 * which the panel's radio bindings call when a button is clicked. */
#include "host.h"
#include "sims2_settings.h"
#include "stories_fill.h"
#include "settings_policy.h"
#include "scene_start.h"
#include "settings_commit.h"
#include "stories_preview.h"
#include "settings_xml.h"
#include "graphics_preset.h"
#include "sims2_extender.h"
#include "input.h"
#ifdef VOID_HAS_CASTAWAY
#include "ui_panels.h"
#endif
#include <sys/stat.h>
#include <stdatomic.h>
#include <unistd.h>
#ifdef __ANDROID__
#include <sys/system_properties.h>
#endif

static _Atomic int ui_scale = 300;
static int adaptive_ui;
static _Atomic int fps_limit = 60;
static _Atomic int render_scale = 100;
static int ui_filter,render_aa,render_upscaler;
static _Atomic int render_msaa;
static int ui_scale_choice;
static int ui_startup_fit;
static unsigned ui_fit_depth, ui_fit_height_depth;
/* The last fit closed less than ui_fit_linger_ns ago: its size stays (1 its
 * width, 2 also its height) in case another fitting window follows. */
static int ui_fit_linger;
static uint64_t ui_fit_linger_ns = 400000000ull, ui_fit_linger_until;
static int ui_modal_floor_right, ui_modal_floor_bottom;
static uint32_t ui_fit_option;
static uint32_t ui_fit_cas;
static uint32_t ui_fit_chooser;
static unsigned ui_chooser_attach_depth;
static uint32_t ui_fit_loading, ui_fit_loading_screen;
static uint32_t ui_fit_town_loading, ui_fit_lot_loading;
static uint32_t ui_fit_lot_until_scene;
static uint32_t ui_fit_lot_info;
static unsigned ui_option_resize_depth;
static unsigned ui_lot_info_refresh_depth;
static unsigned touch_modal_depth, touch_mode_flags;
static uint32_t touch_modal_window;
static unsigned ui_pie_depth;
static unsigned touch_input_flags;
static uint32_t touch_mode_owner;
static _Atomic unsigned touch_context;
static _Atomic int touch_rewards;
static _Atomic uint32_t touch_photo_owner;
static int phys_w = 2780, phys_h = 1264;
/* Minimal Graphics: the state applied, and the panel's choice waiting for the next pump (-1: none). */
static int minimal_graphics, minimal_requested = -1, minimal_resume, minimal_startup;
static int minimal_applying;
static int minimal_user_pending;
static uint64_t minimal_retry;
/* The Graphics/Performance panel's controller (its second interface, as its refresh gets it) and that
 * interface's table: the pointer is used only while Options are open and the table still matches. */
static uint32_t graphics_panel, graphics_panel_table;
/* Guest ABIs differ: Legacy has SSO strings; Stories has begin/end/capacity
 * strings. Keep the rendering policy and atomic writer shared. */
typedef struct {
    uint32_t user_props, release_props, any_uint32, refresh_bindings;
} graphics_binding;
static const graphics_binding graphics_base = {
    0xA01CBAF3u, 0xA01CBD79u, 0xA0D9F534u, 0xA0648AABu
};
static const graphics_binding graphics_cs = {
    0x00424D74u, 0x00424D1Au, 0x011A8878u, 0x004FE5D5u
};
static const graphics_binding *graphics_bindings(void)
{
    return s2_is_castaway() ? &graphics_cs : &graphics_base;
}
static char props_path[1200];
static int display_rates[10] = {0, 30, 60}, display_rate_count = 3;

static void read_display_rates(void)
{
    const char *text = getenv("S2_FRAME_RATES");
    int minimum = text && *text ? 15 : 30;
    if (!text || !*text) text = getenv("S2_DISPLAY_RATES");
    if (!text || !*text) return;
    int rates[10] = {0, 30}, count = minimum == 15 ? 1 : 2;
    int first = count;
    while (*text) {
        char *end;
        long hz = strtol(text, &end, 10);
        if (end == text || (*end && *end != ',') || hz < minimum || hz > 240) return;
        int found = 0;
        for (int i = 0; i < count; ++i) if (rates[i] == hz) found = 1;
        if (!found) {
            /* shortcut: eight display rates fit the original panel; add scrolling if a display exceeds this. */
            if (count == 10) { void_log("[settings] too many display rates for the FPS panel"); return; }
            rates[count++] = (int)hz;
        }
        if (!*end) break;
        text = end + 1;
        if (!*text) return;
    }
    for (int i = first; i < count; ++i) for (int j = i; j >= first && rates[j] < rates[j - 1]; --j) {
        int value = rates[j]; rates[j] = rates[j - 1]; rates[j - 1] = value;
    }
    memcpy(display_rates, rates, sizeof rates);
    display_rate_count = count;
}

int s2_ui_scale(void) { return ui_scale; }
int s2_fps_limit(void) { return fps_limit; }
int s2_render_scale(void) { return s2_policy_test_scale(render_scale); }
int s2_ui_filter(void) { return s2_policy_test_filter(ui_filter); }
int s2_ui_fsr(void) { return ui_filter == 1; }
int s2_render_aa(void) { return render_aa; }
int s2_render_msaa(void) { return render_msaa; }
int s2_render_upscaler(void) { return render_upscaler; }
unsigned s2_touch_context(void)
{
#ifdef VOID_HAS_CASTAWAY
    if (s2_touch_cs_modal_active()) return atomic_load(&touch_context) | S2_TOUCH_MODAL;
#endif
    return atomic_load(&touch_context);
}
uint32_t s2_touch_modal_window(void) { return touch_modal_window; }
int s2_touch_rewards(void) { return atomic_load(&touch_rewards); }
int s2_touch_photo(void) { return atomic_load(&touch_photo_owner) != 0; }
void s2_physical_size(int *w, int *h) { *w = phys_w; *h = phys_h; }

static void touch_publish(void)
{
    unsigned world=S2_TOUCH_TOWN|S2_TOUCH_LIVE|S2_TOUCH_BUY|S2_TOUCH_BUILD;
    unsigned mode=touch_mode_flags?touch_mode_flags:touch_input_flags&world;
    atomic_store(&touch_context, mode | (touch_input_flags&~world) |
        (touch_modal_depth ? S2_TOUCH_MODAL : 0) | (ui_fit_option ? S2_TOUCH_OPTIONS : 0) |
        (ui_fit_cas ? S2_TOUCH_CAS : 0) | (ui_fit_chooser ? S2_TOUCH_CHOOSER : 0) |
        ((ui_fit_loading || ui_fit_loading_screen || ui_fit_town_loading || ui_fit_lot_loading) ? S2_TOUCH_LOADING : 0) |
        (ui_fit_lot_info ? S2_TOUCH_LOT_INFO : 0));
}

void s2_touch_input_context(unsigned flags)
{
    if (touch_input_flags != flags) { touch_input_flags = flags; touch_publish(); }
}

static void touch_mode(uint32_t self, unsigned flags)
{
    if (flags || touch_mode_owner == self) {
        if (touch_mode_owner != (flags ? self : 0) || touch_mode_flags != flags) s2_touch_reset_cas_pan();
        touch_mode_owner = flags ? self : 0;
        touch_mode_flags = flags;
        atomic_store(&touch_rewards, flags && self && MEM32(self) == 0xA0DE1FB4u);
        touch_publish();
    }
}

/* RTTI identifies each mode's constructor/destructor; no keypress inference. */
void sub_A0619442_lifted(void);
void sub_A0619442(void) { uint32_t self = g_ecx; sub_A0619442_lifted(); touch_mode(self, S2_TOUCH_BUILD); }
void sub_A06194E1_lifted(void);
void sub_A06194E1(void) { uint32_t self = g_ecx; sub_A06194E1_lifted(); touch_mode(self, S2_TOUCH_BUY); }
void sub_A0619A89_lifted(void);
void sub_A0619A89(void) { uint32_t self = g_ecx; sub_A0619A89_lifted(); touch_mode(self, S2_TOUCH_LIVE); }
void sub_A0619C09_lifted(void);
void sub_A0619C09(void) { uint32_t self = g_ecx; sub_A0619C09_lifted(); touch_mode(self, S2_TOUCH_TOWN); }
void sub_A0619E26_lifted(void);
void sub_A0619E26(void) { uint32_t self = g_ecx; sub_A0619E26_lifted(); touch_mode(self, S2_TOUCH_OPTIONS); }
void sub_A0619F86_lifted(void);
void sub_A0619F86(void) { uint32_t self = g_ecx; sub_A0619F86_lifted(); touch_mode(self, S2_TOUCH_BUY); }
void sub_A061A29D_lifted(void);
void sub_A061A29D(void) { touch_mode(g_ecx, 0); sub_A061A29D_lifted(); }
void sub_A061A2CB_lifted(void);
void sub_A061A2CB(void) { touch_mode(g_ecx, 0); sub_A061A2CB_lifted(); }
void sub_A061A67F_lifted(void);
void sub_A061A67F(void) { touch_mode(g_ecx, 0); sub_A061A67F_lifted(); }
void sub_A061A796_lifted(void);
void sub_A061A796(void) { touch_mode(g_ecx, 0); sub_A061A796_lifted(); }
void sub_A061A919_lifted(void);
void sub_A061A919(void) { touch_mode(g_ecx, 0); sub_A061A919_lifted(); }
void sub_A061A9F2_lifted(void);
void sub_A061A9F2(void) { touch_mode(g_ecx, 0); sub_A061A9F2_lifted(); }

/* The album manager owns the EP6 framing window. The game's C and Escape handlers finish it. */
void sub_A060AFF1_lifted(void);
void sub_A060AFF1(void)
{
    uint32_t self = g_ecx;
    sub_A060AFF1_lifted();
    if (g_eax & 0xFF) atomic_store(&touch_photo_owner, self);
}

void sub_A0609486_lifted(void);
void sub_A0609486(void)
{
    uint32_t self = g_ecx;
    sub_A0609486_lifted();
    if (atomic_load(&touch_photo_owner) == self) atomic_store(&touch_photo_owner, 0);
}

static int clamp(int v, int lo, int hi) { return v < lo ? lo : v > hi ? hi : v; }
static double ui_applied_factor = 1.0;
static int ui_layout_pending;

double s2_ui_factor(void) { return ui_applied_factor; }
void s2_fit_scene_attached(void) { ui_fit_lot_until_scene = 0; }

uint32_t s2_ui_pick(uint32_t root, int x, int y)
{
    uint32_t point[2] = { (uint32_t)(int)((float)x / (float)ui_applied_factor), (uint32_t)(int)((float)y / (float)ui_applied_factor) };
    return void_call_guest_this(MEM32(MEM32(root) + 0xBC), root, 2, point);
}

/* The window a mouse click at (x, y) reaches: vt+0xC0 (A0931458) is vt+0xBC without the
 * children flagged winflag_ignoremouse (0x200000), as the manager's mouse dispatch
 * (A0932462). Decorative bitmaps such as the "overlay" frame of the Choose a Pet dialog
 * (EP4 UI FEEDBAAF) lie over its name field: vt+0xBC returns the bitmap, the mouse the field. */
uint32_t s2_ui_mouse_pick(uint32_t root, int x, int y)
{
    uint32_t point[2] = { (uint32_t)(int)((float)x / (float)ui_applied_factor), (uint32_t)(int)((float)y / (float)ui_applied_factor) };
    return void_call_guest_this(MEM32(MEM32(root) + 0xC0), root, 2, point);
}

static double ui_bounded_factor(int width, int height, int floor_width, int floor_height)
{
    double factor = ui_scale / 100.0;
    if (factor * floor_width > width) factor = (double)width / floor_width;
    if (factor * floor_height > height) factor = (double)height / floor_height;
    return factor < 1.0 ? 1.0 : factor;
}

static double ui_desired_factor(void)
{
    int width, height;
    s2_game_resolution(&width, &height);
    int full = !adaptive_ui || ui_startup_fit || ui_fit_height_depth || ui_fit_linger == 2 || ui_fit_lot_until_scene;
    /* The Live HUD (control panel + expanded Wants/Fears + Needs) is wider than
     * 800 units, and the expanded rewards catalog sits beside Wants/Fears too:
     * at an 800-unit floor both run past the right edge of a 2400x1080 phone at
     * 300% UI. 1024 is the original's regular layout width; height-bound fits
     * (600/360 floors, tablets) are unaffected. */
    int floor_width = adaptive_ui && ui_modal_floor_right > 1024 ? ui_modal_floor_right : 1024;
    int floor_height = full ? 600 : 360;
    if (adaptive_ui && ui_modal_floor_bottom > floor_height) floor_height = ui_modal_floor_bottom;
    return ui_bounded_factor(width, height, floor_width, floor_height);
}

static void ui_reposition_card(uint32_t manager, uint32_t root)
{
    if (!ui_fit_lot_info || ui_lot_info_refresh_depth) return;
    uint32_t owner = ui_fit_lot_info + 0xC;
    if (!void_vm_readable(owner, 4) || !void_vm_readable(MEM32(owner), 0x20)) return;
    uint32_t window = void_call_guest_this(MEM32(MEM32(owner) + 0x1C), owner, 0, NULL);
    if (!window || !void_vm_readable(window, 0xEC) || MEM32(window + 4) != manager ||
        MEM32(window + 0x58) != root || !(MEM32(window + 0xE8) & 1)) return;
    int width = (int)MEM32(window + 0xD0) - (int)MEM32(window + 0xC8);
    int height = (int)MEM32(window + 0xD4) - (int)MEM32(window + 0xCC);
    int max_x = (int)MEM32(root + 0x2C) - width, max_y = (int)MEM32(root + 0x30) - height;
    if (width <= 0 || height <= 0 || max_x < 0 || max_y < 0) return;
    int x = clamp((int)MEM32(window + 0xC8), 0, max_x), y = max_y / 2;
    if (x == (int)MEM32(window + 0xC8) && y == (int)MEM32(window + 0xCC)) return;
    uint32_t position[4] = { (uint32_t)x, (uint32_t)y, (uint32_t)(x + width), (uint32_t)(y + height) };
    /* Base SetArea preserves size/clipping; Gen MoveTo also notifies the portrait-rebuilding proc. */
    void_call_guest_this(0xA0932914u, window, 4, position);
}

static void ui_owner_fit(uint32_t *owner, uint32_t self, int open);

static void ui_chooser_background_layout(void);

static void ui_sync_chooser(void)
{
    uint32_t self = ui_fit_chooser;
    if (!self || ui_chooser_attach_depth) return;
    uint32_t manager = s2_touch_owner_manager();
    if (!manager || !void_vm_readable(manager, 0x48)) return;
    uint32_t root = MEM32(manager + 0x44);
    if (!root) return;
    /* Closing the in-town modal chooser can hide its window without detaching its controller. */
    if (void_vm_readable(self, 0x19C) && MEM32(self) == 0xA0DF9358u) {
        uint32_t window = MEM32(self + 0x198);
        for (unsigned depth = 0; depth < 16 && void_vm_readable(window, 0xEC); ++depth) {
            if (window == root) return;
            if (MEM32(window + 4) != manager || !(MEM32(window + 0xE8) & 1)) break;
            window = MEM32(window + 0x58);
        }
    }
    ui_owner_fit(&ui_fit_chooser, self, 0);
}

void s2_game_resolution(int *w, int *h)
{
    /* UI magnification uses the game's own layout/drawing transform, never D3D Reset. */
    *w = phys_w & ~1;
    *h = phys_h & ~1;
    int min_width = 800, min_height = 600;
    if (*w < min_width) {
        *w = (min_width + 1) & ~1;
        *h = (phys_h * *w / phys_w + 1) & ~1;
    }
    if (*h < min_height) {
        *h = (min_height + 1) & ~1;
        *w = (phys_w * *h / phys_h + 1) & ~1;
    }
    /* Castaway also keeps this desktop fixed. Its owner-thread root layout,
     * UI-only raster viewport and inverse event transform share one factor. */

}

static void ui_fit(int enter, int full_height)
{
    int old_w, old_h, new_w, new_h;
    s2_game_resolution(&old_w, &old_h);
    if (enter) {
        ui_fit_linger = 0;                        /* takes over a closing fit's size */
        ++ui_fit_depth;
        if (full_height) ++ui_fit_height_depth;
    } else {
        if (ui_fit_depth) --ui_fit_depth;
        if (full_height && ui_fit_height_depth) --ui_fit_height_depth;
        if (!ui_fit_depth && ui_fit_linger_ns) {
            ui_fit_linger = full_height ? 2 : 1;
            ui_fit_linger_until = void_monotonic_ns() + ui_fit_linger_ns;
        }
    }
    s2_game_resolution(&new_w, &new_h);
    if (new_w != old_w || new_h != old_h) s2_ui_scale_requested(ui_scale);
    ui_layout_pending = 1;
}

#ifdef VOID_HAS_CASTAWAY
/* Both modal dialogs and the nonmodal neighborhood lot card must stay
 * inside the temporary full-height canvas. Preserve their original size. */
static void cs_fit_window(uint32_t manager, uint32_t root, uint32_t window, int old_w, int old_h)
{
    void_regs saved;
    void_regs_save(&saved);
    /* RunModal has not attached a parentless dialog yet. A root resize
     * cannot move it: preserve a centered placement in the new canvas,
     * otherwise only clamp an overflowing dialog to the fitted area. */
    if (root && void_vm_readable(window, 0x5C) && MEM32(window + 4) == manager &&
        (!MEM32(window + 0x58) || MEM32(window + 0x58) == root) &&
        MEM32(manager + 0x40) == root && !MEM32(root + 0x24) && !MEM32(root + 0x28)) {
        int l = (int32_t)MEM32(window + 0x24), t = (int32_t)MEM32(window + 0x28);
        /* Original unsigned centering underflows when the 562-high chooser
         * is built against the 360-high HUD. Its wrapped span is still valid;
         * signed edge subtraction/abs would itself overflow here. */
        uint32_t span_w = MEM32(window + 0x2C) - MEM32(window + 0x24);
        uint32_t span_h = MEM32(window + 0x30) - MEM32(window + 0x28);
        int w = span_w <= 4096u ? (int)span_w : 0;
        int h = span_h <= 4096u ? (int)span_h : 0;
        int rw = (int)MEM32(root + 0x2C), rh = (int)MEM32(root + 0x30);
        uint32_t vt = MEM32(window);
        uint32_t set = void_vm_readable(vt + 0x100, 4) ? MEM32(vt + 0x100) : 0;
        if (w > 0 && h > 0 && w <= rw && h <= rh && (rw != old_w || rh != old_h) &&
            (set == 0x006D53FEu || set == 0x006CA9FBu)) {
            int64_t cx = (int32_t)(2u * (uint32_t)l + span_w - (uint32_t)old_w);
            int64_t cy = (int32_t)(2u * (uint32_t)t + span_h - (uint32_t)old_h);
            int x = cx >= -2 && cx <= 2 ? (rw - w) / 2 : clamp(l, 0, rw - w);
            int y = cy >= -2 && cy <= 2 ? (rh - h) / 2 : clamp(t, 0, rh - h);
            uint32_t bounds[] = {(uint32_t)x, (uint32_t)y, (uint32_t)(x + w), (uint32_t)(y + h)};
            if (x != l || y != t) void_call_guest_this(set, window, 4, bounds);
            void_log("[fit] Castaway dialog %dx%d in %dx%d at %d,%d", w, h, rw, rh, x, y);
        }
    }
    void_regs_load(&saved);
}

/* The lot info card is a direct child of the original root. A hidden cached
 * card never keeps the neighborhood HUD fitted. No guest calls in this scan. */
static uint32_t cs_visible_lot_card(uint32_t manager, uint32_t root)
{
    if (!manager || !root || !void_vm_readable(root, 0x58)) return 0;
    uint32_t list = MEM32(root + 0x54);
    uint32_t head = list && void_vm_readable(list, 4) ? MEM32(list) : 0;
    uint32_t node = head && void_vm_readable(head, 12) ? MEM32(head) : 0;
    for (unsigned n = 0; node && node != head && n < 128 && void_vm_readable(node, 12); ++n) {
        uint32_t window = MEM32(node + 8);
        node = MEM32(node);
        if (window && void_vm_readable(window, 0xDC) && MEM32(window) == 0x011AB030u &&
            MEM32(window + 4) == manager && MEM32(window + 0x58) == root &&
            MEM32(window + 0x10) == 0xCDC02DE3u && (MEM32(window + 0xD8) & 3u) == 3u) return window;
    }
    return 0;
}

static const s2_panel_sites cs_panels = { 0x005A2CA4u, 0x84, 0x54, 0xA0 };
static void_fn cs_panel_width;
int s2_touch_cs_layout_begin(uint32_t manager, uint32_t root);
void s2_touch_cs_layout_end(void);
static void cs_panel_width_hook(void)
{
    s2_panel_note(&cs_panels, g_ecx);
    cs_panel_width();
}

/* A catalogue laid out for a wider root is laid out again, under the same reservation as a root resize. */
static void cs_fit_panels(uint32_t manager, uint32_t root)
{
    if (!cs_panel_width) {
        cs_panel_width = void_dispatch_find(cs_panels.width);
        if (cs_panel_width) void_dispatch_add(cs_panels.width, cs_panel_width_hook);
    }
    for (unsigned n = 0, i; n < 16 && (i = s2_panel_over(&cs_panels, manager, root)) != 0; ++n) {
        if (!s2_touch_cs_layout_begin(manager, root)) return;
        s2_panel_layout(&cs_panels, i, root, "Castaway");
        s2_touch_cs_layout_end();
    }
}

/* A HUD flyout stays inside the panel that the enlarged layout placed (rule: s2_ui_flyout). */
int s2_cs_modal_panel(uint32_t manager, uint32_t root, uint32_t window)
{
    if (!s2_ui_flyout(manager, root, window)) return 0;
    void_log("[fit] Castaway panel %X %ux%u at %d,%d stays in %ux%u", MEM32(window + 0x10),
        MEM32(window + 0x2C) - MEM32(window + 0x24), MEM32(window + 0x30) - MEM32(window + 0x28),
        (int32_t)MEM32(window + 0x24), (int32_t)MEM32(window + 0x28), MEM32(root + 0x2C), MEM32(root + 0x30));
    return 1;
}

void s2_cs_modal_fit(int enter, uint32_t window)
{
    void_regs saved;
    void_regs_save(&saved);
    uint32_t manager = enter ? s2_touch_cs_owner_manager() : 0;
    uint32_t root = manager ? MEM32(manager + 0x40) : 0;
    int old_w = root ? (int)MEM32(root + 0x2C) : 0;
    int old_h = root ? (int)MEM32(root + 0x30) : 0;
    if (enter) ++ui_fit_height_depth;
    else if (ui_fit_height_depth) --ui_fit_height_depth;
    s2_fit_tick();
    if (enter) cs_fit_window(manager, root, window, old_w, old_h);
    void_regs_load(&saved);
}
#endif

/* Consecutive dialogs share a fit; apply at an owner-thread pump boundary,
 * or before a hidden card builds its layout, without rebuilding the scene. */
static int apply_minimal_graphics(int on, int resume);
static void changed(const char *,uint32_t);
#ifdef VOID_HAS_CASTAWAY
unsigned s2_cs_tracked_mode(uint32_t owner);
int s2_cs_town_page(uint32_t manager, uint32_t root);
#endif

/* GetOption is safe only once the edition has a live configuration.
 * Guest calls can pump messages recursively, including during replay. */
int void_is_main_guest_thread(void);
static void graphics_tick(void)
{
    if (!void_is_main_guest_thread() || minimal_applying) return;
    minimal_applying = 1;
    s2_graphics_choices_tick();
    if(void_monotonic_ns()<minimal_retry){minimal_applying=0;return;}
    if (minimal_requested >= 0) {
        int on = minimal_requested, resume = on && minimal_resume;
        minimal_requested = -1;
        if (resume) minimal_resume = 0;
        if (!apply_minimal_graphics(on, resume)) {
            minimal_requested = on;
            if (resume) minimal_resume = 1;
        }
    } else if (minimal_startup) {
        if (apply_minimal_graphics(1, 0)) minimal_startup = 0;
    } else if (minimal_resume) {
        minimal_resume = 0;
        if (!apply_minimal_graphics(1, 1)) minimal_resume = 1;
    } else if(s2_graphics_preset_pending()){
        apply_minimal_graphics(s2_graphics_preset_desired(),0);
    }
    if(minimal_requested>=0||minimal_startup||minimal_resume||s2_graphics_preset_pending())
        minimal_retry=void_monotonic_ns()+UINT64_C(1000000000);
    minimal_applying = 0;
}

void s2_fit_tick(void)
{
#ifdef VOID_HAS_CASTAWAY
    if (s2_is_castaway()) {
        int width, height;
        s2_game_resolution(&width, &height);
        /* Share Base's user UI scale and adaptive 360/600 height policy.
         * The story HUD also needs its own minimum width below. Mode commits
         * identify play; apply through root SetArea without a device reset. */
        int menu = 1, floor_w = 800, town = 0;
        if (void_vm_readable(0x014440ECu, 4)) {
            unsigned mode = s2_cs_tracked_mode(MEM32(0x014440ECu));
            if (mode == 2 || mode == 3 || mode == 4 || mode == 8 || mode == 9 || mode == 11) menu = 0;
            if (mode == 2 || mode == 3 || mode == 4 || mode == 11) floor_w = 1024;
            town = mode == 8 || mode == 9;
        }
        /* CS's story HUD adds Wants/Goals/Rewards to the Base-sized UCP.
         * Its native horizontal layout needs the original 1024-pixel floor;
         * 800 clips Rewards even though the root itself fits the display. */
        uint32_t card_manager = s2_touch_cs_owner_manager();
        uint32_t card_root = card_manager ? MEM32(card_manager + 0x40) : 0;
        uint32_t card = cs_visible_lot_card(card_manager, card_root);
        int old_w = card_root ? (int)MEM32(card_root + 0x2C) : 0;
        int old_h = card_root ? (int)MEM32(card_root + 0x30) : 0;
        int floor_h = menu || !adaptive_ui || ui_fit_height_depth || card ||
            (town && s2_cs_town_page(card_manager, card_root)) ? 600 : 360;
        double factor = ui_bounded_factor(width, height, floor_w, floor_h);
        int logical_w = (int)ceil(width / factor) & ~1;
        int logical_h = (int)ceil(height / factor) & ~1;
        if (logical_w < floor_w) logical_w = floor_w;
        if (logical_h < floor_h) logical_h = floor_h;
        uint64_t start = void_monotonic_ns();
        s2_touch_cs_ui_layout(logical_w, logical_h);
        uint32_t manager = s2_touch_cs_owner_manager();
        if (!manager || !void_vm_readable(manager, 0x44)) return;
        uint32_t root = MEM32(manager + 0x40);
        if (!root || !void_vm_readable(root, 0x34)) return;
        if (MEM32(root + 0x2C) == (uint32_t)logical_w && MEM32(root + 0x30) == (uint32_t)logical_h &&
            ui_applied_factor != factor) {
            ui_applied_factor = factor;
            void_log("[ui-layout] Castaway scale %.4f root %ux%u in %.3f ms (no device reset)", factor,
                (unsigned)logical_w, (unsigned)logical_h, (double)(void_monotonic_ns() - start) / 1e6);
        }
        if (card && manager == card_manager && root == card_root)
            cs_fit_window(manager, root, card, old_w, old_h);
        cs_fit_panels(manager, root);
        if (!menu || graphics_panel) graphics_tick();
        return;
    }
#endif
    if (ui_fit_chooser || ui_fit_town_loading || ui_fit_option) graphics_tick();
    ui_sync_chooser();
    if (ui_fit_linger && void_monotonic_ns() >= ui_fit_linger_until) {
        ui_fit_linger = 0;
        ui_layout_pending = 1;
    }
    /* The pie menu lays out around the cursor in the current logical coordinates. */
    if (ui_pie_depth) return;
    double factor = ui_desired_factor();
    ui_chooser_background_layout();
    if (!ui_layout_pending && factor == ui_applied_factor) return;
    uint32_t manager = s2_touch_owner_manager();
    if (!manager || !void_vm_readable(manager, 0x214) || MEM32(manager) != 0xA0E5B240u) return;
    uint32_t root = MEM32(manager + 0x44);
    if (!root || !void_vm_readable(root, 0xEC)) return;
    ui_layout_pending = 0;
    if (factor == ui_applied_factor) return;
    void_regs saved;
    void_regs_save(&saved);
    ui_applied_factor = factor;
    s2_touch_reset_cas_pan();
    uint64_t start = void_monotonic_ns();
    /* The original scale refresh resizes only the window tree; shaders and scene resources stay live. */
    void_call_guest_this(0xA0971A55u, manager, 0, NULL);
    ui_reposition_card(manager, root);
    ui_chooser_background_layout();
    void_log("[ui-layout] scale %.4f root %ux%u in %.3f ms (no device reset)", factor,
        MEM32(root + 0x2C), MEM32(root + 0x30), (double)(void_monotonic_ns() - start) / 1e6);
    void_regs_load(&saved);
}

static const char *fit_owner_name(const uint32_t *owner)
{
    return owner == &ui_fit_option ? "options" : owner == &ui_fit_cas ? "cas" : owner == &ui_fit_chooser ? "chooser" :
        owner == &ui_fit_loading ? "loading" : owner == &ui_fit_loading_screen ? "loading-screen" :
        owner == &ui_fit_town_loading ? "town-loading" :
        owner == &ui_fit_lot_loading ? "lot-loading" : owner == &ui_fit_lot_info ? "lot-info" : "?";
}

static void ui_owner_fit(uint32_t *owner, uint32_t self, int open)
{
    if (open) {
        int was_open = *owner != 0;
        *owner = self;
        touch_publish();
        if (!was_open) {
            void_log("[fit] %s open (depth %u)", fit_owner_name(owner), ui_fit_depth + 1);
            ui_fit(1, 1);
        }
    } else if (*owner == self) {
        *owner = 0;
        touch_publish();
        void_log("[fit] %s close (depth %u)", fit_owner_name(owner), ui_fit_depth ? ui_fit_depth - 1 : 0);
        ui_fit(0, 1);
    }
}

static _Thread_local unsigned ui_sampling_depth;
static _Thread_local unsigned cs_scene_drawing;
#ifdef VOID_HAS_CASTAWAY
static _Thread_local uint32_t cs_scene_window;
#endif
int s2_font_drawing(void);

/* The portrait is a child window. Its paint (slot +194h) sets up the
 * subviewport and calls A05CCA98. The pie's own paint and RunModal also
 * dispatch unrelated work, so neither of those is a portrait scope. */
static void_fn pie_paint_original;
static _Thread_local uint32_t pie_paint_window;

static void pie_paint(void)
{
    uint32_t previous = pie_paint_window;
    pie_paint_window = ui_pie_depth && void_vm_readable(g_ecx, 4) && MEM32(g_ecx) == 0xA0DD9274u &&
        void_vm_readable(touch_modal_window, 4) && MEM32(touch_modal_window) == 0xA0DDA24Cu ? touch_modal_window : 0;
    pie_paint_original();
    pie_paint_window = previous;
}

static void install_pie_paint(void)
{
    if (pie_paint_original || !void_vm_readable(0xA0DD9274u + 0x194, 4) ||
        MEM32(0xA0DD9274u + 0x194) != 0xA05C26CFu) return;
    pie_paint_original = void_dispatch_find(0xA05C26CFu);
    if (pie_paint_original) void_dispatch_add(0xA05C26CFu, pie_paint);
}

/* The interface is painted now: a window of the UI draws, and not the 3D window that is part of its tree. */
int s2_ui_drawing(void)
{
    if (cs_scene_drawing || s2_scene_painting()) return 0;
    return ui_sampling_depth || s2_font_drawing() ||
        (ui_pie_depth && pie_paint_window && pie_paint_window == touch_modal_window && s2_scene_paint_known());
}
int s2_ui_scaled_draw(void) { return s2_is_castaway() && s2_ui_drawing(); }

/* The main 3D window belongs to the logical UI tree, while its scene is
 * rendered on the physical backbuffer (00593C11). Its initial background
 * clear still passes GetArea's logical rectangle to the scene renderer.
 * Convert only that whole-window clear; scene/depth/offscreen rectangles
 * retain the coordinates chosen by their own render passes. */
int s2_ui_scene_clear_rect(uint32_t rect[4])
{
#ifdef VOID_HAS_CASTAWAY
    uint32_t window = cs_scene_window;
    if (!window || !void_vm_readable(window, 0x34)) return 0;
    uint32_t manager = MEM32(window + 4);
    if (!manager || !void_vm_readable(manager, 0x44) || MEM32(manager) != 0x011D2300u) return 0;
    uint32_t root = MEM32(manager + 0x40);
    if (!root || !void_vm_readable(root, 0x34) || MEM32(root + 4) != manager ||
        MEM32(window + 0x24) || MEM32(window + 0x28) ||
        MEM32(window + 0x2C) != MEM32(root + 0x2C) || MEM32(window + 0x30) != MEM32(root + 0x30)) return 0;
    for (unsigned i = 0; i < 4; ++i)
        if (rect[i] != MEM32(window + 0x24 + 4 * i)) return 0;
    int width, height;
    s2_game_resolution(&width, &height);
    static unsigned logged;
    if (logged++ < 4) void_log("[ui-cover] scene window=%08X table=%08X id=%08X clear %ux%u -> %dx%d",
        window, MEM32(window), MEM32(window + 0x10), rect[2], rect[3], width, height);
    rect[2] = (uint32_t)width;
    rect[3] = (uint32_t)height;
    return 1;
#else
    (void)rect;
    return 0;
#endif
}

#ifdef VOID_HAS_CASTAWAY
static int cs_cutscene_running(void);
#endif
/* Shared committed-mode gate: a pending mode transition is not Live. */
static uint32_t cs_committed_owner(void)
{
#ifdef VOID_HAS_CASTAWAY
    if (!void_vm_readable(0x014440ECu,4)) return 0;
    uint32_t owner=MEM32(0x014440ECu);
    if (owner && void_vm_readable(owner,0x44) && MEM32(owner)==0x011ACC80u &&
        MEM32(owner+0x3C)==MEM32(owner+0x40)) return owner;
#endif
    return 0;
}
int s2_ui_live_mode(void)
{
#ifdef VOID_HAS_CASTAWAY
    if (s2_is_castaway()) {
        uint32_t owner=cs_committed_owner();
        return owner && MEM32(owner+0x3C)==2;
    }
#endif
    return !!(s2_touch_context() & S2_TOUCH_LIVE);
}
/* May a black first frame of the 3D window stay off the screen (d3d9_device.c)? Not under a dialog. */
int s2_ui_scene_hold_allowed(void)
{
    unsigned context = s2_touch_context();
    if (context & (S2_TOUCH_MODAL | S2_TOUCH_OPTIONS | S2_TOUCH_CAS |
        S2_TOUCH_CHOOSER | S2_TOUCH_FOCUSED_TEXT)) return 0;
    if (!s2_is_castaway()) return 1;
#ifdef VOID_HAS_CASTAWAY
    uint32_t owner = cs_committed_owner();
    if (!owner || (MEM32(owner + 0x3C) != 2 && MEM32(owner + 0x3C) != 8 &&
        MEM32(owner + 0x3C) != 9)) return 0;
    void_regs saved;
    void_regs_save(&saved);
    int cinematic = cs_cutscene_running();
    void_regs_load(&saved);
    return !cinematic;
#else
    return 0;
#endif
}

void sub_A08B8600_lifted(void);
void sub_A08B8600(void)
{
    ++ui_sampling_depth;
    sub_A08B8600_lifted();
    --ui_sampling_depth;
}

/* Drawing, clipping and the manager's inverse mouse transform share one scale. */
void sub_A08B8390(void)
{
    double factor = 1.0;
    uint32_t rect = MEM32(g_esp + 4);
    int width, height;
    s2_game_resolution(&width, &height);
    /* Portraits and other offscreen surfaces keep their own coordinate system. */
    if (width > 0 && height > 0 && void_vm_readable(rect, 16) && MEM32(rect) == 0 && MEM32(rect + 4) == 0 &&
        MEM32(rect + 8) == (uint32_t)width && MEM32(rect + 12) == (uint32_t)height)
        factor = ui_applied_factor;
    void_x87_push(factor);
    g_esp += 8;
}

#ifdef VOID_HAS_CASTAWAY
static _Thread_local int cs_cinematic_drawing;

static uint32_t cs_cutscene_call(uint32_t object, unsigned slot)
{
    if (!object || !void_vm_readable(object, 4)) return 0;
    uint32_t vt = MEM32(object);
    if (vt < 0x01195000u || vt > 0x0137A000u - slot - 4 || !void_vm_readable(vt + slot, 4)) return 0;
    uint32_t method = MEM32(vt + slot);
    return void_dispatch_find(method) ? void_call_guest_this(method, object, 0, NULL) : 0;
}

static int cs_cutscene_running(void)
{
    uint32_t owner = cs_committed_owner();
    if (!owner || !void_vm_readable(owner, 0x74) || MEM32(owner + 0x3C) != 2) return 0;
    uint32_t iface = MEM32(owner + 0x6C);
    if (iface < 0xE8) return 0;
    uint32_t scene = iface - 0xE8;
    if (!void_vm_readable(scene, 0xF8) || MEM32(scene) != 0x011B6290u) return 0;
    /* Original CameraSysIsProgramRunning (008DBB30): game+D4 -> camera+A4
     * -> 007B4C40, which returns program+29. Query fresh on the guest owner. */
    uint32_t camera = cs_cutscene_call(MEM32(scene + 0xF4), 0xD4);
    uint32_t program = cs_cutscene_call(camera, 0xA4);
    return program && void_vm_readable(program, 0x2A) && MEM8(program + 0x29) != 0;
}

/* Screen pixels of the mouse record currently inside sub_00708CC1, and the
 * logical point it wrote. Buy/Build world tools read that logical point as
 * a viewport pixel. Live tools keep logical UI points until their ray calls. */
struct cs_mouse_scope {
    uint32_t event;
    struct cs_mouse_scope *previous;
    int scaled;
    int32_t x, y, lx, ly;
    int world;   /* 00592668 is passing x,y (pixels) to the game window */
};
static _Thread_local struct cs_mouse_scope *cs_mouse_active;

/* Recent scaled mouse records: logical point -> finger pixel. The Live
 * "Go Here" target is projected later (after the pie choice), outside the
 * ground click's record, from the logical point the tool stored. */
static struct { int32_t lx, ly, x, y; } cs_recent_points[16];
static unsigned cs_recent_next;
static void cs_remember_point(int32_t lx, int32_t ly, int32_t x, int32_t y)
{
    unsigned i = cs_recent_next++ % 16u;
    cs_recent_points[i].lx = lx; cs_recent_points[i].ly = ly;
    cs_recent_points[i].x = x; cs_recent_points[i].y = y;
}
static int cs_recent_physical(int32_t lx, int32_t ly, int32_t *x, int32_t *y)
{
    for (unsigned n = 0; n < 16u && n < cs_recent_next; ++n) {
        unsigned i = (cs_recent_next - 1u - n) % 16u;
        if (cs_recent_points[i].lx == lx && cs_recent_points[i].ly == ly) {
            *x = cs_recent_points[i].x; *y = cs_recent_points[i].y;
            return 1;
        }
    }
    return 0;
}

/* Keep the canvas bind unchanged. CS magnifies its completed screen UI
 * in our raster viewport; offscreen canvases retain their coordinate system. */
void sub_0092C320_lifted(void);
void sub_0092C320(void) { sub_0092C320_lifted(); }
void sub_00708CC1_lifted(void);
void sub_00708CC1(void)
{
    /* Original 00708CEF..00708D01 consumes signed x/y at event+4/+8;
     * type 20 (leave) branches before those fields. Preserve the caller's
     * record and apply the transform once across nested manager dispatch. */
    uint32_t event = MEM32(g_esp + 4);
    int repeated = 0;
    for (struct cs_mouse_scope *scope = cs_mouse_active; scope; scope = scope->previous)
        if (scope->event == event) { repeated = 1; break; }
    int scaled = !repeated && ui_applied_factor != 1.0 && void_vm_readable(event, 12) && MEM32(event) != 20;
    uint32_t x = 0, y = 0, ox = 0, oy = 0;
    int32_t lx = 0, ly = 0;
    if (scaled) {
        x = ox = MEM32(event + 4); y = oy = MEM32(event + 8);
        { /* 00709024 re-posts the manager's stored (already logical) point as a
           * move (type 13). Map it back to its finger pixel so it is not divided twice. */
            int32_t rx, ry;
            if (cs_recent_physical((int32_t)x, (int32_t)y, &rx, &ry)) {
                static unsigned rp_logs;
                if (rp_logs++ < 40) void_log("[cs-repost] type=%u xy=%d,%d -> %d,%d", MEM32(event), (int32_t)x, (int32_t)y, rx, ry);
                x = (uint32_t)rx; y = (uint32_t)ry;
            }
        }
        lx = (int32_t)((int32_t)x / ui_applied_factor);
        ly = (int32_t)((int32_t)y / ui_applied_factor);
        MEM32(event + 4) = (uint32_t)lx;
        MEM32(event + 8) = (uint32_t)ly;
        cs_remember_point(lx, ly, (int32_t)x, (int32_t)y);
    }
    /* A button can run a modal pump before its outer mouse handler returns.
     * New records in that pump still need scaling; only the same active
     * record must be protected from a second inverse transform. */
    struct cs_mouse_scope current = {event, cs_mouse_active, scaled, (int32_t)x, (int32_t)y, lx, ly};
    cs_mouse_active = &current;
    {   /* Development trace (debug.s2.options=touch_diagnostics=1). */
        static int trace = -1;
        static unsigned trace_logs;
        if (trace < 0) trace = getenv("PORT_OPTION_TOUCH_DIAGNOSTICS") != NULL;
        uint32_t type = void_vm_readable(event, 12) ? MEM32(event) : 0;
        if (trace && type != 13 && trace_logs++ < 96) {
            uint32_t manager = g_ecx;
            int ok = void_vm_readable(manager, 0x180);
            void_log("[cs-mouse] type=%u xy=%d,%d -> %d,%d repeated=%d manager=%08X capture=%08X modal=%08X depth=%u",
                type, (int32_t)ox, (int32_t)oy, (int32_t)MEM32(event + 4), (int32_t)MEM32(event + 8), repeated,
                manager, ok ? MEM32(manager + 0x30) : 0, ok ? MEM32(manager + 0x38) : 0, ok ? MEM32(manager + 0x17C) : 0);
        }
    }
    sub_00708CC1_lifted();
    cs_mouse_active = current.previous;
    if (scaled) { MEM32(event + 4) = ox; MEM32(event + 8) = oy; }
}

/* The game scene consumes backbuffer pixels; restore the active finger point
 * only for mouse events whose logical coordinates came from 00708CC1. */
void sub_00592668_lifted(void);
void sub_00592668(void)
{
    uint32_t event = MEM32(g_esp + 4);
    uint32_t type = void_vm_readable(event, 4) ? MEM32(event) : 0;
    struct cs_mouse_scope *scope = cs_mouse_active;
    while (scope && scope->event != event) scope = scope->previous;
    int conv = s2_is_castaway() && (type == 7 || type == 10 || type == 13) &&
        scope && scope->scaled && void_vm_writable(event, 12) &&
        (int32_t)MEM32(event + 4) == scope->lx && (int32_t)MEM32(event + 8) == scope->ly;
    uint32_t ox = 0, oy = 0;
    if (conv) {
        ox = MEM32(event + 4); oy = MEM32(event + 8);
        int32_t sx = scope->x, sy = scope->y;
        MEM32(event + 4) = (uint32_t)sx; MEM32(event + 8) = (uint32_t)sy;
        ++scope->world;
        static unsigned logs;
        if (logs++ < 20)
            void_log("[cs-game] type=%u in=%d,%d out=%d,%d", type, (int32_t)ox, (int32_t)oy, sx, sy);
    }
    sub_00592668_lifted();
    if (conv) --scope->world;
    if (conv && void_vm_writable(event, 12)) { MEM32(event + 4) = ox; MEM32(event + 8) = oy; }
}

/* 005DC506 is the Buy/Build tool input (hand 011A59F8, sledge 011A2170,
 * wall/floor). It copies the mouse point and the lot projector treats that
 * copy as a screen pixel. UI dispatch and the live tool (011A48F0 ->
 * 005DC6D8) keep the logical point for pie anchoring; their ray calls convert it. */
/* UI events are logical; the world projector consumes backbuffer pixels.
 * Recover the exact finger pixel when this point came from the active event. */
static void cs_world_screen_point(int32_t lx, int32_t ly, int32_t *sx, int32_t *sy)
{
    *sx = (int32_t)((double)lx * ui_applied_factor);
    *sy = (int32_t)((double)ly * ui_applied_factor);
    for (struct cs_mouse_scope *scope = cs_mouse_active; scope; scope = scope->previous) {
        if (!scope->scaled || scope->lx != lx || scope->ly != ly) continue;
        *sx = scope->x; *sy = scope->y; break;
    }
}

/* 00592668 hands the tools a point it already restored to pixels. The hooks
 * below expect the logical one: scaling it again moved Build/Buy placement
 * and the Mammamia lot pick away from the finger. Frame-side replays reach
 * the tools without an active record, so also look at the recent points. */
static void cs_tool_logical_point(int32_t *x, int32_t *y)
{
    for (struct cs_mouse_scope *scope = cs_mouse_active; scope; scope = scope->previous) {
        if (!scope->scaled) continue;
        if (scope->world && scope->x == *x && scope->y == *y) { *x = scope->lx; *y = scope->ly; return; }
        if (scope->lx == *x && scope->ly == *y) return;
    }
    for (unsigned n = 0; n < 16u && n < cs_recent_next; ++n) {
        unsigned i = (cs_recent_next - 1u - n) % 16u;
        if (cs_recent_points[i].lx == *x && cs_recent_points[i].ly == *y) return;
        if (cs_recent_points[i].x == *x && cs_recent_points[i].y == *y) {
            static unsigned logs;
            if (logs++ < 40) void_log("[cs-point] replayed pixel %d,%d -> logical %d,%d", *x, *y,
                                      cs_recent_points[i].lx, cs_recent_points[i].ly);
            *x = cs_recent_points[i].lx; *y = cs_recent_points[i].ly; return;
        }
    }
}

/* Every tool with this input slot, not a list of some: the Wall tool (011A3FA0), floors, wallpaper and stairs were missing.
 * Room fill calls the input itself with an exact pixel. */
static int cs_buy_world_tool(uint32_t vt)
{
    return !s2_fill_direct() && void_vm_readable(vt, 0x24) && MEM32(vt + 0x20) == 0x005DC506u;
}

/* The Hand's frame-side replay may already have divided its saved logical
 * point before reaching this world-only boundary. Cache the last physical
 * ray across callbacks, fenced by each accepted CS point packet. */
extern uint64_t void_cs_point_sequence(void);
static pthread_mutex_t cs_hand_echo_lock = PTHREAD_MUTEX_INITIALIZER;
static struct {
    uint32_t tool;
    int valid;
    int32_t lx, ly, sx, sy;
    double factor;
    uint64_t generation, sequence;
} cs_hand_echo;

void sub_005DC506_lifted(void);
void sub_005DC506(void)
{
    uint32_t point = MEM32(g_esp + 12), tool = g_ecx;
    uint32_t vt = tool && void_vm_readable(tool, 4) ? MEM32(tool) : 0;
    int32_t sx = 0, sy = 0, lx = 0, ly = 0;
    int rewrite = 0;
    /* The router copies the post-divide event point. These tools project it
     * in backbuffer pixels (Base's buy pick does the same with sx,sy). */
    if (cs_buy_world_tool(vt) && ui_applied_factor > 1.0 && point && void_vm_readable(point, 8)) {
        lx = (int32_t)MEM32(point);
        ly = (int32_t)MEM32(point + 4);
        cs_tool_logical_point(&lx, &ly);
        uint64_t generation = void_input_cs_idle_generation(), sequence = void_cs_point_sequence();
        int replay = 0, divided = 0, depth = 0;
        pthread_mutex_lock(&cs_hand_echo_lock);
        /* A fresh accepted packet always advances sequence, even if its point
         * coincides with a divided cache value. Never suppress that packet. */
        if (cs_hand_echo.valid && cs_hand_echo.factor == ui_applied_factor && cs_hand_echo.sequence == sequence) {
            int32_t ex = cs_hand_echo.lx, ey = cs_hand_echo.ly;
            for (depth = 1; depth <= 8; ++depth) {
                ex = (int32_t)(ex / ui_applied_factor); ey = (int32_t)(ey / ui_applied_factor);
                if (lx == ex && ly == ey) { divided = 1; break; }
                if (!ex && !ey) break;
            }
        }
        /* Frame-side Hand replays can use another instance or idle generation
         * without accepting a point packet. Retain the vt/type/valid/scale and
         * sequence fences, and never replace the cache with its own divide. */
        replay = divided && vt == 0x011A59F8u && (MEM32(g_esp + 8) == 3 || MEM32(g_esp + 8) == 7);
        if (replay && (cs_hand_echo.tool != tool || !generation || cs_hand_echo.generation != generation)) {
            static unsigned old_guard_logs;
            if (old_guard_logs++ < 80)
                void_log("[cs-point] hand old-guard-reject type=%u tool_diff=%d generation_zero=%d generation_diff=%d cached_tool=%08X tool=%08X cached_generation=%llu generation=%llu sequence=%llu depth=%d",
                    MEM32(g_esp + 8), cs_hand_echo.tool != tool, !generation, cs_hand_echo.generation != generation,
                    cs_hand_echo.tool, tool, (unsigned long long)cs_hand_echo.generation,
                    (unsigned long long)generation, (unsigned long long)sequence, depth);
        }
        if (replay) {
            sx = cs_hand_echo.sx; sy = cs_hand_echo.sy;
            static unsigned logs;
            if (logs++ < 80)
                void_log("[cs-point] hand replay type=%u tool=%08X input=%d,%d logical=%d,%d screen=%d,%d depth=%d generation=%llu sequence=%llu",
                    MEM32(g_esp + 8), tool, lx, ly, cs_hand_echo.lx, cs_hand_echo.ly, sx, sy, depth,
                    (unsigned long long)generation, (unsigned long long)sequence);
        } else {
            cs_world_screen_point(lx, ly, &sx, &sy);
            if (!divided) {
                cs_hand_echo.valid = vt == 0x011A59F8u;
                cs_hand_echo.tool = tool; cs_hand_echo.factor = ui_applied_factor;
                cs_hand_echo.lx = lx; cs_hand_echo.ly = ly; cs_hand_echo.sx = sx; cs_hand_echo.sy = sy;
                cs_hand_echo.generation = generation; cs_hand_echo.sequence = sequence;
            }
        }
        pthread_mutex_unlock(&cs_hand_echo_lock);
        rewrite = 1;
        static unsigned logs;
        static int32_t last_x = -1, last_y = -1;
        if (logs < 160 && (sx != last_x || sy != last_y || MEM32(g_esp + 8) == 4 || MEM32(g_esp + 8) == 5)) {
            ++logs; last_x = sx; last_y = sy;
            void_log("[cs-point] world vt=%08X screen=%d,%d logical=%d,%d type=%u",
                vt, sx, sy, lx, ly, MEM32(g_esp + 8));
        }
        MEM32(point) = (uint32_t)sx;
        MEM32(point + 4) = (uint32_t)sy;
    }
    if (ui_applied_factor == 1.0) {
        pthread_mutex_lock(&cs_hand_echo_lock); cs_hand_echo.valid = 0; pthread_mutex_unlock(&cs_hand_echo_lock);
    }
    sub_005DC506_lifted();
    /* The router reuses this published copy as its next cursor sample.
     * Keep pixels here: restoring logical coordinates feeds another divide
     * into the next move. ECX is caller-saved after nested original calls. */
    if (rewrite) {
        if (void_vm_readable(tool, 0x1C) && MEM32(tool) == vt) {
            MEM32(tool + 0x14) = (uint32_t)sx;
            MEM32(tool + 0x18) = (uint32_t)sy;
        }
    }
}

/* Neighborhood lot tool 011A4C78 uses 005D1482 -> 004C3C00,
 * rather than Buy/Build's 005DC506. Both eventually project screen pixels.
 * This thunk does not cache the point (unlike 005DC6D8), so restore its copy. */
void sub_005D1482_lifted(void);
void sub_005D1482(void)
{
    uint32_t point = MEM32(g_esp + 12), tool = g_ecx;
    uint32_t vt = tool && void_vm_readable(tool, 4) ? MEM32(tool) : 0;
    int rewrite = vt == 0x011A4C78u && ui_applied_factor > 1.0 && point && void_vm_readable(point, 8);
    int32_t lx = 0, ly = 0, sx = 0, sy = 0, ox = 0, oy = 0;
    if (rewrite) {
        ox = lx = (int32_t)MEM32(point); oy = ly = (int32_t)MEM32(point + 4);
        cs_tool_logical_point(&lx, &ly);
        cs_world_screen_point(lx, ly, &sx, &sy);
        MEM32(point) = (uint32_t)sx; MEM32(point + 4) = (uint32_t)sy;
        static unsigned logs;
        if (logs++ < 32) void_log("[cs-point] town screen=%d,%d logical=%d,%d type=%u",
            sx, sy, lx, ly, MEM32(g_esp + 8));
    }
    sub_005D1482_lifted();
    if (rewrite) { MEM32(point) = (uint32_t)ox; MEM32(point + 4) = (uint32_t)oy; }
}

/* 011CC088/011CA0D0+198 -> 006CA77E; root traversal and final canvas flush. */
/* cTSWinGame (011B6290+194) renders its scene and cinematic postprocessing
 * inside that traversal. Those draws already use the full backbuffer: applying
 * the UI viewport multiplier also magnifies the letterbox and crops the scene.
 * Keep the scope nested, since guest callbacks can re-enter the draw path. */
void sub_00593C11_lifted(void);
void sub_00593C11(void)
{
    static unsigned logged;
    if (!logged++ && void_vm_readable(g_ecx, 0xF8)) {
        uint32_t game = MEM32(g_ecx + 0xF4);
        uint32_t vt = game && void_vm_readable(game, 4) ? MEM32(game) : 0;
        void_log("[cs-scene] physical scene scope inside UI depth=%u game=%08X table=%08X state=%08X",
            ui_sampling_depth, game, vt, vt && void_vm_readable(vt + 0xE0, 4) ? MEM32(vt + 0xE0) : 0);
    }
    uint32_t previous_window = cs_scene_window;
    cs_scene_window = g_ecx;
    ++cs_scene_drawing;
    sub_00593C11_lifted();
    --cs_scene_drawing;
    cs_scene_window = previous_window;
}

void sub_006CA77E_lifted(void);
void sub_006CA77E(void)
{
    int previous = cs_cinematic_drawing;
    void_regs saved;
    void_regs_save(&saved);
    cs_cinematic_drawing = cs_cutscene_running();
    void_regs_load(&saved);
    if (!ui_sampling_depth) {
        static int last = -1;
        if (last != cs_cinematic_drawing) {
            last = cs_cinematic_drawing;
            void_log("[cs-cutscene] camera program running=%d", last);
        }
    }
    ++ui_sampling_depth;
    sub_006CA77E_lifted();
    --ui_sampling_depth;
    cs_cinematic_drawing = previous;
}

/* The main menu's aerial bitmap 0DA36C7D is 1044x788 around a centered
 * dialog, so a wider UI root shows bare bars at both sides. Base's startup
 * chooser and the other Stories have the same resource and the same cure:
 * cover the whole root, crop the image, keep its proportions. The root
 * itself gives the logical size. Every other bitmap keeps its painter. */
static int cs_backdrop_root(uint32_t window, int *w, int *h)
{
    if (!window || !void_vm_readable(window, 0x10C) || MEM32(window) != 0x011CC370u ||
        MEM32(window + 0x10) != 0x0DA36C7Du || !MEM32(window + 0xEC)) return 0;
    uint32_t manager = MEM32(window + 4), parent = MEM32(window + 0x58);
    if (!manager || !void_vm_readable(manager, 0x44) || MEM32(manager) != 0x011D2300u ||
        !parent || !void_vm_readable(parent, 0x34)) return 0;
    uint32_t root = MEM32(manager + 0x40);
    if (!root || !void_vm_readable(root, 0x34) || MEM32(root + 4) != manager ||
        MEM32(root + 0x24) || MEM32(root + 0x28)) return 0;
    *w = (int32_t)MEM32(root + 0x2C);
    *h = (int32_t)MEM32(root + 0x30);
    /* The root is rounded down to even sizes: include the last logical pixel. */
    int width, height;
    s2_game_resolution(&width, &height);
    int dw = (int)ceil(width / ui_applied_factor), dh = (int)ceil(height / ui_applied_factor);
    if (dw == *w + 1) *w = dw;
    if (dh == *h + 1) *h = dh;
    return *w > 0 && *h > 0 && *w <= 16384 && *h <= 16384;
}

static uint32_t cs_backdrop_call(uint32_t object, unsigned slot, int n, const uint32_t *args)
{
    if (!object || !void_vm_readable(object, 4) || !void_vm_readable(MEM32(object) + slot, 4)) return 0;
    uint32_t method = MEM32(MEM32(object) + slot);
    return void_dispatch_find(method) ? void_call_guest_this(method, object, n, args) : 0;
}

static void cs_backdrop_layout(uint32_t window)
{
    static _Thread_local int busy;
    int w, h;
    if (busy || !cs_backdrop_root(window, &w, &h)) return;
    uint32_t parent = MEM32(window + 0x58);
    int sized = MEM32(window + 0x24) == 0 && MEM32(window + 0x28) == 0 &&
        MEM32(window + 0x2C) == (uint32_t)w && MEM32(window + 0x30) == (uint32_t)h;
    if (sized && !(MEM32(window + 0xD8) & 0x20u)) return;
    void_regs saved;
    void_regs_save(&saved);
    busy = 1;
    /* A private pbuffer is bounded by its allocation: paint on the desktop. */
    if (MEM32(window + 0xD8) & 0x20u) {
        uint32_t flag[2] = {0x20u, 0};
        cs_backdrop_call(window, 0x14C, 2, flag);
    }
    if (!sized) {
        uint32_t x = 0u - MEM32(parent + 0x24), y = 0u - MEM32(parent + 0x28);
        uint32_t area[4] = {x, y, x + (uint32_t)w, y + (uint32_t)h};
        cs_backdrop_call(window, 0x100, 4, area);
    }
    busy = 0;
    void_regs_load(&saved);
}

void sub_006D6DCB_lifted(void);
void sub_006D6DCB(void)
{
    uint32_t window = g_ecx;
    int w, h;
    if (!cs_backdrop_root(window, &w, &h) || !MEM32(window + 0x7C) || !void_vm_writable(g_esp - 48, 48)) {
        sub_006D6DCB_lifted();
        return;
    }
    uint32_t canvas = MEM32(window + 0x7C), image = MEM32(window + 0xEC);
    void_regs saved;
    void_regs_save(&saved);
    uint32_t source = cs_backdrop_call(image, 0x30, 0, NULL);
    int l = 0, t = 0, r = 0, b = 0;
    if (void_vm_readable(source, 16)) {
        l = (int32_t)MEM32(source); t = (int32_t)MEM32(source + 4);
        r = (int32_t)MEM32(source + 8); b = (int32_t)MEM32(source + 12);
    }
    if (r <= l || b <= t) {
        void_regs_load(&saved);
        sub_006D6DCB_lifted();
        return;
    }
    /* The stock 1044x788 PNG has a 10-pixel decorative frame around 1024x768. */
    if (r - l == 1044 && b - t == 788) { l += 10; t += 10; r -= 10; b -= 10; }
    int sw = r - l, sh = b - t;
    if ((int64_t)sw * h > (int64_t)sh * w) {
        int crop = (int)((int64_t)sh * w / h);
        l += (sw - crop) / 2; r = l + crop;
    } else {
        int crop = (int)((int64_t)sw * h / w);
        t += (sh - crop) / 2; b = t + crop;
    }
    uint32_t scratch = g_esp - 48;
    g_esp = scratch;
    uint32_t rects[8] = {(uint32_t)l, (uint32_t)t, (uint32_t)r, (uint32_t)b, 0, 0, (uint32_t)w, (uint32_t)h};
    for (unsigned n = 0; n < 8; ++n) MEM32(scratch + 4 * n) = rects[n];
    uint32_t area = scratch + 16;
    /* The stock order (006D6DD4..006D6EE7): fill, then white or the fade color. */
    if (!(MEM8(window + 0x108) & 2)) {
        uint32_t fill = cs_backdrop_call(window, 0x238, 0, NULL);
        cs_backdrop_call(canvas, 0x54, 1, &fill);
        cs_backdrop_call(canvas, 0x90, 1, &area);
    }
    uint32_t fading = 8, color = 0xFFFFFFFFu;
    if (cs_backdrop_call(window, 0x148, 1, &fading) & 255u) {
        uint32_t out = scratch + 32;
        MEM32(out) = 0xFF000000u;
        cs_backdrop_call(window, 0x1F4, 1, &out);
        color = MEM32(out);
    }
    cs_backdrop_call(canvas, 0x54, 1, &color);
    uint32_t args[3] = {image, scratch, scratch + 16};
    cs_backdrop_call(canvas, 0x9C, 3, args);
    static unsigned logged;
    if (logged++ < 4) void_log("[cs-backdrop] cover %dx%d -> %dx%d crop=%d,%d..%d,%d", sw, sh, w, h, l, t, r, b);
    void_regs_load(&saved);
    g_eax = (g_eax & 0xFFFFFF00u) | 1u;
    g_esp += 4;
}

void sub_006CA0FB_lifted(void);
void sub_006CA0FB(void)
{
    /* 005CFC6C constructs the native action icon at VT 011BAFD0;
     * secondary 011BAF98 owns its queued interaction. Omit only painting
     * this subtree while the original camera program runs. No window flags,
     * queued actions, or UI state are changed, so normal play restores it. */
    if (cs_cinematic_drawing && ui_sampling_depth && void_vm_readable(g_ecx, 4) && MEM32(g_ecx) == 0x011BAFD0u) {
        static unsigned logged;
        if (logged++ < 2) void_log("[cs-cutscene] action icon omitted from cinematic paint");
        g_eax = (g_eax & 0xFFFFFF00u) | 1u;
        g_esp += 8;
        return;
    }
    cs_backdrop_layout(g_ecx);
    sub_006CA0FB_lifted();
}

#endif

void sub_A09713BE(void)
{
    void_x87_push(ui_applied_factor);
    g_esp += 8;
}

void sub_A05CA399_lifted(void);
void sub_A05CA399(void)
{
    uint32_t menu = g_ecx, rect = MEM32(g_esp + 4), manager = MEM32(menu + 4);
    uint32_t root = manager && void_vm_readable(manager, 0x48) ? MEM32(manager + 0x44) : 0;
    if (ui_applied_factor == 1.0 || !void_vm_readable(root, 0x34)) {
        sub_A05CA399_lifted();
        return;
    }
    /* The original multiplies the edge correction by the UI scale, then adds it to logical coordinates. */
    int left = (int)MEM32(rect), top = (int)MEM32(rect + 4);
    int right = (int)MEM32(rect + 8), bottom = (int)MEM32(rect + 12);
    int margin_x = (int)MEM32(menu + 0x118), margin_y = (int)MEM32(menu + 0x11C);
    int min_x = (int)MEM32(root + 0x24) + margin_x, min_y = (int)MEM32(root + 0x28) + margin_y;
    int max_x = (int)MEM32(root + 0x2C) - margin_x, max_y = (int)MEM32(root + 0x30) - margin_y;
    int dx = left < min_x ? min_x - left : right > max_x ? max_x - right : 0;
    int dy = top < min_y ? min_y - top : bottom > max_y ? max_y - bottom : 0;
    uint32_t bounds[] = { left + dx, top + dy, right + dx, bottom + dy };
    for (unsigned i = 0; i < 4; ++i) MEM32(rect + 4 * i) = bounds[i];
    void_regs saved;
    void_regs_save(&saved);
    void_call_guest_this(0xA0932914u, menu, 4, bounds);
    void_regs_load(&saved);
    MEM32(menu + 0x110) = MEM32(menu + 0x108);
    MEM32(menu + 0x114) = MEM32(menu + 0x10C);
    MEM32(menu + 0x108) += dx;
    g_eax = (MEM32(menu + 0x10C) += dy);
    g_esp += 8;
}

static int ui_modal_gen(uint32_t window)
{
    uint32_t table = MEM32(window);
    return table == 0xA0E54498u && void_vm_readable(table, 0x1A0) &&
        MEM32(table + 0x2C) == 0xA01DFF70u && MEM32(table + 0x30) == 0xA0932FF7u &&
        MEM32(table + 0x4C) == 0xA093061Au && MEM32(table + 0xE0) == 0xA0931190u &&
        MEM32(table + 0x19C) == 0xA0930463u;
}

static int ui_story_window(uint32_t manager, uint32_t window)
{
    if (!manager || manager != s2_touch_owner_manager() || !window ||
        !void_vm_readable(window, 0xA4) || MEM32(window + 4) != manager) return 0;
    uint32_t head = MEM32(window + 0xA0);
    if (!head || !void_vm_readable(head, 12)) return 0;
    uint32_t node = MEM32(head);
    for (unsigned i = 0; node && node != head && i < 64 && void_vm_readable(node, 12); ++i) {
        uint32_t proc = MEM32(node + 8);
        if (proc && void_vm_readable(proc, 0x14) && MEM32(proc + 0x10) == window &&
            (MEM32(proc) == 0xA0DE145Cu || MEM32(proc) == 0xA0DE1564u)) return 1;
        node = MEM32(node);
    }
    return 0;
}

static int ui_modal_fits(uint32_t manager, uint32_t window)
{
    if (!manager || manager != s2_touch_owner_manager() || !void_vm_readable(manager, 0x48) ||
        !window || !void_vm_readable(window, 0xEC) || MEM32(window + 4) != manager) return 0;
    uint32_t root = MEM32(manager + 0x44);
    if (!root || root == window || !void_vm_readable(root, 0xEC) || MEM32(root + 4) != manager ||
        MEM32(root + 0x58) || MEM32(root + 0x24) || MEM32(root + 0x28)) return 0;
    int left = (int)MEM32(window + 0x24), top = (int)MEM32(window + 0x28);
    int right = (int)MEM32(window + 0x2C), bottom = (int)MEM32(window + 0x30);
    int width, height, current_width, current_height;
    s2_game_resolution(&width, &height);
    void_input_screen_size(&current_width, &current_height);
    if (left < 0 || top < 0 || right <= left || bottom <= top ||
        width <= 0 || height <= 0 || current_width <= 0 || current_height <= 0 ||
        right > width || bottom > height || right > current_width || bottom > current_height ||
        right > (int)MEM32(root + 0x2C) || bottom > (int)MEM32(root + 0x30)) return 0;
    /* RunModal attaches a registered parentless Gen to this root before Show
     * (A0973044..3050). AddChild then recomputes its global rect (+19C).
     * Accept only initialized canonical geometry whose attachment preserves it. */
    if (!MEM32(window + 0x58)) {
        uint32_t table = MEM32(manager);
        if (!ui_modal_gen(window) || !ui_modal_gen(root) || !void_vm_readable(manager, 0x64) ||
            table != 0xA0E5B240u || !void_vm_readable(table, 0x5C) ||
            MEM32(table + 0x58) != 0xA09737BFu || width != current_width || height != current_height ||
            MEM32(root + 0x2C) != (uint32_t)width || MEM32(root + 0x30) != (uint32_t)height) return 0;
        for (unsigned i = 0; i < 16; i += 4)
            if (MEM32(window + 0x24 + i) != MEM32(window + 0xC8 + i) ||
                MEM32(root + 0x24 + i) != MEM32(root + 0xC8 + i)) return 0;
        /* The original +58 method is a pure manager registration lookup. */
        void_regs saved;
        void_regs_save(&saved);
        int registered = (void_call_guest_this(0xA09737BFu, manager, 1, &window) & 255) != 0 &&
            (void_call_guest_this(0xA09737BFu, manager, 1, &root) & 255) != 0;
        void_regs_load(&saved);
        return registered;
    }
    for (unsigned depth = 0; window && depth < 16 && void_vm_readable(window, 0x5C); ++depth) {
        if (window == root) return 1;
        window = MEM32(window + 0x58);
    }
    return 0;
}

/* The story dialog is laid out again by the manager when the factor changes. */
static int ui_measure_modal(uint32_t manager, uint32_t window, int *width, int *height)
{
    if (!adaptive_ui || !manager || manager != s2_touch_owner_manager() ||
        !void_vm_readable(window, 0x34) || MEM32(window + 4) != manager) return 0;
    int64_t w = (int64_t)(int32_t)MEM32(window + 0x2C) - (int32_t)MEM32(window + 0x24);
    int64_t h = (int64_t)(int32_t)MEM32(window + 0x30) - (int32_t)MEM32(window + 0x28);
    if (w <= 0 || h <= 0 || w > 4096 || h > 4096) return 0;
    int sw, sh;
    s2_game_resolution(&sw, &sh);
    *width = (int)w + 16;
    *height = (int)h + 16;
    return *width * ui_applied_factor > sw || *height * ui_applied_factor > sh;
}

/* Fitting modals retain their measured edges through later UI scale changes.
 * Stack-local saves restore outer floors without retaining destroyed windows. */
void sub_A0972F48_lifted(void);
void sub_A0972F48(void)
{
    uint32_t window = MEM32(g_esp + 4);
    uint32_t previous_window = touch_modal_window;
    int pie = void_vm_readable(window, 4) && MEM32(window) == 0xA0DDA24Cu;
    /* A dialog right after a fitted one fits only by its size: it continues
     * the fit instead (no resize now, and none to a floor in between). */
    /* Story procs stay attached after Close; fit only their RunModal lifetime. */
    int story = !pie && ui_story_window(g_ecx, window);
    /* cTSWinProcSimlessLotValueUI opens Lot Information over the lot.
     * Its rect fits at 1024x460, but the Build HUD covers Close (y=300..340).
     * Use the full-height layout only for this RunModal call (A062DEE1). */
    int lot_value = g_cur_func == 0xA062DE90u;
    int fit = !pie && (ui_fit_linger || story || lot_value || !ui_modal_fits(g_ecx, window));
    int saved_right = ui_modal_floor_right, saved_bottom = ui_modal_floor_bottom;
    int width, height;
    int dialog = fit && void_vm_readable(window, 4) && MEM32(window) == 0xA0DE3704u;
    int measured = fit && (story || dialog) && !ui_fit_linger && !ui_fit_height_depth &&
        ui_measure_modal(g_ecx, window, &width, &height);
    if (measured) {
        if (width > ui_modal_floor_right) ui_modal_floor_right = width;
        if (height > ui_modal_floor_bottom) ui_modal_floor_bottom = height;
    } else if (!fit && !pie) {
        int right = (int)MEM32(window + 0x2C), bottom = (int)MEM32(window + 0x30);
        if (right > ui_modal_floor_right) ui_modal_floor_right = right;
        if (bottom > ui_modal_floor_bottom) ui_modal_floor_bottom = bottom;
    }
    if (pie) {
        install_pie_paint();
        ++ui_pie_depth;
    }
    ++touch_modal_depth;
    touch_modal_window = window;
    touch_publish();
    if (fit) {
        if (measured) void_log("[fit] modal measured %08X %dx%d", window, width, height);
        else void_log("[fit] modal open %08X (depth %u)", window, ui_fit_depth + 1);
        ui_fit(1, !measured);
    }
    unsigned previous_depth = void_begin_modal_messages();
    sub_A0972F48_lifted();
    void_end_modal_messages(previous_depth);
    if (fit) {
        if (measured) {
            ui_modal_floor_right = saved_right;
            ui_modal_floor_bottom = saved_bottom;
        }
        void_log("[fit] modal close %08X (depth %u)", window, ui_fit_depth ? ui_fit_depth - 1 : 0);
        ui_fit(0, !measured);
    } else if (!pie) {
        int old_w, old_h, new_w, new_h;
        s2_game_resolution(&old_w, &old_h);
        ui_modal_floor_right = saved_right;
        ui_modal_floor_bottom = saved_bottom;
        s2_game_resolution(&new_w, &new_h);
        if (new_w != old_w || new_h != old_h) s2_ui_scale_requested(ui_scale);
    }
    if (pie) --ui_pie_depth;
    --touch_modal_depth;
    touch_modal_window = previous_window;
    touch_publish();
}

/* Options replace their nonmodal category directly. Keep the whole options
 * session fitted; category zero closes it. */
void sub_A0648ADF_lifted(void);
void sub_A0648ADF(void)
{
    uint32_t self = g_ecx;
    int open = MEM32(g_esp + 4) != 0;
    if (!ui_option_resize_depth && open) ui_owner_fit(&ui_fit_option, self, 1);
    sub_A0648ADF_lifted();
    if (!ui_option_resize_depth && !open) ui_owner_fit(&ui_fit_option, self, 0);
}

/* Hiding the whole Options window retains its selected category, bypassing
 * category zero; restore that category's fit when the window opens again. */
void sub_A06491B9_lifted(void);
void sub_A06491B9(void)
{
    uint32_t self = g_ecx - 8;
    int show = MEM8(g_esp + 4) != 0;
    if (!ui_option_resize_depth && show && MEM32(self + 0x1C)) ui_owner_fit(&ui_fit_option, self, 1);
    sub_A06491B9_lifted();
    if (!ui_option_resize_depth && !show) ui_owner_fit(&ui_fit_option, self, 0);
}

void sub_A0647521_lifted(void);
void sub_A0647521(void)
{
    uint32_t self = g_ecx;
    sub_A0647521_lifted();
    ui_owner_fit(&ui_fit_option, self, 0);
}

/* The CAS mode object lives only while Create-a-Sim is active. Its fixed
 * full-screen layout needs the same fit as Options and modal dialogs. */
void sub_A06195A1_lifted(void);
void sub_A06195A1(void)
{
    s2_touch_reset_cas_pan();
    ui_owner_fit(&ui_fit_cas, g_ecx, 1);
    sub_A06195A1_lifted();
}

void sub_A061A2F9_lifted(void);
void sub_A061A2F9(void)
{
    uint32_t self = g_ecx;
    sub_A061A2F9_lifted();
    ui_owner_fit(&ui_fit_cas, self, 0);
    s2_touch_reset_cas_pan();
}

static void ui_chooser_background_layout(void)
{
    if (!ui_fit_chooser || ui_chooser_attach_depth ||
        !void_vm_readable(ui_fit_chooser, 0x19C)) return;
    uint32_t parent = MEM32(ui_fit_chooser + 0x198);
    if (!parent || !void_vm_readable(parent, 0xEC) ||
        MEM32(parent + 0x10) != 0xCDA360CEu) return;
    void_regs saved;
    void_regs_save(&saved);
    uint32_t id = 0x0DA36C7Du;
    uint32_t window = void_call_guest_this(0xA09314F0u, parent, 1, &id);
    if (window && void_vm_readable(window, 0x11C) &&
        MEM32(window) == 0xA0E541A8u && MEM32(window + 0x58) == parent) {
        /* Pbuffer paint is local and bounded by its allocation. Paint this
         * background directly on the desktop, then stretch its image below. */
        if (MEM32(window + 0xE8) & 0x20u) {
            uint32_t flags[2] = {0x20u, 0};
            void_call_guest_this(0xA0932C88u, window, 2, flags);
        }
        int width, height; s2_game_resolution(&width, &height);
        uint32_t x = 0u - MEM32(parent + 0x24), y = 0u - MEM32(parent + 0x28);
        uint32_t bounds[4] = {x, y, x + (uint32_t)ceil(width / ui_applied_factor),
                                  y + (uint32_t)ceil(height / ui_applied_factor)};
        int changed = 0;
        for (unsigned n = 0; n < 4; ++n)
            changed |= MEM32(window + 0xC8 + 4 * n) != bounds[n];
        if (changed) void_call_guest_this(0xA0932914u, window, 4, bounds);
    }
    void_regs_load(&saved);
}

/* Only the startup chooser's aerial bitmap. Its stock painter builds a
 * destination with the image's native span (A09376AA..A09376C0). Replacing
 * SetArea alone therefore cannot make it fill the magnified UI desktop.
 * Install through dispatch at the existing chooser attach hook, before paint;
 * every other bitmap retains the original painter and window geometry. */
static void_fn chooser_bitmap_paint_original;
static void ui_chooser_background_paint(void)
{
    uint32_t window = g_ecx;
    uint32_t owner = ui_fit_chooser;
    uint32_t parent = owner && void_vm_readable(owner, 0x19C) ? MEM32(owner + 0x198) : 0;
    uint32_t manager = s2_touch_owner_manager();
    if (!parent || !manager || !void_vm_readable(window, 0x11C) ||
        MEM32(window) != 0xA0E541A8u || MEM32(window + 0x10) != 0x0DA36C7Du ||
        MEM32(window + 0x58) != parent || MEM32(window + 4) != manager ||
        !void_vm_readable(parent, 0xEC) || MEM32(parent + 0x10) != 0xCDA360CEu ||
        !(MEM32(window + 0xE8) & 1u) || !(MEM32(parent + 0xE8) & 1u)) {
        chooser_bitmap_paint_original();
        return;
    }
    uint32_t canvas = MEM32(window + 0x88), image = MEM32(window + 0xFC);
    if (!canvas || !image || !void_vm_readable(canvas, 4) ||
        MEM32(canvas) != 0xA0E4ED70u || !void_vm_readable(image, 4) ||
        !void_vm_readable(MEM32(image), 0x34) || !void_vm_writable(g_esp - 48, 48)) {
        chooser_bitmap_paint_original();
        return;
    }
    void_regs saved;
    void_regs_save(&saved);
    uint32_t scratch = g_esp - 48;
    g_esp = scratch;
    uint32_t source = void_call_guest_this(MEM32(MEM32(image) + 0x30), image, 0, NULL);
    if (!void_vm_readable(source, 16)) {
        void_regs_load(&saved);
        chooser_bitmap_paint_original();
        return;
    }
    int l = (int32_t)MEM32(source), t = (int32_t)MEM32(source + 4);
    int r = (int32_t)MEM32(source + 8), b = (int32_t)MEM32(source + 12);
    int width, height;
    s2_game_resolution(&width, &height);
    int dw = (int)ceil(width / ui_applied_factor), dh = (int)ceil(height / ui_applied_factor);
    if (r <= l || b <= t || dw <= 0 || dh <= 0) {
        void_regs_load(&saved);
        chooser_bitmap_paint_original();
        return;
    }
    /* The stock 1044x788 PNG has a 10-pixel decorative frame around 1024x768. */
    if (r - l == 1044 && b - t == 788) { l += 10; t += 10; r -= 10; b -= 10; }
    int sw = r - l, sh = b - t;
    if ((int64_t)sw * dh > (int64_t)sh * dw) {
        int crop = (int)((int64_t)sh * dw / dh);
        l += (sw - crop) / 2; r = l + crop;
    } else {
        int crop = (int)((int64_t)sw * dh / dw);
        t += (sh - crop) / 2; b = t + crop;
    }
    uint32_t rects[8] = {(uint32_t)l, (uint32_t)t, (uint32_t)r, (uint32_t)b,
                         0, 0, (uint32_t)dw, (uint32_t)dh};
    for (unsigned n = 0; n < 8; ++n) MEM32(scratch + 4 * n) = rects[n];
    uint32_t clip = scratch + 16, white = UINT32_MAX;
    void_call_guest_this(MEM32(MEM32(canvas) + 0x90), canvas, 1, &clip);
    void_call_guest_this(MEM32(MEM32(canvas) + 0x54), canvas, 1, &white);
    uint32_t args[3] = {image, scratch, scratch + 16};
    /* Existing canvas scaled blit A08BBCA0; uses the normal UI scale/backend. */
    void_call_guest_this(MEM32(MEM32(canvas) + 0x9C), canvas, 3, args);
    void_regs_load(&saved);
    g_eax = (g_eax & 0xFFFFFF00u) | 1u;
    g_esp += 4; /* original A0937788: ret, no arguments */
}

/* The startup chooser and loading service are persistent objects: fit their
 * attached windows, then restore gameplay's scale when those windows leave. */
void sub_A0769278_lifted(void);
void sub_A0769278(void)
{
    if (!chooser_bitmap_paint_original) {
        chooser_bitmap_paint_original = void_dispatch_find(0xA09375F7u);
        if (chooser_bitmap_paint_original)
            void_dispatch_add(0xA09375F7u, ui_chooser_background_paint);
    }
    ui_owner_fit(&ui_fit_chooser, g_ecx, 1);
    ++ui_chooser_attach_depth;
    sub_A0769278_lifted();
    --ui_chooser_attach_depth;
    ui_chooser_background_layout();
}

void sub_A0769B01_lifted(void);
void sub_A0769B01(void)
{
    uint32_t self = g_ecx;
    sub_A0769B01_lifted();
    ui_owner_fit(&ui_fit_chooser, self, 0);
}

void sub_A076662A_lifted(void);
void sub_A076662A(void)
{
    uint32_t self = g_ecx;
    sub_A076662A_lifted();
    ui_owner_fit(&ui_fit_chooser, self, 0);
}

void sub_A05C0B82_lifted(void);
void sub_A05C0B82(void)
{
    ui_owner_fit(&ui_fit_loading, g_ecx, 1);
    ui_startup_fit = 0;
    s2_fit_tick();
    sub_A05C0B82_lifted();
}

void sub_A05C0C89_lifted(void);
void sub_A05C0C89(void)
{
    uint32_t self = g_ecx;
    sub_A05C0C89_lifted();
    ui_owner_fit(&ui_fit_loading, self, 0);
}

/* LotIntro draws town, district and lot screens independently of their loaders. */
void sub_A05BE74D_lifted(void);
void sub_A05BE74D(void)
{
    uint32_t self = g_ecx, message = MEM32(g_esp + 8);
    uint32_t event = MEM32(g_esp + 4) && void_vm_readable(message, 4) ? MEM32(message) : 0;
    if (event == 0xA2BF8AD5u) {
        ui_owner_fit(&ui_fit_loading_screen, self, 1);
        s2_fit_tick();
    }
    sub_A05BE74D_lifted();
    if (event == 0xA2BF8AD6u || (event == 0xA2BF8AD5u && !(g_eax & 0xFF)))
        ui_owner_fit(&ui_fit_loading_screen, self, 0);
}


/* One [loading] line per loading screen (its windows open at the same time, as names), when it
 * changes: its frames, and the "idle" ones where the game thread worked under 8 ms, waiting for
 * the next frame (the time the blocking loading animations take, sims2_loading.c). */
void s2_load_present(uint64_t work_ns)
{
    static unsigned mask0, frames, idle;
    static uint64_t t0, idle_ns, last;
    unsigned mask = (ui_fit_loading ? 1 : 0) | (ui_fit_loading_screen ? 2 : 0) | (ui_fit_town_loading ? 4 : 0) |
                    (ui_fit_lot_loading ? 8 : 0);
    uint64_t now = void_monotonic_ns();
    if (mask != mask0) {
        if (mask0 && frames)
            void_log("[loading] %s%s%s%s screen %.1f s: %u frames, %u idle (%.1f s)",
                     mask0 & 1 ? "startup " : "", mask0 & 2 ? "intro " : "", mask0 & 4 ? "town " : "",
                     mask0 & 8 ? "lot " : "", (double)(now - t0) / 1e9, frames, idle, (double)idle_ns / 1e9);
        mask0 = mask; t0 = last = now; idle_ns = 0; frames = idle = 0;
        return;
    }
    if (!mask) return;
    ++frames;
    if (work_ns < 8000000ull) { ++idle; idle_ns += now - last; }
    last = now;
}

/* Loaders can draw during setup, before the next window-message pump. */
void sub_A0C47EFC_lifted(void);
void sub_A0C47EFC(void)
{
    ui_fit_lot_until_scene = 0;
    ui_owner_fit(&ui_fit_town_loading, g_ecx, 1);
    s2_fit_tick();
    sub_A0C47EFC_lifted();
}
static char neighborhood_failure_info[1024];

const char *s2_neighborhood_failure_info(void) { return neighborhood_failure_info; }

/* One loader shape. Base sub_A0C471DA and Castaway sub_00E82C71 both switch on
 * the step (cmp ..., 0x13), copy the neighborhood through the same resource
 * ids 0xF05F6B5A/0xF05F6B60, store the result byte, and advance to step 6.
 * Castaway fields sit four bytes higher (castaway_00E80000.c). info_vt 0 skips
 * the object-vtable check: the Castaway cTSNeighborhoodInfo vtable is not
 * confirmed, so a string is copied only when its own vtable matches. */
struct s2_hood_fail {
    uint32_t step_off, result_off, hood_off, info_off, info_vt, string_vt, readable;
};
static const struct s2_hood_fail hood_fail_base = {
    0x10, 0x28, 0x30, 0x1C, 0xA0DCBD50u, 0xA0D9B470u, 0x34
};
static const struct s2_hood_fail hood_fail_cs = {
    0x14, 0x2C, 0x34, 0x20, 0, 0x012B53A0u, 0x38
};
void void_process_exit(uint32_t code, int run_detach);

static void neighborhood_failure_record(uint32_t self, const struct s2_hood_fail *game)
{
    neighborhood_failure_info[0] = 0;
    uint32_t info = MEM32(self + game->info_off);
    /* cTSNeighborhoodInfo's original getters return its two cGZString8 fields (A0238EC0/A04A6CF0). */
    if (!void_vm_readable(info, 0x94) || (game->info_vt && MEM32(info) != game->info_vt)) return;
    size_t used = 0;
    for (unsigned i = 0; i < 2; ++i) {
        uint32_t text = info + (i ? 120 : 88);
        uint32_t length = MEM32(text + 0x14), capacity = MEM32(text + 0x18);
        uint32_t data = capacity > 15 ? MEM32(text + 4) : text + 4;
        if (MEM32(text) != game->string_vt || !length || length > capacity ||
            length > 500 || !void_vm_readable(data, length)) continue;
        int valid = 1;
        for (uint32_t j = 0; j < length; ++j) if (MEM8(data + j) < 32) valid = 0;
        if (!valid) continue;
        if (used) neighborhood_failure_info[used++] = '\n';
        memcpy(neighborhood_failure_info + used, GPTR(data), length);
        used += length;
        neighborhood_failure_info[used] = 0;
    }
}

static int neighborhood_load_failed(uint32_t self, const struct s2_hood_fail *game)
{
    return void_vm_readable(self, game->readable) && MEM32(self + game->step_off) == 6 &&
        (!MEM8(self + game->result_off) || !MEM32(self + game->hood_off));
}

static void neighborhood_load_exit(uint32_t self, const struct s2_hood_fail *game)
{
    void_log("[loading] neighborhood initialization failed (result %u, neighborhood %08X)",
             (unsigned)MEM8(self + game->result_off), MEM32(self + game->hood_off));
    neighborhood_failure_record(self, game);
    void_log("[loading] neighborhood data: %s", neighborhood_failure_info);
    void_process_exit(68, 0);
}

void sub_A0C471DA_lifted(void);
void sub_A0C471DA(void)
{
    uint32_t self = g_ecx;
    /* A rejected NGBH still reaches step 6; the original failure callback leaves the loading screen open. */
    if (neighborhood_load_failed(self, &hood_fail_base)) neighborhood_load_exit(self, &hood_fail_base);
    else sub_A0C471DA_lifted();
    if (!(g_eax & 0xFF)) ui_owner_fit(&ui_fit_town_loading, self, 0);
}

/* CS posts 8D0D0923 (neighborhood) and 2CFD59EF (lot) from setup.
 * The dispatchers repost only while the step returns true in AL. Keep the
 * picture across pumps independently of the touch context and of each other. */
static _Atomic uint32_t cs_hood_loader, cs_lot_loader;
int s2_cs_loading(void) { return cs_hood_loader || cs_lot_loader; }

static void cs_loader_done(_Atomic uint32_t *owner, uint32_t self)
{
    atomic_compare_exchange_strong(owner, &self, 0);
}

#ifdef VOID_HAS_CASTAWAY
void sub_00E82673_lifted(void);
void sub_00E82673(void) { cs_hood_loader = g_ecx; sub_00E82673_lifted(); }
void sub_00E825B0_lifted(void);
void sub_00E825B0(void) { cs_loader_done(&cs_hood_loader, g_ecx); sub_00E825B0_lifted(); }

void sub_00E83F41_lifted(void);
void sub_00E83F41(void) { cs_lot_loader = g_ecx; sub_00E83F41_lifted(); }
void sub_00E83D44_lifted(void);
void sub_00E83D44(void) { cs_loader_done(&cs_lot_loader, g_ecx); sub_00E83D44_lifted(); }
void sub_00E84097_lifted(void);
void sub_00E84097(void)
{
    uint32_t self = g_ecx;
    sub_00E84097_lifted();
    if (!(g_eax & 0xFF)) cs_loader_done(&cs_lot_loader, self);
}
#endif

void sub_00E82C71_lifted(void);
void sub_00E82C71(void)
{
    uint32_t self = g_ecx;
    /* Castaway's step 6 ignores the result byte (+0x2C): it calls the hood's
     * vtable +0x48 and branches on the flags at +0x1C. Result 0 with a hood
     * is a normal location load (0.5-dev exited 68 there: "file damaged" on
     * story travel). Only a null hood is fatal, as in the original case 6. */
    if (void_vm_readable(self, hood_fail_cs.readable) && MEM32(self + hood_fail_cs.step_off) == 6 &&
        !MEM32(self + hood_fail_cs.hood_off)) {
        cs_loader_done(&cs_hood_loader, self);
        neighborhood_load_exit(self, &hood_fail_cs);
    } else {
        static int logged;
        if (logged < 8 && void_vm_readable(self, hood_fail_cs.readable) &&
            MEM32(self + hood_fail_cs.step_off) == 6 && !MEM8(self + hood_fail_cs.result_off)) {
            ++logged;
            void_log("[loading] castaway step 6 result 0, neighborhood %08X: original continues",
                     MEM32(self + hood_fail_cs.hood_off));
        }
        sub_00E82C71_lifted();
        if (!(g_eax & 0xFF)) cs_loader_done(&cs_hood_loader, self);
    }
}
void sub_A0C46C58_lifted(void);
void sub_A0C46C58(void)
{
    uint32_t self = g_ecx;
    sub_A0C46C58_lifted();
    ui_owner_fit(&ui_fit_town_loading, self, 0);
}
void sub_A0C44B8C_lifted(void);
void sub_A0C44B8C(void)
{
    /* The last loading frame can still draw after the loader controller closes. */
    ui_fit_lot_until_scene = g_ecx;
    ui_owner_fit(&ui_fit_lot_loading, g_ecx, 1);
    s2_fit_tick();
    sub_A0C44B8C_lifted();
}
void sub_A0C42D84_lifted(void);
void sub_A0C42D84(void)
{
    uint32_t self = g_ecx;
    sub_A0C42D84_lifted();
    if (!(g_eax & 0xFF)) {
        /* State 35 means the load finished and the scene is about to attach. */
        if (ui_fit_lot_until_scene == self &&
            (!void_vm_readable(self + 20, 4) || MEM32(self + 20) != 35)) ui_fit_lot_until_scene = 0;
        ui_owner_fit(&ui_fit_lot_loading, self, 0);
    }
}
void sub_A0C42483_lifted(void);
void sub_A0C42483(void)
{
    uint32_t self = g_ecx;
    sub_A0C42483_lifted();
    ui_owner_fit(&ui_fit_lot_loading, self, 0);
}

void s2_card_preview_cancel(uint32_t owner);
int s2_preview_card_visible(uint32_t owner) { return ui_fit_lot_info == owner; }

/* Lot Info stays attached while hidden. Fit only its visible family/lot
 * card; refreshing it temporarily hides and shows the same card. */
void sub_A07B7B27_lifted(void);
void sub_A07B7B27(void)
{
    uint32_t self = g_ecx - 0xC;
    uint32_t mode = MEM32(g_esp + 12);
    int was_open = ui_fit_lot_info != 0;
    if (!ui_lot_info_refresh_depth) ui_owner_fit(&ui_fit_lot_info, self, 1);
    /* Fit while the card is hidden, before Show builds its portraits and layout. */
    if (!ui_lot_info_refresh_depth && !was_open) s2_fit_tick();
    sub_A07B7B27_lifted();
    if (!ui_lot_info_refresh_depth && !was_open && (mode == 0 || mode == 3) && !(g_eax & 0xFF))
        ui_owner_fit(&ui_fit_lot_info, self, 0);
}

void sub_A07B6484_lifted(void);
void sub_A07B6484(void)
{
    uint32_t self = g_ecx - 0xC;
    s2_card_preview_cancel(self);
    sub_A07B6484_lifted();
    if (!ui_lot_info_refresh_depth) ui_owner_fit(&ui_fit_lot_info, self, 0);
}

void sub_A07B6F59_lifted(void);
void sub_A07B6F59(void)
{
    ++ui_lot_info_refresh_depth;
    sub_A07B6F59_lifted();
    --ui_lot_info_refresh_depth;
}

void sub_A07B2A6F_lifted(void);
void sub_A07B2A6F(void)
{
    uint32_t self = g_ecx;
    s2_card_preview_cancel(self);
    sub_A07B2A6F_lifted();
    ui_owner_fit(&ui_fit_lot_info, self, 0);
}

/* Show can run before the queued WM_SIZE updates its parent. Reuse the
 * card's native refresh after that resize so it centers in the fitted area. */
void s2_ui_resized(void)
{
#ifdef VOID_HAS_CASTAWAY
    if (s2_is_castaway()) return;
#endif
    if (ui_fit_lot_info && !ui_lot_info_refresh_depth)
        void_call_guest_this(0xA07B6F59u, ui_fit_lot_info + 0xC, 0, NULL);
}

/* WM_SIZE temporarily selects category zero, then restores the category.
 * Retain its fit across that rebuild, or each resize queues another resize. */
void sub_A064785E_lifted(void);
void sub_A064785E(void)
{
    ++ui_option_resize_depth;
    sub_A064785E_lifted();
    --ui_option_resize_depth;
}

static char *read_text(const char *path, size_t *size)
{
    return s2_xml_read(path,size);
}

static const char *xml_property_value(const char *text,const char *name)
{ return s2_policy_xml_property(text,name); }

/* <AnyUint32 key="NAME" type="...">VALUE</AnyUint32>: VALUE, or -1. */
static int xml_value(const char *text, const char *name)
{
    const char *value = xml_property_value(text, name);
    return value ? atoi(value) : -1;
}

/* Set (or add) one AnyUint32 / AnyString property in the file's text. */
static char *xml_set(char *text, const char *element, const char *name, const char *type, const char *value)
{
    char needle[96], line[256];
    snprintf(needle, sizeof needle, "key=\"%s\"", name);
    snprintf(line, sizeof line, "<%s key=\"%s\" type=\"%s\">%s</%s>", element, name, type, value, element);
    char *at = strstr(text, needle);
    size_t n = strlen(text);
    if (at) {
        char *start = at;
        while (start > text && *start != '<') --start;
        char *end = strstr(at, "</");
        end = end ? strchr(end, '>') : NULL;
        if (!end) return text;
        ++end;
        size_t head = (size_t)(start - text), tail = n - (size_t)(end - text);
        char *out = (char *)malloc(head + strlen(line) + tail + 1);
        if (!out) return text;
        memcpy(out, text, head);
        memcpy(out + head, line, strlen(line));
        memcpy(out + head + strlen(line), end, tail + 1);
        free(text);
        return out;
    }
    char *close = strstr(text, "</cGZPropertySetString>");
    if (!close) return text;
    size_t head = (size_t)(close - text);
    char *out = (char *)malloc(n + strlen(line) + 8);
    if (!out) return text;
    memcpy(out, text, head);
    size_t k = head;
    k += (size_t)sprintf(out + k, "  %s\n", line);
    memcpy(out + k, close, n - head + 1);
    free(text);
    return out;
}

static void minimal_backup_path(char *out, size_t size)
{
    snprintf(out, size, "%.*s/port-graphics-before-minimal.txt",
             (int)(strrchr(props_path, '/') ? strrchr(props_path, '/') - props_path : 0), props_path);
}

void s2_settings_init(const char *data_dir, int screen_w, int screen_h)
{
    read_display_rates();
    s2_policy_option_overrides();
    if (screen_w > 0 && screen_h > 0) {
        phys_w = screen_w > screen_h ? screen_w : screen_h;    /* the game runs in landscape */
        phys_h = screen_w > screen_h ? screen_h : screen_w;
    }
    snprintf(props_path, sizeof props_path, "%s/Documents/%s/%s/Config/userProps.xml", data_dir,
             s2_is_castaway() ? "Electronic Arts" : "EA Games", s2_profile_game_name());
    s2_setting_observe(changed);s2_preview_hooks_init();
    s2_policy_fps_profile(props_path);
    s2_setting_migrate_profile(props_path);
    s2_graphics_preset_init(props_path);
    size_t size = 0;
    char *text = read_text(props_path, &size);
    const char *disabled_content = xml_property_value(text, "disableCustomObjects");
    const char *allowed_content = xml_property_value(text, "allowCustomContent");
    s2_extender_custom_content(disabled_content && !strncmp(disabled_content, "false<", 6) &&
                              (!allowed_content || !strncmp(allowed_content, "true<", 5)));
    if (text) {
        int v;
        if ((v = xml_value(text, "s2UIScale")) > 0) ui_scale = v;
        if ((v = xml_value(text, "s2FrameRateLimit")) >= 0) fps_limit = v;
        if ((v = xml_value(text, "s2RenderScale")) > 0) render_scale = v;
        if ((v = xml_value(text, "s2RenderMSAA")) >= 0) render_msaa = v == 2 || v == 4 ? v : 0;
    }
    /* The game can exit before userProps.xml is flushed. The stock values' saved copy
     * also marks the preset as enabled, and stays intact when it is reapplied. */
    char backup[1300];
    struct stat snapshot;
    minimal_backup_path(backup, sizeof backup);
    minimal_resume = !stat(backup, &snapshot) && snapshot.st_size > 0;
    /* The shared request can also come from an edit in another edition. */
    minimal_startup = s2_graphics_preset_pending() && s2_graphics_preset_desired() && !minimal_resume;
    if(s2_graphics_preset_pending()&&!s2_graphics_preset_desired()){
        minimal_requested=0;minimal_resume=0;
    }
    void_log("[settings] minimal graphics preset %s",
             minimal_startup ? "requested" : minimal_resume ? "saved" : "off");
    ui_scale = s2_policy_ui_scale(clamp(ui_scale, 100, 300));
    fps_limit = s2_policy_requested("s2FrameRateLimit",fps_limit);
    render_scale = s2_policy_requested("s2RenderScale",render_scale);render_msaa=s2_policy_msaa();
    const char *adaptive = getenv("PORT_OPTION_ADAPTIVE_UI");
    adaptive_ui = adaptive && !strcmp(adaptive, "1");
    void_log("[settings] adaptive UI %s", adaptive_ui ? "on" : "off");
    s2_loading_animations();
    /* The user's values go back to the file; S2_* overrides last one run. */
    int saved_ui = ui_scale, saved_fps = fps_limit, saved_render = render_scale;
    const char *resolution=getenv("PORT_OPTION_SCREEN_RESOLUTION");
    int percent=resolution?atoi(resolution):0;
    const char *aa = getenv("PORT_OPTION_RENDER_AA");
    ui_filter = s2_policy_ui_filter();
    render_aa = aa && !strcmp(aa, "1");
    const char *upscaler=getenv("PORT_OPTION_RENDER_UPSCALER");
    /* "3" was FSR 3.1 (removed: too slow on phones); a profile that chose it keeps an upscaler, FSR 1 */
    render_upscaler=upscaler && (!strcmp(upscaler,"1") || !strcmp(upscaler,"3"))?1:0;
    void_log("[settings] launcher resolution %d%%, interface filter %d, FXAA %d, render upscaler %d",percent,ui_filter,render_aa,render_upscaler);
    const char *ui_override = getenv("S2_UI_SCALE"), *fps_override = getenv("S2_FPS_LIMIT"),
               *render_override = getenv("S2_RENDER_SCALE");
    double extender_reference = s2_extender_ui_reference();
    if (extender_reference > 0 && !getenv("PORT_CONTROL_UI_SCALE"))
        ui_scale = clamp((int)(phys_h * 100.0 / extender_reference + 0.5), 100, 300);
    if (ui_override) ui_scale = clamp(atoi(ui_override), 100, 300);
    if (fps_override) {
        int fps = atoi(fps_override);
        fps_limit = fps ? clamp(fps, 5, 240) : 0;
    }
    if (render_override) render_scale = clamp(atoi(render_override), 25, 200);
    ui_scale_choice = ui_scale;
    /* Start with the fitted UI; later owner-thread ticks only update its transform. */
    ui_startup_fit = 1;
    ui_applied_factor = s2_is_castaway() ? 1.0 : ui_desired_factor();
    ui_layout_pending = 1;
    int gw, gh;
    s2_game_resolution(&gw, &gh);
    void_input_set_screen_size(gw, gh);
    if (text) {
        /* The options panel shows what the file holds, and the game opens
         * with its active display mode: write ours in before it reads them. */
        char mode[48];
        snprintf(mode, sizeof mode, "%dx%dx32x60", gw, gh);
        char ui[16],fps[16],render[16];
        snprintf(ui,sizeof ui,"%d",saved_ui);snprintf(fps,sizeof fps,"%d",saved_fps);snprintf(render,sizeof render,"%d",saved_render);
        const s2_xml_change changes[]={
            {"s2UIScale","AnyUint32","0xeb61e4f7",ui},
            {"s2FrameRateLimit","AnyUint32","0xeb61e4f7",fps},
            {"s2RenderScale","AnyUint32","0xeb61e4f7",render},
            {"activeDeviceDisplayMode","AnyString","0x0b8bea18",mode}};
        if(!s2_xml_update(props_path,changes,sizeof changes/sizeof *changes))void_log("[settings] preserving startup XML update failed");
        free(text);
    }
    void_log("[settings] screen %dx%d, UI scale %d%% -> game %dx%d, frame rate limit %d, render scale %d%% (render %dx%d, effective UI %.1f%%)",
        phys_w, phys_h, ui_scale, gw, gh, fps_limit, render_scale,
        phys_w * render_scale / 100, phys_h * render_scale / 100,
        (double)phys_w * render_scale / gw);
}

/* Port choices must survive Android process death, not only the game's normal Quit. */
static int persist_graphics_setting(const char *key, int setting)
{
    char value[16];snprintf(value,sizeof value,"%d",setting);
    const s2_xml_change change={key,"AnyUint32","0xeb61e4f7",value};
    return s2_xml_update(props_path,&change,1);
}


static void changed(const char *key, uint32_t value)
{
    int persist_value = -1;
    /* A value forced for this run (S2_*) stays, whatever the game loads. */
    if ((!strcmp(key, "s2FrameRateLimit") && getenv("S2_FPS_LIMIT")) ||
        (!strcmp(key, "s2RenderScale") && getenv("S2_RENDER_SCALE")) || (!strcmp(key, "s2UIScale") && getenv("S2_UI_SCALE")))
        return;
    if (!strcmp(key, "s2FrameRateLimit")) {
        fps_limit = value ? clamp((int)value, 5, 240) : 0;
        void_log("[settings] frame rate limit %d", fps_limit);
        persist_value = fps_limit;
    } else if (!strcmp(key, "s2RenderScale")) {
        int v = clamp((int)value, 25, 200);
        persist_value = v;
        if (v != render_scale) {
            render_scale = v;
            s2_touch_reset_cas_pan();
            s2_ui_scale_requested(ui_scale);
            void_log("[settings] render scale %d%% requested render=%dx%d display=%dx%d", render_scale,
                (phys_w * render_scale + 50) / 100, (phys_h * render_scale + 50) / 100, phys_w, phys_h);
        }
    } else if (!strcmp(key, "s2RenderMSAA")) {
        render_msaa = value == 2 || value == 4 ? (int)value : 0;
        void_log("[settings] scene MSAA %dx", (int)render_msaa);
        persist_value = render_msaa;
    } else if (!strcmp(key, "s2MinimalGraphics")) {
        int v = value ? 1 : 0;
        minimal_requested = v;minimal_user_pending=1;minimal_retry=0;
    } else if (!strcmp(key, "s2UIScale")) {
        int v = clamp((int)value, 100, 300);
        if (v != ui_scale_choice) {
            ui_scale_choice = v;
            if (v != ui_scale) {
                ui_scale = v;
                s2_touch_reset_cas_pan();
                s2_ui_scale_requested(v);
            }
        }
    }
    if (persist_value >= 0 && graphics_panel && void_vm_readable(graphics_panel, 4) &&
        MEM32(graphics_panel) == graphics_panel_table && !persist_graphics_setting(key, persist_value))
        void_log("[settings] could not persist %s=%d", key, persist_value);
}

static int persist_ui_scale(int scale)
{
    return persist_graphics_setting("s2UIScale",scale);
}

/* Owner-thread gesture command. The original live property is verified before disk persistence. */
int s2_ui_scale_apply(int scale)
{
    static unsigned diagnostics;
    unsigned log = diagnostics++ < 16;
    const char *stage = "bounds";
    uint32_t slot = 0, set = 0, table = 0, setter = 0, getter = 0, readback = 0, any_table = 0, value = 0;
    int applied = 0, persisted = -1, cs = 0;
    uint32_t constructor = 0xA01CBAF3u, release = 0xA01CBD79u, uint32_type = 0xA0D9F534u;
#ifdef VOID_HAS_CASTAWAY
    cs = s2_is_castaway();
    if (cs) {
        const graphics_binding *binding = graphics_bindings();
        constructor = binding->user_props; release = binding->release_props; uint32_type = binding->any_uint32;
    }
#endif
    if (scale < 100 || scale > 300 || getenv("S2_UI_SCALE") || s2_setting_batch_open()) goto done;
    stage = "allocation";
    slot = void_galloc(72);
    if (!slot) goto done;
    uint32_t key = slot + 4, chars = slot + 28, any = slot + 60;
    memset(GPTR(slot), 0, 72);
    void_call_guest_this(constructor, slot, 0, NULL);
    stage = "service";
    set = MEM32(slot);
    if (!set || !void_vm_readable(set, 4)) goto cleanup;
    table = MEM32(set);
    stage = "table";
    if (!table || !void_vm_readable(table, 0x24)) goto cleanup;
    setter = MEM32(table + 0xC);
    getter = MEM32(table + (cs ? 0x24 : 0x20));
    stage = "methods";
    if ((setter == 0xA01BF515u && getter == 0xA01BF670u) ||
        (table == 0xA0E98C60u && setter == 0xA0C299E2u && getter == 0xA01BF670u) ||
        (cs && (setter == 0x00E4FFE3u || (table == 0x01267928u && setter == 0x00E6FF8Eu)) && getter == 0x00E4FBBDu)) {
        memcpy(GPTR(chars), "s2UIScale", 10);
        MEM32(key) = chars;
        if (cs) { MEM32(key + 4) = chars + 9; MEM32(key + 8) = chars + 32; }
        else { MEM32(key + 16) = 9; MEM32(key + 20) = 31; }
        MEM32(any) = uint32_type;
        MEM32(any + 4) = (uint32_t)scale;
        uint32_t args[2] = { key, any };
        s2_setting_command_begin();
        void_call_guest_this(setter, set, 2, args);
        s2_setting_command_end();
        readback = void_call_guest_this(getter, set, 1, &key);
        stage = "readback";
        if (readback && void_vm_readable(readback, 8)) {
            any_table = MEM32(readback);
            value = MEM32(readback + 4);
            stage = any_table != uint32_type ? "valueType" : value != (uint32_t)scale ? "value" : "live";
            applied = any_table == uint32_type && value == (uint32_t)scale && s2_ui_scale() == scale;
        }
    }
cleanup:
    if (set) void_call_guest_this(release, slot, 0, NULL);
    void_gfree(slot);
    if (applied) {
        stage = "done";
        persisted = persist_ui_scale(scale);
        void_log("[native-ui] scale=%d persisted=%d", scale, persisted);
    }
done:
    if (log) void_log("[native-ui-scale] stage=%s request=%d current=%d set=%08X table=%08X setter=%08X getter=%08X read=%08X any=%08X value=%u applied=%d persisted=%d",
        stage, scale, s2_ui_scale(), set, table, setter, getter, readback, any_table, value, applied, persisted);
    return applied;
}

/* cGZPropertySetString::SetProperty (__thiscall, std::string const &key,
 * cIGZAny const &value, `retn 8`): the property set behind userProps.xml
 * and many others; keys of the port start with "s2". */
void sub_A01BF515_lifted(void);
void sub_A01BF515(void)
{
    s2_setting_property(sub_A01BF515_lifted,1,graphics_base.any_uint32);
}

#ifdef VOID_HAS_CASTAWAY
/* Stories' std::string is three pointers, with no small-string variant. */
void sub_00E4FFE3_lifted(void);
void sub_00E4FFE3(void)
{
    s2_setting_property(sub_00E4FFE3_lifted,0,graphics_cs.any_uint32);
}
#endif

/* The Graphics/Performance Options controller refreshes its own controls
 * (slot 3 of its second interface, 0xA064CB41) without the base class's
 * refresh of the panel's property bindings (0xA0648AAB), which the other
 * option panels run: the port's radio groups showed no selection. */

/* The game copies only the properties it knows from userProps.xml into the
 * live set, so the port's are written into it (through its own SetProperty)
 * before the bindings read them: the panel shows the values in effect. */
static void put_live_settings(void)
{
    const graphics_binding *binding = graphics_bindings();
    static const char *const names[5] = { "s2UIScale", "s2FrameRateLimit", "s2RenderScale", "s2MinimalGraphics", "s2RenderMSAA" };
    uint32_t values[5] = { (uint32_t)ui_scale_choice, (uint32_t)fps_limit, (uint32_t)render_scale, (uint32_t)minimal_graphics, (uint32_t)render_msaa };
    uint32_t slot = void_galloc(4 + 24 + 32 + 8);
    if (!slot) return;
    uint32_t key = slot + 4, chars = slot + 28, any = slot + 60;
    MEM32(slot) = 0;
    void_call_guest_this(binding->user_props, slot, 0, NULL); /* the user property set (cTSUserProps) */
    uint32_t set = MEM32(slot);
    for (int i = 0; set && i < 5; ++i) {
        uint32_t length = (uint32_t)strlen(names[i]);
        memset(GPTR(key), 0, 24);
        memset(GPTR(chars), 0, 32);
        memcpy(GPTR(chars), names[i], length);
        MEM32(key) = chars;                                    /* std::string, heap form */
        if (s2_is_castaway()) {
            MEM32(key + 4) = chars + length;
            MEM32(key + 8) = chars + 32;
        } else {
            MEM32(key + 16) = length;
            MEM32(key + 20) = 31;
        }
        MEM32(any) = binding->any_uint32;
        MEM32(any + 4) = values[i];
        uint32_t args[2] = { key, any };
        void_call_guest_this(MEM32(MEM32(set) + 12), set, 2, args);
    }
    if (set) void_call_guest_this(binding->release_props, slot, 0, NULL);
    void_gfree(slot);
}

/* Minimal Graphics sets the game's own options (Graphics Rules) to their lowest through its option
 * manager, as the panel's buttons do (0xA064D4AD: SetOption(name, value) at vt+52, then 0xA064C42A).
 * Texture Detail Low loads every texture two mip levels down (imageDataSizeReductionOnLoad 2): with
 * the neighbouring lots, the town's people and a smaller skirt left out of lots it saves the most
 * memory; textures and those parts change at the next lot or town load. Off restores the values in
 * effect when it was set (kept beside userProps.xml, so they survive restarts). */
static int apply_minimal_graphics(int on, int resume)
{
    if(minimal_user_pending){
        int result=s2_graphics_preset_user_try(on,NULL,NULL);
        if(result<0)return 0;
        minimal_user_pending=0;
        minimal_startup=minimal_resume=0;
        if(!result)void_log("[settings] original minimal edit rejected");
    }else if(!s2_graphics_preset_apply(on,resume,NULL,NULL))return 0;
    minimal_graphics=s2_graphics_preset_active();
    void_regs saved;void_regs_save(&saved);
    if((ui_fit_option||s2_is_castaway())&&graphics_panel&&void_vm_readable(graphics_panel,4)&&MEM32(graphics_panel)==graphics_panel_table)
        void_call_guest_this(s2_is_castaway()?0x0050AF70u:0xA064CB41u,graphics_panel,0,NULL);
    void_regs_load(&saved);
    return 1;
}

void sub_A064CB41_lifted(void);
void sub_A064CB41(void)
{
    uint32_t self = g_ecx;
    graphics_panel = self;
    graphics_panel_table = MEM32(self);
    sub_A064CB41_lifted();
    uint32_t eax = g_eax;
    put_live_settings();
    void_call_guest_this(0xA0648AABu, self, 0, NULL);
    g_eax = eax;
}

static int options_caption(uint32_t window, const char *caption)
{
    /* Standalone Legacy ABI probes omit the edition header. */
#ifdef SIMS2_EDITION_H
    int cs = s2_is_castaway();
#else
    int cs = 0;
#endif
    if (!window || !void_vm_readable(window, 0xEC)) return 0;
    uint32_t table = MEM32(window), method;
    if (table == (cs ? 0x011CC088u : 0xA0E54498u)) method = cs ? 0x006D4324u : 0xA0939083u;
    else if (table == (cs ? 0x011CB600u : 0xA0E53EECu)) method = cs ? 0x00525E66u : 0xA0628F0Eu;
    else return 0;
    if (!void_vm_readable(table, 0x16C) || MEM32(table + 0x168) != method) return 0;
    size_t length = strlen(caption);
    if (length > 159) return 0;
    uint32_t text = void_galloc(28 + (uint32_t)length + 1);
    if (!text) return 0;
    memset(GPTR(text), 0, 28);
    MEM32(text) = cs ? 0x012B53A0u : 0xA0D9B470u; /* original cGZString */
    MEM32(text + 4) = text + 28;
    if (cs) {
        MEM32(text + 8) = text + 28 + (uint32_t)length;
        MEM32(text + 12) = text + 28 + (uint32_t)length + 1;
    } else {
        MEM32(text + 20) = (uint32_t)length;
        MEM32(text + 24) = length > 15 ? (uint32_t)length : 16;
    }
    memcpy(GPTR(text + 28), caption, length + 1);
    void_call_guest_this(method, window, 1, &text);
    void_gfree(text);
    return 1;
}

static void options_display_rates(uint32_t group)
{
#ifdef SIMS2_EDITION_H
    int cs = s2_is_castaway();
#else
    int cs = 0;
#endif
    uint32_t gen_table = cs ? 0x011CC088u : 0xA0E54498u;
    uint32_t button_table = cs ? 0x011CB600u : 0xA0E53EECu;
    uint32_t string_table = cs ? 0x012B53A0u : 0xA0D9B470u;
    uint32_t find_window = cs ? 0x006CB7EFu : 0xA09314F0u;
    uint32_t set_flags = cs ? 0x006D2D96u : 0xA093621Du;
    if (!group || !void_vm_readable(group, 0xEC) || MEM32(group) != gen_table ||
        MEM32(group + 0x60) != string_table) return;
    uint32_t string = group + 0x64, length, chars;
    if (cs) {
        chars = MEM32(string);
        if (MEM32(string + 4) < chars) return;
        length = MEM32(string + 4) - chars;
    } else {
        length = MEM32(string + 16);
        chars = MEM32(string + 20) > 15 ? MEM32(string) : string;
    }
    const char prefix[] = "radio:s2FrameRateLimit:int:";
    if (length < sizeof prefix - 1 || length > 159 || !void_vm_readable(chars, length + 1) ||
        MEM8(chars + length) || memcmp(GPTR(chars), prefix, sizeof prefix - 1)) return;
    uint32_t buttons[10];
    for (uint32_t id = 1; id <= 10; ++id) {
        buttons[id - 1] = void_call_guest_this(find_window, group, 1, &id);
        if (!buttons[id - 1] || !void_vm_readable(buttons[id - 1], 0xEC) || MEM32(buttons[id - 1]) != button_table ||
            MEM32(button_table + 0x14C) != set_flags) return;
    }
    char caption[160];
    size_t used = (size_t)snprintf(caption, sizeof caption, "%s", prefix);
    for (int i = 0; i < display_rate_count; ++i)
        used += (size_t)snprintf(caption + used, sizeof caption - used, "%s%d", i ? ":" : "", display_rates[i]);
    if (!options_caption(group, caption)) return;
    for (int i = 0; i < display_rate_count; ++i) {
        if (!display_rates[i]) continue;       /* original STR# localization supplies the Off label */
        char label[16];
        snprintf(label, sizeof label, "%d", display_rates[i]);
        if (!options_caption(buttons[i], label)) void_log("[settings] cannot label FPS button %d", i);
    }
    for (int i = 0; i < 10; ++i) {
        uint32_t flags[2] = { 1, i < display_rate_count };
        void_call_guest_this(set_flags, buttons[i], 2, flags);
    }
    void_log("[settings] FPS options %s", caption);
}

void sub_A0649404_lifted(void);
void sub_A0649404(void)
{
    void_regs saved;
    void_regs_save(&saved);
    options_display_rates(MEM32(g_esp + 4));
    void_regs_load(&saved);
    sub_A0649404_lifted();
}

#ifdef VOID_HAS_CASTAWAY
void sub_0050AF70_lifted(void);
void sub_0050AF70(void)
{
    uint32_t self = g_ecx;
    graphics_panel = self;
    graphics_panel_table = MEM32(self);
    sub_0050AF70_lifted();
    void_regs saved;
    void_regs_save(&saved);
    put_live_settings();
    void_call_guest_this(graphics_bindings()->refresh_bindings, self, 0, NULL);
    void_regs_load(&saved);
}

/* Radio binding enters the protected 501017 body directly from 11A8FA0,
 * rather than through the base controller's 500FE0 thunk. The CPS runner
 * calls this before its unchanged first block; no guest RET is consumed. */
void s2_cs_options_bind(void)
{
    void_regs saved;
    void_regs_save(&saved);
    options_display_rates(MEM32(g_esp + 4));
    void_regs_load(&saved);
}

void sub_0050AC19_lifted(void);
void sub_0050AC19(void)
{
    if (graphics_panel == g_ecx + 8) graphics_panel = graphics_panel_table = 0;
    sub_0050AC19_lifted();
}
#endif

/* The game keeps two sets of interface layouts: 800x600 (group 0x08000600, 60 screens such as the CAS
 * steps) and the regular one for 1024x768 and up (0xA99D8A11). At its first interface load it reads its
 * view size once (0xA0B429B0) and below 1024x768 caches 800x600 at 0xA10FB340/44: the 800x600 group
 * wins wherever it exists. The port's view is the screen divided by the interface scale, so at large
 * scales the compact set is in use, and interface mods made for the regular set (the usual case) do
 * not apply there. 0: not decided yet, 1: compact set, 2: regular set. */
int s2_ui_layout_set(void)
{
    if (!void_vm_readable(0xA10FB340u, 8)) return 0;
    uint32_t width = MEM32(0xA10FB340u), height = MEM32(0xA10FB344u);
    if (!width || !height) return 0;
    return width == 800 && height == 600 ? 1 : 2;
}

void sub_A0B429B0_lifted(void);
void sub_A0B429B0(void)
{
    sub_A0B429B0_lifted();
    const char *regular = getenv("PORT_OPTION_REGULAR_UI_LAYOUTS");
    if (regular && !strcmp(regular, "1") && s2_ui_layout_set() == 1) {
        MEM32(0xA10FB340u) = 1024;
        MEM32(0xA10FB344u) = 768;
    }
}
