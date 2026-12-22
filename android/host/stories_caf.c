/* Typed original CAF editor and model-rotation window. No camera fields guessed. */
#include "host.h"
#include "controls_binding.h"
#include "stories_caf.h"
static const s2_caf_binding caf_bindings[]={
    {0x11B3540,0x566BE1,0x11B37F4,0x2B4,0x29C,0x5B0,0x164,0xF22190,0xD4},
    {0x113D1C8,0x5579C4,0x113D47C,0x2B4,0x29C,0x5B0,0x164,0xEB4B70,0xD0},
    {0x1090330,0x53B5AC,0x1090230,0x1C0,0x1A4,0x3D8,0x124,0xE41D00,0xD0}
};
const s2_caf_binding *s2_caf_binding_for(enum s2_edition_id edition)
{return edition>=S2_EDITION_CS&&edition<=S2_EDITION_LS?caf_bindings+edition-S2_EDITION_CS:0;}
int s2_caf_ready(const s2_control_binding *b,uint32_t editor,uint32_t manager,uint32_t root)
{
    const s2_caf_binding *c=b?s2_caf_binding_for(b->edition):0;
    if(!c||!editor||!manager||!root||!void_vm_readable(editor,c->closing+4)||MEM32(editor)!=c->editor||
       !void_vm_readable(manager,0x180)||MEM32(manager)!=b->manager_vt||MEM32(manager+b->manager_root)!=root||
       !void_vm_readable(root,0xDC)||!(MEM32(root+0xD8)&1)||!(MEM32(editor+0xD8)&1)||
       MEM32(editor+4)!=manager||MEM32(editor+0x58)!=root||!MEM32(editor+c->resource)||
       !MEM32(editor+c->ready)||MEM32(editor+c->closing)||MEM32(manager+b->manager_modal)||
       MEM32(manager+b->manager_depth)||!void_vm_readable(b->owner_global,4))return 0;
    uint32_t owner=MEM32(b->owner_global);
    return owner&&void_vm_readable(owner,0x44)&&MEM32(owner)==b->owner_vt&&
        MEM32(owner+b->owner_mode)==1&&MEM32(owner+b->owner_requested)==1;
}
/* The identity checks of Castaway's s2_cas_view_editor: editor, manager, root and
 * resource pane. No modal, capture or owner-mode rule: a dialog must not move the Sim. */
int s2_caf_view(const s2_control_binding *b,uint32_t editor)
{
    const s2_caf_binding *c=b?s2_caf_binding_for(b->edition):0;
    if(!c||!editor||!void_vm_readable(editor,c->closing+4)||MEM32(editor)!=c->editor||
       !(MEM32(editor+0xD8)&1)||!MEM32(editor+c->resource))return 0;
    uint32_t manager=MEM32(editor+4),root=MEM32(editor+0x58);
    return manager&&root&&void_vm_readable(manager,0x180)&&MEM32(manager)==b->manager_vt&&
        MEM32(manager+b->manager_root)==root;
}
int s2_caf_rotation(const s2_caf_binding *b,uint32_t window,uint32_t editor,uint32_t manager)
{
    if(!b||!editor||!void_vm_readable(window,0xDC)||MEM32(window+4)!=manager||
        MEM32(window+0x10)!=0x4D097B6D||!void_vm_readable(editor+b->procedure_offset,4)||
        MEM32(editor+b->procedure_offset)!=b->procedure)return 0;
    uint32_t head=MEM32(window+0x98);
    if(!head||!void_vm_readable(head,8))return 0;
    uint32_t node=MEM32(head),prev=head;int found=0;
    for(unsigned n=0;node!=head;++n){
        if(!node||n==64||!void_vm_readable(node,12)||MEM32(node+4)!=prev)return 0;
        if(MEM32(node+8)==editor+b->procedure_offset)found=1;
        prev=node;node=MEM32(node);
    }
    return found&&MEM32(head+4)==prev;
}
