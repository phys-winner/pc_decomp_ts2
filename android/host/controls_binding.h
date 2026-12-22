#ifndef S2_CONTROLS_BINDING_H
#define S2_CONTROLS_BINDING_H
#include "edition_binding.h"
#include "camera_motion.h"
#include "stories_widgets.h"
#include "stories_tools.h"
#include "stories_catalog.h"
#include "stories_text.h"
enum { S2_CONTROL_UI=1, S2_CONTROL_CAMERA=2, S2_CONTROL_PIE=4, S2_CONTROL_TEXT=8,
       S2_CONTROL_TARGETS=16, S2_CONTROL_PREVIEW=32, S2_CONTROL_CHEATS=64, S2_CONTROL_PIE_NEAR=128,
       S2_CONTROL_WIDGETS=256, S2_CONTROL_CATALOG=512, S2_CONTROL_PIE_CANCEL=1024, S2_CONTROL_CAF=2048 };
typedef struct s2_control_binding {
    enum s2_edition_id edition;
    unsigned enabled;
    uint32_t manager_vt, manager_init_vt, manager_init, manager_shutdown, manager_run_modal;
    uint32_t root_vt, concrete_root_vt, root_paint, root_pick;
    uint32_t scene_vt, scene_paint, button_vt, menu_button_vt, pie_vt;
    uint16_t root_pick_slot, window_flags, manager_root, manager_capture, manager_modal, manager_depth;
    uint16_t scene_game, game_camera, scene_paint_slot;
    uint32_t owner_global,owner_vt,live_mode_vt;
    uint16_t owner_mode,owner_requested,owner_mode_object,owner_scene,scene_interface;
    uint32_t view_vt, camera_entry_vt, camera_vt, camera_layout_vt, camera_setter, camera_basis, rotate_vector;
    uint16_t camera_adjust, camera_basis_slot, window_destroy_slot;
    const s2_camera_layout *camera_layout;
    const s2_widget_binding *widgets;
    const s2_tool_binding *tools;
    const s2_catalog_binding *catalog;
    const s2_text_binding *text;
    s2_camera_type alternate_camera,town_camera;
} s2_control_binding;
const s2_control_binding *s2_controls_binding(void);
uint32_t s2_controls_camera_base(const s2_control_binding *,uint32_t entry,int town,uint32_t *setter);
#endif
