/* Optional contracts outside the shared Stories presentation hooks.
 * Bound startup, movie, projection and cinematic hooks live in
 * stories_features.c. Unbound touch/Extender accelerators still defer to
 * the original game; these stubs mean "no host override". */
#ifdef VOID_LIFESTORIES
#include "host.h"
#include "preview_budget.h"
#include "sims2_settings.h"
#include "stories_controls.h"
#include "settings_policy.h"
#include "frame_stats.h"
#include "sims2_extender.h"
#include "sims2_window_search.h"

void void_android_renderer_failed(const char *reason, int lost, int recorded)
{
    void_log("[stories] renderer failed: %s lost=%d recorded=%d", reason ? reason : "unknown", lost, recorded);
#ifdef VOID_ANDROID_APP
    extern void s2_stories_renderer_failed(const char *, int, int);
    s2_stories_renderer_failed(reason, lost, recorded);
#endif
}
void void_android_gpu_strings(const char *renderer, const char *version)
{ s2_frame_stats_gpu_set(renderer,version);void_log("[lifestories] GPU: %s / %s",renderer?renderer:"unknown",version?version:"unknown"); }

unsigned s2_extender_flags;
const char s2_extender_downloads_dir[] = "Downloads";
const char *s2_extender_download_name(unsigned index) { (void)index; return NULL; }
const char *s2_extender_download_path(const char *name) { (void)name; return NULL; }
void s2_extender_note_package_open(const char *path) { (void)path; }
#ifdef VOID_ANDROID_APP
void lifestories_native_size(int *w,int *h);
/* The screen of the start, in landscape, as in Legacy and Castaway (s2_settings_init). The game's canvas is made for it
 * and stays: in split screen the renderers fit the picture into the window. With the size of the window the layout of
 * dialogs and the sizes of the render targets no longer matched the canvas. */
static int screen_w,screen_h;
void s2_stories_screen_start(void)
{
    int w,h; lifestories_native_size(&w,&h);
    screen_h=w<h?w:h; screen_w=w<h?h:w;
}
void s2_physical_size(int *w, int *h)
{
    if(!screen_w) { lifestories_native_size(w,h); return; }
    *w=screen_w; *h=screen_h;
}
#else
void s2_stories_screen_start(void) {}
void s2_physical_size(int *w, int *h) { *w = 1280; *h = 720; }
#endif
void s2_stories_resolution(int *w, int *h);
void s2_game_resolution(int *w, int *h) { s2_stories_resolution(w, h); }
/* Guest windows use the selected logical canvas without the CS root transform. */
double s2_stories_ui_factor(void);
int s2_stories_ui_scaled_draw(void);
int s2_stories_ui_drawing(void);
double s2_ui_factor(void) { return s2_stories_ui_factor(); } /* 1.0 without the adaptive interface */
int s2_render_scale(void) { return s2_policy_render_scale(); }
int s2_fps_limit(void) { return s2_policy_fps_limit(); }
int s2_render_upscaler(void) { return s2_policy_upscaler(); }
int s2_render_aa(void) { return s2_policy_aa(); }
int s2_render_msaa(void) { return s2_policy_msaa(); }
int s2_ui_drawing(void) { return s2_stories_ui_drawing(); }
int s2_ui_scaled_draw(void) { return s2_stories_ui_scaled_draw(); }
int s2_ui_filter(void) { return s2_policy_test_filter(s2_policy_ui_filter()); }
int s2_ui_fsr(void) { return s2_policy_ui_filter()==1; }
int s2_ui_scene_hold_allowed(void) { return s2_controls_scene_hold(); }
int s2_touch_camera_projection(float projection[3]) { return s2_controls_camera_projection(projection); }
void s2_load_present(uint64_t work_ns) { (void)work_ns; }
void s2_fit_tick(void) {}
void s2_touch_barrier(unsigned serial) { (void)serial; }
void s2_touch_pump(void) { s2_controls_pump(); }
uint32_t s2_touch_tool_handler(void) { return 0; } /* the game has its own way to the tool manager */
void s2_preview_frame_submitted(void) {s2_preview_budget_frame();}
int s2_preview_pending(void) { return 0; }
void s2_preview_input_pending(void) {s2_preview_budget_input();}
void s2_preview_tick(void) {}
const s2_window_binding s2_base_window_binding = { .edition = "lifestories-unbound" };
s2_window_state s2_base_window_state;
void s2_window_present(const s2_window_binding *binding, s2_window_state *state, unsigned frame)
{ (void)binding; (void)state; (void)frame; }
#endif
