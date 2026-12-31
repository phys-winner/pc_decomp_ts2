/* Remove for a town decoration: s2_decoration_read and s2_decoration_delete are the production text, the tool is a model
 * of the original (hover, press, release, Delete) with its fields; the guest calls and the edition are stubs. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
enum { S2_EDITION_BASE, S2_EDITION_CS, S2_EDITION_PS, S2_EDITION_LS };
static struct edition { unsigned id; } edition = { TEST_ED };
static const struct edition *s2_edition(void) { return &edition; }
static unsigned char memory[0x8000];
#define LEGACY (TEST_ED == S2_EDITION_BASE)
#define TOOL_TABLE (LEGACY ? 0xA0DEB5D4u : 0x011A1F08u)
#define MANAGER_TABLE (LEGACY ? 0xA0DF97A8u : 0x011BF478u)
#define FLORA (LEGACY ? 0xA0DD4710u : 0x011F0200u)
static uint32_t guest_at(uint32_t a)
{ return a - TOOL_TABLE < 0x100 ? a - TOOL_TABLE + 0x1800 : a - MANAGER_TABLE < 0x40 ? a - MANAGER_TABLE + 0x1A00 : a; }
#define MEM32(a) (*(uint32_t *)(memory + guest_at(a)))
#define MEM8(a) memory[guest_at(a)]
static int void_vm_readable(uint32_t a, uint32_t n) { uint32_t p = guest_at(a); return p && p < sizeof memory && n <= sizeof memory - p; }
static uint32_t tool_type(uint32_t object) { return object && void_vm_readable(object, 4) ? MEM32(object) : 0; }
static void void_input_cursor(uint32_t *x, uint32_t *y) { *x = *y = 0; }
static uint32_t g_esp = 0x7000;
typedef void (*void_fn)(void);
static void dummy(void) { }
static void_fn void_dispatch_find(uint32_t va) { return va ? dummy : 0; }
static uint32_t s2_touch_tool_handler(void);
static uint32_t void_call_guest(uint32_t va, int count, const uint32_t *args, int pops);
static uint32_t void_call_guest_this(uint32_t va, uint32_t self, int count, const uint32_t *args);
typedef struct { uint32_t tool, object, record; unsigned state; } s2_decoration;
enum { S2_DECO_HAND = 1, S2_DECO_NEW, S2_DECO_PICKED };
/* PRODUCTION */
enum { ITS_REFERENCE = 0x5001, ITS_RELEASE, ITS_TYPE, TOOL_REFERENCE, TOOL_RELEASE };
enum { OWN = 0x1000, IFACE = OWN + 8, TOOL = 0x2000, MESSAGE = 0x2200, MESSAGE_TABLE = 0x2300, EVENTS = 0x2400,
       TREE = 0x3000, ROAD = 0x3010, MANAGER = 0x3020, RECORD = 0x3030, OTHER = 0x3100 };
