/* The CAS scripts author an 800x600 or 1024x768 island. Keep the game's
 * widgets, callbacks and bitmap sizes; move their real windows after layout.
 * No camera, projection, scene or thumbnail state is changed here. */
#include "host.h"
#include "input.h"
#include "sims2_settings.h"
#include <stdlib.h>
#ifdef VOID_HAS_CASTAWAY
int s2_touch_cs_layout_begin(uint32_t manager, uint32_t root);
void s2_touch_cs_layout_end(void);
#endif

enum { CAS_LIMIT = 96 };
typedef struct {
    uint32_t window, table, parent, id;
    int from[4];
} cas_item;
typedef struct {
    uint32_t editor, resource, manager, root;
    int design_w, design_h, used;
    int view_left, view_right, view_width, view_height;
    cas_item items[CAS_LIMIT];
} cas_state;
typedef struct {
    cas_item *item;
    int to[4], transparent;
} cas_op;
typedef struct {
    cas_state *state;
    unsigned rect, flags;
    int width, height, cs, used;
    cas_op ops[CAS_LIMIT];
} cas_plan;
static cas_state cas_states[2];
static int cas_layout_running;

/* Owner-thread snapshot of the applied panes. Never reuse it after resize,
 * editor teardown or a different root; projection builders also gate the viewer. */
int s2_cas_view_center(int cs, float *fraction, int *width, int *height)
{
    cas_state *s=&cas_states[cs != 0];
    unsigned flags=cs?0xD8:0xE8, offset=cs?0x2B4:0x34C;
    /* Castaway does not publish Base's ui_fit_cas context bit. Its visible
     * native editor/manager/root identities below are the CAS lifetime gate. */
    if ((!cs && !(s2_touch_context() & S2_TOUCH_CAS)) || !s->view_width ||
        !void_vm_readable(s->editor,cs?0x5B4:0x790) ||
        !void_vm_readable(s->manager,0x48) || !void_vm_readable(s->root,flags+4) ||
        MEM32(s->editor)!=(cs?0x011B3540u:0xA0DDB6E8u) ||
        !(MEM32(s->editor+flags)&1) || !MEM32(s->editor+(cs?0x29C:0x32C)) ||
        MEM32(s->editor+(cs?0x5B0:0x78C)) || MEM32(s->editor+offset)!=s->resource ||
        MEM32(s->editor+0x58)!=s->root || MEM32(s->manager+(cs?0x40:0x44))!=s->root ||
        MEM32(s->root+0x2C)!=(uint32_t)s->view_width ||
        MEM32(s->root+0x30)!=(uint32_t)s->view_height ||
        s->view_width<900 || (int64_t)s->view_width*9 <= (int64_t)s->view_height*16 ||
        s->view_right<=s->view_left+40) return 0;
    *fraction=(float)(s->view_left+s->view_right)/(2.f*s->view_width);
    *width=s->view_width; *height=s->view_height;
    return 1;
}

uint32_t s2_cas_view_editor(int cs)
{
    cas_state *s=&cas_states[cs != 0];
    unsigned offset=cs?0x2B4:0x34C, flags=cs?0xD8:0xE8;
    /* Focus notifications can arrive during an editor restore or resize.
     * Capture their owner now; the projection requires the fully ready gap. */
    if ((!cs && !(s2_touch_context() & S2_TOUCH_CAS)) || !s->editor ||
        !void_vm_readable(s->editor,offset+4) || !void_vm_readable(s->manager,0x48) ||
        MEM32(s->editor)!=(cs?0x011B3540u:0xA0DDB6E8u) ||
        !(MEM32(s->editor+flags)&1) || MEM32(s->editor+4)!=s->manager ||
        MEM32(s->editor+offset)!=s->resource || MEM32(s->editor+0x58)!=s->root ||
        MEM32(s->manager+(cs?0x40:0x44))!=s->root) return 0;
    return s->editor;
}

