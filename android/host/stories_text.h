#ifndef S2_STORIES_TEXT_H
#define S2_STORIES_TEXT_H
#include <stdint.h>
typedef struct s2_editor_api {
    uint32_t primary,secondary,iid,qi,get,length,set;
} s2_editor_api;
typedef struct {
    s2_editor_api editors[3];
    uint32_t string,focus;
    uint16_t refresh_slot,string_set_slot;
} s2_text_binding;
const s2_text_binding *s2_text_binding_current(void);
const s2_editor_api *s2_text_editor_api(const s2_text_binding *,uint32_t);
int s2_text_interface(const s2_text_binding *,uint32_t,const s2_editor_api *);
int s2_text_editable(const s2_text_binding *,uint32_t);
int s2_text_valid_utf8(const uint8_t *,unsigned);
int s2_text_get_shared(const s2_text_binding *,uint32_t,uint32_t,uint8_t[513],unsigned *);
int s2_text_set_shared(const s2_text_binding *,uint32_t,uint32_t,uint32_t,unsigned);
#endif
