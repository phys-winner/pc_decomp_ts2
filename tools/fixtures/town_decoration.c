/* The decoration tool of the town with the original's fields; only the guest call, the cursor and the edition are stubs. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
enum { S2_EDITION_BASE, S2_EDITION_CS, S2_EDITION_PS, S2_EDITION_LS };
static struct edition { unsigned id; } edition = { TEST_ED };
static const struct edition *s2_edition(void) { return &edition; }
static unsigned char memory[0x4000];
#define MEM8(a) (*(uint8_t *)(memory + (uint32_t)(a)))
#define MEM32(a) (*(uint32_t *)(memory + (uint32_t)(a)))
static int void_vm_readable(uint32_t p, uint32_t n) { return p && p < sizeof memory && n <= sizeof memory - p; }
static uint32_t tool_type(uint32_t object) { return object && void_vm_readable(object, 4) ? MEM32(object) : 0; }
static uint32_t cursor_x = 500, cursor_y = 300;
static void void_input_cursor(uint32_t *x, uint32_t *y) { *x = cursor_x; *y = cursor_y; }
typedef void (*void_fn)(void);
static void dummy(void) { }
static void_fn void_dispatch_find(uint32_t va) { return va ? dummy : 0; }
static int moves;
static uint32_t move_va, move_from;
static uint32_t void_call_guest_this(uint32_t va, uint32_t self, int count, const uint32_t *args)
{
    assert(count == 2 && args[1] == 1 && self == 0x1000);
    ++moves; move_va = va; move_from = args[0];
    return 0;
}
typedef struct { uint32_t tool, object, record; unsigned state; } s2_decoration;
enum { S2_DECO_HAND = 1, S2_DECO_NEW, S2_DECO_PICKED };
/* PRODUCTION */
#define TOOL 0x1000u
#define TREE 0x2000u
#define SIGN 0x2100u
#define BRIDGE 0x2200u
static const struct { uint32_t vt, flora, prop, move, held, object, angle; } game[] = {
    { 0xA0DEB5D4, 0xA0DD4710, 0xA0DD4934, 0xA06B2826, 0xA8, 0xE4, 0x84 }, { 0x11A1F08, 0x11F0200, 0x11F0278, 0x49CA89, 0x88, 0xBC, 0x60 },
    { 0x112BFC8, 0x11780F8, 0x1178170, 0x4945D0, 0x88, 0xBC, 0x60 }, { 0x1082190, 0x10C6FA8, 0x10C7020, 0x48CA6A, 0x88, 0xBC, 0x60 } };
#define G game[TEST_ED]
static void hold(uint32_t object, int placed)
{ MEM32(TOOL + G.object) = object; MEM8(TOOL + G.held) = 1; MEM8(TOOL + G.held + 1) = 0; MEM8(TOOL + G.held + 2) = (uint8_t)placed; }
static void drop(void) { MEM8(TOOL + G.held) = MEM8(TOOL + G.held + 1) = MEM8(TOOL + G.held + 2) = 0; s2_decoration_hold(TOOL); }
static void press(int down) { MEM8(TOOL + G.held + 1) = (uint8_t)down; s2_decoration_hold(TOOL); }
int main(void)
{
    MEM32(TOOL) = G.vt; MEM32(TREE) = G.flora; MEM32(SIGN) = G.prop; MEM32(BRIDGE) = 0x1234;
    if (TEST_ED > S2_EDITION_CS) { /* No decoration catalogue in these towns. */
        hold(TREE, 0); assert(!s2_decoration_tool_kind(TOOL)); s2_decoration_hold(TOOL); assert(!moves);
        puts("no decorations in this town: PASS"); return 0;
    }
    /* Nothing held, the decoration under the cursor, one that turns, one that does not, another tool. */
    assert(!s2_decoration_tool_kind(0) && !s2_decoration_tool_kind(TOOL));
    MEM32(TOOL + G.object) = TREE; assert(!s2_decoration_tool_kind(TOOL));
    hold(TREE, 0); assert(s2_decoration_tool_kind(TOOL) == 7);
    hold(SIGN, 0); assert(s2_decoration_tool_kind(TOOL) == 7);
    hold(BRIDGE, 0); assert(!s2_decoration_tool_kind(TOOL));
    MEM32(TOOL) = 0x5678; hold(TREE, 0); assert(!s2_decoration_tool_kind(TOOL)); MEM32(TOOL) = G.vt;
    /* A new decoration keeps the tool's angle and follows the mouse. */
    MEM32(TOOL + G.angle) = 0x42480000; MEM32(TOOL + G.held + 16) = 0x43340000;
    hold(SIGN, 0); s2_decoration_hold(TOOL); press(1); assert(!moves && MEM32(TOOL + G.angle) == 0x42480000); drop();
    /* A placed one starts from its own angle, once; the press puts it back where it stood. */
    hold(SIGN, 1); s2_decoration_hold(TOOL); assert(MEM32(TOOL + G.angle) == 0x43340000 && !moves);
    MEM32(TOOL + G.angle) = 0x433E0000; s2_decoration_hold(TOOL); assert(MEM32(TOOL + G.angle) == 0x433E0000 && !moves);
    press(1); assert(moves == 1 && move_va == G.move && move_from == TOOL + G.held + 4);
    press(0); assert(moves == 1); drop();
    /* Once dragged, it goes where the mouse is, also when the mouse comes back. */
    moves = 0; hold(SIGN, 1); s2_decoration_hold(TOOL); cursor_x = 640; s2_decoration_hold(TOOL); cursor_x = 500; press(1); assert(!moves); drop();
    /* The next one is again its own. */
    hold(TREE, 1); s2_decoration_hold(TOOL); press(1); assert(moves == 1); drop();
    puts("held town decoration: PASS"); return 0;
}