static int cas_window(cas_plan *p, uint32_t w, uint32_t parent)
{
    return w && void_vm_readable(w, p->flags + 4) &&
        MEM32(w + 4) == p->state->manager && MEM32(w + 0x58) == parent &&
        void_vm_readable(MEM32(w) + 0x14C, 4);
}

/* Snapshot the bounded native ring before any SetArea callback can alter it.
 * The owner thread holds the guest machine; no guest call occurs in this walk. */
static unsigned cas_children(cas_plan *p, uint32_t w, uint32_t out[64])
{
    uint32_t list = MEM32(w + 0x54);
    if (!list || !void_vm_readable(list, 4)) return 0;
    uint32_t head = MEM32(list);
    if (!head || !void_vm_readable(head, 8)) return 0;
    uint32_t prev = head, node = MEM32(head);
    unsigned n = 0;
    while (node != head) {
        if (!node || n == 64 || !void_vm_readable(node, 12) || MEM32(node + 4) != prev) return 0;
        uint32_t child = MEM32(node + 8);
        if (!cas_window(p, child, w)) return 0;
        out[n++] = child;
        prev = node; node = MEM32(node);
    }
    return MEM32(head + 4) == prev ? n : 0;
}

static cas_item *cas_original(cas_plan *p, uint32_t w)
{
    cas_state *s = p->state;
    for (int i = 0; i < s->used; ++i) {
        cas_item *a = &s->items[i];
        if (a->window == w && a->table == MEM32(w) && a->parent == MEM32(w + 0x58) &&
            a->id == MEM32(w + 0x10)) return a;
    }
    if (s->used == CAS_LIMIT) return NULL;
    cas_item *a = &s->items[s->used++];
    *a = (cas_item){.window=w, .table=MEM32(w), .parent=MEM32(w+0x58), .id=MEM32(w+0x10)};
    for (int i = 0; i < 4; ++i) a->from[i] = (int32_t)MEM32(w + p->rect + 4*i);
    return a;
}

static void cas_place(cas_plan *p, cas_item *a, int l, int t, int r, int b, int transparent)
{
    if (!a || l < -1024 || t < -1024 || r > 8192 || b > 8192 ||
        r <= l || b <= t || (int64_t)r-l > 8192 || (int64_t)b-t > 8192) return;
    int i = 0;
    while (i < p->used && p->ops[i].item != a) ++i;
    if (i == p->used) {
        if (p->used == CAS_LIMIT) return;
        ++p->used;
    }
    p->ops[i] = (cas_op){.item=a, .to={l,t,r,b}, .transparent=transparent};
}

static void cas_shift(cas_plan *p, cas_item *a, int x, int y)
{
    if (a) cas_place(p,a,a->from[0]+x,a->from[1]+y,a->from[2]+x,a->from[3]+y,0);
}

/* The wizard background is split in the original XML: its tall bitmap frames
 * the left tabs, its short bitmap frames the name/undo/cancel footer. */
