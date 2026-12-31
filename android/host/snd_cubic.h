/* Scalar-compatible SND four-point interpolation, shared by every edition.
 * PS 01006C01 / LS 00F69161 are the original scalar references. The SSE
 * alternatives square t twice (t^4); use the scalar t^3 polynomial instead. */
#ifndef S2_SND_CUBIC_H
#define S2_SND_CUBIC_H
static void s2_snd_cubic(void)
{
    static int logged;
    int32_t count = (int32_t)ARG(0);
    if (count > 0 && !logged) {
        logged = 1;
        void_log("[snd] native cubic kernel active (original scalar PCM parity)");
    }
    const float *source = (const float *)GPTR(ARG(1));
    float *output = (float *)GPTR(ARG(2));
    uint32_t position_ptr = ARG(3), fraction_ptr = ARG(4);
    uint32_t position = MEM32(position_ptr), phase = MEM32(fraction_ptr) >> 16;
    uint32_t step = (ARG(5) << 16) | (ARG(6) >> 16);
    for (int32_t i = 0; i < count; ++i) {
        float t = (float)phase * 1.5258e-5f;
        const float *at = source + position;
        float a = 0.5f * (3.0f * (at[0] - at[1]) - at[-1] + at[2]);
        float b = at[-1] + 2.0f * at[1] - 0.5f * (5.0f * at[0] + at[2]);
        float c = 0.5f * (at[1] - at[-1]);
        output[i] = at[0] + t * (c + t * (b + t * a));
        phase += step;
        position += phase >> 16;
        phase &= 0xFFFFu;
    }
    MEM32(position_ptr) = position;
    MEM32(fraction_ptr) = phase << 16;
    g_esp += 4; /* cdecl: caller removes seven arguments. */
}
#endif
