/* The end of a build or buy drag that a second finger, a lost focus or a Cancel button breaks off. Two parts:
 *
 * 1. s2_tool_cancel(): "Cancel" at the right time and without what the Escape key does besides.
 * The tools know the command 8CA297E2: they drop their preview and mark the drag as cancelled. The Escape key is no
 * good way to send it when the button is released right after, as the port does:
 * - Legacy: the key is exactly this command, but it waits in a queue of the tool manager. The mouse events have their own
 *   queue, and the manager's update (A076C6A8) empties that one first. A release of the same frame overtakes the
 *   "Cancel" and builds.
 * - The later games bind the key to another command ("Cancel or Options" in Castaway and Pet Stories, the hotkey help in
 *   Life Stories). Its handler also sends 8CA297E2 to the tool first, but for the wall, floor, wallpaper, foundation,
 *   stairs, roof pattern, water and terrain tools it goes on and opens the "..." drawer or the help. That is right for a
 *   player who presses Escape, not for a second finger.
 * So the port gives the tool its command itself, with the calls of the original senders (Legacy A061CF45, Castaway
 * 0053B682, Pet Stories 0052DA35, Life Stories 00519FB8). It reaches the tool at once. A press that still waits in the
 * manager's queue would begin after its own "Cancel" and build at the release that follows. Such a press is handed out
 * first, with the calls of the manager's own loop.
 *
 * 2. release_hook(), every game: the release of a cancelled drag builds nothing.
 * The floor, foundation, awning and stairs tools ask for the mark at the release and then only start afresh. But the
 * method they share for the release clears the mark just before it asks them, so the drag was built after all. Here the
 * mark is cleared afterwards. The wall tool does not ask; it looks whether the drag had been a good one. Its "Cancel"
 * resets that in three games, but not in Life Stories (004A4C97): there the release does it. */
#include "host.h"
#include "sims2_edition.h"
#include "sims2_settings.h"
#include "tool_cancel.h"
#include "stories_tools.h"
enum { TOOL_CANCEL = 0x8CA297E2u, MESSAGE_BYTES = 0x2C };
enum { REFERENCE = 0x04, RELEASE = 0x08, SET_TYPE = 0x14, /* message */
       CURRENT_TOOL = 0x14,                               /* tool manager */
       TOOL_MESSAGE = 0x28 };                             /* tool: (message, already handled) */
/* The queue of the mouse events, an event is {kind, buttons and modifiers, x, y}. In the later games: first and end
 * position, each {event, block, block end, block list}. In Legacy: a ring of pointers to the events with its size (a
 * power of two), the place of the first one and their number. The manager's own object begins 8 bytes before its
 * interface. */
enum { QUEUE = 0x3C, QUEUE_END = 0x10, BLOCK_END = 0x08, BLOCK_LIST = 0x0C, BLOCK = 0x80,
       RING = 0x40, RING_SIZE = 0x44, RING_FIRST = 0x48, RING_COUNT = 0x4C,
       EVENT = 0x10, PRESS = 4, LEFT = 1, QUEUE_LIMIT = 1024 };
/* manager 0: the port saw the manager start (sims2_touch.c); take 0: Legacy's loop takes an event out in its own code. */
typedef struct { uint32_t table, manager, allocate, construct, take, hand_out; } cancel_binding;
static const cancel_binding cancel_bindings[] = {
    [S2_EDITION_BASE] = { 0xA0DF97A8, 0, 0xA01C03B7, 0xA01C033D, 0, 0xA076C453 },
    [S2_EDITION_CS] = { 0x011BF478, 0x00772EDB, 0x00401281, 0x0040FA72, 0x00609E40, 0x0060A36F },
    [S2_EDITION_PS] = { 0x01148940, 0x00757755, 0x0040F609, 0x0040FA82, 0x005F5938, 0x005F5EFC },
    [S2_EDITION_LS] = { 0x0109968C, 0x007220D2, 0x0040123F, 0x0040F6DD, 0x005C995D, 0x005C9F3E },
};

static const cancel_binding *cancel_ready(void)
{
    const cancel_binding *b = cancel_bindings + s2_edition()->id;
    return (!b->manager || void_dispatch_find(b->manager)) && void_dispatch_find(b->allocate) &&
        void_dispatch_find(b->construct) && (!b->take || void_dispatch_find(b->take)) && void_dispatch_find(b->hand_out) ? b : NULL;
}

