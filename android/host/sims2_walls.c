/* The two scans over all walls of a lot, native reject.
 *
 * 0xA0806C00 asks 0xA08084D0 for every wall of the lot whether the line between
 * two points crosses it, 0xA0809E60 asks 0xA08081A0 whether a circle around a point
 * touches it: particles that collide do it several hundred times per frame, routing
 * and line-of-sight tests during the simulation. Each wall costs
 * about ten virtual calls that fetch its two corners, its angle and its level.
 * Nearly every wall is far away. The native scan reads the corners directly and
 * drops walls on another level, and straight or diagonal walls whose bounding
 * rectangle, widened by WALL_SLACK, misses the one of the line or circle. The original tests
 * turn the points by a multiple of 45 degrees around one corner, so their rounding
 * error is far below that margin. Every remaining wall runs the original test, in
 * the same order; so do walls of another class or at another angle. */
#include "host.h"
#include "backedge.h"
#include <math.h>
#include <string.h>
#ifdef __ANDROID__
#include <sys/system_properties.h>
#endif

#define WALL_VT 0xA0E05300u       /* the wall; its four directed edges follow at +8, 24 bytes each */
#define EDGE_VT 0xA0E053F4u       /* the edge: its corner at +10h, coordinates at corner +8 */
#define WALL_SLACK 0.0625f

void sub_A08084D0(void);
void sub_A08081A0(void);
void sub_A0806C00_lifted(void);
void sub_A0809E60_lifted(void);

static float wall_f(uint32_t va) { uint32_t u = MEM32(va); float f; memcpy(&f, &u, 4); return f; }

/* 1: the class tables hold the functions this file replaces. */
static int wall_classes(void)
{
    static int state;
    if (!state)
        state = MEM32(WALL_VT + 4) == 0xA081FD80u && MEM32(EDGE_VT + 0x28) == 0xA0821090u &&
                MEM32(EDGE_VT + 0x80) == 0xA0820EE0u && MEM32(EDGE_VT + 0x8C) == 0xA0149CF0u &&
                MEM32(EDGE_VT + 0x90) == 0xA0820CC0u ? 1 : -1;
    return state > 0;
}

/* What a scan asks for; read from the guest when the first wall on the right level needs it, like the original. */
typedef struct { uint32_t point[2], radius; int circle, known, plain; float lo[2], hi[2]; } wall_query;

static int query_plain(wall_query *q)
{
    if (!q->known) {
        const float x = wall_f(q->point[0]), y = wall_f(q->point[0] + 4);
        q->known = 1;
        /* The comparisons are also false for NaN: no margin can be promised. */
        q->plain = fabsf(x) < 4096.0f && fabsf(y) < 4096.0f;
        if (q->circle) {
            float r;
            memcpy(&r, &q->radius, 4);
            q->plain = q->plain && r >= 0.0f && r < 256.0f;
            q->lo[0] = x - r; q->lo[1] = y - r; q->hi[0] = x + r; q->hi[1] = y + r;
        } else {
            const float u = wall_f(q->point[1]), v = wall_f(q->point[1] + 4);
            q->plain = q->plain && fabsf(u) < 4096.0f && fabsf(v) < 4096.0f;
            q->lo[0] = x < u ? x : u; q->lo[1] = y < v ? y : v; q->hi[0] = x < u ? u : x; q->hi[1] = y < v ? v : y;
        }
    }
    return q->plain;
}

/* 1: the original test returns 0 for this wall. The order of the reads is the original one: the wall, its first
 * corner and the level, and only for a wall on this level the points and the opposite corner. */
static inline int wall_far(uint32_t w, wall_query *q)
{
    if (MEM32(w) != WALL_VT || MEM32(w + 0x08) != EDGE_VT || MEM32(w + 0x10) != 0) return 0;
    const uint32_t a = MEM32(w + 0x18);
    if (MEM32(MEM32(a) + 0x14) != 0xA0142840u) return 0;
    if (MEM32(a + 0x10) != MEM32(q->point[0] + 8)) return 1;
    if (!query_plain(q) || MEM32(w + 0x38) != EDGE_VT || MEM32(w + 0x40) != 2) return 0;
    const uint32_t b = MEM32(w + 0x48);
    if (MEM32(a) != MEM32(b)) return 0;
    const float ax = wall_f(a + 8), ay = wall_f(a + 12), bx = wall_f(b + 8), by = wall_f(b + 12);
    const float dx = fabsf(bx - ax), dy = fabsf(by - ay);
    /* The second test is false for NaN: such a wall runs the original test. */
    if (!(dx == 0.0f || dy == 0.0f || dx == dy) || !(dx + dy < 16384.0f)) return 0;
    return q->hi[0] + WALL_SLACK < (ax < bx ? ax : bx) || q->lo[0] - WALL_SLACK > (ax < bx ? bx : ax) ||
           q->hi[1] + WALL_SLACK < (ay < by ? ay : by) || q->lo[1] - WALL_SLACK > (ay < by ? by : ay);
}

