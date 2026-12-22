/* Original child-only pie hit test, shared by every edition. */
#include "host.h"
#include "pie_hit.h"
#include <math.h>
static const struct pie_binding {
    uint32_t vtable,direct;
    uint16_t convert,head,items,node_size,node_id,flags;
} pies[]={
    {0xA0DDA24Cu,0xA05C929Eu,0x128,0x1A0,0x254,0x6C,0x68,0xE8},
    {0x011B4A10u,0x00585F12u,0x128,0x160,0x204,0x48,0x44,0xD8},
    {0x0113E608u,0x00576500u,0x128,0x160,0x204,0x48,0x44,0xD8},
    {0x01091748u,0x00559BF9u,0xF4,0x160,0x204,0x48,0x44,0xD8},
};
static const struct pie_binding *pie_type(uint32_t pie)
{
    if(!void_vm_readable(pie,4))return NULL;
    for(unsigned i=0;i<sizeof pies/sizeof *pies;++i)if(MEM32(pie)==pies[i].vtable)return pies+i;
    return NULL;
}
int s2_pie_direct(uint32_t pie,uint32_t id,int lx,int ly)
{
    const struct pie_binding *b=pie_type(pie);
    if(!b||!void_vm_readable(pie,0x5C)||!void_dispatch_find(b->direct))return 0;
    uint32_t parent=MEM32(pie+0x58);
    if(!void_vm_readable(parent,4))return 0;
    uint32_t vt=MEM32(parent);
    if(vt>UINT32_MAX-b->convert-4||!void_vm_readable(vt+b->convert,4))return 0;
    uint32_t convert=MEM32(vt+b->convert);
    if(!void_dispatch_find(convert))return 0;
    uint32_t sp=g_esp,scratch=sp-64;
    if(sp<64||!void_vm_writable(scratch,64))return 0;
    MEM32(scratch)=(uint32_t)lx;MEM32(scratch+4)=(uint32_t)ly;g_esp=scratch;
    uint32_t points[]={scratch,scratch+4};
    void_call_guest_this(convert,parent,2,points);
    uint32_t args[]={id,MEM32(scratch),MEM32(scratch+4)};g_esp=sp;
    return (void_call_guest_this(b->direct,pie,3,args)&255)!=0;
}
int s2_pie_hits(uint32_t pie,double factor,int x,int y)
{
    const struct pie_binding *b=pie_type(pie);
    if(!b||!isfinite(factor)||factor<1||factor>8||!void_vm_readable(pie,b->items+4))return 0;
    int lx=(int)(x/factor),ly=(int)(y/factor);
    if(s2_pie_direct(pie,MEM32(pie+b->head),lx,ly))return 1;
    uint32_t sentinel=MEM32(pie+b->items);
    if(!sentinel||!void_vm_readable(sentinel,4))return 0;
    uint32_t node=MEM32(sentinel);
    for(unsigned n=0;node&&node!=sentinel&&n<64&&void_vm_readable(node,b->node_size);++n){
        if(s2_pie_direct(pie,MEM32(node+b->node_id),lx,ly))return 1;
        node=MEM32(node);
    }
    return 0;
}

/* The existing B/CS near-miss policy. A label center must pass the original child-only hit. */
uint32_t s2_pie_label(uint32_t row, unsigned flags)
{
    uint32_t list = MEM32(row + 0x54);
    if (!list || !void_vm_readable(list, 12)) return 0;
    uint32_t head = MEM32(list);
    if (!head || !void_vm_readable(head, 12)) return 0;
    uint32_t node = MEM32(head);
    for (unsigned n = 0; node && node != head && n < 32 && void_vm_readable(node, 12); ++n) {
        uint32_t child = MEM32(node + 8);
        if (void_vm_readable(child, 0xEC) && MEM32(child + 0x58) == row &&
            MEM32(child + 0x10) == 0xCB93E6FCu && (MEM32(child + flags) & 1)) return child;
        node = MEM32(node);
    }
    return 0;
}

static int pie_rect(uint32_t window, double px, double py, double grow)
{
    int left = (int)MEM32(window + 0x24), top = (int)MEM32(window + 0x28);
    int right = (int)MEM32(window + 0x2C), bottom = (int)MEM32(window + 0x30);
    return left <= right && top <= bottom && right - left <= 8192 && bottom - top <= 8192 &&
        px >= left - grow && px < right + grow && py >= top - grow && py < bottom + grow;
}

