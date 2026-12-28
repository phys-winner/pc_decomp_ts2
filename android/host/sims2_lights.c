/* Choosing the lights of one object, native.
 *
 * The renderer keeps the light set of every object from the last frame
 * (0xA0AA2F40) and evaluates each light that changed since then against each
 * drawn object; the full choice (0xA0AA0130) does it for all lights of the
 * scene. Coloured and moving lights change every frame, so a night club asks
 * for several thousand evaluations per frame. One evaluation composes two
 * transforms (0xA019BE20), moves the eight corners of the object's box into the
 * light's space (0xA019C820) and keeps the brightest attenuation (spot light:
 * 0xA0A495B0/0xA0A49900, also the box centre; point light: 0xA03C90A0/
 * 0xA0A49540), then inserts the light into the list of the best ones
 * (0xA0AA1430).
 *
 * tools/build_android.py calls s2_lights_changed / s2_lights_all at the entry of
 * the two loops. They use the SSE code's float operations in the same order (no
 * fused multiply-add), so the lists come out bit for bit. A light of another
 * class or with unusual values returns 0 and the lifted loop runs. */
#include "host.h"
#include "backedge.h"
#include <math.h>
#include <string.h>
#if defined(__aarch64__)
#include <arm_neon.h>
#endif
#ifdef __ANDROID__
#include <sys/system_properties.h>
#endif

typedef struct { uint32_t entry; float weight; } light_item;
typedef struct { uint32_t items, capacity, count; } light_list;      /* guest layout */
typedef struct { uint32_t spot_vtable, spot, spot_at, point_vtable, point, point_at; } light_binding;
static const light_binding light_bind = {0xA0E6A868u, 0xA0A495B0u, 0xA0A49900u, 0xA0E6A6ACu, 0xA03C90A0u, 0xA0A49540u};

typedef struct { float r[9], t[3]; } light_matrix;

static inline const float *fp_at(uint32_t va) { return (const float *)ADDR(va); }

/* out = object, then entry: 0xA019BE20 with 0xA01A5D20. Both guest transforms are a flags word, nine floats and three. */
static inline void light_compose(const float *restrict o, const float *restrict e, light_matrix *out)
{
#if defined(__aarch64__)
    const float32x4_t o0 = vld1q_f32(o + 1), o1 = vld1q_f32(o + 4), o2 = vld1q_f32(o + 7);
    for (int r = 0; r < 3; r++) {
        float32x4_t v = vaddq_f32(vmulq_n_f32(o0, e[1 + r * 3]), vmulq_n_f32(o1, e[2 + r * 3]));
        v = vaddq_f32(v, vmulq_n_f32(o2, e[3 + r * 3]));
        vst1_f32(out->r + r * 3, vget_low_f32(v));
        out->r[r * 3 + 2] = vgetq_lane_f32(v, 2);
    }
#else
    for (int r = 0; r < 3; r++)
        for (int c = 0; c < 3; c++) {
            float a = e[1 + r * 3] * o[1 + c], b = e[2 + r * 3] * o[4 + c], d = e[3 + r * 3] * o[7 + c];
            a = a + b;
            out->r[r * 3 + c] = a + d;
        }
#endif
    for (int r = 0; r < 3; r++) {
        float a = o[10] * e[1 + r * 3], b = o[11] * e[2 + r * 3], d = o[12] * e[3 + r * 3];
        a = a + b;
        a = a + d;
        out->t[r] = a + e[10 + r];
    }
}

/* 0xA0A49900 for one point in the light's space. */
static inline float spot_at(const float *l, float x, float y, float z)
{
    float d2 = x * x + y * y, nz = -z;
    d2 = d2 + z * z;
    if (!(d2 > 0.0f)) return 0.0f;
    float r2 = l[0x3C / 4] * l[0x3C / 4];
    if (!(r2 > d2)) return 0.0f;
    float d = sqrtf(d2), inner = l[0x4C / 4] * d;    /* (float)sqrt((double)d2) is the same value */
    if (!(nz > inner)) return 0.0f;
    float q = d2 * l[0x38 / 4];
    q = q + 1.0f;
    float v = l[0x48 / 4] / q, outer = l[0x50 / 4] * d;
    if (outer > nz) {
        float a = nz / d, b = l[0x50 / 4] - l[0x4C / 4];
        a = a - l[0x4C / 4];
        a = a / b;
        v = a * v;
    }
    return v;
}
/* 0xA0A49540 */
static inline float point_at(const float *l, float x, float y, float z)
{
    float d2 = x * x + y * y, r2 = l[0x3C / 4] * l[0x3C / 4];
    d2 = d2 + z * z;
    if (!(r2 > d2)) return 0.0f;
    float q = d2 * l[0x38 / 4];
    q = q + 1.0f;
    return l[0x40 / 4] / q;
}
static inline float max_of(float a, float b) { return a > b ? a : b; }

