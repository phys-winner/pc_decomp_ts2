/* The tool manager of every game with the original's queue of mouse events, and a wall tool; the release of a floor, a
 * wall and a stairs tool. tool_cancel.c is the production text; the guest calls, their registers and the edition are stubs. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
enum { S2_EDITION_BASE, S2_EDITION_CS, S2_EDITION_PS, S2_EDITION_LS };
static struct edition { unsigned id; } edition = { TEST_ED };
static const struct edition *s2_edition(void) { return &edition; }
static unsigned char memory[0x8000];
/* The manager's table of the original program at 1800, the wall tool's at 1900, everything else at its own address. */
static uint32_t guest_at(uint32_t a)
{ return TABLE && a - TABLE < 0x40 ? a - TABLE + 0x1800 : WALL && a - WALL < 0x100 ? a - WALL + 0x1900 : a; }
#define MEM32(a) (*(uint32_t *)(memory + guest_at(a)))
#define MEM8(a) memory[guest_at(a)]
static int void_vm_readable(uint32_t a, uint32_t n) { uint32_t p = guest_at(a); return p && p < sizeof memory && n <= sizeof memory - p; }
static uint32_t g_esp = 0x7000, g_ecx;
typedef struct { uint32_t esp, ecx; } void_regs;
static void void_regs_save(void_regs *r) { r->esp = g_esp; r->ecx = g_ecx; }
static void void_regs_load(const void_regs *r) { g_esp = r->esp; g_ecx = r->ecx; }
static void void_log(const char *format, ...) { (void)format; }
typedef void (*void_fn)(void);
static void dummy(void) { }
static uint32_t absent;
static void original_release(void), original_stairs(void), original_active(void);
static struct { uint32_t va; void_fn fn; } hooks[3]; static unsigned hooked;
static void_fn void_dispatch_find(uint32_t va);
static void void_dispatch_add(uint32_t va, void_fn fn) { assert(hooked < 3); hooks[hooked].va = va; hooks[hooked++].fn = fn; }
static uint32_t s2_touch_tool_handler(void);
static uint32_t void_call_guest(uint32_t va, int count, const uint32_t *args, int pops);
static uint32_t void_call_guest_this(uint32_t va, uint32_t self, int count, const uint32_t *args);
/* PRODUCTION */
/* Own numbers for the methods of the objects below. */
enum { ITS_TOOL = 0x5001, ITS_MESSAGE, ITS_REFERENCE, ITS_RELEASE, ITS_TYPE, FLOOR_RELEASE, WALL_RELEASE };
enum { OWN = 0x1000, IFACE = OWN + 8, FIFO = OWN + 0x3C, TOOL = 0x2000, TOOL_TABLE = 0x2100,
       MESSAGE = 0x2200, MESSAGE_TABLE = 0x2300, LIST = 0x3000, BLOCKS = 0x4000 };
