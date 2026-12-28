#ifndef S2_UI_PANELS_H
#define S2_UI_PANELS_H
/* Panels as wide as their contents (catalogue, bins) take the free width, root width minus their own left edge, only
 * when the game lays them out. The adaptive interface may narrow the root after that: closing the options brings the
 * catalogue back while the root is still the wide one. The panel then keeps the wide layout and its right end, with the
 * arrow and the "larger" button, is off the screen. The hook on the free-width method knows every such panel; one that
 * still stands where it was laid out and now ends past the root gets its own original layout again. */
typedef struct {
    uint32_t width;   /* the free-width method (LS 576BD1, PS 596D80, CS 5A2CA4) */
    uint16_t slot;    /* its place in the panel's table; the panel's layout is slot +C of the interface at panel+8 */
    uint16_t window;  /* the panel's window */
    uint16_t resize;  /* kAllowHorizontalResizing, bit 0 */
} s2_panel_sites;
static struct { uint32_t panel, left, tried; } s2_panel_seen[16];
static unsigned s2_panel_next;
static uint32_t s2_panel_busy;

static uint32_t s2_panel_window(const s2_panel_sites *b, uint32_t panel)
{
    uint32_t vt = panel && void_vm_readable(panel, b->window + 4u) && void_vm_readable(panel, b->resize + 1u) ? MEM32(panel) : 0;
    if (!vt || !void_vm_readable(vt + b->slot, 4) || MEM32(vt + b->slot) != b->width) return 0;
    uint32_t window = MEM32(panel + b->window);
    return window && void_vm_readable(window, 0x5C) ? window : 0;
}

/* The game asks a panel for its free width: it lays the panel out now. */
static void s2_panel_note(const s2_panel_sites *b, uint32_t panel)
{
    uint32_t window = s2_panel_window(b, panel);
    if (!window) return;
    unsigned i = 0;
    while (i < 16u && s2_panel_seen[i].panel != panel) ++i;
    if (i == 16u) for (i = 0; i < 16u && s2_panel_window(b, s2_panel_seen[i].panel); ++i);
    if (i == 16u) i = s2_panel_next++ % 16u;
    if (s2_panel_seen[i].panel != panel || s2_panel_busy != panel) s2_panel_seen[i].tried = 0;
    s2_panel_seen[i].panel = panel;
    s2_panel_seen[i].left = MEM32(window + 0x24);
}

/* Index + 1 of a panel of this root that ends past it, or 0. No guest calls. A panel that slides or is parked somewhere
 * else is left alone, and one that cannot get narrower is asked once for each root width. */
static unsigned s2_panel_over(const s2_panel_sites *b, uint32_t manager, uint32_t root)
{
    if (!manager || !root || !void_vm_readable(root, 0x5C)) return 0;
    for (unsigned i = 0; i < 16u; ++i) {
        uint32_t panel = s2_panel_seen[i].panel, wide = MEM32(root + 0x2C);
        if (!panel || s2_panel_seen[i].tried == wide) continue;
        uint32_t window = s2_panel_window(b, panel), node = window;
        if (!window) { s2_panel_seen[i].panel = 0; continue; }
        if (!(MEM8(panel + b->resize) & 1u) || MEM32(window + 0x24) != s2_panel_seen[i].left ||
            (int32_t)MEM32(window + 0x2C) <= (int32_t)wide) continue;
        for (unsigned n = 0; node != root && n < 32u && node && void_vm_readable(node, 0x5C) && MEM32(node + 4) == manager; ++n)
            node = MEM32(node + 0x58);
        if (node == root) return i + 1u;
    }
    return 0;
}

static void s2_panel_layout(const s2_panel_sites *b, unsigned index, uint32_t root, const char *edition)
{
    uint32_t panel = s2_panel_seen[index - 1u].panel, face = panel + 8u, vt = MEM32(face);
    uint32_t layout = void_vm_readable(vt + 0xC, 4) ? MEM32(vt + 0xC) : 0, window = MEM32(panel + b->window);
    int before = (int32_t)MEM32(window + 0x2C);
    s2_panel_seen[index - 1u].tried = MEM32(root + 0x2C);
    if (!layout || !void_dispatch_find(layout)) return;
    void_regs saved;
    void_regs_save(&saved);
    s2_panel_busy = panel;
    void_call_guest_this(layout, face, 0, NULL);
    s2_panel_busy = 0;
    void_regs_load(&saved);
    window = s2_panel_window(b, panel);
    void_log("[fit] %s panel %08X laid out again: right edge %d -> %d in %ux%u", edition, panel, before,
        window ? (int32_t)MEM32(window + 0x2C) : -1, MEM32(root + 0x2C), MEM32(root + 0x30));
}

/* A flyout of the HUD (wall view, 4000: LS 004BDD15, PS 004CA8AC, CS 004D52BA) also runs through RunModal, but it is a
 * part of a panel that the enlarged layout already placed. A window below a child of the root whose rectangle (root
 * coordinates) lies inside the root is such a panel; one attached to the root or to nothing yet is a dialog, and one
 * that does not fit is no panel. */
static int s2_ui_flyout(uint32_t manager, uint32_t root, uint32_t window)
{
    if (!root || window == root || !void_vm_readable(root, 0x5C) || !void_vm_readable(window, 0x5C)) return 0;
    uint32_t node = window;
    unsigned depth = 0;
    for (; node != root; ++depth) {
        if (depth >= 32 || !node || !void_vm_readable(node, 0x5C) || MEM32(node + 4) != manager) return 0;
        node = MEM32(node + 0x58);
    }
    int l = (int32_t)MEM32(window + 0x24), t = (int32_t)MEM32(window + 0x28), r = (int32_t)MEM32(window + 0x2C), b = (int32_t)MEM32(window + 0x30);
    return depth >= 2 && l >= 0 && t >= 0 && r > l && b > t && r <= (int32_t)MEM32(root + 0x2C) && b <= (int32_t)MEM32(root + 0x30);
}
#endif
