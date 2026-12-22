/* One original optional-work admission budget for every edition. This leaves
 * original thumbnail cache lookup, generation, publication and invalidation intact. */
#include "host.h"
#include "stories_originals.h"
#include "input.h"
#include "preview_budget.h"
#include "edition_binding.h"
#include <stdatomic.h>
static _Atomic uint64_t budget_frame,input_frame;
static _Atomic int input_seen,quiet_enabled=1;
static uint64_t consumed_frame;
static int consumed;
int void_is_main_guest_thread(void);
void s2_preview_budget_frame(void){if(void_is_main_guest_thread())++budget_frame;}
void s2_preview_budget_input(void){input_frame=budget_frame;input_seen=1;}
void s2_preview_budget_quiet(int enabled){quiet_enabled=!!enabled;}
int s2_preview_budget_take(int pending,int input_ready)
{
    uint64_t frame=budget_frame;
    if(!pending||!void_is_main_guest_thread()||(consumed&&consumed_frame==frame)||
        (void_audio_pause_state()&1u))return 0;
    if(quiet_enabled&&(!input_ready||void_input_active()||(input_seen&&input_frame==frame)))return 0;
    consumed=1;consumed_frame=frame;return 1;
}
typedef struct {uint32_t update;uint16_t pending,cap;} budget_binding;
static const budget_binding budget_bindings[]={
    {0x62145A,0x18,0x4C},{0x60C570,0x24,0x4C},{0x5DE998,0x50,0x40}
};
static const budget_binding *budget_binding_current;
static void_fn budget_update_original;
static void budget_update_hook(void)
{
    const budget_binding *b=budget_binding_current;uint32_t owner=g_ecx;
    if(!b||!void_is_main_guest_thread()||!void_vm_writable(owner,0x64))goto original;
    uint32_t vt=MEM32(owner);
    if(!void_vm_readable(vt,0x18)||MEM32(vt+0x14)!=b->update)goto original;
    uint32_t add=MEM32(vt+4),release=MEM32(vt+8);
    if(!void_dispatch_find(add)||!void_dispatch_find(release))goto original;
    void_regs entry;void_regs_save(&entry);void_call_guest_this(add,owner,0,0);
    uint32_t cap=MEM32(owner+b->cap),head=MEM32(owner+b->pending);
    int patched=cap&&void_vm_readable(head,4);
    if(patched){int pending=MEM32(head)!=head;MEM32(owner+b->cap)=s2_preview_budget_take(pending,1)?1u:0u;}
    void_regs_load(&entry);budget_update_original();
    void_regs result;void_regs_save(&result);
    if(patched)MEM32(owner+b->cap)=cap;
    void_call_guest_this(release,owner,0,0);void_regs_load(&result);return;
original:
    budget_update_original();
}
void s2_preview_budget_hooks_init(void)
{
    if(budget_binding_current)return;
    unsigned ed=s2_edition()->id;if(ed<S2_EDITION_PS||ed>S2_EDITION_LS)return;
    const budget_binding *b=budget_bindings+ed-S2_EDITION_CS;
    budget_update_original=s2_original_find(b->update);
    if(!budget_update_original){void_log("[preview-budget] disabled: original update missing");return;}
    budget_binding_current=b;void_dispatch_add(b->update,budget_update_hook);
    void_log("[preview-budget] %s original=%08X pending=+%X cap=+%X",s2_edition()->distribution,b->update,b->pending,b->cap);
}