void s2_pie_center(uint32_t window, double factor, int *x, int *y)
{
    int left = (int)MEM32(window + 0x24), top = (int)MEM32(window + 0x28);
    float sx = (left + ((int)MEM32(window + 0x2C) - left) / 2) * (float)factor;
    float sy = (top + ((int)MEM32(window + 0x30) - top) / 2) * (float)factor;
    /* The inverse input transform truncates to an integer logical pixel. */
    *x = (int)sx; *y = (int)sy;
    *x += *x < sx; *y += *y < sy;
}

int s2_pie_pick(uint32_t pie, uint32_t manager, double factor, int *x, int *y, int side)
{
    const struct pie_binding *b=pie_type(pie);
    if(!b)return 0;
    if (factor < 1 || factor > 8 || side < 1 || side > 512) return 0;
    if (s2_pie_hits(pie, factor, *x, *y)) return 1;
    unsigned flags = b->flags;
    double px = *x / factor, py = *y / factor, minimum = side / factor;
    uint32_t labels[8];
    double scores[8];
    unsigned count = 0;
    uint32_t list = MEM32(pie + 0x54);
    if (!list || !void_vm_readable(list, 12)) return 0;
    uint32_t head = MEM32(list), node = head && void_vm_readable(head, 12) ? MEM32(head) : 0;
    for (unsigned n = 0; node && node != head && n < 64 && void_vm_readable(node, 12); ++n) {
        uint32_t child = MEM32(node + 8);
        node = MEM32(node);
        if (!child || !void_vm_readable(child, 0xEC) || MEM32(child + 0x58) != pie || MEM32(child + 4) != manager ||
            (MEM32(child + flags) & 3) != 3 || (MEM32(child + flags) & 0x200000)) continue;
        uint32_t label = s2_pie_label(child,flags);
        if (!label || MEM32(label + 4) != manager) continue;
        int left = (int)MEM32(label + 0x24), top = (int)MEM32(label + 0x28);
        int right = (int)MEM32(label + 0x2C), bottom = (int)MEM32(label + 0x30);
        int width = right - left, height = bottom - top;
        if (width <= 0 || height <= 0 || width > 8192 || height > 8192) continue;
        double cx = left + width * .5, cy = top + height * .5;
        double half_w = fmax(width, minimum) * .5 + minimum / 8, half_h = fmax(height, minimum) * .5 + minimum / 8;
        if (!pie_rect(child, px, py, 0) && (fabs(px - cx) > half_w || fabs(py - cy) > half_h)) continue;
        double dx = px < left ? left - px : px > right ? px - right : 0;
        double dy = py < top ? top - py : py > bottom ? py - bottom : 0;
        double score = dx * dx + dy * dy;
        unsigned at = count < 8 ? count++ : 8;
        while (at > 0 && scores[at - 1] > score) {
            if (at < 8) { scores[at] = scores[at - 1]; labels[at] = labels[at - 1]; }
            --at;
        }
        if (at < 8) { scores[at] = score; labels[at] = label; }
    }
    for (unsigned i = 0; i < count; ++i) {
        int tx, ty;
        s2_pie_center(labels[i], factor, &tx, &ty);
        /* Only a point the menu itself resolves to an item. */
        if (!s2_pie_hits(pie, factor, tx, ty)) continue;
        *x = tx; *y = ty;
        return 2;
    }
    return 0;
}

uint32_t s2_pie_open(uint32_t manager,uint32_t root,uint32_t modal,uint32_t capture,uint32_t vtable,unsigned flags)
{
    uint32_t owner=modal?modal:capture;
    if(owner){
        for(unsigned n=0;owner&&n<32;++n){
            if(!void_vm_readable(owner,0x5C))return 0;
            if(MEM32(owner)==vtable)return owner;
            uint32_t parent=MEM32(owner+0x58);if(parent==owner)return 0;owner=parent;
        }
        return 0;
    }
    /* Live mode opens the pie without mouse capture: find it among the visible windows. */
    uint32_t stack[512] = {root};
    unsigned pending = 1, visited = 0;
    while (pending && ++visited <= 4096) {
        uint32_t window = stack[--pending];
        if (!void_vm_readable(window, 0xEC) || MEM32(window + 4) != manager || !(MEM32(window + flags) & 1)) continue;
        if (MEM32(window) == vtable) {
            if ((MEM32(window + flags) & 3) == 3) return window;
            continue;
        }
        uint32_t list = MEM32(window + 0x54);
        if (!list || !void_vm_readable(list, 12)) continue;
        uint32_t head = MEM32(list), node = head && void_vm_readable(head, 12) ? MEM32(head) : 0;
        for (unsigned n = 0; node && node != head && n < 4096 && void_vm_readable(node, 12); ++n) {
            uint32_t child = MEM32(node + 8);
            if (child && void_vm_readable(child, 0xEC) && MEM32(child + 0x58) == window) {
                if (pending == 512) return 0;
                stack[pending++] = child;
            }
            node = MEM32(node);
        }
    }
    return 0;
}



