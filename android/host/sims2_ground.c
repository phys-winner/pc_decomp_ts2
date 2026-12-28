/* Height of the ground or a floor at a point, native.
 *
 * 0xA07E4680 (0xA07DDC40 is a second copy) interpolates the lot's height grid at
 * (x, y) on one level; 0xA07E28D0 looks for the level a point stands on by asking
 * for the height of every level from the top. Particles that collide ask for it
 * twice per step, routing and placement during the simulation. One answer costs
 * some fifteen virtual calls of small getters and two CRT floor() calls.
 *
 * The native versions read the grid directly and keep the original arithmetic:
 * the same SSE float operations in the same order, and double where the original
 * stays on the x87. A lot of another class, a point outside the grid or a level
 * outside the lot runs the original. */
#include "host.h"
#include "backedge.h"
#include <math.h>
#include <string.h>
#ifdef __ANDROID__
#include <sys/system_properties.h>
#endif

#define GROUND_OBJECT 0xA10CC45Cu   /* the lot's terrain object, set by the first query */
#define GROUND_VT 0xA0EBB520u

void sub_A07E4680_lifted(void);
void sub_A07E28D0_lifted(void);

typedef struct { int32_t z0, x1, y1, z1, columns, rows; uint32_t data; } ground_grid;   /* data[level][x][y] */
typedef struct { float x, y; int32_t ix, iy; float tx, ty; int on_x, on_y; } ground_cell;

static inline float ground_f(uint32_t va) { uint32_t u = MEM32(va); float f; memcpy(&f, &u, 4); return f; }
static inline uint32_t ground_bits(float f) { uint32_t u; memcpy(&u, &f, 4); return u; }

static int ground_classes(void)
{
    static int state;
    static const struct { uint16_t slot; uint32_t fn; } want[] = {
        {0xF8, 0xA0D0DE50u}, {0x11C, 0xA0D0F850u}, {0x144, 0xA0046390u}, {0x148, 0xA0145770u}, {0x14C, 0xA0149D00u},
        {0x150, 0xA0148BA0u}, {0x160, 0xA0149CF0u}, {0x164, 0xA0147D00u}};
    if (!state) {
        state = 1;
        for (unsigned i = 0; i < sizeof want / sizeof *want; i++)
            if (MEM32(GROUND_VT + want[i].slot) != want[i].fn) state = -1;
    }
    return state > 0;
}
static int ground_open(ground_grid *g)
{
    const uint32_t t = MEM32(GROUND_OBJECT);
    if (!t || MEM32(t) != GROUND_VT || !ground_classes() || MEM32(t + 8) || MEM32(t + 12)) return 0;   /* grid origin 0, 0 */
    const uint32_t table = MEM32(t + 0x88);
    if (!table) return 0;
    g->z0 = (int32_t)MEM32(t + 0x10); g->x1 = (int32_t)MEM32(t + 0x14); g->y1 = (int32_t)MEM32(t + 0x18); g->z1 = (int32_t)MEM32(t + 0x1C);
    g->columns = (int32_t)MEM32(table + 8); g->rows = (int32_t)MEM32(table + 12); g->data = MEM32(table + 0x14);
    return g->x1 > 0 && g->y1 > 0;
}
/* The tile of a coordinate: the conversion trick of the original (0xA07E47CF). */
static inline int32_t ground_tile(float v)
{
    float f = v - 0.5f;
    f = f + 12582912.0f;
    int32_t i = (int32_t)(ground_bits(f) - 0x4B400000u);
    return (float)(int32_t)((uint32_t)i + 1u) == v ? i + 1 : i;
}
/* Fewer than 32 representable values apart: the original's test for "on a grid line". */
static inline int ground_near(float a, float b)
{
    uint32_t u = ground_bits(a), v = ground_bits(b), su = u >> 31, sv = v >> 31;
    int32_t d = (int32_t)((u ^ ((0u - su) >> 1)) + su - ((v ^ ((0u - sv) >> 1)) + sv));
    return !(((d >> 26) ^ d) & ~31);
}
/* 0: outside the grid. */
static int ground_locate(const ground_grid *g, float x, float y, ground_cell *c)
{
    if (!(x >= 0.0f && y >= 0.0f && x < 4096.0f && y < 4096.0f)) return 0;
    c->ix = ground_tile(x); c->iy = ground_tile(y);
    if (c->ix < 0 || c->ix > g->x1 || c->iy < 0 || c->iy > g->y1) return 0;
    const float fx = floorf(x), fy = floorf(y);
    c->x = x; c->y = y;
    c->on_x = ground_near(x, fx); c->on_y = ground_near(y, fy);
    c->tx = x - fx; c->ty = y - fy;
    return 1;
}
static inline double ground_height(const ground_grid *g, const ground_cell *c, int32_t level)
{
    const uint32_t at = g->data + (uint32_t)(((level - g->z0) * g->columns + c->ix) * g->rows + c->iy) * 4u, right = (uint32_t)g->rows * 4u;
    const float h00 = ground_f(at);
    if (c->on_x) {
        if (c->on_y) return h00;
        double t = c->ty, a = (double)ground_f(at + 4) * t;
        return a + (1.0 - t) * (double)h00;
    }
    if (c->on_y) {
        double t = c->tx, a = (double)ground_f(at + right) * t;
        return a + (1.0 - t) * (double)h00;
    }
    const float h10 = ground_f(at + right), h11 = ground_f(at + right + 4), h01 = ground_f(at + 4), ny = 1.0f - c->ty;
    float a = h01 * c->ty, b = ny * h00, d = ny * h10, e = h11 * c->ty;
    a = a + b;
    a = a * (1.0f - c->tx);
    d = d + e;
    d = d * c->tx;
    return a + d;
}

