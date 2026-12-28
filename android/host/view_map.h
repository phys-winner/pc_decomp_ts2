#ifndef S2_VIEW_MAP_H
#define S2_VIEW_MAP_H
#include <stdint.h>
/* The renderers keep the aspect of the picture (s2r_fit): in split screen it has bars above and below or at the sides.
 * Java counts a position from the corner of the window, the game from the corner of the picture. Without bars every
 * value passes unchanged. One snapshot serves a whole call; the window can have another size in the next one. */
void s2r_fit(uint32_t sw, uint32_t sh, uint32_t dw, uint32_t dh, int32_t *x, int32_t *y, int32_t *w, int32_t *h);
struct view_map { int bars, width, height, x, y, w, h; };   /* the window, and the picture in it */
static inline void view_fit(struct view_map *v, int w, int h, int width, int height)
{
    *v = (struct view_map){0};
    if (w <= 0 || h <= 0 || width <= 0 || height <= 0) return;
    v->width = width; v->height = height;
    s2r_fit((uint32_t)w, (uint32_t)h, (uint32_t)width, (uint32_t)height, &v->x, &v->y, &v->w, &v->h);
    v->bars = v->w > 0 && v->h > 0 && (v->w != width || v->h != height);
}
static inline float view_axis(float at, int window, int offset, int size)
{
    if (size == window) return at;
    float p = (at * window - offset) / size, near = 1.0f / size;   /* a border point, rounded on its way through Java */
    return p < 0 && p >= -near ? 0 : p > 1 && p <= 1 + near ? 1 : p;
}
/* Returns 0 for a point beside the picture; x and y are then outside 0..1. */
static inline int view_in(const struct view_map *v, float *x, float *y)
{
    if (!v->bars) return 1;
    *x = view_axis(*x, v->width, v->x, v->w); *y = view_axis(*y, v->height, v->y, v->h);
    return *x >= 0 && *x <= 1 && *y >= 0 && *y <= 1;
}
static inline void view_out(const struct view_map *v, float *x, float *y)
{
    if (!v->bars) return;
    if (v->w != v->width) *x = (*x * v->w + v->x) / v->width;
    if (v->h != v->height) *y = (*y * v->h + v->y) / v->height;
}
/* A mouse or a pen can press beside the picture. The cursor waits at the edge there, and the press must not reach what
 * the edge shows. A press that began in the picture is released everywhere. Every absolute or relative move sets
 * pointer_in_bar. One user per engine: android_main.c or stories_controls.c. */
static _Atomic int pointer_in_bar;
static _Atomic unsigned pointer_dropped;
static inline int pointer_button(int button, int down)
{
    if (button < 0 || button >= 8) return 1;   /* input.c ignores it */
    unsigned bit = 1u << button;
    if (down && pointer_in_bar) { pointer_dropped |= bit; return 0; }
    if (!down && (pointer_dropped & bit)) { pointer_dropped &= ~bit; return 0; }
    pointer_dropped &= ~bit; return 1;
}
#endif
