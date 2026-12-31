/* Shared committed-mode and object-preview selection. No guest pointers leave the owner. */
#include "host.h"
#include "controls_binding.h"
#include "stories_tools.h"
#include "stories_fill.h"
#include "sims2_settings.h"
#include "input.h"
static uint32_t tool_type(uint32_t object)
{ return object&&void_vm_readable(object,4)?MEM32(object):0; }
const s2_tool_binding *s2_tools_binding(void)
{ const s2_control_binding *b=s2_controls_binding();return b?b->tools:0; }
int s2_tools_selection(const s2_tool_binding *b,uint32_t tool,uint32_t *selection,uint32_t *object)
{
    *selection=*object=0;
    if(!b||tool_type(tool)!=b->object_vt||!void_vm_readable(tool+b->selector_flag,1)||
       !void_vm_readable(tool+b->selection_alternate,4))return 0;
    uint32_t hand=MEM32(tool+(MEM8(tool+b->selector_flag)?b->selection_alternate:b->selection_primary));
    if(tool_type(hand)!=b->hand_vt||!void_vm_readable(hand,0x64))return 0;
    *selection=hand;
    uint32_t state=MEM32(hand+b->hand_state),held=MEM32(hand+b->hand_object);
    if(!state&&!held)return 1;
    if((state==1||state==3)&&held&&void_vm_readable(held,4)){*object=held;return 2;}
    return 0;
}
/* Build and Buy tools of Castaway, Pet and Life Stories with Base's kinds (touch_tool_kind in sims2_touch.c): 3 is drawn
 * by dragging, 4 changes the terrain, 5 is the sledgehammer. The Stories have no RTTI: identities come from resource ids and
 * strings that only one Base tool class uses, and from the vtable order, which is Base's order reversed in all three images.
 * Zero = no such tool. Eyedropper, ObjectDesign and ObjectForSale stay 0: a tap uses them and a drag moves the camera. */