/* 1: no value above can become NaN or infinite, so the order of the maxima does not matter.
 * False for NaN. The original keeps a NaN weight in some places and drops it in others. */
static inline int light_plain(const float *l, int spot)
{
    return l[0x38 / 4] >= 0.0f && l[0x38 / 4] < 1e15f && fabsf(l[0x3C / 4]) < 1e9f &&
           fabsf(l[(spot ? 0x48 : 0x40) / 4]) < 1e30f &&
           (!spot || (fabsf(l[0x4C / 4]) < 1e9f && fabsf(l[0x50 / 4]) < 1e9f));
}

static float light_weight(const float *l, int spot, const float *box, const light_matrix *m)
{
    float best = 0.0f;
#if defined(__aarch64__)
    const float32x4_t zero = vdupq_n_f32(0.0f), one = vdupq_n_f32(1.0f);
    const float32x4_t x = vcombine_f32(vcreate_f32(0), vcreate_f32(0));
    (void)x;
    const float32x2_t bx = {box[0], box[3]};
    const float32x4_t xs = vcombine_f32(bx, bx), ys = {box[1], box[1], box[4], box[4]};
    float32x4_t p[2][3];
    for (int r = 0; r < 3; r++) {
        float32x4_t xy = vaddq_f32(vmulq_n_f32(xs, m->r[r * 3]), vmulq_n_f32(ys, m->r[r * 3 + 1]));
        float32x4_t t = vdupq_n_f32(m->t[r]);
        p[0][r] = vaddq_f32(vaddq_f32(xy, vdupq_n_f32(box[2] * m->r[r * 3 + 2])), t);
        p[1][r] = vaddq_f32(vaddq_f32(xy, vdupq_n_f32(box[5] * m->r[r * 3 + 2])), t);
    }
    const float32x4_t r2 = vdupq_n_f32(l[0x3C / 4] * l[0x3C / 4]);
    float32x4_t top = zero;
    for (int h = 0; h < 2; h++) {
        float32x4_t d2 = vaddq_f32(vaddq_f32(vmulq_f32(p[h][0], p[h][0]), vmulq_f32(p[h][1], p[h][1])), vmulq_f32(p[h][2], p[h][2]));
        uint32x4_t on = vcgtq_f32(r2, d2);
        if (spot) on = vandq_u32(on, vcgtq_f32(d2, zero));
        if (!vmaxvq_u32(on)) continue;
        float32x4_t q = vaddq_f32(vmulq_n_f32(d2, l[0x38 / 4]), one), v;
        if (spot) {
            float32x4_t nz = vnegq_f32(p[h][2]), d = vsqrtq_f32(d2);
            on = vandq_u32(on, vcgtq_f32(nz, vmulq_n_f32(d, l[0x4C / 4])));
            if (!vmaxvq_u32(on)) continue;
            v = vdivq_f32(vdupq_n_f32(l[0x48 / 4]), q);
            uint32x4_t edge = vcgtq_f32(vmulq_n_f32(d, l[0x50 / 4]), nz);
            if (vmaxvq_u32(vandq_u32(on, edge))) {
                float32x4_t c = vdupq_n_f32(l[0x4C / 4]);
                float32x4_t a = vsubq_f32(vdivq_f32(nz, d), c), b = vdupq_n_f32(l[0x50 / 4] - l[0x4C / 4]);
                v = vbslq_f32(edge, vmulq_f32(vdivq_f32(a, b), v), v);
            }
        } else v = vdivq_f32(vdupq_n_f32(l[0x40 / 4]), q);
        v = vbslq_f32(on, v, zero);
        top = vbslq_f32(vcgtq_f32(v, top), v, top);
    }
    best = vmaxvq_f32(top);
#else
    float xy[3][4], z[3][2];
    for (int r = 0; r < 3; r++) {
        const float *k = m->r + r * 3;
        for (int i = 0; i < 4; i++) xy[r][i] = box[i & 1 ? 3 : 0] * k[0] + box[i & 2 ? 4 : 1] * k[1];
        z[r][0] = box[2] * k[2];
        z[r][1] = box[5] * k[2];
    }
    for (int i = 0; i < 8; i++) {
        float x = xy[0][i & 3] + z[0][i >> 2], y = xy[1][i & 3] + z[1][i >> 2], w = xy[2][i & 3] + z[2][i >> 2];
        x = x + m->t[0]; y = y + m->t[1]; w = w + m->t[2];
        best = max_of(spot ? spot_at(l, x, y, w) : point_at(l, x, y, w), best);
    }
#endif
    if (spot) {
        float c[3], w[3];
        for (int i = 0; i < 3; i++) { c[i] = box[i + 3] + box[i]; c[i] = c[i] * 0.5f; }
        for (int r = 0; r < 3; r++) {
            const float *k = m->r + r * 3;
            float a = c[0] * k[0] + c[1] * k[1];
            a = a + c[2] * k[2];
            w[r] = a + m->t[r];
        }
        best = max_of(spot_at(l, w[0], w[1], w[2]), best);
    }
    return best;
}

