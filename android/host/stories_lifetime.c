/* Shared original service teardown: retain borrowed allocators through CRT,
 * and pass the still-live destroying server to its original unsubscribe API. */
#include "host.h"
#include "stories_originals.h"
#include "edition_binding.h"
#include "stories_lifetime.h"
typedef struct {uint32_t allocator,destroy,unsubscribe;} lifetime_binding;
static const lifetime_binding lifetime_bindings[]={
    {0xE4AFF0,0xE53162,0x40FB70},
    {0xDDE930,0xDE6903,0x40FB80},
    {0xD6D659,0xD7623F,0x40F7DB}
};
static _Thread_local uint32_t destroying_message_server;
typedef struct allocator_ref {uint32_t object;struct allocator_ref *next;} allocator_ref;
static allocator_ref *allocators;
static int allocators_closing;
static void_fn allocator_original,destroy_original,unsubscribe_original;
void s2_lifetime_allocator(void (*original)(void))
{
    original();uint32_t object=g_eax;
    if(!object||allocators_closing)return;
    for(allocator_ref *p=allocators;p;p=p->next)if(p->object==object)return;
    allocator_ref *p=malloc(sizeof *p);if(!p)void_fatal("cannot retain original allocator");
    p->object=object;p->next=allocators;allocators=p;
    void_regs saved;void_regs_save(&saved);
    void_call_guest_this(MEM32(MEM32(object)+4),object,0,0);
    void_log("[stories-lifetime] retained allocator %08X",object);void_regs_load(&saved);
}
void s2_lifetime_end(void)
{
    allocators_closing=1;void_regs saved;void_regs_save(&saved);
    while(allocators){
        allocator_ref *p=allocators;uint32_t object=p->object;allocators=p->next;free(p);
        uint32_t refs=void_call_guest_this(MEM32(MEM32(object)+8),object,0,0);
        void_log("[stories-lifetime] released allocator %08X (references %u)",object,refs);
    }
    void_regs_load(&saved);
}
void s2_lifetime_server_destroy(void (*original)(void))
{
    uint32_t previous=destroying_message_server;destroying_message_server=g_ecx;
    original();destroying_message_server=previous;
}
void s2_lifetime_unsubscribe(void (*original)(void))
{
    uint32_t slot=g_esp+8,server=destroying_message_server;
    if(!server||MEM32(slot)){original();return;}
    MEM32(slot)=server;original();MEM32(slot)=0;
}
static void allocator_hook(void){s2_lifetime_allocator(allocator_original);}
static void destroy_hook(void){s2_lifetime_server_destroy(destroy_original);}
static void unsubscribe_hook(void){s2_lifetime_unsubscribe(unsubscribe_original);}
void s2_lifetime_hooks_init(void)
{
    static int initialized;unsigned ed=s2_edition()->id;
    /* CS's existing generated override entries delegate to this same core. */
    if(initialized||ed<S2_EDITION_PS||ed>S2_EDITION_LS)return;
    const lifetime_binding *b=lifetime_bindings+ed-S2_EDITION_CS;
    allocator_original=s2_original_find(b->allocator);destroy_original=s2_original_find(b->destroy);
    unsubscribe_original=s2_original_find(b->unsubscribe);
    if(!allocator_original||!destroy_original||!unsubscribe_original){void_log("[stories-lifetime] disabled: original dispatch missing");return;}
    initialized=1;void_dispatch_add(b->allocator,allocator_hook);void_dispatch_add(b->destroy,destroy_hook);
    void_dispatch_add(b->unsubscribe,unsubscribe_hook);
    void_log("[stories-lifetime] original allocator/unsubscribe teardown installed for %s",s2_edition()->distribution);
}
