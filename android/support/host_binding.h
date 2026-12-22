/* Process-lifetime borrowed root state. No allocation or C++ object crosses this ABI. */
#ifndef S2_HOST_BINDING_H
#define S2_HOST_BINDING_H
#include <stddef.h>
#include <stdint.h>
#include "host_layout_v1.h"
#define S2_HOST_ABI_VERSION 1u
#define S2_HOST_ADDRESS_CALLBACKS 1u
#if defined(_WIN32)
#define S2_HOST_API __declspec(dllexport)
#else
#define S2_HOST_API __attribute__((visibility("default")))
#endif
enum { S2_HOST_BIND_OK=0, S2_HOST_BIND_INVALID=-1, S2_HOST_BIND_CONFLICT=-2 };
typedef struct s2_host_context_v1 {
    uint32_t struct_bytes, abi_version;
    uint64_t layout_id;
    uint32_t pointer_bits, edition, address_model, reserved;
    uint32_t machine_bytes, x87_bytes, snapshot_bytes, machine_offsets[S2_HOST_MACHINE_FIELDS];
    const void *owner_cookie;
    void *machine, *x87;
    int *fp_bias;
    uint16_t *fpu_sw, *fpu_tw;
    unsigned *fpu_top_bias;
    uint64_t *mmx;
    uint16_t *segments[6];
    uint32_t *gs_base, *es_base;
    ptrdiff_t *memory_base_slot;
    void (**yield_hook_slot)(void);
    /* Returns this calling thread's EXISTING opaque root record, or NULL.
     * Never cache the result across thread exit or use it from another thread. */
    void *(*thread_current)(void);
    void (*machine_enter)(void), (*machine_leave)(void);
    void (*blocking_begin)(void), (*blocking_end)(void);
    /* Opaque buffers of snapshot_bytes, aligned at least 16 bytes. Caller owns
     * the buffers and must hold the root machine while saving/loading. */
    void (*regs_save)(void *), (*regs_load)(const void *);
    int (*vm_readable)(uint32_t,uint32_t), (*vm_writable)(uint32_t,uint32_t);
    /* Root ADDR semantics, including segmented ARM32 mapping. Not a span proof.
     * Hoist a proved contiguous mapping outside hot loops; never add a getter
     * or edition branch to MEM/dispatch through this interface. */
    uintptr_t (*guest_address)(uint32_t);
} s2_host_context_v1;
#ifdef __cplusplus
extern "C" {
#endif
/* Copies this descriptor once. Pointers/functions remain borrowed from a root
 * mapped for the process lifetime. Equal repeat binds are idempotent; another
 * owner or changed descriptor is refused. Binding does not acquire the machine. */
S2_HOST_API int s2_host_bind_v1(const s2_host_context_v1 *state);
/* Acquire-published immutable descriptor, NULL before bind. The pointed-to root
 * registers remain mutable under that root's existing machine lock. */
S2_HOST_API const s2_host_context_v1 *s2_host_state_v1(void);
#ifdef __cplusplus
}
#endif
#endif
