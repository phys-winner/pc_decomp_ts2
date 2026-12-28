#ifndef S2_UI_TIPS_H
#define S2_UI_TIPS_H
#include <stdint.h>
/* The original's button tooltips by touch, in all editions (ui_tips.c). Any thread. */
int s2_ui_tip_request(int x,int y,int hold);
/* Guest owner thread, once per input pump. */
void s2_ui_tip_pump(uint32_t manager,uint32_t root);
/* Guest owner thread, after the module's dispatch is ready: labels over the lot follow the interface scale. */
void s2_world_label_install(void);
#endif