static void cas_controls(cas_plan *p, cas_item *group, int *footer_edge, int *component_right)
{
    if (!group) return;
    uint32_t rows[64]; unsigned n=cas_children(p,group->window,rows);
    cas_item *tabs=NULL, *component=NULL;
    for (unsigned i=0;i<n;++i) {
        cas_item *a=cas_original(p,rows[i]);
        if (!a) return;
        if (a->id==0x4C6B1D69u) tabs=a;
        if (a->id==0xCCB7BD6Au) component=a;
    }
    if (!tabs || !component) return;
    int dy=p->height-p->state->design_h;
    int edge=group->from[0]+tabs->from[2];
    if (edge < 350 || edge > 800) return;
    *footer_edge=edge;
    *component_right=40+component->from[2]-component->from[0];
    cas_place(p,group,0,0,p->width,p->height,0);
    for (unsigned i=0;i<n;++i) {
        cas_item *a=cas_original(p,rows[i]);
        if (!a) continue;
        int x=p->width-tabs->from[2]+a->from[0];
        int y=group->from[1]+a->from[1]+dy;
        int w=a->from[2]-a->from[0], h=a->from[3]-a->from[1];
        if (a==component) {
            cas_place(p,a,40,y,40+w,y+h,0);
        } else if (a==tabs) {
            /* Keep Accept's original parent and notification route. The
             * expanded no-fill parent must pass empty space to the Sim. */
            cas_place(p,a,4,y,p->width,y+h,1);
            uint32_t buttons[64]; unsigned nb=cas_children(p,a->window,buttons);
            for (unsigned j=0;j<nb;++j) {
                cas_item *button=cas_original(p,buttons[j]);
                if (button && button->id==0xEC6B2109u) {
                    int bw=button->from[2]-button->from[0];
                    cas_place(p,button,p->width-44,button->from[1],p->width-44+bw,button->from[3],0);
                }
            }
        } else if (a->id==0xACB7BA47u) {
            cas_place(p,a,0,y,p->width,y+h,1);
            uint32_t images[64]; unsigned ni=cas_children(p,a->window,images);
            for (unsigned j=0;j<ni;++j) {
                cas_item *image=cas_original(p,images[j]);
                if (!image) continue;
                int iw=image->from[2]-image->from[0], ih=image->from[3]-image->from[1];
                int ix=p->width-tabs->from[2]+a->from[0]+image->from[0];
                if (iw<=110 && ih>=200) ix=4+a->from[0]+image->from[0]-tabs->from[0];
                cas_place(p,image,ix,image->from[1],ix+iw,image->from[3],0);
            }
        } else {
            cas_place(p,a,x,y,x+w,y+h,0);
        }
    }
}

/* These cached popups have their own invisible AAAA anchor. Move each window
 * and its resource marker by the SAME delta, preserving native alignment.
 * Treating all markers as component/footer anchors can put a popup offscreen. */
static void cas_auxiliary(cas_plan *p, const uint32_t *rows, unsigned n)
{
    static const struct {uint32_t pane, marker; int center;} pairs[] = {
        {0xFEEDCA03u,0x2D050914u,0}, /* face preset / component sub-panel */
        {0xCB980E86u,0x2D016E9Fu,0}, /* saved Sim bin */
        {0xCB980E92u,0xEEE16E9Fu,0}, /* custom skins */
        {0xCB980E87u,0x0D016E8Au,1}, /* genetics / parent picker */
    };
    for (unsigned j=0;j<sizeof pairs/sizeof *pairs;++j) {
        cas_item *pane=NULL,*marker=NULL;
        for (unsigned i=0;i<n;++i) {
            uint32_t id=MEM32(rows[i]+0x10);
            if (id==pairs[j].pane) pane=cas_original(p,rows[i]);
            if (id==pairs[j].marker) marker=cas_original(p,rows[i]);
        }
        if (!pane || !marker) continue;
        int w=pane->from[2]-pane->from[0],h=pane->from[3]-pane->from[1];
        if (w<=0 || h<=0 || w>p->width || h>p->height) continue;
        int x=40,y=pane->from[1]+p->height-p->state->design_h;
        if (pairs[j].center) {x=(p->width-w)/2;y=(p->height-h)/2;}
        else {
            if (w>p->width-80) continue;
            if (y<0) y=0;
            if (y>p->height-h) y=p->height-h;
        }
        int dx=x-pane->from[0],dy=y-pane->from[1];
        cas_shift(p,pane,dx,dy);
        cas_shift(p,marker,dx,dy);
    }
}

static int cas_changed(cas_plan *p, cas_op *op)
{
    cas_item *a=op->item;
    if (!cas_window(p,a->window,a->parent) || MEM32(a->window)!=a->table ||
        MEM32(a->window+0x10)!=a->id) return 0;
    for (int i=0;i<4;++i) if ((int32_t)MEM32(a->window+p->rect+4*i)!=op->to[i]) return 1;
    return op->transparent && !(MEM32(a->window+p->flags)&0x80000u);
}

