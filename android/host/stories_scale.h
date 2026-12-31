#ifndef S2_STORIES_SCALE_H
#define S2_STORIES_SCALE_H
void s2_stories_scale_start(int requested);
int s2_stories_scale_value(void);
void s2_stories_scale_resolution(int *,int *);
int s2_stories_scale_apply(int requested);
#include <stdint.h>
/* Adaptive interface: UI-only factor over the retained logical desktop. */
double s2_stories_ui_factor(void);
int s2_stories_ui_scaled_draw(void);
int s2_stories_ui_drawing(void); /* the interface is painted now, not the 3D window */
int s2_stories_recent_pixel(int32_t lx,int32_t ly,int32_t *x,int32_t *y);
double s2_stories_compact(int w,int h,int pw,int ph,int scale,int *lw,int *lh);
int s2_stories_fit_tick(uint32_t root,int play);
int s2_stories_loading(void); /* the loading screen of a lot or the town is shown */
int s2_stories_modal_panel(uint32_t manager,uint32_t root,uint32_t window); /* a HUD flyout that keeps the layout */
int s2_stories_modal_fit(uint32_t manager,uint32_t root,uint32_t window);
void s2_stories_adaptive_init(void);
#endif
