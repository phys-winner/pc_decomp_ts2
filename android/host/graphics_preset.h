#ifndef S2_GRAPHICS_PRESET_H
#define S2_GRAPHICS_PRESET_H
#include <stdint.h>
typedef struct {
    uint32_t app_get,apply,text_begin,text_end;
    uint16_t manager_slot,get_slot,set_slot;
} s2_graphics_binding;
typedef int (*s2_graphics_guard)(void *);
const s2_graphics_binding *s2_graphics_binding_current(void);
void s2_graphics_preset_init(const char *user_props);
void s2_graphics_choices_tick(void);
int s2_graphics_preset_active(void);
int s2_graphics_preset_pending(void);
int s2_graphics_preset_desired(void);
int s2_graphics_preset_apply(int on,int resume,s2_graphics_guard guard,void *scope);
/* Owner pump: -1 for incomplete native apply, 0 for rejected save, 1 for committed. */
int s2_graphics_preset_user_try(int on,s2_graphics_guard guard,void *scope);
int s2_graphics_preset_user_apply(int on,s2_graphics_guard guard,void *scope);
#endif