void s2_cas_layout(uint32_t editor, int cs)
{
    if (cas_layout_running || void_input_active()) return;
    unsigned offset=cs?0x2B4:0x34C, flags=cs?0xD8:0xE8;
    unsigned ready=cs?0x29C:0x32C, busy=cs?0x5B0:0x78C;
    /* Match the original editor paint's initialized/not-restoring guard. */
    if (!editor || !void_vm_readable(editor,busy+4) ||
        MEM32(editor)!=(cs?0x011B3540u:0xA0DDB6E8u) || !(MEM32(editor+flags)&1) ||
        !MEM32(editor+ready) || MEM32(editor+busy)) return;
    uint32_t manager;
#ifdef VOID_HAS_CASTAWAY
    manager=cs?s2_touch_cs_owner_manager():s2_touch_owner_manager();
#else
    if (cs) return;
    manager=s2_touch_owner_manager();
#endif
    if (!manager || MEM32(editor+4)!=manager || !void_vm_readable(manager,0x48)) return;
    uint32_t root=MEM32(manager+(cs?0x40:0x44)), resource=MEM32(editor+offset);
    if (!root || !void_vm_readable(root,flags+4) || MEM32(editor+0x58)!=root ||
        MEM32(root+0x58) || MEM32(root+0x24) || MEM32(root+0x28)) return;
    cas_state *s=&cas_states[cs];
    cas_plan p={.state=s, .cs=cs, .rect=cs?0xB8:0xC8, .flags=flags,
        .width=(int)MEM32(root+0x2C), .height=(int)MEM32(root+0x30)};
    s->manager=manager;
    if (!cas_window(&p,resource,editor) || MEM32(resource+0x10)!=1 ||
        p.width<900 || p.width>8192 || p.height<600 || p.height>8192) return;
    if (s->editor!=editor || s->resource!=resource || s->root!=root) {
        int dw=(int)MEM32(resource+p.rect+8)-(int)MEM32(resource+p.rect);
        int dh=(int)MEM32(resource+p.rect+12)-(int)MEM32(resource+p.rect+4);
        if (!((dw==800 && dh==600) || (dw==1024 && dh==768))) return;
        *s=(cas_state){.editor=editor,.resource=resource,.root=root,.manager=manager,.design_w=dw,.design_h=dh};
    }
    /* The editor identity above is always captured (CS framing needs it);
     * the 0.5-dev pane moves are a QA opt-in, default = original placement. */
    const char *qa_layout=getenv("PORT_OPTION_CAS_LAYOUT");
    if (!qa_layout || qa_layout[0]!='1' || qa_layout[1]) return;
    uint32_t rows[64]; unsigned n=cas_children(&p,resource,rows);
    if (!n) return;
    cas_place(&p,cas_original(&p,editor),0,0,p.width,p.height,0);
    cas_place(&p,cas_original(&p,resource),0,0,p.width,p.height,0);
    int footer=0,component=0;
    for (unsigned i=0;i<n;++i) if (MEM32(rows[i]+0x10)==0x8C6B1CA2u)
        cas_controls(&p,cas_original(&p,rows[i]),&footer,&component);
    if (!footer) return;
    cas_auxiliary(&p,rows,n);
    int dy=p.height-s->design_h, dx=p.width-footer;
    for (unsigned i=0;i<n;++i) {
        cas_item *a=cas_original(&p,rows[i]);
        if (!a) continue;
        switch (a->id) {
        case 0x6CB7EA1Au: case 0x0C327D9Fu: case 0x2D051E30u:
            cas_shift(&p,a,dx,dy);break;
        case 0x4BDEFFACu: case 0x4BDEFFABu:
            cas_shift(&p,a,0,dy);break;
        case 0x4D097B6Du:
            cas_place(&p,a,component+5,0,p.width-80,p.height-60,0);break;
        case 0x6CB7BF0Du: {
            int w=a->from[2]-a->from[0];
            /* The short real popup follows the options marker. The large
             * authored FlatRect is an unused placeholder with the same ID. */
            if (w<=footer) cas_shift(&p,a,dx,dy);
            break;
        }
        default: break;
        }
    }
    int changed=0;
    for (int i=0;i<p.used;++i) changed |= cas_changed(&p,&p.ops[i]);
    if (!changed) goto publish_view;
#ifdef VOID_HAS_CASTAWAY
    if (cs && !s2_touch_cs_layout_begin(manager,root)) return;
#endif
    cas_layout_running=1;
    void_regs saved;void_regs_save(&saved);
    if (!cs) s2_touch_reset_cas_pan();
    for (int i=0;i<p.used;++i) {
        cas_op *op=&p.ops[i];cas_item *a=op->item;
        if (!cas_changed(&p,op)) continue;
        if (MEM32(editor+offset)!=resource || MEM32(editor+0x58)!=root) break;
        uint32_t set=MEM32(a->table+0x100);
        if (!void_dispatch_find(set)) continue;
        uint32_t bounds[4];for(int j=0;j<4;++j) bounds[j]=(uint32_t)op->to[j];
        void_call_guest_this(set,a->window,4,bounds);
        if (op->transparent && cas_window(&p,a->window,a->parent)) {
            uint32_t method=MEM32(a->table+0x14C), args[2]={0x80000u,1};
            if (void_dispatch_find(method)) void_call_guest_this(method,a->window,2,args);
        }
    }
    static unsigned reports[2];
    if (reports[cs]++<16) void_log("[cas-layout] %s authored=%dx%d root=%dx%d left=40 footer=%d windows=%d",
        cs?"cs":"base",s->design_w,s->design_h,p.width,p.height,dx,p.used);
#ifdef VOID_HAS_CASTAWAY
    if (cs) s2_touch_cs_layout_end();
#endif
    void_regs_load(&saved);
    cas_layout_running=0;
publish_view:
    /* Read the applied visible right controls, not the stretched no-fill
     * parents or AAAA anchor markers. These bounds are already root-relative. */
    s->view_width=0;
    if (changed) for (int i=0;i<p.used;++i) {
        cas_item *a=p.ops[i].item;
        if (!cas_window(&p,a->window,a->parent) || MEM32(a->window)!=a->table ||
            MEM32(a->window+0x10)!=a->id || cas_changed(&p,&p.ops[i])) return;
    }
    int right=p.width;
    for (unsigned i=0;i<n;++i) {
        uint32_t w=rows[i];
        if (!cas_window(&p,w,resource)) return;
        uint32_t id=MEM32(w+0x10);
        if ((id==0x6CB7EA1Au || id==0x0C327D9Fu) && (MEM32(w+flags)&1)) {
            int x=(int32_t)MEM32(w+0x24);
            if (x<right) right=x;
        }
    }
    for (int i=0;i<s->used;++i) {
        cas_item *a=&s->items[i];
        if (a->id==0xEC6B2109u && cas_window(&p,a->window,a->parent) &&
            (MEM32(a->window+flags)&1)) {
            int x=(int32_t)MEM32(a->window+0x24);
            if (x<right) right=x;
        }
    }
    if (component>0 && right>component+40 && right<=p.width) {
        s->view_left=component; s->view_right=right;
        s->view_width=p.width; s->view_height=p.height;
    }
}