#define B cancel_bindings[TEST_ED]
#define LEGACY (TEST_ED == S2_EDITION_BASE)
#define R release_bindings[TEST_ED]
static void_fn void_dispatch_find(uint32_t va)
{ return !va || va == absent ? 0 : va == R.release ? original_release : va == R.stairs ? original_stairs : va == inactive_bindings[TEST_ED].active ? original_active : dummy; }
static unsigned built, own_releases, asked_while_marked, stairs_removed;
/* The tools' own releases: the floor asks for the mark (then it only starts afresh), the wall for its "good drag". */
static void own_release(uint32_t va, uint32_t tool, uint32_t point)
{
    assert(point == tool + R.place); ++own_releases; asked_while_marked += MEM8(tool + R.mark);
    if (va == FLOOR_RELEASE) built += !MEM8(tool + R.mark); else { assert(R.wall); built += MEM8(tool + R.good); MEM8(tool + R.good) = 0; }
}
/* sub_005AF2B9: clears the mark, then the tool's own release if the mouse was over the ground. */
static void original_release(void)
{
    uint32_t tool = g_ecx; assert(MEM32(g_esp + 4) == 0x1234); MEM8(tool + R.mark) = 0;
    if (MEM8(tool + R.ground)) own_release(MEM32(MEM32(tool) + R.slot), tool, tool + R.place);
    g_ecx = 0xBAD; g_esp += 8;
}
static void original_stairs(void) { ++stairs_removed; original_release(); } /* sub_0049D112 */
static uint32_t manager = IFACE;
static uint32_t s2_touch_tool_handler(void) { assert(LEGACY); return manager; }
static unsigned down, dropped, commands, references, allocated;
static void original_active(void) {
    /* Original derived deactivation calls the common drag deactivation,
     * which always clears "over ground". Bytes checked by check_tool_cancel. */
    if(!MEM8(g_esp+4)){
        uint32_t up=MEM32(MEM32(TOOL)+inactive_bindings[TEST_ED].up_slot);
        if(up==R.release||up==R.stairs)MEM8(TOOL+R.ground)=0;
    }
    g_esp += 8;
}
static void deactivation(void)
{
    const inactive_binding *i = inactive_bindings + TEST_ED;
    /* Held and just-released tap, or cancelled drag, then Escape/tool switch.
     * Up may arrive arbitrarily late. SetActive(true) remains unchanged. */
    for (unsigned capture = 0; capture < 2; ++capture) {
        for (unsigned active = 0; active < 2; ++active) {
            MEM32(TOOL) = TOOL_TABLE;
            MEM32(TOOL_TABLE + i->up_slot) = R.release;
            MEM8(TOOL + 0x10) = capture;
            MEM32(TOOL + 0x1C) = 1;
            MEM8(TOOL + R.mark) = 1;MEM8(TOOL+R.ground)=1;
            g_ecx = TOOL; g_esp = 0x7000; MEM32(g_esp + 4) = active;
            active_hook();
            assert(g_esp == 0x7008 && g_ecx == TOOL);
            assert(MEM8(TOOL + 0x10) == (active ? capture : 0));
            assert(MEM32(TOOL + 0x1C) == active && MEM8(TOOL + R.mark) == active);
            assert(MEM8(TOOL+R.ground)==active);
            if(!active){
                unsigned before=built;g_ecx=TOOL;g_esp=0x7000;MEM32(g_esp+4)=0x1234;
                release_hook();assert(built==before&&g_esp==0x7008); // arbitrarily late original Up builds nothing
            }
        }
    }
    if(R.wall){
        MEM32(TOOL)=R.wall;MEM32(R.wall+i->up_slot)=R.release;
        MEM8(TOOL+R.good)=1;g_ecx=TOOL;g_esp=0x7000;MEM32(g_esp+4)=0;
        active_hook();assert(!MEM8(TOOL+R.good));MEM32(TOOL)=TOOL_TABLE;
    }
    /* Non-drag tools use +mark for unrelated state; do not touch it. */
    MEM32(TOOL_TABLE + i->up_slot) = 0x5000;
    MEM8(TOOL + R.mark) = 42; MEM8(TOOL + 0x10) = 0;
    g_ecx = TOOL; g_esp = 0x7000; MEM32(g_esp + 4) = 0;
    active_hook(); assert(MEM8(TOOL + R.mark) == 42);
    g_esp = 0x7000;
    puts("deactivation relinquishes capture and resets only drag state: PASS");
}
/* sub_005A3535 and the wall tool of Life Stories: "Cancel" while the button is down marks the drag, the next press starts a new one. */
static void event(uint32_t kind, uint32_t buttons)
{
    if (kind == 4 && (buttons & 1)) { down = 1; dropped = 0; }
    if (kind == 5) { built += down && !dropped; down = 0; }
}
static uint32_t void_call_guest(uint32_t va, int count, const uint32_t *args, int pops)
{
    if (va == B.manager) { assert(!count && pops); return manager; }
    assert(va == B.allocate && count == 1 && args[0] == 0x2C && !pops);
    ++allocated; return MESSAGE;
}
static uint32_t void_call_guest_this(uint32_t va, uint32_t self, int count, const uint32_t *args)
{
    if (va == inactive_bindings[TEST_ED].ungrab) {
        assert(self == TOOL && count == 0 && MEM8(TOOL + 0x10));
        MEM8(TOOL + 0x10) = 0;
    } else if (va == B.take) { /* sub_005C995D: the next event, the next block after the last of one */
        assert(self == FIFO && !count);
        if ((MEM32(FIFO) += 16) == MEM32(FIFO + 8)) {
            MEM32(FIFO + 12) += 4;
            MEM32(FIFO) = MEM32(FIFO + 4) = MEM32(MEM32(FIFO + 12));
            MEM32(FIFO + 8) = MEM32(FIFO) + 0x80;
        }
    } else if (va == B.hand_out) {
        assert(self == OWN && count == 3 && MEM32(args[2]) == 640 && MEM32(args[2] + 4) == 480 && args[2] >= g_esp);
        event(args[1], args[0]);
    } else if (va == B.construct) {
        assert(self == MESSAGE && !count); MEM32(MESSAGE) = MESSAGE_TABLE;
    } else if (va == ITS_REFERENCE) { assert(self == MESSAGE); ++references;
    } else if (va == ITS_RELEASE) { assert(self == MESSAGE); --references;
    } else if (va == ITS_TYPE) { assert(self == MESSAGE && count == 1); MEM32(MESSAGE + 8) = args[0];
    } else if (va == FLOOR_RELEASE || va == WALL_RELEASE) { assert(count == 1); own_release(va, self, args[0]);
    } else if (va == ITS_TOOL) { assert(self == manager && !count); return MEM32(IFACE + 0x20);
    } else {
        assert(va == ITS_MESSAGE && self == TOOL && count == 2 && args[0] == MESSAGE && !args[1] && references);
        assert(MEM32(MESSAGE + 8) == 0x8CA297E2); /* sub_00519CC0 gives the tool this command, not the key */
        ++commands; dropped = down; return 1;
    }
    return 0;
}
/* One release of a tool with this table through the hook at the original's address. */
static void release(uint32_t va, uint32_t table, int marked, int ground)
{
    for (unsigned n = 0; n < 2; ++n) {
        if (hooks[n].va != va) continue;
        built = own_releases = asked_while_marked = stairs_removed = 0;
        MEM32(TOOL) = table; MEM8(TOOL + R.mark) = (uint8_t)marked; MEM8(TOOL + R.ground) = (uint8_t)ground;
        if (R.wall && table == R.wall) MEM8(TOOL + R.good) = 1;
        g_esp = 0x7000; g_ecx = TOOL; MEM32(g_esp) = 0; MEM32(g_esp + 4) = 0x1234; /* return address, the place on the screen */
        hooks[n].fn();
        assert(g_esp == 0x7008 && !MEM8(TOOL + R.mark)); g_esp = 0x7000; return;
    }
    assert(!"no hook at the original's address");
}
static void releases(void)
{
    memset(memory, 0, sizeof memory); absent = R.stairs; s2_tool_release_init(); assert(!hooked); /* nothing by halves */
    absent = 0; s2_tool_release_init(); s2_tool_release_init(); assert(hooked == 3);
    MEM32(TOOL_TABLE + R.slot) = FLOOR_RELEASE; if (R.wall) MEM32(R.wall + R.slot) = WALL_RELEASE;
    for (unsigned stairs = 0; stairs < 2; ++stairs) {
        uint32_t va = stairs ? R.stairs : R.release;
        release(va, TOOL_TABLE, 0, 1); assert(built == 1 && own_releases == 1 && stairs_removed == stairs); /* as ever */
        release(va, TOOL_TABLE, 0, 0); assert(!built && !own_releases);
        release(va, TOOL_TABLE, 1, 1); assert(!built && own_releases == 1 && asked_while_marked == 1 && !stairs_removed);
        release(va, TOOL_TABLE, 1, 0); assert(!built && !own_releases && !stairs_removed);
        release(va, TOOL_TABLE, 0, 1); assert(built == 1); /* the next drag */
    }
    if (R.wall) {
        release(R.release, R.wall, 0, 1); assert(built == 1);
        release(R.release, R.wall, 1, 1); assert(!built && own_releases == 1 && !MEM8(TOOL + R.good));
        release(R.release, R.wall, 0, 1); assert(built == 1);
    }
    MEM8(TOOL + 0xDC) = 7; if (!R.wall) { release(R.release, TOOL_TABLE, 1, 1); assert(MEM8(TOOL + 0xDC) == 7); }
}
static uint32_t slot(unsigned n) { return MEM32(LIST + n / 8 * 4) + n % 8 * 16; }
static unsigned last;
/* Legacy's ring: 64 pointers to events, the first place is not cut to the size. */
static uint32_t ring_slot(unsigned n) { return MEM32(LIST + n % 64 * 4); }
static void at(uint32_t p, unsigned n)
{ MEM32(p) = slot(n); MEM32(p + 4) = MEM32(LIST + n / 8 * 4); MEM32(p + 8) = MEM32(p + 4) + 0x80; MEM32(p + 12) = LIST + n / 8 * 4; }
static void start(unsigned first)
{
    memset(memory, 0, sizeof memory); /* blocks far apart: the next one does not follow in memory */
    for (unsigned n = 0; n < 8; ++n) MEM32(LIST + n * 4) = BLOCKS + (7 - n) * 0x100;
    if (LEGACY) {
        for (unsigned n = 0; n < 64; ++n) MEM32(LIST + n * 4) = BLOCKS + (63 - n) * 0x20;
        MEM32(OWN + 0x40) = LIST; MEM32(OWN + 0x44) = 64; MEM32(OWN + 0x48) = first + 60;
    }
    MEM32(IFACE) = B.table; MEM32(IFACE + 0x20) = TOOL; MEM32(B.table + 0x14) = ITS_TOOL;
    MEM32(TOOL) = TOOL_TABLE; MEM32(TOOL_TABLE + 0x28) = ITS_MESSAGE;
    MEM32(MESSAGE_TABLE + 4) = ITS_REFERENCE; MEM32(MESSAGE_TABLE + 8) = ITS_RELEASE; MEM32(MESSAGE_TABLE + 0x14) = ITS_TYPE;
    built = down = dropped = commands = allocated = 0; manager = IFACE; absent = 0; last = first; if (!LEGACY) { at(FIFO, first); at(FIFO + 16, first); }
}
static void queue(uint32_t kind)
{ uint32_t p = LEGACY ? ring_slot(MEM32(OWN + 0x48) + MEM32(OWN + 0x4C)) : slot(last); MEM32(p) = kind; MEM32(p + 4) = kind == 5 ? 0 : 1; MEM32(p + 8) = 640; MEM32(p + 12) = 480; if (LEGACY) ++MEM32(OWN + 0x4C); else at(FIFO + 16, ++last); }
static void update(void) /* sub_005CA2CE; Legacy A076C179 */
{
    while (LEGACY && MEM32(OWN + 0x4C)) {
        uint32_t p = ring_slot(MEM32(OWN + 0x48)); --MEM32(OWN + 0x4C); ++MEM32(OWN + 0x48); event(MEM32(p), MEM32(p + 4));
    }
    if (LEGACY) return;
    while (MEM32(FIFO) != MEM32(FIFO + 16)) { uint32_t p = MEM32(FIFO); event(MEM32(p), MEM32(p + 4)); void_call_guest_this(B.take, FIFO, 0, NULL); }
}
static int cancel(void)
{ uint32_t esp = g_esp; int done = s2_tool_cancel(); assert(g_esp == esp && !references); return done; }
int main(void)
{
    releases(); deactivation(); puts("the release of a cancelled drag builds nothing: PASS");
    for (unsigned first = 0; first < 8; ++first) { /* every place of the queue in its block */
        /* The usual case: the drag runs, nothing waits. The release builds nothing, the next drag builds. */
        start(first); queue(4); update(); queue(3); update(); assert(cancel() && commands == 1); queue(5); update(); assert(!built);
        queue(4); queue(3); queue(5); update(); assert(built == 1);
        /* The press of the drag still waits in the queue. */
        start(first); queue(3); queue(4); queue(3); assert(cancel()); queue(5); update(); assert(!built && commands == 1);
        /* A release that waits is not handed out before the command. */
        start(first); queue(4); update(); queue(3); queue(5); assert(cancel()); update(); assert(!built);
        /* A finished click before the drag builds, the drag does not. */
        start(first); queue(4); queue(5); queue(4); queue(3); assert(cancel()); queue(5); update(); assert(built == 1);
        /* Several blocks of moves around the press. */
        start(first); for (unsigned n = 0; n < 20; ++n) queue(3);
        queue(4); for (unsigned n = 0; n < 20; ++n) queue(3);
        assert(cancel()); if (LEGACY) assert(MEM32(OWN + 0x4C) == 20); queue(5); update(); assert(!built);
        /* The press is the only one and the queue gets empty (Legacy then starts its ring at 0). */
        start(first); queue(4); assert(cancel()); if (LEGACY) assert(!MEM32(OWN + 0x4C) && !MEM32(OWN + 0x48));
        queue(5); update(); assert(!built);
    }
    /* No tool: nothing to cancel. No manager, another one or a missing function: the caller sends the Escape key. */
    start(0); MEM32(IFACE + 0x20) = 0; assert(cancel() && !commands && !allocated);
    start(0); manager = 0; assert(!cancel() && !commands);
    start(0); MEM32(IFACE) = TOOL_TABLE; MEM32(TOOL_TABLE + 0x14) = ITS_TOOL; assert(!cancel() && !commands);
    start(0); absent = B.hand_out; assert(!cancel() && !commands);
    puts("the drag ends, the tool stays: PASS");
    return 0;
}
