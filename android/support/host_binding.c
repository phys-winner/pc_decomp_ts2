#include "host_binding.h"
#include <stdatomic.h>

static _Atomic unsigned publication;
static s2_host_context_v1 published;
#define OFFSET_VALUE(name,offset) offset,
static const uint32_t expected_offsets[]={S2_HOST_MACHINE_LAYOUT(OFFSET_VALUE)};
#undef OFFSET_VALUE

static int valid(const s2_host_context_v1 *s)
{
    if (!s || s->struct_bytes!=sizeof *s || s->abi_version!=S2_HOST_ABI_VERSION ||
        s->layout_id!=S2_HOST_LAYOUT_ID || s->pointer_bits!=sizeof(void *)*8 ||
        s->edition>3 || s->address_model!=S2_HOST_ADDRESS_CALLBACKS || s->reserved ||
        s->machine_bytes!=S2_HOST_MACHINE_BYTES || s->x87_bytes!=S2_HOST_X87_BYTES ||
        !s->snapshot_bytes || s->snapshot_bytes>65536) return 0;
    for (unsigned i=0;i<S2_HOST_MACHINE_FIELDS;i++)
        if (s->machine_offsets[i]!=expected_offsets[i]) return 0;
    for (unsigned i=0;i<6;i++) if (!s->segments[i]) return 0;
    return s->owner_cookie && s->machine && s->x87 && s->fp_bias && s->fpu_sw &&
        s->fpu_tw && s->fpu_top_bias && s->mmx && s->gs_base && s->es_base &&
        s->memory_base_slot && s->yield_hook_slot && s->thread_current &&
        s->machine_enter && s->machine_leave && s->blocking_begin && s->blocking_end &&
        s->regs_save && s->regs_load && s->vm_readable && s->vm_writable && s->guest_address;
}

static int equal(const s2_host_context_v1 *a,const s2_host_context_v1 *b)
{
    /* All other scalar/offset fields were checked against this ABI by valid().
     * Compare members, never struct padding supplied by a caller. */
    if (a->edition!=b->edition || a->snapshot_bytes!=b->snapshot_bytes) return 0;
#define SAME(member) if (a->member!=b->member) return 0;
    SAME(owner_cookie) SAME(machine) SAME(x87) SAME(fp_bias) SAME(fpu_sw) SAME(fpu_tw)
    SAME(fpu_top_bias) SAME(mmx) SAME(gs_base) SAME(es_base) SAME(memory_base_slot)
    SAME(yield_hook_slot) SAME(thread_current) SAME(machine_enter) SAME(machine_leave)
    SAME(blocking_begin) SAME(blocking_end) SAME(regs_save) SAME(regs_load)
    SAME(vm_readable) SAME(vm_writable) SAME(guest_address)
#undef SAME
    for (unsigned i=0;i<6;i++) if (a->segments[i]!=b->segments[i]) return 0;
    return 1;
}

int s2_host_bind_v1(const s2_host_context_v1 *state)
{
    if (!valid(state)) return S2_HOST_BIND_INVALID;
    unsigned empty=0;
    if (atomic_compare_exchange_strong_explicit(&publication,&empty,1,memory_order_acq_rel,memory_order_acquire)) {
        published=*state;
        atomic_store_explicit(&publication,2,memory_order_release);
        return S2_HOST_BIND_OK;
    }
    while (atomic_load_explicit(&publication,memory_order_acquire)!=2) {}
    return equal(&published,state)?S2_HOST_BIND_OK:S2_HOST_BIND_CONFLICT;
}

const s2_host_context_v1 *s2_host_state_v1(void)
{
    return atomic_load_explicit(&publication,memory_order_acquire)==2?&published:NULL;
}