/* 0xA0AA1430: is a kept before b? Near-equal weights order by the light's number. */
static inline int light_before(const light_item *a, uint32_t entry, float weight)
{
    float d = fabsf(a->weight - weight);
    if (!(d >= 0.009999999776482582f)) return MEM32(a->entry + 4) > MEM32(entry + 4);
    return a->weight > weight;
}
static int light_insert(light_list *list, light_item *items, uint32_t entry, float weight, uint32_t *jumps)
{
    if (0.0f >= weight) return 0;
    int32_t n = (int32_t)list->count, cap = (int32_t)list->capacity, lo = 0;
    if (n == cap && light_before(items + n - 1, entry, weight)) return 0;
    for (int32_t len = n; len;) {
        int32_t half = len >> 1, odd = len & 1;
        ++*jumps;
        if (light_before(items + lo + half, entry, weight)) { lo += half + 1; len = half - (1 - odd); }
        else len = half;
    }
    if (n < cap) {
        list->count = (uint32_t)n + 1;
        *jumps += (uint32_t)(n - lo);
        for (int32_t i = n; i > lo; i--) items[i] = items[i - 1];
    }
    items[lo].entry = entry;
    items[lo].weight = weight;
    return 1;
}

typedef struct { light_list list[2]; light_item item[2][8]; int added; } light_result;

/* Runs the loop over `count` entries; 1: done. Otherwise nothing was written and the original loop has to run: 0 = a light of an
 * unknown class, unusual values or addresses, a list without room; -1 = the machine has to be handed over within the loop. */
static int light_run(uint32_t base, uint32_t table, int32_t count, uint32_t box, uint32_t object, uint32_t select,
                     const uint32_t lists[2], light_result *out)
{
    const light_binding *b = &light_bind;
    static uint32_t good;                                   /* the two tables were looked at */
    if (!good) {
        if (MEM32(b->spot_vtable + 0x98) != b->spot || MEM32(b->spot_vtable + 0x9C) != b->spot_at ||
            MEM32(b->point_vtable + 0x98) != b->point || MEM32(b->point_vtable + 0x9C) != b->point_at) return 0;
        good = 1;
    }
    if (count < 0 || ((base | table | box | object) & 3u)) return 0;
    if (!s2_backedge_room((uint32_t)count)) return -1;
    const uint32_t mask = MEM32(select), room = MEM32(select + 4);
    uint32_t jumps = 0;
    for (int k = 0; k < 2; k++) {
        memcpy(&out->list[k], (const void *)ADDR(lists[k]), sizeof(light_list));
        if (!out->list[k].capacity || out->list[k].capacity > 8u || out->list[k].count > out->list[k].capacity || (out->list[k].items & 3u)) return 0;
        memcpy(out->item[k], (const void *)ADDR(out->list[k].items), out->list[k].count * sizeof(light_item));
    }
    out->added = 0;
    const float *o = fp_at(object), *bx = fp_at(box);
    for (int32_t i = 0; i < count; i++) {
        uint32_t e = table ? MEM32(table + (uint32_t)i * 4u) : base + (uint32_t)i * 128u;
        uint8_t kind = MEM8(e + 0x14);
        if (!(MEM32(e + 0xC) & mask) || !(kind == 2 || ((room == MEM32(e + 0x10)) != (kind == 1)))) continue;
        uint32_t light = MEM32(e), vt = MEM32(light);
        if (((e | light) & 3u) || (vt != b->spot_vtable && vt != b->point_vtable)) return 0;
        if (!light_plain(fp_at(light), vt == b->spot_vtable)) return 0;
        light_matrix m;
        light_compose(o, fp_at(e + 0x4C), &m);
        float w = light_weight(fp_at(light), vt == b->spot_vtable, bx, &m);
        int k = MEM32(e + 8) >= 4u;
        out->added |= light_insert(&out->list[k], out->item[k], e, w, &jumps);
    }
    s2_backedge_spend(jumps);
    return 1;
}
static void light_store(const uint32_t lists[2], const light_result *r)
{
    for (int k = 0; k < 2; k++) {
        MEM32(lists[k] + 8) = r->list[k].count;
        memcpy((void *)ADDR(r->list[k].items), r->item[k], r->list[k].count * sizeof(light_item));
    }
}

