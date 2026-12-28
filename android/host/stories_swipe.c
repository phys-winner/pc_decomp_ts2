/* The Stories counterpart of the Legacy tab and speed swipes (sims2_touch.c): a swipe clicks the original
 * button a step away, and the caption is published only after the game has taken it over. */
#include "host.h"
#include "controls_binding.h"
#include "stories_swipe.h"

enum { SWIPE_HUD=0x77D986A1, SWIPE_CLOCK=0x37D82A93, SWIPE_MAX=7 };
/* Ids of the original UI scripts, the same in every edition; row = family of TouchLayer.swipeLabel. */
static const uint32_t swipe_ids[][SWIPE_MAX]={
    {0x27D7258Fu,0x57E01CC1u,0x37E01CC3u,0x47E01CC5u},
    {0x0D8AB291u,0x17DEFBF5u,0x57DEFBF4u,0x47DEFBF2u,0x8B85BA4Eu,0x8B85BADDu},
    {0x40000000u,0x50000000u,0x60000000u,0x70000000u,0x80000000u},
    {0xB1u,0xB2u,0xB3u,0xB4u},
    {0x8C6B0000u,0x8C6B0001u,0x8C6B0002u,0x8C6B0003u,0x8C6B0004u,0x8C6B0005u,0x8C6B0006u},
    {0x4CB80000u,0x4CB80001u,0x4CB80002u,0x4CB80003u,0x4CB80004u,0x4CB80005u,0x4CB80006u},
    {0x6C6E0000u,0x6C6E0001u,0x6C6E0002u,0x6C6E0003u,0x6C6E0004u,0x6C6E0005u,0x6C6E0006u}
};
static const struct { uint32_t id;unsigned family; } swipe_strips[]={
    {0xA94E97E8u,1},{0xA94E97F4u,1},{0x31D5BA3Au,1},{0x49064820u,2},{0xFEED2008u,3},
    {0x4C6B1D69u,4},{0xCB980E82u,5},{0xCB980E85u,6}
};
struct swipe_set { uint32_t button[SWIPE_MAX];int left,top,right,bottom;unsigned family,count;int current; };
static struct { uint32_t button,id;unsigned family,position,count,context;int index;uint64_t expires; } swipe_pending;
static uint64_t swipe_shown;
static unsigned swipe_sequence;