/* GetWindowAtPoint visits children first, but native mouse routing tests
 * each container BEFORE forwarding to its children (Base A0932462 / CS006CA61D).
 * These two no-fill containers therefore need an input shape equal to their
 * visible child rectangles: always-false loses buttons; a full-width rectangle
 * swallows siblings. Keep every native parent and notification route intact. */
static int cas_passthrough(uint32_t w, int cs)
{
    cas_state *s=&cas_states[cs];
    unsigned rect=cs?0xB8:0xC8, flags=cs?0xD8:0xE8, offset=cs?0x2B4:0x34C;
    if (!w || !s->editor || !void_vm_readable(w,flags+4) ||
        !void_vm_readable(s->editor,offset+4) ||
        !void_vm_readable(s->manager,0x48) || !void_vm_readable(s->root,flags+4) ||
        !void_vm_readable(s->resource,flags+4) ||
        MEM32(s->manager+(cs?0x40:0x44))!=s->root ||
        MEM32(s->editor)!=(cs?0x011B3540u:0xA0DDB6E8u) ||
        MEM32(s->editor+offset)!=s->resource || MEM32(s->editor+0x58)!=s->root ||
        MEM32(s->resource+0x58)!=s->editor || MEM32(s->resource+0x10)!=1 ||
        MEM32(w+4)!=s->manager) return 0;
    uint32_t id=MEM32(w+0x10);
    if (id!=0x4C6B1D69u && id!=0xACB7BA47u) return 0;
    for (int i=0;i<s->used;++i) {
        cas_item *a=&s->items[i];
        if (a->window!=w || a->id!=id || a->table!=MEM32(w) ||
            a->parent!=MEM32(w+0x58)) continue;
        if (!void_vm_readable(a->parent,flags+4) ||
            MEM32(a->parent+0x58)!=s->resource || MEM32(a->parent+0x10)!=0x8C6B1CA2u)
            return 0;
        return MEM32(w+rect)==(id==0x4C6B1D69u?4u:0u) &&
            MEM32(w+rect+8)==MEM32(s->root+0x2C) && MEM32(s->root+0x2C)>=900;
    }
    return 0;
}