#define T decoration_tools[TEST_ED]
#define HELD MEM8(TOOL + T.held)
#define DOWN MEM8(TOOL + T.held + 1)
#define PLACED MEM8(TOOL + T.held + 2)
#define OBJECT MEM32(TOOL + T.object)
#define PRODUCT MEM32(TOOL + T.object - 4)
static uint32_t manager = IFACE, under, current_tool;
static unsigned presses, moved, deleted, discarded, references, held_tool, steals;
static uint32_t s2_touch_tool_handler(void) { assert(LEGACY); return manager; }
static uint32_t void_call_guest(uint32_t va, int count, const uint32_t *args, int pops)
{
    if (!LEGACY && va == cancel_bindings[TEST_ED].manager) { assert(!count && pops); return manager; }
    assert(va == cancel_bindings[TEST_ED].allocate && args[0] == 0x2C); return MESSAGE;
}
static uint32_t void_call_guest_this(uint32_t va, uint32_t self, int count, const uint32_t *args)
{
    if (va == (LEGACY ? 0xA015E550u : 0x006019E3u)) return current_tool;
    if (va == TOOL_REFERENCE) { ++held_tool; return 0; }
    if (va == TOOL_RELEASE) { assert(held_tool); --held_tool; return 0; }
    assert(held_tool); /* the tool lives through its own callbacks */
    if (va == cancel_bindings[TEST_ED].construct) MEM32(MESSAGE) = MESSAGE_TABLE;
    else if (va == ITS_REFERENCE) ++references;
    else if (va == ITS_RELEASE) --references;
    else if (va == ITS_TYPE) MEM32(MESSAGE + 8) = args[0];
    else if (va == (LEGACY ? 0xA06B2145u : 0x0049D6B9u)) {
        assert(self == TOOL && count == 3 && MEM32(args[2]) == 320 && MEM32(args[2] + 4) == 200 && args[2] >= g_esp);
        if (args[1] == 3) { ++moved; if (!HELD) OBJECT = under; }
        else if (args[1] == 4) { assert(args[0] == 1); ++presses; DOWN = 1; }
        else { assert(args[1] == 5); DOWN = 0; if (OBJECT) { HELD = 1; PLACED = 1; MEM32(TOOL + T.object + 8) = RECORD; } if (steals) current_tool = OTHER; }
        return 1;
    } else {
        assert(va == (LEGACY ? 0xA06B1F9Au : 0x0049D2C2u) && self == TOOL && args[0] == MESSAGE && !args[1] && references);
        assert(MEM32(MESSAGE + 8) == 0xECB3FB43u);
        if (!HELD) return 0;
        if (PLACED) ++deleted; else ++discarded;
        HELD = PLACED = 0; OBJECT = PRODUCT = MEM32(TOOL + T.object + 8) = 0; return 1;
    }
    return 0;
}
static void start(void)
{
    memset(memory, 0, sizeof memory);
    MEM32(IFACE) = MANAGER_TABLE; MEM32(MANAGER_TABLE + 0x14) = LEGACY ? 0xA015E550u : 0x006019E3u;
    MEM32(TOOL) = TOOL_TABLE; MEM32(TOOL_TABLE + 4) = TOOL_REFERENCE; MEM32(TOOL_TABLE + 8) = TOOL_RELEASE;
    MEM32(TOOL_TABLE + 0x28) = LEGACY ? 0xA06B1F9Au : 0x0049D2C2u; MEM32(TOOL_TABLE + 0x44) = LEGACY ? 0xA06B2145u : 0x0049D6B9u;
    MEM32(MESSAGE_TABLE + 4) = ITS_REFERENCE; MEM32(MESSAGE_TABLE + 8) = ITS_RELEASE; MEM32(MESSAGE_TABLE + 0x14) = ITS_TYPE;
    MEM32(TREE) = FLORA; MEM32(ROAD) = MEM32(MANAGER) = MEM32(RECORD) = 0x1234; MEM32(TOOL + T.object - 8) = MANAGER; MEM32(TOOL + T.object + 4) = RECORD;
    current_tool = TOOL; under = 0; presses = moved = deleted = discarded = steals = 0;
}
static void hold(int placed) { HELD = 1; PLACED = (uint8_t)placed; OBJECT = TREE; if (placed) MEM32(TOOL + T.object + 8) = RECORD; else PRODUCT = RECORD; }
static int act(void)
{ s2_decoration now = s2_decoration_read(TOOL); int done = s2_decoration_delete(now, 320, 200); assert(g_esp == 0x7000 && !references && !held_tool); return done; }
int main(void)
{
    /* The states. The one under the cursor is not in the hand, and nothing counts while the button is down. */
    start(); assert(s2_decoration_read(TOOL).state == S2_DECO_HAND); OBJECT = TREE; assert(s2_decoration_read(TOOL).state == S2_DECO_HAND);
    PRODUCT = RECORD; assert(!s2_decoration_read(TOOL).state); /* a catalog item, no Hand */
    start(); hold(0); assert(s2_decoration_read(TOOL).state == S2_DECO_NEW); DOWN = 1; assert(!s2_decoration_read(TOOL).state);
    start(); hold(1); assert(s2_decoration_read(TOOL).state == S2_DECO_PICKED);
    PRODUCT = RECORD; assert(!s2_decoration_read(TOOL).state); PRODUCT = 0; MEM32(TOOL + T.object + 8) = 0; assert(!s2_decoration_read(TOOL).state);
    start(); MEM32(TOOL) = 0x1234; assert(!s2_decoration_read(TOOL).state && !s2_decoration_read(0).state);
    /* The one in the hand goes, without a click; a new one never does. */
    start(); hold(1); assert(act() && deleted == 1 && !moved && !presses && !HELD);
    start(); hold(0); assert(!act() && !deleted && !discarded && HELD);
    /* Tap mode: one tap, one decoration. A miss presses nothing and leaves nothing for the next tap. */
    start(); under = TREE; assert(act() && deleted == 1 && presses == 1 && moved == 1 && !HELD);
    under = 0; assert(!act() && deleted == 1 && presses == 1); under = TREE; assert(act() && deleted == 2);
    /* What the game picks but that is no flora or prop stays. */
    start(); under = ROAD; assert(!act() && !deleted);
    /* A press of the player still waits, another tool or manager, another tool after the pick. */
    start(); hold(1); s2_decoration old = s2_decoration_read(TOOL); current_tool = OTHER; MEM32(OTHER) = 0x1234; assert(!s2_decoration_delete(old, 0, 0) && !deleted);
    start(); hold(1); old = s2_decoration_read(TOOL); OBJECT = TREE + 0x40; MEM32(TREE + 0x40) = FLORA; assert(!s2_decoration_delete(old, 0, 0) && !deleted && !held_tool);
    start(); hold(1); MEM32(IFACE) = 0x1234; assert(!act() && !deleted);
    start(); under = TREE; steals = 1; assert(!act() && !deleted);
    start(); hold(1);
    if (LEGACY) { MEM32(OWN + 0x40) = EVENTS + 0x40; MEM32(OWN + 0x44) = 64; MEM32(OWN + 0x4C) = 1; MEM32(EVENTS + 0x40) = EVENTS; }
    else { MEM32(OWN + 0x3C) = EVENTS; MEM32(OWN + 0x44) = EVENTS + 0x80; MEM32(OWN + 0x4C) = EVENTS + 0x10; }
    MEM32(EVENTS) = 4; MEM32(EVENTS + 4) = 1; assert(!act() && !deleted);
    puts("a town decoration is removed from the hand and by one tap: PASS"); return 0;
}