static int swipe_window(uint32_t window,uint32_t manager)
{
    return void_vm_readable(window,0xEC)&&MEM32(window+4)==manager&&
        (MEM32(window+s2_controls_binding()->window_flags)&1);
}
static int swipe_button(uint32_t window)
{
    const s2_control_binding *b=s2_controls_binding();
    return (MEM32(window)==b->button_vt||MEM32(window)==b->menu_button_vt)&&(MEM32(window+b->window_flags)&0x200003u)==3;
}
/* The simulator interface that the original speed buttons use (CS 00772D46): paused at slot 68, speed 2..4 at 54. */
static int swipe_speed(void)
{
    uint32_t getter=s2_controls_binding()->edition==S2_EDITION_LS?0x00721F83u:0x007575EBu;
    if(!void_dispatch_find(getter))return -1;
    uint32_t simulator=void_call_guest(getter,0,NULL,0),vt=void_vm_readable(simulator,4)?MEM32(simulator):0;
    if(!void_vm_readable(vt,0x6C)||!void_dispatch_find(MEM32(vt+0x54))||!void_dispatch_find(MEM32(vt+0x68)))return -1;
    uint32_t speed=void_call_guest_this(MEM32(vt+0x54),simulator,0,NULL);
    if(void_call_guest_this(MEM32(vt+0x68),simulator,0,NULL)&255u)return 0;
    return speed>=2&&speed<=4?(int)speed-1:-1;
}
static void swipe_collect(uint32_t parent,uint32_t manager,unsigned depth,unsigned *budget,struct swipe_set *s)
{
    uint32_t list=MEM32(parent+0x54),head=void_vm_readable(list,4)?MEM32(list):0,node=void_vm_readable(head,12)?MEM32(head):0;
    while(node&&node!=head&&*budget&&void_vm_readable(node,12)){
        --*budget;uint32_t child=MEM32(node+8);node=MEM32(node);
        if(!swipe_window(child,manager)||MEM32(child+0x58)!=parent)continue;
        int n=-1;for(int i=0;i<SWIPE_MAX;++i)if(swipe_ids[s->family][i]&&MEM32(child+0x10)==swipe_ids[s->family][i])n=i;
        if(n>=0&&!swipe_button(child))n=-1;
        /* The original clock is always disabled; its label belongs to the speed buttons. */
        if(n>=0||(!s->family&&MEM32(child+0x10)==SWIPE_CLOCK)){
            int l=(int)MEM32(child+0x24),t=(int)MEM32(child+0x28),r=(int)MEM32(child+0x2C),b=(int)MEM32(child+0x30);
            if(r<=l||b<=t)continue;
            if(l<s->left)s->left=l;if(t<s->top)s->top=t;if(r>s->right)s->right=r;if(b>s->bottom)s->bottom=b;
            if(n>=0&&!s->button[n]){s->button[n]=child;++s->count;}
        }
        else if(depth<3)swipe_collect(child,manager,depth+1,budget,s);
    }
}
static int swipe_box(uint32_t window,uint32_t manager,unsigned family,int x,int y,struct swipe_set *s)
{
    *s=(struct swipe_set){.left=INT32_MAX,.top=INT32_MAX,.family=family,.current=-1};
    unsigned budget=512;swipe_collect(window,manager,0,&budget,s);
    return s->count>=2&&x>=s->left&&x<s->right&&y>=s->top&&y<s->bottom;
}
static int swipe_strip(uint32_t window,uint32_t manager,unsigned depth,unsigned *budget,int x,int y,struct swipe_set *s)
{
    for(unsigned n=0;n<sizeof swipe_strips/sizeof *swipe_strips;++n)
        if(MEM32(window+0x10)==swipe_strips[n].id)return swipe_box(window,manager,swipe_strips[n].family,x,y,s);
    uint32_t list=MEM32(window+0x54),head=void_vm_readable(list,4)?MEM32(list):0,node=void_vm_readable(head,12)?MEM32(head):0;
    while(depth<2&&node&&node!=head&&*budget&&void_vm_readable(node,12)){
        --*budget;uint32_t child=MEM32(node+8);node=MEM32(node);
        if(swipe_window(child,manager)&&MEM32(child+0x58)==window&&swipe_strip(child,manager,depth+1,budget,x,y,s))return 1;
    }
    return 0;
}
/* Original overlays of the same panel can cover the buttons, so the strip is looked up by the point; the walk starts
 * at the hit and ends below the full-screen layer: a window over the HUD belongs to another panel. */
