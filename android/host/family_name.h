#ifndef S2_FAMILY_NAME_H
#define S2_FAMILY_NAME_H
#include <stdint.h>
/* The household name on the original family card and lot dialog, editable by touch in all editions (family_name.c).
 * Guest owner thread only; x and y are screen pixels. value holds S2_TEXT_BYTES+1 bytes. */
enum {
    S2_FAMILY_NAME_LIMIT=18,        /* "Enter Family Name" of the original family creation */
    S2_FAMILY_NAME_KIND=1|16|131072 /* pick result: UI, text, and no mouse press (TouchLayer.TEXT_LABEL) */
};
int s2_family_name_hit(uint32_t manager,uint32_t root,int x,int y);
/* Opens the editing session; a new read ends the previous one. */
int s2_family_name_read(uint32_t manager,uint32_t root,int x,int y,uint8_t *value,unsigned *length);
int s2_family_name_active(void);
/* Ends the session. S2_SLIDER_CHANGED, _LIMIT (nothing to change), _REJECTED (the card shows something else now). */
unsigned s2_family_name_write(uint32_t manager,uint32_t root,const uint8_t *value,unsigned length);
#endif
