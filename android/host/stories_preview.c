/* Owned-object cursor freeze shared by the Stories editions. Original movement
 * resumes only after the same held object's explicit preview approval. */
#include "host.h"
#include "stories_originals.h"
#include "controls_binding.h"
#include "stories_preview.h"
#include "sims2_settings.h"
#include <stdatomic.h>
typedef struct {uint32_t move,quantize,anchor;uint16_t move_slot,quantize_slot,anchor_slot,tool_point,hand_point,container,valid;} preview_binding;
static const preview_binding preview_bindings[]={
    {0x4CF42D,0x4CAA1E,0x4CD4F2,0x118,0xE4,0x158,0x68,0x64,0x74,0x81},
    {0x4C4DA8,0x4C066E,0x4C305F,0x114,0xE0,0x150,0x68,0x64,0x74,0x81},
    {0x4B822B,0x4B3D6B,0x4B6562,0x10C,0xE0,0x148,0x68,0x64,0x74,0x81}
};
static void_fn preview_move_original,preview_quantize_original,preview_anchor_original;
static _Atomic uint32_t preview_approved;
static uint32_t preview_tool,preview_hand,preview_object;
int s2_preview_frozen_state(unsigned state,uint32_t object,uint32_t approved)
{return state==3&&object&&object!=approved;}
void s2_preview_reset(void){preview_approved=0;}
void s2_preview_approve(uint32_t object){preview_approved=object;}
void s2_preview_publish(uint32_t tool,uint32_t hand,uint32_t object)
{
    if(tool!=preview_tool||hand!=preview_hand||object!=preview_object){
        preview_tool=tool;preview_hand=hand;preview_object=object;preview_approved=0;
    }
}
static int preview_scope(uint32_t tool,int quantize)
{
    const s2_control_binding *b=s2_controls_binding();
    if(!b||!void_vm_readable(b->owner_global,4))return 0;
    uint32_t owner=MEM32(b->owner_global);
    if(!owner||!void_vm_readable(owner,0x74)||MEM32(owner)!=b->owner_vt)return 0;
    uint32_t iface=MEM32(owner+b->owner_scene);if(iface<0xE8)return 0;
    s2_tool_scope scope;
    if(!s2_tools_snapshot(b,iface-0xE8,&scope)||scope.tool!=tool||scope.kind!=2||
       (scope.context!=S2_TOUCH_BUY&&scope.context!=S2_TOUCH_BUILD))return 0;
    s2_preview_publish(tool,scope.selection,scope.object);
    if(quantize)return 1; /* Same stationary pickup rule as Base. */
    return s2_preview_frozen_state(MEM32(scope.selection+b->tools->hand_state),scope.object,preview_approved);
}
static void preview_move_hook(void)
{
    void_regs saved;void_regs_save(&saved);int frozen=preview_scope(g_ecx,0);void_regs_load(&saved);
    if(frozen){g_eax=(g_eax&~255u)|1u;g_esp+=8;return;}
    preview_move_original();
}
static void preview_quantize_hook(void)
{
    void_regs saved;void_regs_save(&saved);int block=preview_scope(g_ecx,1);void_regs_load(&saved);
    if(block){g_eax=(g_eax&~255u)|1u;g_esp+=8;return;}
    preview_quantize_original();
}
static void preview_anchor_hook(void)
{
    void_regs saved;void_regs_save(&saved);uint32_t tool=g_ecx,slot=g_esp+4;
    int frozen=preview_scope(tool,0);void_regs_load(&saved);
    if(!frozen){preview_anchor_original();return;}
    const preview_binding *p=preview_bindings+s2_edition()->id-S2_EDITION_CS;
    uint32_t hand=preview_hand;
    /* Original undo record, not the current finger/hover WorldLocation. A
     * contained object or an invalid record has no safe world anchor. */
    if(!void_vm_readable(hand,p->valid+1)||!MEM8(hand+p->valid)||
       MEM32(hand+p->container)||!void_vm_writable(tool+p->tool_point,12)||
       !void_vm_writable(slot,4)){
        g_eax=(g_eax&~255u)|1u;g_esp+=8;return;
    }
    uint32_t argument=MEM32(slot);
    memcpy(GPTR(tool+p->tool_point),GPTR(hand+p->hand_point),12);
    MEM32(slot)=tool+p->tool_point;preview_anchor_original();MEM32(slot)=argument;
}
void s2_preview_hooks_init(void)
{
    static int initialized;if(initialized)return;
    unsigned ed=s2_edition()->id;if(ed<S2_EDITION_CS||ed>S2_EDITION_LS)return;
    const s2_control_binding *b=s2_controls_binding();const preview_binding *p=preview_bindings+ed-S2_EDITION_CS;
    if(!b||!b->tools||!void_vm_readable(b->tools->object_vt,p->anchor_slot+4)||
        MEM32(b->tools->object_vt+p->move_slot)!=p->move||MEM32(b->tools->object_vt+p->quantize_slot)!=p->quantize||
        MEM32(b->tools->object_vt+p->anchor_slot)!=p->anchor)return;
    preview_move_original=s2_original_find(p->move);preview_quantize_original=s2_original_find(p->quantize);
    preview_anchor_original=s2_original_find(p->anchor);
    if(!preview_move_original||!preview_quantize_original||!preview_anchor_original){void_log("[preview] movement/anchor freeze disabled: original dispatch missing");return;}
    initialized=1;void_dispatch_add(p->move,preview_move_hook);void_dispatch_add(p->quantize,preview_quantize_hook);void_dispatch_add(p->anchor,preview_anchor_hook);
    void_log("[preview] owned-object movement, stationary rotation and undo-anchor guards installed for %s",s2_edition()->distribution);
}
