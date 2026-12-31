/* Castaway GameLoad bindings. The original Legacy movie-open path
 * A05C0ADC-A05C0B6C fits the decoded dimensions into its parent window;
 * SimsCS 58E3B3-58E3C8 queries those dimensions but never uses them. */
#include "host.h"
#include "input.h"
#include <stdatomic.h>

#ifdef VOID_HAS_CASTAWAY
static _Atomic unsigned movie_active, movie_tap, movie_escape;
int s2_cs_movie_visible(void) { return atomic_load(&movie_active) != 0; }

/* Producer side: no guest memory reads. A tap skips only a published movie. */
int s2_cs_movie_tap(void)
{
    if (!atomic_load(&movie_active)) return 0;
    atomic_store(&movie_tap, 1);
    return 1;
}

/* A short physical/script ESC may be released between guest movie ticks. */
int s2_cs_movie_escape(void)
{
    if (!atomic_load(&movie_active)) return 0;
    atomic_store(&movie_escape, 1);
    return 1;
}

static int skip_movies(void)
{
    const char *choice = getenv("PORT_SKIP_INTRO");
    return choice && (!strcmp(choice, "1") || !strcmp(choice, "true"));
}

static uint32_t movie_call(uint32_t object, unsigned slot, int n, const uint32_t *args)
{
    if (!object || !void_vm_readable(object, 4)) return 0;
    uint32_t vt = MEM32(object);
    if (!void_vm_readable(vt + slot, 4) || !void_dispatch_find(MEM32(vt + slot))) return 0;
    return void_call_guest_this(MEM32(vt + slot), object, n, args);
}

void s2r_fit(uint32_t, uint32_t, uint32_t, uint32_t, int32_t *, int32_t *, int32_t *, int32_t *);

static void movie_fit(uint32_t owner)
{
    uint32_t player = MEM32(owner + 0x2C), parent = MEM32(owner + 0x18);
    uint32_t scratch = g_esp - 16;
    if (!player || !parent || !void_vm_writable(scratch, 16)) return;
    g_esp = scratch;
    MEM32(scratch) = MEM32(scratch + 4) = MEM32(scratch + 8) = 0;
    uint32_t query[] = {0x22BA0121u, scratch}; /* same window QI as original open/cleanup */
    movie_call(player, 0, 2, query);
    uint32_t window = MEM32(scratch);
    if (!window) return;
    uint32_t dims[] = {scratch + 4, scratch + 8};
    movie_call(player, 0x30, 2, dims);
    uint32_t sw = MEM32(scratch + 4), sh = MEM32(scratch + 8);
    uint32_t dw = movie_call(parent, 0xC4, 0, NULL), dh = movie_call(parent, 0xC8, 0, NULL);
    if (sw && sh && dw && dh && sw <= 16384 && sh <= 16384 && dw <= 16384 && dh <= 16384) {
        int32_t x, y, w, h;
        s2r_fit(sw, sh, dw, dh, &x, &y, &w, &h);
        uint32_t bounds[] = {(uint32_t)x, (uint32_t)y, (uint32_t)(x + w), (uint32_t)(y + h)};
        movie_call(window, 0x100, 4, bounds);
        void_log("[cs-movie] fit %ux%u into %ux%u: %d,%d %dx%d", sw, sh, dw, dh, x, y, w, h);
    }
    movie_call(window, 8, 0, NULL); /* release QI reference */
}

void sub_0058E1C0_lifted(void);
void sub_0058E1C0(void)
{
    if (skip_movies()) {
        /* Original missing-file branch handles transition and cleanup. ret 8. */
        void_log("[cs-movie] launcher skipped startup movie");
        g_eax = 0;
        g_esp += 12;
        return;
    }
    uint32_t owner = g_ecx;
    sub_0058E1C0_lifted();
    if ((g_eax & 0xFF) && void_vm_readable(owner, 0xC0)) {
        void_regs saved;
        void_regs_save(&saved);
        movie_fit(owner);
        void_regs_load(&saved);
    }
}

void sub_0058E485_lifted(void);
void sub_0058E485(void)
{
    uint32_t owner = g_ecx;
    if (!void_vm_readable(owner, 0xC0) || MEM32(owner) != 0x011B5D64u) {
        sub_0058E485_lifted();
        return;
    }
    unsigned state = MEM32(owner + 0xBC);
    int tap = atomic_exchange(&movie_tap, 0);
    int escape = atomic_exchange(&movie_escape, 0);
    if ((state == 3 || state == 6 || state == 7) &&
        (tap || escape || skip_movies() || MEM8(owner + 0x11) || (void_input_key_state(0x1B) & 0x8000))) {
        if (state == 3) {
            /* The EA-logo state only tests IsPlaying (+24); Stop (+20)
             * lets it take its normal state-4 cleanup, without jumping states. */
            void_regs saved;
            void_regs_save(&saved);
            movie_call(MEM32(owner + 0x2C), 0x20, 0, NULL);
            void_regs_load(&saved);
        } else MEM8(owner + 0x11) = 1; /* original state-6/7 input-skip latch */
        void_log("[cs-movie] skip state=%u tap=%d escape=%d", state, tap, escape);
    }
    sub_0058E485_lifted();
    state = void_vm_readable(owner, 0xC0) && MEM32(owner) == 0x011B5D64u ? MEM32(owner + 0xBC) : 0;
    atomic_store(&movie_active, state == 3 || state == 7);
}
#endif
