/* Typed bindings: build/gen114/parityport/control-witnesses.json.
 * Flags name actual admitted operations; missing types never inherit CS VAs. */
#include "controls_binding.h"
#include "host.h"
static const s2_text_binding cs_text={{{0x11cdbd8,0x11cda48,0x231a1c57,0x6e59d9,0xe5d705,0x6e95e1,0x6ea303},{0x11d12f0,0x11d1258,0x21335c59,0x701666,0x40ccec,0x40ced4,0x702746},{0x11cc370,0x11cc340,0xc12cea13,0x6d6b12,0x40ccec,0x40ced4,0x40deff}},0x12b53a0,0x709131,0x1a4,0x10,0x110};
static const s2_text_binding ps_text={{{0x1157110,0x1156f80,0x231a1c57,0x6ca3b6,0x5e132f,0x6ce0ba,0x6cedf6},{0x115a910,0x115a878,0x21335c59,0x6e628d,0x5de132,0x40cf68,0x6e736d},{0x1155830,0x1155800,0xc12cea13,0x6bb48c,0x5de132,0x40cf68,0x40dfa2}},0x1238e70,0x6edd7d,0x1a4,0x10,0x110};
static const s2_text_binding ls_text={{{0x10a6a28,0x10a68a8,0x231a1c57,0x6968e1,0xdbe58d,0x69a445,0x69b158},{0x10a9e10,0x10a9d78,0x21335c59,0x6b2535,0xdbe589,0x40cfa0,0x6b3733},{0x10a52f8,0x10a52c8,0xc12cea13,0x6879bc,0xdbe589,0x40cfa0,0x40ddf7}},0x1183048,0x6ba188,0x16c,0x10,0xfc};
static const s2_catalog_binding cs_catalog={0x11beb68,0x11b94a8,0x11b9448,0x11b9524,0x60344e,0x5af7f1,0xe427a6,0x164,0x168,0x18c,0x154,0x1,0x0,0x11cb600,0x0BD78A90u,0x64,0x54,0x5a4331};
static const s2_catalog_binding ps_catalog={0x1148030,0x1142da8,0x1142d50,0x1142e24,0x5ef09b,0x59e47b,0xdd60e5,0x164,0x168,0x18c,0x154,0x1,0x0,0x1154cb8,0x0BD78A90u,0x64,0x54,0x598418};
static const s2_catalog_binding ls_catalog={0x1098e88,0x1094d78,0x1094d20,0x1094df4,0x5c2ba2,0x579182,0xd65155,0x15c,0x160,0x184,0x154,0x3,0x1,0x10a46b8,0x0BD78A90u,0x38,0xE4,0x5c2ba2};
static const s2_tool_binding cs_tools={0x11BF478,0x60A25C,0x11A13D8,0x11A59F8,0x11A47E8,0x4C7F54,0x4C7F3C,0x4C91ED,
    {[2]=0x11ACBD8,[3]=0x11ACBF4,[4]=0x11ACBE0,[11]=0x11ACBF8},0xF0,0x70,0x58,0x60,0x54,0x58};
static const s2_tool_binding ps_tools={0x1148940,0x5F5DB9,0x112BC20,0x112FB68,0x112E9F8,0x4BF008,0x4BEFF0,0x4C0016,
    {[2]=0x1136598,[3]=0x11365B0,[8]=0x1136528,[9]=0x1136528,[11]=0x11365B4},0xEC,0x70,0x58,0x60,0x54,0x58};
static const s2_tool_binding ls_tools={0x109968C,0x5C9DFB,0x1081DE8,0x1085840,0x10846D8,0x4B272F,0x4B2717,0x4B3735,
    {[2]=0x108B860,[3]=0x108B878,[4]=0x108B868,[8]=0x108B6BC,[9]=0x108B6BC,[11]=0x108B87C},0xE0,0x70,0x58,0x60,0x54,0x58};
static const s2_widget_binding cs_widgets={0x11CDBD8,0x11CE1A8,0x11D1950,0x11D1918,0x11D18C8,0x11D1610,0x11D15A8,
    0x7058DA,0x705900,0x702DC9,0x1FC,0x2B8,0x190,0x18C,0x1F0,0x1A4,0x11CB600};
static const s2_widget_binding ps_widgets={0x1157110,0x11576E0,0x115AF70,0x115AF38,0x115AEE8,0x115AC30,0x115ABC8,
    0x6EA517,0x6EA53D,0x6E79F0,0x1FC,0x2B8,0x190,0x18C,0x1F0,0x1A4,0x1154CB8};