/* debug.s2.lights: "off" keeps the lifted loops, "check" compares every list with the lifted one. */
int s2_lights_mode = -1;
int s2_lights_pending;
static light_result light_expect;
static uint32_t light_where[2], light_checked, light_bad, light_foreign;
static int light_mode(void)
{
    if (__builtin_expect(s2_lights_mode < 0, 0)) {
        s2_lights_mode = 1;
#ifdef __ANDROID__
        char v[PROP_VALUE_MAX] = "";
        __system_property_get("debug.s2.lights", v);
        if (!strcmp(v, "off")) s2_lights_mode = 0;
        else if (!strcmp(v, "check")) s2_lights_mode = 2;
#endif
        if (s2_lights_mode != 1) void_log("[lights] mode %s", s2_lights_mode ? "check" : "off");
    }
    return s2_lights_mode;
}
static int light_finish(int done, const uint32_t lists[2], light_result *r)
{
    if (done != 1) {
        if (!done && !light_foreign++) void_log("[lights] a light of an unknown class or with unusual values: the original loop stays in use");
        return 0;
    }
    if (s2_lights_mode == 2) {
        light_expect = *r;
        light_where[0] = lists[0];
        light_where[1] = lists[1];
        s2_lights_pending = 1;
        return 0;
    }
    light_store(lists, r);
    return 1;
}
/* At 0xA0AA3262, the changed lights; 1: go to 0xA0AA3378. */
int s2_lights_changed(void)
{
    if (!light_mode()) return 0;
    const uint32_t sp = g_esp, lists[2] = {sp + 0x30, sp + 0x3C};
    light_result r;
    int done = light_run(0, MEM32(g_edi + 0x68), (int32_t)MEM32(g_edi + 0x64), MEM32(sp + 0x128), MEM32(sp + 0x12C),
                         MEM32(sp + 0x130), lists, &r);
    if (!light_finish(done, lists, &r)) return 0;
    if (r.added) MEM8(sp + 0x12) = 1;
    g_ecx = (g_ecx & 0xFFFFFF00u) | MEM8(sp + 0x12);
    return 1;
}
/* At 0xA0AA02A6, all lights; 1: go to 0xA0AA039C. */
int s2_lights_all(void)
{
    if (!light_mode()) return 0;
    const uint32_t bp = g_ebp, lists[2] = {bp - 0x50, bp - 0x44};
    light_result r;
    int done = light_run(MEM32(g_esi + 0x58), 0, (int32_t)MEM32(g_esi + 0x54), MEM32(bp + 0x10), MEM32(bp + 0x14),
                         MEM32(bp + 0x18), lists, &r);
    return light_finish(done, lists, &r);
}
/* At the end of a lifted loop in check mode. */
void s2_lights_check(void)
{
    light_result *e = &light_expect;
    int bad = 0;
    if (light_where[0] != g_esp + 0x30 && light_where[0] != g_ebp - 0x50) return;   /* the comparison of another call is waiting */
    s2_lights_pending = 0;
    for (int k = 0; k < 2; k++) {
        bad |= MEM32(light_where[k] + 8) != e->list[k].count;
        bad |= memcmp((const void *)ADDR(e->list[k].items), e->item[k], e->list[k].count * sizeof(light_item)) != 0;
    }
    light_checked++;
    if (bad && light_bad++ < 20) void_log("[lights] list differs: %u/%u lights", MEM32(light_where[0] + 8), e->list[0].count);
    if (light_checked <= 1 || !(light_checked & 0x3FFF)) void_log("[lights] checked %u lists, %u differ", light_checked, light_bad);
}
