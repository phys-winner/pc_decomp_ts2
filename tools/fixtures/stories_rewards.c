#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static uint32_t *memory,g_eax,g_ecx,g_esp=0x100000;
#define MEM32(p) memory[(uint32_t)(p)/4]
typedef void (*void_fn)(void);
static int void_vm_readable(uint32_t p,uint32_t n){return p&&p<0x2000000&&n<=0x2000000-p;}
static void void_log(const char *text,...){(void)text;}
static void_fn void_dispatch_find(uint32_t);
static void void_dispatch_add(uint32_t,void_fn);
static uint32_t void_call_guest_this(uint32_t,uint32_t,int,const uint32_t *);
/* HEADERS */
static struct {unsigned manager_root,manager_capture,manager_modal;} control={0x40,0x30,0x38};
typedef __typeof__(control) s2_control_binding;
static const s2_control_binding *s2_controls_binding(void){return &control;}
static const s2_catalog_binding *s2_catalog_binding_current(void);
/* PRODUCTION */
enum {ROOT=0x1000,OWNER=0x2000,WINDOW=0x3000,MANAGER=0x4000,CATALOG=0x5000,THUMB=0x6000,ITEMS=0x7000,PRODUCTS=0x8000,PRODUCT=0x9000,CARD=0xA000,TARGET=0xB000,ROUTER=0xC000,WVT=0xD000,TVT=0xD100,RVT=0xD200,GVT=0xD300,WINCARD=0xE000};
static const s2_catalog_binding cards[]={
 {.card_vt=0x11B94A8,.popup_vt=0x11B9448,.adapter_vt=0x11B9524,.show=0x5AF7F1,.pause_timer=0xE427A6},
 {.card_vt=0x1142DA8,.popup_vt=0x1142D50,.adapter_vt=0x1142E24,.show=0x59E47B,.pause_timer=0xDD60E5},
 {.card_vt=0x1094D78,.popup_vt=0x1094D20,.adapter_vt=0x1094DF4,.show=0x579182,.pause_timer=0xD65155}
};
static const s2_catalog_binding *s2_catalog_binding_current(void){return cards+TEST_ED-1;}
static void_fn panel_entry,select_entry;
static unsigned epoch=4,expected=4,prepare_calls,shown,stopped,original_sends,original_selects,refs_cat,refs_thumb;
static int mutate;
static unsigned preparing;static uint32_t explicit_popup;
static void real_panel(void){++original_sends;g_eax=23;g_esp+=12;}
static void real_select(void){++original_selects;g_eax=24;g_esp+=8;}
static void noop(void){}
static void_fn void_dispatch_find(uint32_t va){
 if(va==300)return panel_entry?panel_entry:real_panel;
 if(va==reward_current()->select)return select_entry?select_entry:real_select;
 return va?noop:0;
}
static void void_dispatch_add(uint32_t va,void_fn fn){if(va==300)panel_entry=fn;else{assert(va==reward_current()->select);select_entry=fn;}}
int s2_catalog_preparing(void){return (int)preparing;}
void s2_catalog_prepare_scope(int enter){if(enter)++preparing;else{assert(preparing);--preparing;}}
int s2_catalog_card_frame(uint32_t window){return window==WINCARD;}
void s2_catalog_show_explicit(const s2_catalog_binding *c,uint32_t p,uint32_t manager){assert(manager==MANAGER);uint32_t old=explicit_popup;explicit_popup=p;void_call_guest_this(c->show,p,0,0);explicit_popup=old;}
static uint32_t void_call_guest_this(uint32_t fn,uint32_t self,int argc,const uint32_t *args){
 const reward_binding *b=reward_current();const s2_catalog_binding *card=s2_catalog_binding_current();
 if(fn==100||fn==104){assert(!argc);if(self==CATALOG){if(fn==100)++refs_cat;else{assert(refs_cat);--refs_cat;}}else{assert(self==THUMB);if(fn==100)++refs_thumb;else{assert(refs_thumb);--refs_thumb;}}return 0;}
 if(fn==200){assert(self==OWNER&&!argc);return TARGET;}
 if(fn==204){assert(self==TARGET&&!argc);return ROUTER;}
 if(fn==card->pause_timer){assert(self==CARD+0x38);++stopped;return 0;}
 if(fn==card->show){assert(self==CARD+8&&!argc);if(!preparing||explicit_popup==self)++shown;return 0;}
 assert(fn==b->prepare&&self==CATALOG&&argc==(TEST_ED==3?2:3)&&args[0]==1&&args[1]==0);if(argc==3)assert(!args[2]);
 ++prepare_calls;assert(refs_cat==1&&refs_thumb==1&&preparing);
 uint32_t old_sp=g_esp,old_ecx=g_ecx,old_eax=g_eax;
 g_ecx=CATALOG+b->grid;g_esp=0x110000;select_entry();assert(g_esp==0x110008&&!g_eax);
 g_ecx=ROUTER;g_esp=0x110000;MEM32(g_esp+4)=TARGET;MEM32(g_esp+8)=0x111000;MEM32(0x111000)=3;MEM32(0x111004)=0x8DACDCAF;
 panel_entry();assert(g_esp==0x11000C&&g_eax==1);
 g_ecx=ROUTER;g_esp=0x110000;MEM32(0x111004)=0x99;panel_entry();assert(g_esp==0x11000C&&g_eax==23);
 void_call_guest_this(card->show,CARD+8,0,0);assert(!shown);
 if(mutate==1)++epoch;if(mutate==2)MEM32(PRODUCTS+4)=PRODUCT+4;
 g_esp=old_sp;g_ecx=old_ecx;g_eax=old_eax;return 0;
}
static void ring(uint32_t window,uint32_t proc,uint32_t head){MEM32(window+0x98)=head;MEM32(head)=head+0x10;MEM32(head+4)=head+0x10;MEM32(head+0x10)=head;MEM32(head+0x14)=head;MEM32(head+0x18)=proc;}
static int guard(void *p){(void)p;return epoch==expected;}
int main(void){
 _putenv_s("PORT_DISTRIBUTION",TEST_ED==1?"castaway":TEST_ED==2?"petstories":"lifestories");
 memory=calloc(0x2000000/4,4);assert(memory);const reward_binding *b=reward_current();const s2_catalog_binding *card=s2_catalog_binding_current();
 uint32_t windows[]={ROOT,OWNER,WINDOW,WINCARD};for(unsigned n=0;n<4;++n){MEM32(windows[n])=WVT;MEM32(windows[n]+4)=MANAGER;MEM32(windows[n]+0xD8)=3;MEM32(windows[n]+0x58)=n==2||n==3?OWNER:ROOT;}
 MEM32(MANAGER+0x40)=ROOT;MEM32(WVT+0x2C)=200;MEM32(TARGET)=TVT;MEM32(TVT+0x18)=204;MEM32(ROUTER)=RVT;MEM32(RVT+0x34)=300;
 MEM32(CATALOG)=b->catalog;MEM32(CATALOG+b->owner)=OWNER;MEM32(CATALOG+b->grid)=GVT;MEM32(GVT+0x18)=b->select;
 MEM32(b->catalog+4)=100;MEM32(b->catalog+8)=104;MEM32(THUMB)=b->thumbnail;MEM32(b->thumbnail+4)=100;MEM32(b->thumbnail+8)=104;
 MEM32(THUMB+0x0C)=WINDOW;MEM32(THUMB+0x20)=1;MEM32(THUMB+0x24)=0;
 MEM32(CATALOG+0x10)=ITEMS;MEM32(CATALOG+0x24)=1;MEM32(ITEMS)=WINDOW;MEM32(ITEMS+4)=THUMB;
 MEM32(CATALOG+b->products)=PRODUCTS;MEM32(CATALOG+b->end)=PRODUCTS+8;MEM32(PRODUCTS+4)=PRODUCT;MEM32(PRODUCT)=WVT;
 ring(WINDOW,THUMB,0x120000);ring(OWNER,CATALOG,0x120040);
 MEM32(CATALOG+b->adapter)=CARD+0x90;MEM32(CARD)=card->card_vt;MEM32(CARD+8)=card->popup_vt;MEM32(CARD+0x90)=card->adapter_vt;MEM32(CARD+0x68)=WINCARD;MEM32(WINCARD+0xD8)=0x8C102; // the attach hides the card's frame; only Show makes it visible
 s2_reward_scope s={0};assert(s2_rewards_target(WINDOW,MANAGER,ROOT,&s)&&s.thumbnail==THUMB&&s.catalog==CATALOG);
 uint32_t sp=g_esp;assert(s2_rewards_info(&s,guard,0)&&shown==1&&prepare_calls==1&&!refs_cat&&!refs_thumb&&!preparing&&g_esp==sp);
 assert(original_sends==1&&!original_selects);g_esp=0x110000;g_ecx=CATALOG+b->grid;select_entry();assert(original_selects==1&&g_esp==0x110008);
 shown=0;mutate=1;assert(!s2_rewards_info(&s,guard,0)&&!shown&&stopped==1&&!refs_cat&&!refs_thumb);expected=epoch;
 mutate=2;assert(!s2_rewards_info(&s,guard,0)&&!shown&&stopped==2&&!refs_cat&&!refs_thumb);MEM32(PRODUCTS+4)=PRODUCT;mutate=0;
 MEM32(THUMB+0x20)=2;assert(!s2_rewards_target(WINDOW,MANAGER,ROOT,&s));MEM32(THUMB+0x20)=1;
 MEM32(MANAGER+0x30)=WINDOW;assert(!s2_rewards_target(WINDOW,MANAGER,ROOT,&s));MEM32(MANAGER+0x30)=0;
 MEM32(WINDOW+0xD8)=1;assert(!s2_rewards_target(WINDOW,MANAGER,ROOT,&s));MEM32(WINDOW+0xD8)=3;
 MEM32(0x120014)=0;assert(!s2_rewards_target(WINDOW,MANAGER,ROOT,&s));MEM32(0x120014)=0x120000;
 assert(s2_rewards_target(WINDOW,MANAGER,ROOT,&s));MEM32(ITEMS+4)=THUMB+4;assert(!s2_rewards_info(&s,guard,0));
 printf("PASS %s actual shared rewards: original ABI, hold-only card, scoped selection suppression, unrelated notifications, refs, stale epoch/product/cell/chain/capture\n",s2_edition()->distribution);
 free(memory);return 0;
}