static int swipe_find(uint32_t hit,uint32_t manager,uint32_t root,int x,int y,struct swipe_set *s)
{
    const s2_control_binding *b=s2_controls_binding();
    if(!b||(b->edition!=S2_EDITION_PS&&b->edition!=S2_EDITION_LS)||!swipe_window(root,manager))return 0;
    for(unsigned depth=0;hit!=root&&depth<8&&swipe_window(hit,manager);++depth,hit=MEM32(hit+0x58)){
        if((int)MEM32(hit+0x24)<=0&&(int)MEM32(hit+0x28)<=0&&MEM32(hit+0x2C)>=MEM32(root+0x2C)&&MEM32(hit+0x30)>=MEM32(root+0x30))return 0;
        unsigned budget=256;
        if(!swipe_strip(hit,manager,0,&budget,x,y,s)&&(MEM32(hit+0x10)!=SWIPE_HUD||!swipe_box(hit,manager,0,x,y,s)))continue;
        if(!s->family)s->current=swipe_speed();
        else{
            /* Pets and other variants order the same ids differently: the visible order counts. */
            unsigned count=0;for(unsigned i=0;i<SWIPE_MAX;++i)if(s->button[i])s->button[count++]=s->button[i];
            for(unsigned i=count;i<SWIPE_MAX;++i)s->button[i]=0;
            for(unsigned i=0;i<count;++i)for(unsigned j=i+1;j<count;++j)
                if((int)MEM32(s->button[j]+0x28)<(int)MEM32(s->button[i]+0x28)){
                    uint32_t swap=s->button[i];s->button[i]=s->button[j];s->button[j]=swap;}
            for(unsigned i=0;i<count;++i)if(MEM32(s->button[i]+0xE8)&1)s->current=(int)i;
        }
        /* With the simulator panel closed no tab is pressed: a swipe then opens the first tab (down) or the last (up). */
        return s->current>=0?s->button[s->current]!=0:s->family!=0;
    }
    return 0;
}
unsigned s2_swipe_kind(uint32_t hit,uint32_t manager,uint32_t root,int x,int y)
{
    struct swipe_set s;if(!swipe_find(hit,manager,root,x,y,&s))return 0;
    return s.family?512:256|1024|(unsigned)s.current<<11; /* the clock always has a current speed */
}
uint32_t s2_swipe_tab(uint32_t hit,uint32_t manager,uint32_t root,int x,int y)
{
    struct swipe_set s;if(!swipe_find(hit,manager,root,x,y,&s)||!s.family)return 0;
    for(unsigned i=0;i<s.count;++i){
        uint32_t w=s.button[i];
        if(x>=(int)MEM32(w+0x24)&&y>=(int)MEM32(w+0x28)&&x<(int)MEM32(w+0x2C)&&y<(int)MEM32(w+0x30))return w;
    }
    return 0;
}
int s2_swipe_step(uint32_t hit,uint32_t manager,uint32_t root,int x,int y,int amount,unsigned context,int *tx,int *ty)
{
    struct swipe_set s;if(!amount||!swipe_find(hit,manager,root,x,y,&s))return 0;
    int step=amount>0?1:-1,next=s.current<0&&step<0?(int)s.count:s.current;
    for(int left=amount*step;left;--left){
        int n=next+step;while(n>=0&&n<SWIPE_MAX&&!s.button[n])n+=step;
        if(n<0||n>=SWIPE_MAX)break;next=n;
    }
    if(next==s.current)return 2;
    uint32_t button=s.button[next];unsigned position=0,family=s.family;
    for(int n=0;n<=next;++n)if(s.button[n])++position;
    /* A pet's steps have the coat (..04) above the collar (..03), a Sim's have clothing (..04) below make-up (..03).
     * This holds in every UI script of every edition; ..00 and ..02 occur in both. */
    if(family==4)for(unsigned n=0,coat=0;n<s.count;++n){
        uint32_t id=MEM32(s.button[n]+0x10);
        if(id==0x8C6B0004u)coat=1;
        else if(id==0x8C6B0003u){if(coat)family=7;break;}
    }
    *tx=((int)MEM32(button+0x24)+(int)MEM32(button+0x2C))/2;*ty=((int)MEM32(button+0x28)+(int)MEM32(button+0x30))/2;
    swipe_pending.button=button;swipe_pending.id=MEM32(button+0x10);swipe_pending.family=family;
    swipe_pending.position=position;swipe_pending.count=s.count;swipe_pending.index=next;
    swipe_pending.context=context;swipe_pending.expires=void_monotonic_ns()+UINT64_C(1000000000);
    return 1;
}
void s2_swipe_pump(unsigned context)
{
    if(!swipe_pending.expires)return;
    if(void_monotonic_ns()>=swipe_pending.expires||!void_vm_readable(swipe_pending.button,0xEC)||MEM32(swipe_pending.button+0x10)!=swipe_pending.id){swipe_pending.expires=0;return;}
    /* The context is empty while the game holds the mouse for the click itself. */
    if(context!=swipe_pending.context)return;
    if(swipe_pending.family?!(MEM32(swipe_pending.button+0xE8)&1):swipe_speed()!=swipe_pending.index)return;
    swipe_pending.expires=0;
    uint64_t receipt=(uint64_t)(++swipe_sequence&0xFFFFFu)<<44|(uint64_t)swipe_pending.family<<40|
        (uint64_t)swipe_pending.count<<36|(uint64_t)swipe_pending.position<<32|swipe_pending.id;
    __atomic_store_n(&swipe_shown,receipt,__ATOMIC_RELEASE);
    void_log("[touch-section] family %u section %u/%u id=%08X",swipe_pending.family,swipe_pending.position,swipe_pending.count,swipe_pending.id);
}
int64_t s2_swipe_feedback(void) { return (int64_t)__atomic_load_n(&swipe_shown,__ATOMIC_ACQUIRE); }