static unsigned tool_row(uint32_t tool,unsigned *mode)
{
    static const struct {uint32_t vt[3];unsigned kind,mode;} tools[]={
        {{0x11A3FA0,0x112DFF0,0x1083D28},3,S2_BUILD_WALL}, /* Wall */
        {{0x11A4F68,0x112F178,0x1084E60},3,S2_BUILD_FLOOR}, /* FloorPattern */
        {{0x11A3D08,0x112DD88,0x1083AB0},3,S2_BUILD_WALLPAPER}, /* Wallpaper */
        {{0x11A3BA0,0x112DC28,0x1083950},3,S2_BUILD_DECK}, /* DeckFoundation */
        {{0x11A1500,0x112E1A0,0x1083ED0},3,S2_BUILD_REMOVE}, /* Water */
        {{0x11A1618,0,0},3,S2_BUILD_REMOVE},{{0x11A1738,0,0},3,S2_BUILD_REMOVE},{{0x11A1858,0,0},3,S2_BUILD_REMOVE}, /* Castaway's other tools of the Water class family */
        {{0x11A2CB8,0x112CD08,0},3,S2_BUILD_REMOVE},         /* CurvedPool */
        {{0x11A2F08,0x112CF38,0x1082C98},3,S2_BUILD_REMOVE}, /* Roof */
        {{0x11A2B18,0x112CB98,0x1082AA8},3,S2_BUILD_PLAIN}, /* RoofPattern */
        {{0x11A29F0,0x112CA78,0x1082988},3,S2_BUILD_PLAIN}, /* AutoRoof */
        {{0x11A38B8,0x112D948,0x1083678},3,S2_BUILD_REMOVE}, /* Awning */
        {{0x11A35A8,0x112D5D0,0x1083310},3,S2_BUILD_REMOVE}, /* ModularStairs */
        {{0x11A1DD0,0x112BE90,0x1082058},3,S2_BUILD_REMOVE}, /* StairsRailing */
        {{0x11A1AD0,0,0},3,S2_BUILD_REMOVE},                 /* GardenPlot */
        {{0x11A3300,0x112D328,0x1083080},3,S2_BUILD_REMOVE}, /* Fireplace */
        {{0x11A30F8,0x112D120,0x1082E88},3,S2_BUILD_REMOVE}, /* Elevator */
        {{0x11A4630,0x112E850,0x1084558},3,S2_BUILD_PLAIN}, /* FloorLevel */
        {{0x11A36F0,0x112D718,0x1083450},3,S2_BUILD_REMOVE}, /* FloorVisibility */
        {{0x11A4178,0x112E398,0x10840B8},4,S2_BUILD_REMOVE}, /* TerrainPaint */
        {{0x11A4460,0x112E680,0x1084388},4,S2_BUILD_SCULPT}, /* TerrainSculpt */
        {{0x11A28C8,0x112C950,0},4,S2_BUILD_PLAIN},         /* FlattenLot */
        {{0x11A2170,0x112C230,0},5,S2_BUILD_PLAIN},         /* SledgeHammer */
    };
    unsigned edition=s2_edition()->id;uint32_t vt=tool_type(tool);
    if(!vt||edition<S2_EDITION_CS||edition>S2_EDITION_LS)return 0;
    for(unsigned n=0;n<sizeof tools/sizeof *tools;++n)if(tools[n].vt[edition-S2_EDITION_CS]==vt){*mode=tools[n].mode;return tools[n].kind;}
    return 0;
}
unsigned s2_build_tool_kind(uint32_t tool){unsigned mode,kind=tool_row(tool,&mode);return kind?kind:s2_decoration_tool_kind(tool);}
unsigned s2_build_tool_mode(uint32_t tool)
{
    unsigned mode=S2_BUILD_REMOVE;tool_row(tool,&mode);
    uint32_t selection,object;
    /* Covering Back selects the original idle Hand. Ctrl/Shift do nothing
     * there; preserve the modifier mode while an object is actually held. */
    if(mode==S2_BUILD_REMOVE&&s2_tools_selection(s2_tools_binding(),tool,&selection,&object)==1)
        return S2_BUILD_PLAIN;
    return mode;
}
/* cTSUserToolPlopNeighborhoodObject. Its message handler (vt+28) turns the held decoration by 10 degrees for the game's own
 * ',' and '.' keys. Only flora and props carry an angle (Legacy A06B29FF asks vt+10 for 0 or 3); a new decoration is held
 * at once, a placed one after a click. The pointer alone is no hold: it is also the decoration under the cursor.
 * Pet and Life Stories have the class, but their town always hides its catalogue (PS 5DEE1D and LS 5B7AA4 push 0). */
static const struct decoration_tool {uint32_t vt,flora,prop,move;uint16_t held,object,angle;} decoration_tools[]={
    [S2_EDITION_BASE]={0xA0DEB5D4,0xA0DD4710,0xA0DD4934,0xA06B2826,0xA8,0xE4,0x84},
    [S2_EDITION_CS]={0x11A1F08,0x11F0200,0x11F0278,0x49CA89,0x88,0xBC,0x60},
};
static const struct decoration_tool *decoration_tool(uint32_t tool)
{
    unsigned edition=s2_edition()->id;
    return tool&&edition<sizeof decoration_tools/sizeof *decoration_tools&&tool_type(tool)==decoration_tools[edition].vt?&decoration_tools[edition]:0;
}
unsigned s2_decoration_tool_kind(uint32_t tool)
{
    const struct decoration_tool *t=decoration_tool(tool);
    if(!t||!void_vm_readable(tool+t->object,4)||!MEM8(tool+t->held))return 0;
    uint32_t object=tool_type(MEM32(tool+t->object));
    return object&&(object==t->flora||object==t->prop)?7:0;
}
/* An idle Hand may have a hover candidate. It is never a Delete target until
 * the game's own press and release create an existing-object undo record. */
