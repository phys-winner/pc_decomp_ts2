/* The black frames between a loading picture and the world, in every edition.
 *
 * The game's 3D window (cTSWinSceneGraph, slot +194h, Life Stories +15Ch) counts its
 * paints. While the game object still asks for black frames, a paint ends by clearing
 * the whole back buffer to black, over the scene it has just drawn: paints 0-2 draw the
 * complete world to warm up its caches, paint 3 posts "scene ready" and draws nothing.
 * A PC is through in a few hundredths of a second each. On a phone each takes up to a second, so the
 * player looks at a black screen for 2.5-5 s. d3d9_device.c keeps the loading picture
 * for those frames; the game still draws and counts them.
 *
 * Only the first four paints of a window qualify. A black screen the game wants later
 * (fades, cutscenes) has a higher count and is shown. */
#include "host.h"
#include "edition_binding.h"
#include "scene_start.h"
enum { SCENE_START_PAINTS = 4 };
typedef struct { uint32_t table, slot, paint, count; } scene_binding;
static const scene_binding scene_bindings[] = {
    [S2_EDITION_BASE] = { 0xA0DD89FC, 0x194, 0xA05B9C09, 0x15C },
    [S2_EDITION_CS] = { 0x011B6290, 0x194, 0x00593C11, 0x154 },
    [S2_EDITION_PS] = { 0x0113FE98, 0x194, 0x00583B47, 0x154 },
    [S2_EDITION_LS] = { 0x01092EB8, 0x15C, 0x00566EA1, 0x154 },
};
static const scene_binding *scene_current;
static void_fn scene_original;
static _Thread_local uint32_t scene_window;

int s2_scene_painting(void) { return scene_window != 0; }
int s2_scene_paint_known(void) { return scene_current != NULL; }

uint32_t s2_ui_scene_startup_window(void)
{
    const scene_binding *b = scene_current;
    uint32_t window = scene_window;
    return b && window && void_vm_readable(window, b->count + 4) && MEM32(window) == b->table &&
        MEM32(window + b->count) < SCENE_START_PAINTS ? window : 0;
}

/* The guest can paint again from inside a paint: keep the scope nested. */
static void scene_paint_hook(void)
{
    uint32_t previous = scene_window;
    scene_window = g_ecx;
    scene_original();
    scene_window = previous;
}

void s2_scene_start_init(void)
{
    if (scene_current) return;
    const scene_binding *b = scene_bindings + s2_edition()->id;
    if (void_vm_readable(b->table + b->slot, 4) && MEM32(b->table + b->slot) == b->paint)
        scene_original = void_dispatch_find(b->paint);
    if (!scene_original) { void_log("[loading] the 3D window's paint was not found: its black first frames are shown"); return; }
    void_dispatch_add(b->paint, scene_paint_hook);
    scene_current = b;
}
