#ifndef S2_ROOT_STATE_LAYOUT_H
#define S2_ROOT_STATE_LAYOUT_H
#include "../runtime/recomp_types.h"
#include "../support/host_layout_v1.h"
_Static_assert(sizeof(recomp_machine_t)==S2_HOST_MACHINE_BYTES,"host machine ABI changed");
_Static_assert(_Alignof(recomp_machine_t)==16,"host machine alignment changed");
_Static_assert(sizeof(x87_window_t)==S2_HOST_X87_BYTES,"x87 storage ABI changed");
#define CHECK_OFFSET(name,offset) _Static_assert(offsetof(recomp_machine_t,name)==offset,"host offset changed: " #name);
S2_HOST_MACHINE_LAYOUT(CHECK_OFFSET)
#undef CHECK_OFFSET
#endif
