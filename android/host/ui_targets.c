/* Shared B/CS button geometry and bounded native-recipient validation. */
#include "host.h"
#include "ui_targets.h"
#include <math.h>
static int target_current(const s2_ui_target_access *a)
{ return a&&a->current&&a->current(a->scope); }
static int target_window(const s2_ui_target_access *a,uint32_t w)
{
    return w&&void_vm_readable(w,0xDC)&&MEM32(w+4)==a->manager&&(MEM32(w+a->flags)&1);
}
static int target_attached(const s2_ui_target_access *a,uint32_t w)
{
    for(unsigned n=0;w&&n<32;++n){
        if(!target_window(a,w))return 0;if(w==a->start)return 1;
        uint32_t next=MEM32(w+0x58);if(next==w)return 0;w=next;
    }
    return 0;
}
uint32_t s2_ui_target_find(const s2_ui_target_access *a,int *x,int *y,int side,int exact)
{
    if(!a||!x||!y||!a->eligible||!target_current(a)||a->factor<1||a->factor>8||side<0||side>512||
       (!exact&&(!side||!a->pick))||a->width<1||a->height<1||!target_window(a,a->root)||!target_window(a,a->start))return 0;
    double px=*x/a->factor,py=*y/a->factor,minimum=side/a->factor,best_score=1e30;
    uint32_t stack[512]={a->start},best=0;unsigned pending=1,visited=0;
    int best_x=0,best_y=0;uint32_t best_rect[4]={0};
    while(pending&&++visited<=4096){
        if(!target_current(a))return 0;
        uint32_t window=stack[--pending];if(!target_window(a,window)||!target_attached(a,window))continue;
        uint32_t id=MEM32(window+0x10);
        int time=id==0x6C364770u||id==0x27D7258Fu||id==0x57E01CC1u||id==0x37E01CC3u||id==0x47E01CC5u;
        if(window!=a->root&&a->eligible(window,a->scope)&&(exact||!time)){
            int l=(int32_t)MEM32(window+0x24),t=(int32_t)MEM32(window+0x28);
            int r=(int32_t)MEM32(window+0x2C),b=(int32_t)MEM32(window+0x30);
            int64_t w=(int64_t)r-l,h=(int64_t)b-t;
            if(l>=-8192&&t>=-8192&&r<=8192&&b<=8192&&w>0&&h>0&&w<=8192&&h<=8192&&
               (exact||w<minimum||h<minimum)){
                double cx=l+w*.5,cy=t+h*.5,score=exact?(double)w*h:(px-cx)*(px-cx)+(py-cy)*(py-cy);
                int inside=exact?px>=l&&px<r&&py>=t&&py<b:
                    fabs(px-cx)<=fmax((double)w,minimum)*.5&&fabs(py-cy)<=fmax((double)h,minimum)*.5;
                int64_t rw=(int32_t)MEM32(a->root+0x2C)-(int32_t)MEM32(a->root+0x24);
                int64_t rh=(int32_t)MEM32(a->root+0x30)-(int32_t)MEM32(a->root+0x28);
                if(exact&&(w*h*5>rw*rh||(w*10>rw*7&&h*10>rh*7)))inside=0;
                if(inside&&score<best_score){
                    // Legacy's near candidate uses the integer logical centre;
                    // CS's exact rectangle walk preserves its half-pixel centre.
                    double aim_x=exact?cx:l+w/2,aim_y=exact?cy:t+h/2;
                    int tx=(int)ceil(aim_x*a->factor),ty=(int)ceil(aim_y*a->factor);
                    if(tx<0)tx=0;if(ty<0)ty=0;if(tx>=a->width)tx=a->width-1;if(ty>=a->height)ty=a->height-1;
                    int accepted=exact;
                    if(!exact){
                        uint32_t picked=a->pick(tx,ty,a->scope),ancestor=picked;
                        if(!target_current(a))return 0;
                        for(unsigned n=0;ancestor&&n<16&&void_vm_readable(ancestor,0x5C);++n){
                            if(ancestor==window)break;uint32_t next=MEM32(ancestor+0x58);if(next==ancestor)break;ancestor=next;
                        }
                        accepted=ancestor==window||(a->equivalent&&a->equivalent(window,picked,tx,ty,a->scope));
                    }
                    if(accepted&&target_current(a)&&target_attached(a,window)){
                        best=window;best_x=tx;best_y=ty;best_score=score;memcpy(best_rect,GPTR(window+0x24),sizeof best_rect);
                    }
                }
            }
        }
        uint32_t list=MEM32(window+0x54);if(!list||!void_vm_readable(list,4))continue;
        uint32_t head=MEM32(list),node=head&&void_vm_readable(head,12)?MEM32(head):0;unsigned n=0;
        for(;node&&node!=head&&n<4096&&void_vm_readable(node,12);++n){
            uint32_t child=MEM32(node+8);if(child&&void_vm_readable(child,0x5C)&&MEM32(child+0x58)==window){
                if(pending==512)return 0;stack[pending++]=child;
            }
            node=MEM32(node);
        }
        if(node&&node!=head)return 0;
    }
    if(pending||!best||!target_current(a)||!target_attached(a,best)||!a->eligible(best,a->scope)||
       memcmp(best_rect,GPTR(best+0x24),sizeof best_rect))return 0;
    *x=best_x;*y=best_y;return best;
}