int s2_pie_outside(uint32_t pie,uint32_t root,double factor,int width,int height,int *x,int *y,
    int (*release_scene)(uint32_t,uint32_t,int,int,void *),void *scope)
{
    if(!release_scene)return 0;
    if (factor < 1 || factor > 8 || width < 1 || height < 1 || !void_vm_readable(pie, 0x104)) return 0;
    const struct pie_binding *binding=pie_type(pie);if(!binding)return 0;
    int cs=binding->flags==0xD8;
    int boundary = (int)MEM32(pie + (cs ? 0xF0 : 0x100));
    if (boundary < 0 || boundary > 512) return 0;
    /* Logical pixels, as the menu sees the cursor; a margin absorbs rounding. */
    double grow = boundary + 4;
    double left = (int)MEM32(pie + 0x24) - grow, top = (int)MEM32(pie + 0x28) - grow;
    double right = (int)MEM32(pie + 0x2C) + grow, bottom = (int)MEM32(pie + 0x30) + grow;
    double px = *x / factor, py = *y / factor, w = (width - 1) / factor, h = (height - 1) / factor;
    if (!(left < right && top < bottom)) return 0;
    double cx[64], cy[64], cd[64];
    unsigned count = 0;
    if (px < left || px > right || py < top || py > bottom) { cx[0] = px; cy[0] = py; cd[0] = 0; count = 1; }
    static const double steps[4] = { 0, 40, 100, 200 };
    for (unsigned step = 0; step < 4; ++step) {
        double ex[4] = { left - steps[step], right + steps[step], px, px };
        double ey[4] = { py, py, top - steps[step], bottom + steps[step] };
        for (unsigned i = 0; i < 4; ++i) {
            if (ex[i] < 0 || ey[i] < 0 || ex[i] > w || ey[i] > h) continue;
            double d = fabs(ex[i] - px) + fabs(ey[i] - py);
            unsigned at = count++;
            while (at > 0 && cd[at - 1] > d) { cx[at] = cx[at - 1]; cy[at] = cy[at - 1]; cd[at] = cd[at - 1]; --at; }
            cx[at] = ex[i]; cy[at] = ey[i]; cd[at] = d;
        }
    }
    /* Axis candidates can all lie in the HUD/tutorial. Add a bounded screen
     * grid, retaining only points outside the cancellation boundary. */
    for (unsigned row = 0; row < 5; ++row) for (unsigned col = 0; col < 9; ++col) {
        double ex = w * col / 8, ey = h * row / 4;
        if (ex >= left && ex <= right && ey >= top && ey <= bottom) continue;
        double d = fabs(ex - px) + fabs(ey - py);
        unsigned at = count++;
        while (at > 0 && cd[at - 1] > d) { cx[at] = cx[at - 1]; cy[at] = cy[at - 1]; cd[at] = cd[at - 1]; --at; }
        cx[at] = ex; cy[at] = ey; cd[at] = d;
    }
    if (!count) return 0;
    unsigned chosen = count;
    for (unsigned i = 0; i < count; ++i) {
        /* Both coordinates are on screen (non-negative): truncation is floor. */
        int gx = (int)(cx[i] * factor + (cx[i] < px ? 0 : cx[i] > px ? 1 : .5));
        int gy = (int)(cy[i] * factor + (cy[i] < py ? 0 : cy[i] > py ? 1 : .5));
        if (gx >= width) gx = width - 1;
        if (gy >= height) gy = height - 1;
        if(release_scene(pie,root,gx,gy,scope)){chosen=i;break;}
    }
    if (chosen == count) return 0;
    int gx = (int)(cx[chosen] * factor + (cx[chosen] < px ? 0 : cx[chosen] > px ? 1 : .5));
    int gy = (int)(cy[chosen] * factor + (cy[chosen] < py ? 0 : cy[chosen] > py ? 1 : .5));
    *x = gx < 0 ? 0 : gx >= width ? width - 1 : gx;
    *y = gy < 0 ? 0 : gy >= height ? height - 1 : gy;
    return 1;
}

