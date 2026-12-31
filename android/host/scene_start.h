#ifndef S2_SCENE_START_H
#define S2_SCENE_START_H
#include <stdint.h>
void s2_scene_start_init(void);
uint32_t s2_ui_scene_startup_window(void); /* the 3D window that is painting its first frames, or 0 */
int s2_scene_paint_known(void);            /* the paint was found: s2_scene_painting() is meaningful */
int s2_scene_painting(void);               /* the game draws or clears from inside the 3D window's paint */
#endif