/* debug.s2.ground: "off" keeps the original, "check" compares every answer. */
int s2_ground_mode = -1;
static uint32_t ground_checked, ground_bad;
static int ground_mode(void)
{
    if (__builtin_expect(s2_ground_mode < 0, 0)) {
        s2_ground_mode = 1;
#ifdef __ANDROID__
        char v[PROP_VALUE_MAX] = "";
        __system_property_get("debug.s2.ground", v);
        if (!strcmp(v, "off")) s2_ground_mode = 0;
        else if (!strcmp(v, "check")) s2_ground_mode = 2;
#endif
        if (s2_ground_mode != 1) void_log("[ground] mode %s", s2_ground_mode ? "check" : "off");
    }
    return s2_ground_mode;
}
static void ground_count(int bad, const char *what, float x, float y, int32_t level, double native, double original)
{
    if (bad && ground_bad++ < 20) void_log("[ground] %s at %.9g %.9g level %d: %.17g, original %.17g", what, x, y, level, native, original);
    if (!(++ground_checked & 0x3FFFF)) void_log("[ground] checked %u, %u differ", ground_checked, ground_bad);
}

/* double height(const float point[2] + int level), cdecl, result on the x87. */
void sub_A07E4680(void)
{
    const uint32_t p = MEM32(g_esp + 4);
    ground_grid g;
    ground_cell c;
    int32_t level = (int32_t)MEM32(p + 8);
    if (!ground_mode() || MEM32(g_esp) != RECOMP_RETADDR || !ground_open(&g) || level < g.z0 || level > g.z1 || !ground_locate(&g, ground_f(p), ground_f(p + 4), &c)) {
        sub_A07E4680_lifted();
        return;
    }
    const double h = ground_height(&g, &c, level);
    if (s2_ground_mode == 2) {
        sub_A07E4680_lifted();
        ground_count(memcmp(&h, &g_st[0], 8) != 0, "height", c.x, c.y, level, h, g_st[0]);
        return;
    }
    fp_push(h);
    g_esp += 4;
}
void sub_A07DDC40(void) { sub_A07E4680(); }

/* int level_under(const float point[3]), cdecl. */
void sub_A07E28D0(void)
{
    const uint32_t p = MEM32(g_esp + 4);
    ground_grid g;
    ground_cell c;
    if (!ground_mode() || MEM32(g_esp) != RECOMP_RETADDR || !ground_open(&g) || g.z1 < g.z0 || g.z1 - g.z0 > 1023 ||
        !ground_locate(&g, ground_f(p), ground_f(p + 4), &c) || !s2_backedge_room((uint32_t)(g.z1 - g.z0 + 1))) {
        sub_A07E28D0_lifted();
        return;
    }
    const float z = ground_f(p + 8) + 0.009999999776482582f;
    int32_t level = g.z1;
    for (; level >= g.z0; level--)
        if (z > (float)ground_height(&g, &c, level)) break;
    if (level < g.z0) level = g.z0;
    if (s2_ground_mode == 2) {
        s2_ground_mode = 0;                       /* the original must ask the original */
        sub_A07E28D0_lifted();
        s2_ground_mode = 2;
        ground_count((int32_t)g_eax != level, "level", c.x, c.y, level, z, (int32_t)g_eax);
        return;
    }
    g_eax = (uint32_t)level;
    g_esp += 4;
}