/* The method in a slot of the object's table, 0 for anything that is not a live original object. */
static uint32_t method(uint32_t object, uint32_t slot)
{
    uint32_t table = object && void_vm_readable(object, 4) ? MEM32(object) : 0;
    uint32_t entry = table && void_vm_readable(table + slot, 4) ? MEM32(table + slot) : 0;
    return entry && void_dispatch_find(entry) ? entry : 0;
}

static int left_press(uint32_t event) { return MEM32(event) == PRESS && (MEM32(event + 4) & LEFT); }

/* Legacy: a waiting event, 0 after the last one. */
static uint32_t ring_event(uint32_t own, uint32_t n)
{
    if (!void_vm_readable(own, RING_COUNT + 4) || n >= MEM32(own + RING_COUNT)) return 0;
    uint32_t entry = MEM32(own + RING) + ((MEM32(own + RING_FIRST) + n) & (MEM32(own + RING_SIZE) - 1)) * 4;
    uint32_t event = void_vm_readable(entry, 4) ? MEM32(entry) : 0;
    return event && void_vm_readable(event, EVENT) ? event : 0;
}

/* How many waiting events end with the last press of the left button; 0 without one. */
static unsigned waiting_press(const cancel_binding *b, uint32_t own)
{
    uint32_t queue = own + QUEUE;
    if (!b->take) {
        unsigned press = 0;
        for (unsigned n = 0; n < QUEUE_LIMIT; ++n) {
            uint32_t event = ring_event(own, n);
            if (!event) break;
            if (left_press(event)) press = n + 1;
        }
        return press;
    }
    if (!void_vm_readable(queue, 0x20)) return 0;
    uint32_t event = MEM32(queue), block_end = MEM32(queue + BLOCK_END), list = MEM32(queue + BLOCK_LIST);
    uint32_t end = MEM32(queue + QUEUE_END);
    unsigned press = 0;
    for (unsigned n = 1; event != end && n <= QUEUE_LIMIT; ++n) {
        if (!void_vm_readable(event, EVENT)) return 0;
        if (left_press(event)) press = n;
        if ((event += EVENT) != block_end) continue;
        list += 4;
        if (!void_vm_readable(list, 4)) return 0;
        event = MEM32(list);
        block_end = event + BLOCK;
    }
    return press;
}

/* The first waiting event leaves the queue; 0 without one. */
static uint32_t first_event(const cancel_binding *b, uint32_t own)
{
    uint32_t queue = own + QUEUE;
    if (!b->take) return ring_event(own, 0);
    return MEM32(queue) != MEM32(queue + QUEUE_END) ? MEM32(queue) : 0;
}
static void take_event(const cancel_binding *b, uint32_t own)
{
    if (b->take) { void_call_guest_this(b->take, own + QUEUE, 0, NULL); return; }
    uint32_t left = MEM32(own + RING_COUNT) -= 1;               /* A076C19F */
    MEM32(own + RING_FIRST) = left ? MEM32(own + RING_FIRST) + 1 : 0;
}

/* The release that the drag tools share, the one of the stairs (it calls the first one itself and may also remove a
 * stair), and in a tool: the mark, "the mouse was over the ground" and the place there, the slot of the tool's own
 * release; the wall tool's table and its "good drag" where its "Cancel" does not reset that, else 0. */
typedef struct { uint32_t release, stairs, mark, ground, place, slot, wall, good; } release_binding;
static const release_binding release_bindings[] = {
    [S2_EDITION_BASE] = { 0xA078EC49, 0xA069A889, 0x4C, 0x60, 0x54, 0xE4, 0, 0 },
    [S2_EDITION_CS] = { 0x005DBAFA, 0x004B2EA3, 0x3C, 0x50, 0x44, 0xE0, 0, 0 },
    [S2_EDITION_PS] = { 0x005DBD45, 0x004A951E, 0x3C, 0x50, 0x44, 0xDC, 0, 0 },
    [S2_EDITION_LS] = { 0x005AF2B9, 0x0049D112, 0x3C, 0x41, 0x44, 0xDC, 0x01083D28, 0xDC },
};
static const release_binding *release_current;
static void_fn release_original, stairs_original;
/* FTD217/223: the original SetActive(false) never relinquishes mouse capture.
 * Escape/tool shortcuts can put a tool away before its queued Up is delivered.
 * Reuse the original capture-release method, on the owner thread, before the
 * virtual deactivation; no synthetic build release and no timing assumption. */