s2_decoration s2_decoration_read(uint32_t tool)
{
    const struct decoration_tool *t=decoration_tool(tool);
    s2_decoration none={0};
    if(!t||!void_vm_readable(tool,t->object+12)||MEM8(tool+t->held+1))return none;
    uint32_t product=MEM32(tool+t->object-4),object=MEM32(tool+t->object);
    if(!MEM8(tool+t->held))return product?none:(s2_decoration){tool,object,0,S2_DECO_HAND};
    if(!s2_decoration_tool_kind(tool))return none;
    if(!MEM8(tool+t->held+2))return (s2_decoration){tool,object,0,S2_DECO_NEW};
    uint32_t record=MEM32(tool+t->object+8);
    if(product||!tool_type(record)||!tool_type(MEM32(tool+t->object+4))||!tool_type(MEM32(tool+t->object-8)))return none;
    return (s2_decoration){tool,object,record,S2_DECO_PICKED};
}
/* Pressing the mouse moves the held decoration to the ground under the cursor. A click picks a tall one up by its top, whose
 * ground lies far behind it, and the finger never moves the mouse afterwards: without this a sign that was only turned would
 * jump there. The tool also keeps the angle of its last decoration, or 0, as the start of the next turn; begin with the
 * angle of this one. held+1: button down (the press has moved it already), held+2: it was placed before, held+4: where it
 * stood, held+16: its angle. */
