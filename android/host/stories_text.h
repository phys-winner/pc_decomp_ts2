#ifndef S2_STORIES_TEXT_H
#define S2_STORIES_TEXT_H
#include <stdint.h>
/* A family or lot description holds up to 1000 characters (the fields' maxglyphs); premade ones come close to 200. */
enum { S2_TEXT_BYTES=4096, S2_TEXT_UNITS=2048, S2_TEXT_DEFAULT_LIMIT=128, S2_TEXT_MULTILINE=0x10000 };
typedef struct s2_editor_api {
    uint32_t primary,secondary,iid,qi,get,length,set;
} s2_editor_api;
typedef struct {
    s2_editor_api editors[3];
    uint32_t string,focus;
    uint16_t refresh_slot,string_set_slot,max_glyphs; /* max_glyphs: from the text interface of the first editor */
} s2_text_binding;
const s2_text_binding *s2_text_binding_current(void);
const s2_editor_api *s2_text_editor_api(const s2_text_binding *,uint32_t);
int s2_text_interface(const s2_text_binding *,uint32_t,const s2_editor_api *);
int s2_text_editable(const s2_text_binding *,uint32_t);
int s2_text_valid_utf8(const uint8_t *,unsigned);
int s2_text_get_shared(const s2_text_binding *,uint32_t,uint32_t,uint8_t[S2_TEXT_BYTES+1],unsigned *);
/* The field's own character limit, with S2_TEXT_MULTILINE for a field of several lines. */
unsigned s2_text_limit(uint32_t flags,uint32_t max_glyphs);
unsigned s2_text_limit_shared(const s2_text_binding *,uint32_t iface,uint32_t primary);
int s2_text_set_shared(const s2_text_binding *,uint32_t,uint32_t,uint32_t,unsigned);
#endif
