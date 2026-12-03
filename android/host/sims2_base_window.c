#include "sims2_window_search.h"

void sub_A0931546(void);
void sub_A0931546_lifted(void);
void sub_A0933FEA(void);
void sub_A0149CF0(void);
void sub_A0628EBC(void);
void sub_A0935C82(void);
void sub_A0933C35(void);

const s2_window_binding s2_base_window_binding = {
    .edition = "base",
    .entry = 0xA0931546u,
    .release = 0xA0933FEAu,
    .pin = 0xA0933C35u,
    .getter = 0xA0149CF0u,
    .thunk = 0xA0628EBCu,
    .adjust = 0xA0935C82u,
    .search_fn = sub_A0931546,
    .fallback = sub_A0931546_lifted,
    .release_fn = sub_A0933FEA,
    .pin_fn = sub_A0933C35,
    .getter_fn = sub_A0149CF0,
    .thunk_fn = sub_A0628EBC,
    .adjust_fn = sub_A0935C82,
    .readers_offset = 8, .frame_stride = 28,
    .base_frame = 1, .entry_backedge = 0,
};
s2_window_state s2_base_window_state;

void sub_A0931546(void)
{
    s2_window_search(&s2_base_window_binding, &s2_base_window_state);
}