void s2_decoration_hold(uint32_t tool)
{
    static uint32_t held_tool,held_object,held_x,held_y;
    const struct decoration_tool *t=decoration_tool(tool);
    if(!s2_decoration_tool_kind(tool)||!MEM8(tool+t->held+2)){held_object=0;return;}
    uint32_t object=MEM32(tool+t->object),x,y;void_input_cursor(&x,&y);
    if(object!=held_object||tool!=held_tool){
        held_tool=tool;held_object=object;held_x=x;held_y=y;MEM32(tool+t->angle)=MEM32(tool+t->held+16);
    }
    if(x!=held_x||y!=held_y){held_x=~0u;return;}
    if(MEM8(tool+t->held+1)&&void_dispatch_find(t->move)){
        uint32_t place[]={tool+t->held+4,1};void_call_guest_this(t->move,tool,2,place);
    }
}
static _Atomic unsigned build_mode;
static uint32_t build_tool,build_vt;
static unsigned build_serial;
void s2_build_mode_publish(unsigned mode){build_mode=(build_serial<<17)|(mode&255);}
void s2_build_tool_publish(unsigned mode,uint32_t tool,uint32_t vt)
{
    /* Only valid samples call this. A manager capture must not erase the identity: the same tool returns after Up. */
    if(tool!=build_tool||vt!=build_vt){build_tool=tool;build_vt=vt;build_serial=(build_serial+1)&32767;}
    s2_build_mode_publish(mode);
}
unsigned s2_build_mode_shown(void){return build_mode|((unsigned)(86*s2_ui_factor()+.5)&511)<<8;}
static unsigned mode_context(uint32_t mode)
{
    switch(mode){case 2:return S2_TOUCH_LIVE;case 3:case 11:return S2_TOUCH_BUY;
        case 4:return S2_TOUCH_BUILD;case 8:case 9:return S2_TOUCH_TOWN;default:return 0;}
}
int s2_tools_same(const s2_control_binding *b,const s2_tool_scope *s)
{
    if(!b||!b->tools||!void_vm_readable(b->owner_global,4)||MEM32(b->owner_global)!=s->owner||
       tool_type(s->owner)!=b->owner_vt||!void_vm_readable(s->owner,0x74)||
       MEM32(s->owner+b->owner_mode)!=s->mode||MEM32(s->owner+b->owner_requested)!=s->mode||
       MEM32(s->owner+b->owner_mode_object)!=s->mode_object||!s->mode_object||
       MEM32(s->owner+b->owner_scene)!=s->scene+b->scene_interface||
       MEM32(s->owner+b->tools->owner_router)!=s->router||tool_type(s->router)!=b->tools->router_vt)return 0;
    if(s->mode>=12||!mode_context(s->mode))return 0;
    uint32_t expected=b->tools->mode_vt[s->mode];
    if(expected&&tool_type(s->mode_object)!=expected)return 0;
    // Unknown mode vtables are never called. +58 is the original completed
    // factory publication and is used only as a stable non-null identity.
    if(!void_vm_readable(s->mode_object,4))return 0;
    if(!s->slot)return !s->tool;
    if(!void_vm_readable(s->slot,4)||MEM32(s->slot)!=s->tool)return 0;
    uint32_t selection=0,object=0;
    unsigned kind=s2_tools_selection(b->tools,s->tool,&selection,&object);
    if(tool_type(s->tool)==b->tools->live_vt)kind=1;
    else if(!kind)kind=s2_build_tool_kind(s->tool);
    return kind==s->kind&&selection==s->selection&&object==s->object;
}
int s2_tools_snapshot(const s2_control_binding *b,uint32_t scene,s2_tool_scope *out)
{
    memset(out,0,sizeof *out);
    if(!b||!b->tools||!scene||!void_vm_readable(b->owner_global,4))return 0;
    uint32_t owner=MEM32(b->owner_global);
    if(tool_type(owner)!=b->owner_vt||!void_vm_readable(owner,0x74))return 0;
    uint32_t mode=MEM32(owner+b->owner_mode),mode_object=MEM32(owner+b->owner_mode_object);
    unsigned context=mode_context(mode);if(!context||MEM32(owner+b->owner_requested)!=mode||!mode_object)return 0;
    if(MEM32(owner+b->owner_scene)!=scene+b->scene_interface)return 0;
    uint32_t router=MEM32(owner+b->tools->owner_router);
    if(router<8||tool_type(router)!=b->tools->router_vt||!void_dispatch_find(b->tools->router_get))return 0;
    uint32_t key=1,slot=void_call_guest_this(b->tools->router_get,router-8,1,&key);
    uint32_t tool=slot&&void_vm_readable(slot,4)?MEM32(slot):0,selection=0,object=0;
    unsigned kind=s2_tools_selection(b->tools,tool,&selection,&object);
    if(tool_type(tool)==b->tools->live_vt)kind=1;
    else if(!kind)kind=s2_build_tool_kind(tool);
    *out=(s2_tool_scope){owner,mode_object,mode,scene,router,slot,tool,selection,object,context,kind};
    return s2_tools_same(b,out);
}
void s2_decoration_pump(const s2_control_binding *b)
{
    /* The published scope is empty while the manager holds the mouse, which is when the press has to be seen. */
    uint32_t owner=void_vm_readable(b->owner_global,4)?MEM32(b->owner_global):0;s2_tool_scope scope;
    if(tool_type(owner)!=b->owner_vt||!void_vm_readable(owner,0x74)||mode_context(MEM32(owner+b->owner_mode))!=S2_TOUCH_TOWN)return;
    void_regs saved;void_regs_save(&saved);
    if(s2_tools_snapshot(b,MEM32(owner+b->owner_scene)-b->scene_interface,&scope))s2_decoration_hold(scope.tool);
    void_regs_load(&saved);
}
int s2_tools_cost(const s2_tool_binding *b,uint32_t tool)
{
    uint32_t hand=0,object=0;
    if(!b||s2_tools_selection(b,tool,&hand,&object)!=2||!void_dispatch_find(b->cost_get))return -1;
    uint32_t add=MEM32(b->object_vt+4),release=MEM32(b->object_vt+8);
    if(!void_dispatch_find(add)||!void_dispatch_find(release))return -1;
    void_call_guest_this(add,tool,0,0);
    uint32_t fresh_hand=0,fresh_object=0;int cost=-1;
    if(s2_tools_selection(b,tool,&fresh_hand,&fresh_object)==2&&fresh_hand==hand&&fresh_object==object)
        cost=(int)void_call_guest_this(b->cost_get,tool,0,0);
    void_call_guest_this(release,tool,0,0);
    return cost>=0&&cost<=1000000000?cost:-1;
}
