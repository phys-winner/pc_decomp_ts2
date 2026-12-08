#pragma once
#include <stdint.h>

/* Immutable guest ABI/dispatch description; never stores window pointers. */
typedef struct s2_window_binding {
    const char *edition;
    uint32_t entry, release, pin, getter, thunk, adjust;
    void (*search_fn)(void), (*fallback)(void), (*release_fn)(void);
    void (*pin_fn)(void), (*getter_fn)(void), (*thunk_fn)(void), (*adjust_fn)(void);
    unsigned readers_offset, frame_stride, base_frame, entry_backedge;
} s2_window_binding;
enum { S2_WINDOW_FAST_STATUSES = 8 };
typedef struct { unsigned nodes, foreign; } s2_window_visits;
typedef struct s2_window_state {
    int count_mode, fast_enabled, snapshot_mode;
    unsigned snapshot_reported, snapshot_counts[4];
    unsigned reported, fast_reported, histogram[S2_WINDOW_FAST_STATUSES];
    unsigned frame, used;
    struct {
        uint32_t root, id;
        unsigned hits, misses, opaque, nodes, foreign;
    } rows[64];
    int clock_mode;
    unsigned clock_reported, clock_counts[4], clock_reject[8];
} s2_window_state;
extern const s2_window_binding s2_base_window_binding;
extern s2_window_state s2_base_window_state;
#ifdef VOID_HAS_CASTAWAY
extern const s2_window_binding s2_cs_window_binding;
extern s2_window_state s2_cs_window_state;
#endif
void s2_window_search(const s2_window_binding *, s2_window_state *);
void s2_window_present(const s2_window_binding *, s2_window_state *, unsigned frame);

void s2_window_clock_enter(void);
void s2_window_clock_leave(void);