static int cas_child_point(uint32_t w, int cs, int x, int y)
{
    cas_plan p={.state=&cas_states[cs], .rect=cs?0xB8:0xC8, .flags=cs?0xD8:0xE8};
    uint32_t children[64];unsigned n=cas_children(&p,w,children);
    for (unsigned i=0;i<n;++i) {
        uint32_t c=children[i],flags=MEM32(c+p.flags);
        if (!(flags&1u) || (flags&0x200000u)) continue;
        int l=(int32_t)MEM32(c+0x24),t=(int32_t)MEM32(c+0x28);
        int r=(int32_t)MEM32(c+0x2C),b=(int32_t)MEM32(c+0x30);
        if (r>l && b>t && (int64_t)r-l<=8192 && (int64_t)b-t<=8192 &&
            x>=l && x<r && y>=t && y<b) return 1;
    }
    return 0;
}

void sub_A0931A81_lifted(void);
void sub_A0931A81(void)
{
    uint32_t self=g_ecx;
    int valid=void_vm_readable(g_esp,12);
    int x=valid?(int32_t)MEM32(g_esp+4):0,y=valid?(int32_t)MEM32(g_esp+8):0;
    sub_A0931A81_lifted();
    if (valid && (g_eax&0xFFu) && cas_passthrough(self,0))
        g_eax=(g_eax&0xFFFFFF00u)|(uint32_t)cas_child_point(self,0,x,y);
}

#ifdef VOID_HAS_CASTAWAY
void sub_006C886B_lifted(void);
void sub_006C886B(void)
{
    uint32_t self=g_ecx;
    int valid=void_vm_readable(g_esp,12);
    int x=valid?(int32_t)MEM32(g_esp+4):0,y=valid?(int32_t)MEM32(g_esp+8):0;
    sub_006C886B_lifted();
    if (valid && (g_eax&0xFFu) && cas_passthrough(self,1))
        g_eax=(g_eax&0xFFFFFF00u)|(uint32_t)cas_child_point(self,1,x,y);
}
#endif

#ifdef VOID_HAS_CASTAWAY
void sub_00566BE1_lifted(void);
void sub_00566BE1(void)
{
    uint32_t self=g_ecx;
    sub_00566BE1_lifted();
    void_regs saved;void_regs_save(&saved);
    s2_cas_layout(self,1);
    void_regs_load(&saved);
}
#endif
