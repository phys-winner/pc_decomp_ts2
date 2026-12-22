#ifndef S2_STORIES_WIDGETS_H
#define S2_STORIES_WIDGETS_H
#include <stdint.h>
typedef struct {
    uint32_t editor_vt,paragraph_vt,bar_window_vt,bar_inner_vt,bar_iface_vt,bar2_window_vt,bar2_inner_vt;
    uint32_t position_get,position_set,catalog_set;
    uint16_t editor_bar,editor_dialog_bar,editor_line,editor_visible,editor_line_height,refresh_slot;
    uint32_t catalog_button_vt;
} s2_widget_binding;
typedef int (*s2_widget_guard)(void *);
/* Guest pointers stay on the input owner. Public fling tokens are separate nonces. */
uint32_t s2_widgets_target(const s2_widget_binding *,uint32_t,uint32_t,uint32_t,uint32_t,int,int,int *);
int s2_widgets_editor(const s2_widget_binding *,uint32_t,int,s2_widget_guard,void *);
int s2_widgets_catalog(const s2_widget_binding *,uint32_t,int,s2_widget_guard,void *);
const s2_widget_binding *s2_widgets_binding(void);
int s2_widgets_hold(const s2_widget_binding *,uint32_t,int,uint32_t *,uint32_t *);
void s2_widgets_drop(uint32_t,uint32_t);
int s2_widgets_bar(const s2_widget_binding *,uint32_t,uint32_t,uint32_t,uint32_t);
#endif
