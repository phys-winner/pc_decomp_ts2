#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
static unsigned char memory[0x02400000];
#define GPTR(a) (memory+(uint32_t)(a))
#define MEM8(a) (*(uint8_t *)GPTR(a))
#define MEM32(a) (*(uint32_t *)GPTR(a))
static int void_vm_readable(uint32_t p,uint32_t n){return p>4096&&p<sizeof memory&&n<=sizeof memory-p;}
static void *void_dispatch_find(uint32_t va){return va>=0x401000&&va<0x1100000?(void *)(uintptr_t)1:0;}
static uint32_t void_call_guest_this(uint32_t,uint32_t,int,const uint32_t *);
static uint32_t void_call_guest(uint32_t,int,const uint32_t *,int);
static uint64_t now,ray_cost,hard_expiry;
static int ground_only;
static uint64_t void_monotonic_ns(void){return ++now;}
static void void_log(const char *format,...){va_list a;va_start(a,format);vfprintf(stderr,format,a);fputc(10,stderr);va_end(a);}
enum {S2_TOUCH_LIVE=2,S2_TOUCH_BUY=4,S2_TOUCH_BUILD=8};
enum {NODE=0x10000,OBJ1=0x20000,OBJ2=0x22000,TOOL=0x30000,SLOT=0x34000,ROOT=0x40000,SCENE=0x50000,
      SCRATCH=0x60000,NAME=0x70000,APP=0x80000,SERVICE=0x90000,HAND=0xA0000,
      PROPERTY=0x500100,NODE_GET=0x500110,SERVICE_GET=0x500120,ELIGIBLE=0x500130,RAY=0x500140};