typedef struct { uint32_t active, ungrab, up_slot; } inactive_binding;
static const inactive_binding inactive_bindings[] = {
    {0xA078DC46, 0xA078DB5C, 0xB0},
    {0x005DC40F, 0x005DC7F0, 0xA8},
    {0x005C9F2C, 0x005CA35E, 0xA8},
    {0x005A3DDC, 0x005A421E, 0xA8},
};
static void_fn active_original;
static const inactive_binding *inactive_current;
static void active_hook(void)
{
    uint32_t tool = g_ecx;
    if (void_vm_readable(g_esp + 4, 4) && !MEM8(g_esp + 4) &&
        void_vm_readable(tool, 0x20)) {
        void_regs saved;
        void_regs_save(&saved);
        if (MEM8(tool + 0x10)) {
            void_call_guest_this(inactive_current->ungrab, tool, 0, NULL);
            void_log("[tool] deactivation released mouse capture");
        }
        MEM32(tool + 0x1C) = 0;
        uint32_t up = method(tool, inactive_current->up_slot);
        if ((up == release_current->release || up == release_current->stairs) &&
            void_vm_readable(tool + release_current->mark, 1)) {
            MEM8(tool + release_current->mark) = 0;
            if (release_current->wall && MEM32(tool) == release_current->wall)
                MEM8(tool + release_current->good) = 0;
        }
        void_regs_load(&saved);
    }
    active_original();
}

/* thiscall, one argument (the place on the screen). */
static int cancelled_release(void)
{
    const release_binding *b = release_current;
    uint32_t tool = g_ecx;
    if (!void_vm_readable(tool, 0x100) || !MEM8(tool + b->mark)) return 0;
    uint32_t own = method(tool, b->slot), place = tool + b->place;
    void_regs saved;
    void_regs_save(&saved);
    if (b->wall && MEM32(tool) == b->wall) MEM8(tool + b->good) = 0;
    if (own && MEM8(tool + b->ground)) void_call_guest_this(own, tool, 1, &place);
    MEM8(tool + b->mark) = 0;
    void_regs_load(&saved);
    g_esp += 8;
    void_log("[tool] a cancelled drag ends, nothing is built: tool=%08X", tool);
    return 1;
}
static void release_hook(void) { if (!cancelled_release()) release_original(); }
static void stairs_hook(void) { if (!cancelled_release()) stairs_original(); }

void s2_tool_release_init(void)
{
    if (release_current) return;
    const release_binding *b = release_bindings + s2_edition()->id;
    release_original = void_dispatch_find(b->release);
    stairs_original = void_dispatch_find(b->stairs);
    if (!release_original || !stairs_original) { void_log("[tool] the tools' release was not found: a cancelled drag can still build"); return; }
    release_current = b;
    void_dispatch_add(b->release, release_hook);
    void_dispatch_add(b->stairs, stairs_hook);
    const inactive_binding *i = inactive_bindings + s2_edition()->id;
    active_original = void_dispatch_find(i->active);
    if (active_original && void_dispatch_find(i->ungrab)) {
        inactive_current = i;
        void_dispatch_add(i->active, active_hook);
    } else void_log("[tool] deactivation capture repair unavailable");
}

static unsigned send_tool_message(const cancel_binding *b, uint32_t tool, uint32_t handler, uint32_t type)
{
    uint32_t bytes = MESSAGE_BYTES, handled = 0;
    uint32_t message = handler ? void_call_guest(b->allocate, 1, &bytes, 0) : 0;
    if (message) {
        uint32_t args[2] = { message, 0 };
        void_call_guest_this(b->construct, message, 0, NULL);
        void_call_guest_this(MEM32(MEM32(message) + REFERENCE), message, 0, NULL);
        void_call_guest_this(MEM32(MEM32(message) + SET_TYPE), message, 1, &type);
        handled = void_call_guest_this(handler, tool, 2, args) & 255u;
        void_call_guest_this(MEM32(MEM32(message) + RELEASE), message, 0, NULL);
    }
    return handled;
}

