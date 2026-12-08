#ifdef VOID_HAS_CASTAWAY
#include "sims2_window_search.h"

void sub_006CB7EF(void);
void sub_006CB7EF_lifted(void);
void sub_006CA59D(void);
void sub_00F5AA70(void);
void sub_00525E4E(void);
void sub_006D1C6E(void);

const s2_window_binding s2_cs_window_binding = {
    .edition = "cs",
    .entry = 0x006CB7EFu,
    .release = 0x006CA59Du,
    .getter = 0x00F5AA70u,
    .thunk = 0x00525E4Eu,
    .adjust = 0x006D1C6Eu,
    .search_fn = sub_006CB7EF,
    .fallback = sub_006CB7EF_lifted,
    .release_fn = sub_006CA59D,
    .getter_fn = sub_00F5AA70,
    .thunk_fn = sub_00525E4E,
    .adjust_fn = sub_006D1C6E,
    .readers_offset = 4, .frame_stride = 32,
    .base_frame = 0, .entry_backedge = 1,
};
s2_window_state s2_cs_window_state;

void sub_006CB7EF(void)
{
    s2_window_search(&s2_cs_window_binding, &s2_cs_window_state);
}
/* Keep the exact original helper ABI/getter/visibility logic. The shared
 * search may fuse only the strictly guarded read-only timer phase. */
void sub_006CC0A6_lifted(void);
void sub_006CC0A6(void)
{
    s2_window_clock_enter();
    sub_006CC0A6_lifted();
    s2_window_clock_leave();
}
#endif