static int active=1,deny_second,unselectable,expired_ray,which,ray_count,ctor_count,dtor_count;
static uint16_t identity=7;
static uint32_t tool_type(uint32_t object){return object&&void_vm_readable(object,4)?MEM32(object):0;}
static uint32_t void_galloc(uint32_t size){assert(size==64);return SCRATCH;}
static void void_gfree(uint32_t p){assert(p==SCRATCH);}
/* PRODUCTION */
static const s2_target_binding *b;
static int current(void *scope){(void)scope;return active&&(!hard_expiry||now<hard_expiry);}
static uint32_t pick(void *scope,int x,int y){(void)scope;return active&&x>=0&&y>=0?SCENE:0;}
static uint32_t void_call_guest(uint32_t target,int n,const uint32_t *args,int entry)
{assert(!n&&!args&&!entry);assert(target==b->actor_get||target==b->app_get);return target==b->actor_get?0xB0000:APP;}
static uint32_t void_call_guest_this(uint32_t va,uint32_t object,int n,const uint32_t *args)
{
    if(va==b->ray||va==RAY){assert(n==5&&args[2]==0&&args[3]==SCRATCH&&args[4]==0);assert(object==(b->tool_ray?TOOL:SCENE+0xE8));
        ++ray_count;now+=ray_cost;if(expired_ray)active=0;which=args[0]>=100?2:1;return ground_only||args[0]>108?0:NODE;}
    if(va==b->ground){assert(n==3&&object==SCENE+0xE8&&args[2]==SCRATCH);return 1;}
    if(va==NODE_GET){assert((object==NODE||object==NODE+0x1000)&&n==1&&args[0]==SCRATCH);return which==1?OBJ1:OBJ2;}
    if(va==b->kind_get){assert(!n&&(object==OBJ1||object==OBJ2));return unselectable?19:4;}
    if(va==b->id_get){assert(!n&&(object==OBJ1||object==OBJ2));return identity+(object==OBJ2);}
    if(va==PROPERTY){assert(n==1&&args[0]==59);return unselectable?0:167;}
    if(va==b->string_ctor){assert(!n&&object==SCRATCH+16);++ctor_count;MEM32(object)=b->string_vt;return object;}
    if(va==b->string_dtor){assert(!n&&object==SCRATCH+16);++dtor_count;return 0;}
    if(va==b->name_get){assert(n==1&&args[0]==SCRATCH+16);const char *name=object==OBJ1?"first":"second";
        strcpy((char *)GPTR(NAME),name);MEM32(args[0]+4)=NAME;MEM32(args[0]+8)=NAME+(uint32_t)strlen(name);MEM32(args[0]+12)=NAME+32;return 1;}
    if(va==SERVICE_GET){assert(!n&&object==APP);return SERVICE;}
    if(va==ELIGIBLE){assert(n==2&&object==SERVICE&&args[0]==0xB0000);return !(deny_second&&args[1]==OBJ2);}
    assert(!"unexpected guest call");return 0;
}
int main(void)
{
    const char *names[]={"castaway","petstories","lifestories"};const s2_tool_binding *tool_tables[]={&cs_tools,&ps_tools,&ls_tools};
    for(unsigned edition=0;edition<3;++edition){
        _putenv_s("PORT_DISTRIBUTION",names[edition]);b=s2_targets_binding();const s2_tool_binding *tools=tool_tables[edition];assert(b);
        memset(memory,0,sizeof memory);uint32_t vt=b->code_end+0x10000;
        MEM32(OBJ1)=MEM32(OBJ2)=vt;MEM32(vt+0x180)=b->kind_get;MEM32(vt+0xB8)=b->id_get;MEM32(vt+0x34)=PROPERTY;MEM32(vt+b->name_slot)=b->name_get;
        MEM32(NODE)=MEM32(NODE+0x1000)=vt+0x1000;MEM32(vt+0x1000+b->node_slot)=NODE_GET;
        MEM32(APP)=vt+0x2000;MEM32(vt+0x2000+0x3C)=SERVICE_GET;
        MEM32(SERVICE)=vt+0x3000;MEM32(vt+0x3000+0x48)=ELIGIBLE;
        MEM32(TOOL)=tools->live_vt;MEM32(TOOL+4)=SCENE+0xE8;MEM32(SLOT)=TOOL;
        MEM32(tools->live_vt+0x20)=b->live_click;MEM32(tools->live_vt+0x3C)=b->live_id;MEM32(tools->live_vt+0x74)=RAY;MEM32(tools->live_vt+0x78)=b->ground;
        s2_target_access access={b,tools,ROOT,SCENE,TOOL,SLOT,S2_TOUCH_LIVE,1.0,1280,720,1,0,current,pick,0};
        s2_world_targets *out=calloc(1,sizeof *out);assert(out);active=1;deny_second=unselectable=expired_ray=0;identity=7;
        assert(s2_targets_scan(&access,100,100,12,0,out));assert(out->count==3&&out->items[0].key&&out->items[1].key&&out->items[2].key==UINT64_MAX);
        assert(!strcmp(out->items[0].name,"second")&&!strcmp(out->items[1].name,"first")&&ctor_count==dtor_count);
        uint64_t key=out->items[0].key;int x=out->items[0].x,y=out->items[0].y;
        assert(s2_targets_scan(&access,x,y,0,key,out));++identity;assert(!s2_targets_scan(&access,x,y,0,key,out));--identity;
        deny_second=1;assert(!s2_targets_scan(&access,x,y,0,key,out));assert(s2_targets_scan(&access,100,100,12,0,out)&&out->count==1&&(uint32_t)out->items[0].key==OBJ1);deny_second=0;
        unselectable=1;assert(s2_targets_scan(&access,100,100,12,0,out)&&out->count==1&&out->items[0].key==UINT64_MAX);unselectable=0;
        active=0;assert(!s2_targets_scan(&access,100,100,12,0,out));active=1;expired_ray=1;assert(!s2_targets_scan(&access,100,100,12,0,out)&&!out->count);expired_ray=0;active=1;
        access.context=S2_TOUCH_BUY;assert(s2_targets_scan(&access,100,100,12,0,out)&&out->count==1&&!out->items[0].key);
        if(b->sledge_vt){
            MEM32(TOOL)=b->sledge_vt;MEM32(b->sledge_vt+0x20)=b->hand_click;MEM32(b->sledge_vt+0x3C)=b->sledge_id;
            MEM32(b->sledge_vt+0x74)=RAY;MEM32(b->sledge_vt+0x78)=b->ground;access.context=S2_TOUCH_BUILD;
            deny_second=1;assert(s2_targets_scan(&access,100,100,12,0,out)&&out->count==3);
            /* Editing selects the original dense sampler; Live action eligibility
             * cannot filter demolition candidates. Confirmation rechecks identity. */
            key=out->items[0].key;x=out->items[0].x;y=out->items[0].y;
            assert(s2_targets_scan(&access,x,y,0,key,out));++identity;assert(!s2_targets_scan(&access,x,y,0,key,out));--identity;
            MEM32(b->sledge_vt+0x3C)=b->hand_id;
            assert(!s2_targets_scan(&access,100,100,12,0,out));
            MEM32(b->sledge_vt+0x3C)=b->sledge_id;MEM32(TOOL)=tools->live_vt;deny_second=0;
        }else assert(!b->sledge_id); /* An unproved tool never receives another title's ID. */
        access.context=S2_TOUCH_LIVE;access.factor=2.3;int before=ray_count;assert(s2_targets_scan(&access,100,100,12,0,out));assert(ray_count-before<100);assert(ctor_count==dtor_count);
        /* Weak-phone dense radius 48: 1.7 ms/ray cannot fit 381 rays in
         * 500 ms. Return validated partial hits before the hard expiry. */
        access.factor=1;access.coarse=0;ray_cost=1700000;
        hard_expiry=now+500000000;access.scan_until=now+400000000;before=ray_count;
        assert(s2_targets_scan(&access,100,100,48,0,out)&&out->count==3);
        assert(ray_count-before<250&&now<hard_expiry);
        printf("PASS weak dense radius48 partial rays=%d, reserved hard-deadline budget preserved\n",ray_count-before);
        assert(out->items[0].x==100&&out->items[0].y==100); /* exact hit first */
        key=out->items[0].key;x=out->items[0].x;y=out->items[0].y;
        assert(s2_targets_scan(&access,x,y,0,key,out));
        ground_only=1;hard_expiry=now+500000000;access.scan_until=now+400000000;
        assert(s2_targets_scan(&access,100,100,48,0,out)&&out->count==1&&out->items[0].key==UINT64_MAX);
        assert(out->items[0].x==100&&out->items[0].y==100&&now<hard_expiry);
        hard_expiry=now+1000000;access.scan_until=now+400000000;
        assert(!s2_targets_scan(&access,100,100,48,0,out)&&!out->count); /* hard expiry still rejects */
        hard_expiry=0;ray_cost=0;ground_only=0;access.scan_until=0;
        access.factor=0;assert(!s2_targets_scan(&access,100,100,12,0,out));free(out);
        printf("PASS %s actual shared area sampler: distinct objects/names, eligibility, Sim filter, ID reuse, confirmation, expiry, fallback and noninteger pixel bins\n",names[edition]);
    }
    return 0;
}