/* debug.s2.walls: "off" keeps the original scan, "check" also runs the original test on every dropped wall. */
int s2_walls_mode = -1;
static uint32_t wall_checked, wall_bad;
static int wall_mode(void)
{
    if (__builtin_expect(s2_walls_mode < 0, 0)) {
        s2_walls_mode = 1;
#ifdef __ANDROID__
        char v[PROP_VALUE_MAX] = "";
        __system_property_get("debug.s2.walls", v);
        if (!strcmp(v, "off")) s2_walls_mode = 0;
        else if (!strcmp(v, "check")) s2_walls_mode = 2;
#endif
        if (s2_walls_mode != 1) void_log("[walls] mode %s", s2_walls_mode ? "check" : "off");
    }
    return s2_walls_mode;
}

/* The original test, cdecl(wall, count arguments); 1: the wall was hit. */
static int wall_test(void (*test)(void), uint32_t wall, const uint32_t *arg, int count)
{
    const uint32_t sp = g_esp;
    for (int i = count - 1; i >= 0; i--) PUSH32(g_esp, arg[i]);
    PUSH32(g_esp, wall);
    PUSH32(g_esp, RECOMP_RETADDR);
    test();
    g_esp = sp;
    return (g_eax & 0xFFu) != 0;
}

/* Both scans: __thiscall(five arguments), retn 14h, al = a wall was hit. 0: nothing was done, the original scan has to run. */
static int wall_scan(void (*test)(void), int circle)
{
    const uint32_t sp = g_esp, self = g_ecx, ebx = g_ebx, ebp = g_ebp, esi = g_esi, edi = g_edi;
    const uint32_t bytes = MEM32(self + 0x20) - MEM32(self + 0x1C);
    /* An empty list reads nothing else. An unusual return address and a list so long that the machine would have to be
     * handed over within it (see s2_backedge_room) are left to the original. */
    if (!wall_mode() || !wall_classes() || MEM32(sp) != RECOMP_RETADDR || !bytes || (bytes & 3u) || !s2_backedge_room(bytes / 4u)) return 0;
    uint32_t arg[5];
    int hit = 0;
    for (int i = 0; i < 5; i++) arg[i] = MEM32(sp + 4 + (uint32_t)i * 4);
    wall_query q = {.point = {arg[0], circle ? 0 : arg[1]}, .radius = arg[1], .circle = circle};
    for (uint32_t it = MEM32(self + 0x1C); it != MEM32(self + 0x20); it += 4) {
        const uint32_t w = MEM32(it);
        if (wall_far(w, &q)) {
            if (s2_walls_mode == 2) {
                wall_checked++;
                if (wall_test(test, w, arg, 5) && wall_bad++ < 20)
                    void_log("[walls] dropped a wall that is hit: %08X, %g %g - %g %g", w, q.lo[0], q.lo[1], q.hi[0], q.hi[1]);
                if (!(wall_checked & 0xFFFFF)) void_log("[walls] checked %u dropped walls, %u wrong", wall_checked, wall_bad);
            }
            continue;
        }
        if (wall_test(test, w, arg, 5)) { hit = 1; break; }
    }
    g_ebx = ebx; g_ebp = ebp; g_esi = esi; g_edi = edi;
    g_eax = (g_eax & 0xFFFFFF00u) | (uint32_t)hit;
    g_esp = sp + 0x18;
    return 1;
}

/* The line from one point to another: (from, to, three results). */
void sub_A0806C00(void) { if (!wall_scan(sub_A08084D0, 0)) sub_A0806C00_lifted(); }

/* A circle around one point: (point, radius, three results). */
void sub_A0809E60(void) { if (!wall_scan(sub_A08081A0, 1)) sub_A0809E60_lifted(); }
