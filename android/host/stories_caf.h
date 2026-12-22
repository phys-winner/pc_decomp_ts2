#ifndef S2_STORIES_CAF_H
#define S2_STORIES_CAF_H
#include <stdint.h>
#include "edition_binding.h"
struct s2_control_binding;
typedef struct {
    uint32_t editor,paint,procedure;
    uint16_t resource,ready,closing,procedure_offset;
    uint32_t projector;uint16_t projector_flags; /* Planar projector: draw method and flags field. */
} s2_caf_binding;
const s2_caf_binding *s2_caf_binding_for(enum s2_edition_id);
int s2_caf_ready(const struct s2_control_binding *,uint32_t,uint32_t,uint32_t);
int s2_caf_rotation(const s2_caf_binding *,uint32_t,uint32_t,uint32_t);
/* Framing only: the shown editor, also under a dialog (s2_caf_ready is the input rule). */
int s2_caf_view(const struct s2_control_binding *,uint32_t editor);
uint32_t s2_controls_caf_view(void);
void s2_stories_caf_reframe(uint32_t editor);
/* framed() tells whether the shifted Create-A-Family frame (caf_frame.h) is in use. */
void s2_caf_mirror_init(enum s2_edition_id,uint32_t (*framed)(void));
#endif
