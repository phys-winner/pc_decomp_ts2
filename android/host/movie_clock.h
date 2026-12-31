/* SND returns the audible stream position. The MAD player divides that
 * position by the frame period BEFORE decoding, uploading and presenting.
 * Predict the position at display only for this virtual call (clock + 0x0c).
 * Other stream users and the mixer's actual play cursor stay unchanged. */
#ifndef S2_MOVIE_CLOCK_H
#define S2_MOVIE_CLOCK_H

#if defined(VOID_PETSTORIES)
#define MOVIE_TICK  0x0100BC30u
#define MOVIE_CLOCK 0x00DEF5E5u
#elif defined(S2_LIFESTORIES_AUDIO)
#define MOVIE_TICK  0x00F6E1B0u
#define MOVIE_CLOCK 0x00D7EE3Fu
#elif defined(S2_CASTAWAY_AUDIO)
#define MOVIE_TICK  0x0107C6A0u
#define MOVIE_CLOCK 0x00E5BF60u
#else
#define MOVIE_TICK  0xA0C5B570u
#define MOVIE_CLOCK 0xA0B141E1u
#endif

static void_fn movie_clock_original;

static void movie_clock(void)
{
    uint32_t caller = g_cur_func, stream = g_ecx, out = ARG(0);
    movie_clock_original();
    if (caller != MOVIE_TICK || !(g_eax & 0xffu)) return;

    /* Allow one smoothed game tick for decode and drawing, plus about
     * two 60 Hz refreshes for the Android presentation queue (37-42 ms
     * median swap to EGL_DISPLAY_PRESENT_TIME_ANDROID on the Mali-G51).
     * Bound the prediction across hitches and restart it on a new clip.
     * Keep frame zero while SND is still priming. */
    static uint32_t last_stream, tick_us;
    static uint64_t last_ns;
    uint64_t now = void_monotonic_ns(), gap = now - last_ns;
    uint32_t elapsed = MEM32(out);
    if (!elapsed || stream != last_stream || gap > 100000000u)
        tick_us = 16667;
    else {
        uint32_t sample = gap > 40000000u ? 40000u : (uint32_t)(gap / 1000u);
        tick_us = (7 * tick_us + sample + 4) / 8;
    }
    last_ns = now;
    last_stream = stream;
    if (elapsed) MEM32(out) = elapsed + 33 + (tick_us + 500) / 1000;
}

/* Called with the guest machine held, after the module has registered
 * its dispatch table. Reopening the output must not wrap our own hook. */
static void movie_clock_install(void)
{
    void_fn fn = void_dispatch_find(MOVIE_CLOCK);
    if (fn && fn != movie_clock && void_dispatch_find(MOVIE_TICK)) {
        movie_clock_original = fn;
        void_dispatch_add(MOVIE_CLOCK, movie_clock);
    }
}
#endif