#ifdef VOID_ANDROID_APP
/* Called on the input owner. No broadcast key, no draining the manager's
 * queue. A tap performs one synchronous PC click on this very tool, so even
 * an empty pick cannot leave a Delete waiting for some later mouse-up. */
int s2_decoration_delete(s2_decoration expected, int x, int y)
{
    unsigned edition = s2_edition()->id;
    if (edition != S2_EDITION_BASE && edition != S2_EDITION_CS) return 0;
    int cs = edition == S2_EDITION_CS;
    const cancel_binding *b = cancel_ready();
    if (!b) return 0;
    uint32_t manager = cs ? void_call_guest(b->manager, 0, NULL, 1) : s2_touch_tool_handler();
    uint32_t current = method(manager, CURRENT_TOOL);
    if (current != (cs ? 0x006019E3u : 0xA015E550u) || MEM32(manager) != b->table ||
        waiting_press(b, manager - 8)) return 0;
    uint32_t tool = void_call_guest_this(current, manager, 0, NULL);
    uint32_t handler = method(tool, TOOL_MESSAGE), mouse = method(tool, 0x44);
    uint32_t retain = method(tool, REFERENCE), release = method(tool, RELEASE);
    if (!tool || tool != expected.tool || !retain || !release ||
        handler != (cs ? 0x0049D2C2u : 0xA06B1F9Au) || mouse != (cs ? 0x0049D6B9u : 0xA06B2145u)) return 0;
    void_call_guest_this(retain, tool, 0, NULL);
    int handled = 0;
    if (expected.state == S2_DECO_HAND && s2_decoration_read(tool).state == S2_DECO_HAND) {
        uint32_t point = g_esp -= 8;
        MEM32(point) = x; MEM32(point + 4) = y;
        uint32_t args[] = { 0, 3, point };
        int moved = void_call_guest_this(mouse, tool, 3, args) & 255;
        s2_decoration hover = s2_decoration_read(tool);
        if (moved && hover.state == S2_DECO_HAND && hover.object &&
            void_call_guest_this(current, manager, 0, NULL) == tool) {
            args[0] = LEFT; args[1] = PRESS;
            int down = void_call_guest_this(mouse, tool, 3, args) & 255;
            args[1] = 5;
            int up = void_call_guest_this(mouse, tool, 3, args) & 255;
            s2_decoration picked = s2_decoration_read(tool);
            if (down && up && picked.object == hover.object) expected = picked;
        }
        g_esp += 8;
    }
    if (expected.state == S2_DECO_PICKED && void_call_guest_this(current, manager, 0, NULL) == tool) {
        s2_decoration live = s2_decoration_read(tool);
        if (live.state == expected.state && live.object == expected.object && live.record == expected.record &&
            method(tool, TOOL_MESSAGE) == handler)
            handled = send_tool_message(b, tool, handler, 0xECB3FB43u);
    }
    void_call_guest_this(release, tool, 0, NULL);
    return handled;
}
#endif

int s2_tool_cancel(void)
{
    const cancel_binding *b = cancel_ready();
    if (!b) return 0;
    void_regs saved;
    void_regs_save(&saved);
    uint32_t manager = b->manager ? void_call_guest(b->manager, 0, NULL, 1) : s2_touch_tool_handler();
    uint32_t current = method(manager, CURRENT_TOOL), tool = 0, handler = 0;
    unsigned waiting = 0, handled = 0;
    int known = current && MEM32(manager) == b->table;
    if (known) {
        uint32_t own = manager - 8, event;
        waiting = waiting_press(b, own);
        for (unsigned n = 0; n < waiting && (event = first_event(b, own)) != 0; ++n) {
            uint32_t point = g_esp -= 8;
            uint32_t args[3] = { MEM32(event + 4), MEM32(event), point };
            MEM32(point) = MEM32(event + 8);
            MEM32(point + 4) = MEM32(event + 12);
            take_event(b, own);
            void_call_guest_this(b->hand_out, own, 3, args);
            g_esp += 8;
        }
        tool = void_call_guest_this(current, manager, 0, NULL);
        handler = method(tool, TOOL_MESSAGE);
    }
    handled = send_tool_message(b, tool, handler, TOOL_CANCEL);
    void_regs_load(&saved);
    void_log("[tool] cancel: tool=%08X handled=%u waiting=%u%s", tool, handled, waiting, known ? "" : ", no tool manager");
    return known;
}
