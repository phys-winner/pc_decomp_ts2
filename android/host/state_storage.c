/* Root-owned storage and cold startup binding. Never moves g_m into support. */
#ifdef S2_SHARED_SUPPORT
#include "host.h"
#include "state_storage.h"
#include "state_layout.h"
#include "../support/host_binding.h"
#include "state_storage.inc"

static void save_registers(void *buffer) { void_regs_save((void_regs *)buffer); }
static void load_registers(const void *buffer) { void_regs_load((const void_regs *)buffer); }
static uintptr_t guest_address(uint32_t address) { return (uintptr_t)ADDR(address); }

__attribute__((visibility("protected"))) unsigned s2_host_edition_v1(void)
{
#if defined(VOID_PETSTORIES)
    return S2_EDITION_PS;
#elif defined(VOID_LIFESTORIES)
    return S2_EDITION_LS;
#else
    return s2_edition()->id;
#endif
}

void void_host_support_bind(void)
{
    _Static_assert(_Alignof(void_regs)<=16,"register snapshot alignment changed");
    _Static_assert(S2_EDITION_BASE==0 && S2_EDITION_CS==1 && S2_EDITION_PS==2 && S2_EDITION_LS==3,"edition ABI changed");
#if defined(VOID_PETSTORIES)
    unsigned edition=S2_EDITION_PS;
#elif defined(VOID_LIFESTORIES)
    unsigned edition=S2_EDITION_LS;
#else
    unsigned edition=s2_edition()->id;
#endif
#define OFFSET_VALUE(name,offset) offset,
    const s2_host_context_v1 state={
        .struct_bytes=sizeof state,.abi_version=S2_HOST_ABI_VERSION,.layout_id=S2_HOST_LAYOUT_ID,
        .pointer_bits=sizeof(void *)*8,.edition=edition,.address_model=S2_HOST_ADDRESS_CALLBACKS,
        .machine_bytes=sizeof g_m,.x87_bytes=sizeof g_x87,.snapshot_bytes=sizeof(void_regs),
        .machine_offsets={S2_HOST_MACHINE_LAYOUT(OFFSET_VALUE)},
        .owner_cookie=&g_m,.machine=&g_m,.x87=&g_x87,.fp_bias=&g_fp_bias,
        .fpu_sw=&g_fpu_sw,.fpu_tw=&g_fpu_tw,.fpu_top_bias=&g_fpu_top_bias,.mmx=g_mm,
        .segments={&g_seg_cs,&g_seg_ds,&g_seg_es,&g_seg_fs,&g_seg_gs,&g_seg_ss},
        .gs_base=&g_gs_base,.es_base=&g_es_base,.memory_base_slot=&g_mem_base,
        .yield_hook_slot=&recomp_yield_hook,.thread_current=void_thread_current_opaque,
        .machine_enter=void_machine_enter,.machine_leave=void_machine_leave,
        .blocking_begin=void_blocking_begin,.blocking_end=void_blocking_end,
        .regs_save=save_registers,.regs_load=load_registers,
        .vm_readable=void_vm_readable,.vm_writable=void_vm_writable,.guest_address=guest_address,
    };
#undef OFFSET_VALUE
    int result=s2_host_bind_v1(&state);
    if (result!=S2_HOST_BIND_OK) void_fatal("shared host state binding refused (%d)",result);
    void_log("[hostshare] state-v1 edition=%u machine=%u snapshot=%u",state.edition,state.machine_bytes,state.snapshot_bytes);
}
#endif