static const s2_widget_binding ls_widgets={0x10A6A28,0x10A6F88,0x10AA468,0x10AA430,0x10AA3E0,0x10AA160,0x10AA0F8,
    0x6B68F4,0x6B691A,0x6B3E05,0x1E8,0x2A0,0x17C,0x178,0x1DC,0x16C,0x10A46B8};
static const s2_control_binding editions[] = {
    { .edition=S2_EDITION_CS, .enabled=S2_CONTROL_CAF|S2_CONTROL_TARGETS|S2_CONTROL_UI|S2_CONTROL_CAMERA|S2_CONTROL_PIE|S2_CONTROL_PIE_NEAR|S2_CONTROL_WIDGETS|S2_CONTROL_PREVIEW|S2_CONTROL_CATALOG|S2_CONTROL_TEXT|S2_CONTROL_PIE_CANCEL,
      .manager_vt=0x011D2300u,.manager_init_vt=0x011D22CCu,.manager_init=0x00708A93u,.manager_shutdown=0x00708B5Bu,.manager_run_modal=0x00709813u,
      .root_vt=0x011CA0D0u,.concrete_root_vt=0x011CC088u,.root_paint=0x006CA77Eu,.root_pick=0x006CB8D4u,
      .scene_vt=0x011B6290u,.scene_paint=0x00593C11u,.button_vt=0x011CA9E8u,.menu_button_vt=0x011CB600u,.pie_vt=0x011B4A10u,
      .root_pick_slot=0xC0,.window_flags=0xD8,.manager_root=0x40,.manager_capture=0x30,.manager_modal=0x38,.manager_depth=0x17C,
      .scene_game=0xF4,.game_camera=0xD4,.scene_paint_slot=0x194,
      .owner_global=0x014440ECu,.owner_vt=0x011ACC80u,.live_mode_vt=0x011ACBD8u,
      .owner_mode=0x3C,.owner_requested=0x40,.owner_mode_object=0x58,.owner_scene=0x6C,.scene_interface=0xE8,
      .alternate_camera={0x11F70E8,0x11F7180,0x11F71B0,0x9DDE60,0x468},
      .town_camera={0x11F6EF8,0x11F6F90,0x11F6FC0,0x9DD300,0x484},
      .view_vt=0x0129D040u,.camera_entry_vt=0x011F7390u,.camera_vt=0x011F7418u,.camera_layout_vt=0x011F7458u,
      .camera_setter=0x009DEEA0u,.camera_basis=0x00CD80D0u,.rotate_vector=0x00E45CC0u,.camera_adjust=0x4BC,.camera_basis_slot=0x2C,.window_destroy_slot=0x2A8,.camera_layout=&s2_stories_camera_layout,.widgets=&cs_widgets,.tools=&cs_tools,.catalog=&cs_catalog,.text=&cs_text },
    { .edition=S2_EDITION_PS, .enabled=S2_CONTROL_CAF|S2_CONTROL_TARGETS|S2_CONTROL_UI|S2_CONTROL_CAMERA|S2_CONTROL_PIE|S2_CONTROL_PIE_NEAR|S2_CONTROL_WIDGETS|S2_CONTROL_PREVIEW|S2_CONTROL_CATALOG|S2_CONTROL_TEXT|S2_CONTROL_PIE_CANCEL,
      .manager_vt=0x0115B920u,.manager_init_vt=0x0115B8ECu,.manager_init=0x006ED6DFu,.manager_shutdown=0x006ED7A7u,.manager_run_modal=0x006EE574u,
      .root_vt=0x01153788u,.concrete_root_vt=0x01155548u,.root_paint=0x006AF125u,.root_pick=0x006B027Bu,
      .scene_vt=0x0113FE98u,.scene_paint=0x00583B47u,.button_vt=0x011540A0u,.menu_button_vt=0x01154CB8u,.pie_vt=0x0113E608u,
      .root_pick_slot=0xC0,.window_flags=0xD8,.manager_root=0x40,.manager_capture=0x30,.manager_modal=0x38,.manager_depth=0x17C,
      .scene_game=0xF4,.game_camera=0xD0,.scene_paint_slot=0x194,
      .owner_global=0x013B865Cu,.owner_vt=0x01136638u,.live_mode_vt=0x01136598u,
      .owner_mode=0x3C,.owner_requested=0x40,.owner_mode_object=0x58,.owner_scene=0x6C,.scene_interface=0xE8,
      .alternate_camera={0x117EFD0,0x117F068,0x11AA224,0x9AA990,0x464},
      .town_camera={0x117EE50,0x117EEE8,0x117EF24,0x9A9F40,0x484},
      .view_vt=0x01222C58u,.camera_entry_vt=0x0117F260u,.camera_vt=0x0117F2E8u,.camera_layout_vt=0x0117F318u,
      .camera_setter=0x009AB9C0u,.camera_basis=0x00C68190u,.rotate_vector=0x00DD9620u,.camera_adjust=0x4BC,.camera_basis_slot=0x2C,.window_destroy_slot=0x2A8,.camera_layout=&s2_stories_camera_layout,.widgets=&ps_widgets,.tools=&ps_tools,.catalog=&ps_catalog,.text=&ps_text },
    { .edition=S2_EDITION_LS, .enabled=S2_CONTROL_CAF|S2_CONTROL_TARGETS|S2_CONTROL_UI|S2_CONTROL_CAMERA|S2_CONTROL_PIE|S2_CONTROL_PIE_NEAR|S2_CONTROL_WIDGETS|S2_CONTROL_PREVIEW|S2_CONTROL_CATALOG|S2_CONTROL_TEXT|S2_CONTROL_PIE_CANCEL,
      .manager_vt=0x010AAD70u,.manager_init_vt=0x010AAD3Cu,.manager_init=0x006B9AEAu,.manager_shutdown=0x006B9BB2u,.manager_run_modal=0x006BA90Du,
      .root_vt=0x010A3240u,.concrete_root_vt=0x010A5048u,.root_paint=0x0067BAD5u,.root_pick=0x0067C969u,
      .scene_vt=0x01092EB8u,.scene_paint=0x00566EA1u,.button_vt=0x010A3AB0u,.menu_button_vt=0x010A46B8u,.pie_vt=0x01091748u,
      .root_pick_slot=0x9C,.window_flags=0xD8,.manager_root=0x40,.manager_capture=0x30,.manager_modal=0x38,.manager_depth=0x17C,
      .scene_game=0xF4,.game_camera=0xD0,.scene_paint_slot=0x15C,
      .owner_global=0x012EB7A4u,.owner_vt=0x0108B900u,.live_mode_vt=0x0108B860u,
      .owner_mode=0x3C,.owner_requested=0x40,.owner_mode_object=0x58,.owner_scene=0x6C,.scene_interface=0xE8,
      .alternate_camera={0x10CDA18,0x10CDA74,0x10CDAA8,0x95E600,0x464},
      .town_camera={0x10CD8B0,0x10CD938,0x10CD96C,0x95DBD0,0x484},
      .view_vt=0x0116D028u,.camera_entry_vt=0x010CDC58u,.camera_vt=0x010CDCF0u,.camera_layout_vt=0x010CDD24u,
      .camera_setter=0x0095F600u,.camera_basis=0x00BFC230u,.rotate_vector=0x00D68730u,.camera_adjust=0x4BC,.camera_basis_slot=0x30,.window_destroy_slot=0x270,.camera_layout=&s2_stories_camera_layout,.widgets=&ls_widgets,.tools=&ls_tools,.catalog=&ls_catalog,.text=&ls_text },
};
const s2_control_binding *s2_controls_binding(void)
{
    for (unsigned i=0;i<sizeof editions/sizeof *editions;++i)
        if (editions[i].edition==s2_edition()->id) return editions+i;
    return 0;
}
uint32_t s2_controls_camera_base(const s2_control_binding *b,uint32_t entry,int town,uint32_t *setter)
{
    if(!b||!setter||!entry||!void_vm_readable(entry,4))return 0;
    s2_camera_type primary={b->camera_entry_vt,b->camera_vt,b->camera_layout_vt,b->camera_setter,b->camera_adjust};
    const s2_camera_type *types[]={&primary,&b->alternate_camera,&b->town_camera};
    for(unsigned i=0;i<3;++i){
        const s2_camera_type *t=types[i];if((i==2)!=!!town||!t->entry||MEM32(entry)!=t->entry||entry<=t->adjustment)continue;
        uint32_t camera=entry-t->adjustment;
        if(!void_vm_writable(camera,t->adjustment)||MEM32(camera)!=t->base||MEM32(camera+4)!=t->layout||
           !void_vm_readable(t->layout+8,4)||MEM32(t->layout+8)!=t->adjustment-4||!void_vm_readable(t->base+12,4)||
           MEM32(t->base+12)!=t->setter||!void_dispatch_find(t->setter))return 0;
        *setter=t->setter;return camera;
    }
    return 0;
}
