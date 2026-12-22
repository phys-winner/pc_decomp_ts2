/* The game's sound engine without DirectSound.
 *
 * The Sims 2 plays every sound through EA's SND library (9.04, linked into
 * Sims2EP9.exe: "SND supports %d voices on device main"). SND mixes all voices
 * itself, in 10 ms ticks of 16-frame blocks, and its PC driver only copied that
 * 16-bit mix into a looping half-second DirectSound buffer from SND's service
 * thread, 45 ms ahead of the write cursor. That driver is native here
 * (tools/build_android.py NATIVE_OVERRIDES), so SND renders straight into the
 * FIFO of the native output (audio.c), which an AAudio low-latency callback
 * drains, at the device's own rate (SND mixes at 11025..48000 Hz):
 *
 *   0xA00E9ACB  probe: stereo output                     (was DirectSoundCreate, GetCaps, SetFormat tries)
 *   0xA00E9C68  open: rate, mixer and output             (DirectSoundCreate, the buffers, Play)
 *   0xA00E98CB  close                                    (Release)
 *   0xA00E9931  latency: mixed PCM not yet heard, in ms  (GetCurrentPosition)
 *   0xA00E9E0D  fill: render up to the FIFO's high mark  (GetCurrentPosition, Lock, Unlock)
 *   0xA00EA0DD  service thread: runs when the output asks (a 10 ms Sleep loop)
 *
 * SND retains its voices, streams, mixer lock and thread lifetime. Both games'
 * four-point interpolation kernel below is native; the rest of its mix runs
 * unchanged. DirectSound itself is not provided any more. */
#include "host.h"
#include <stdlib.h>

#ifdef S2_LIFESTORIES_AUDIO
#include "lifestories_audio.h"
#define SND_ADDRESS(legacy, castaway) LS_SND_##castaway
#elif defined(S2_CASTAWAY_AUDIO)
#define SND_ADDRESS(legacy, castaway) castaway
#define sub_A00E9ACB sub_01070E5C
#define sub_A00E9C68 sub_01071024
#define sub_A00E98CB sub_01070C5C
#define sub_A00E9931 sub_01070CC2
#define sub_A00E9E0D sub_01071217
#define sub_A00EA0DD sub_010714E7
#define sub_A00EF830 sub_01077650
#define sub_A00EF830_lifted sub_01077650_lifted
#define sub_A00E9ACB_lifted sub_01070E5C_lifted
#define sub_A00E9C68_lifted sub_01071024_lifted
#define sub_A00E98CB_lifted sub_01070C5C_lifted
#define sub_A00E9931_lifted sub_01070CC2_lifted
#define sub_A00E9E0D_lifted sub_01071217_lifted
#define sub_A00EA0DD_lifted sub_010714E7_lifted
#else
#define SND_ADDRESS(legacy, castaway) legacy
#endif

/* SND state. The configuration (156 bytes at 0xA10FE9BC) is restored from a
 * snapshot taken when it was last applied (0xA10FEA6C) whenever it is applied
 * again while SND is open: the output's rate and channels go into both. */
#define SND_QUALITY_APPLIED SND_ADDRESS(0xA10FF8C6u, 0x01472036u)
#define SND_CONFIG        SND_ADDRESS(0xA10FE9BCu, 0x01471114u)
#define SND_SNAPSHOT      SND_ADDRESS(0xA10FEA6Cu, 0x014711C4u)
#define SNAPSHOT(field)   (SND_SNAPSHOT + ((field) - SND_CONFIG))
#define SND_RATE_MIN      SND_ADDRESS(0xA10FE9A0u, 0x014710F8u)   /* u16, 11025 */
#define SND_RATE_MAX      SND_ADDRESS(0xA10FE9A2u, 0x014710FAu)   /* u16, 48000 */
#define SND_RATE          SND_ADDRESS(0xA10FE9C6u, 0x0147111Eu)   /* u16, 44100 by default */
#define SND_VOICES        SND_ADDRESS(0xA10FE9CAu, 0x01471122u)   /* u8 */
#define SND_CHANNELS      SND_ADDRESS(0xA10FE9DFu, 0x01471137u)   /* u8: main channels */
#define SND_LFE           SND_ADDRESS(0xA10FE9E0u, 0x01471138u)   /* u8: a low-frequency channel */
#define SND_THREAD_RUN    SND_ADDRESS(0xA10FE995u, 0x0147133Du)   /* u8: the service thread keeps running */
#define SND_THREAD_ALIVE  SND_ADDRESS(0xA10FE994u, 0x0147133Cu)   /* u8: cleared as it exits (its stop spins on it) */
#define SND_SERVICE_PRE   SND_ADDRESS(0xA10FEBC0u, 0x01471318u)   /* optional hooks around a service */
#define SND_SERVICE_POST  SND_ADDRESS(0xA10FEBC4u, 0x0147131Cu)
#define SND_DS_PRIMARY    SND_ADDRESS(0xA10FEC3Cu, 0x0147138Cu)   /* the driver's DirectSound buffers: stay NULL */
#define SND_DS_BUFFER     SND_ADDRESS(0xA10FEC40u, 0x01471390u)
#define SND_LOCK          SND_ADDRESS(0xA10FEBD4u, 0x014713F0u)   /* HANDLE of SND's Win32 mutex */

#define SND_MIXER_INIT    SND_ADDRESS(0xA00EC268u, 0x01073DD6u)   /* cdecl (params *) */
#define SND_MIXER_FREE    SND_ADDRESS(0xA00EBEB1u, 0x010738CCu)
#define SND_VOICE_DONE    SND_ADDRESS(0xA00EB551u, 0x01072DD2u)   /* callback handed to the mixer */
#define SND_RENDER        SND_ADDRESS(0xA00E99A4u, 0x01070D35u)   /* cdecl (int16 **out, frames) */
#define SND_SERVICE       SND_ADDRESS(0xA00EA0CCu, 0x010714D6u)   /* SND's lock/fill/unlock */

/* probe(u8 *max_channels, u8 formats[4]) -> 0: mono and stereo. */
void sub_A00E9ACB_lifted(void);
void sub_A00E9ACB(void)
{
    uint32_t max_channels = ARG(0), formats = ARG(1);
    if (max_channels && void_vm_writable(max_channels, 1)) MEM8(max_channels) = 2;
    if (formats && void_vm_writable(formats, 4)) {
        MEM8(formats) = 1;          /* mono */
        MEM8(formats + 1) = 1;      /* stereo */
        MEM8(formats + 2) = 0;      /* quadraphonic */
        MEM8(formats + 3) = 0;      /* 5.1 */
    }
    g_eax = 0;
    g_esp += 4;
}

/* open(int device, bool start_mixer) -> 0. The original reported DirectSound
 * failures here ("No sound hardware is present"); the native output always
 * opens: without a device its null sink keeps SND's clock. */
void sub_A00E9C68_lifted(void);
void sub_A00E9C68(void)
{
    uint32_t sp = g_esp, start_mixer = ARG(1) & 0xFFu, asked = MEM16(SND_RATE);
    if (MEM8(SND_CHANNELS) != 2 || MEM8(SND_LFE)) {
        void_log("[snd] %u+%u channels configured; the output is stereo", MEM8(SND_CHANNELS), MEM8(SND_LFE));
        MEM8(SND_CHANNELS) = MEM8(SNAPSHOT(SND_CHANNELS)) = 2;
        MEM8(SND_LFE) = MEM8(SNAPSHOT(SND_LFE)) = 0;
    }
    uint32_t low = MEM16(SND_RATE_MIN), high = MEM16(SND_RATE_MAX);
    if (!low || low > high) { low = 11025; high = 48000; }
    uint32_t rate = void_audio_open(low, high);
    MEM16(SND_RATE) = MEM16(SNAPSHOT(SND_RATE)) = (uint16_t)rate;
    /* Both games leave SND's library-default interpolation at 25 (linear),
     * independently of their sound preset. Four-point is selected at >=50.
     * Only opt into cubic when requested; preserve explicit quality values. */
    if (!s2_is_lifestories() && MEM8(SND_CONFIG + 0x1Cu) == 25) {
        const char *cubic = getenv("PORT_OPTION_AUDIO_CUBIC");
        if (cubic && cubic[0] == '1' && cubic[1] == '\0') {
            MEM8(SND_CONFIG + 0x1Cu) = MEM8(SND_SNAPSHOT + 0x1Cu) = 100;
            MEM8(SND_QUALITY_APPLIED) = 100;    /* SND's applied interpolation quality */
            void_log("[snd] default interpolation: linear (25) -> native cubic (100) (port option)");
        } else {
            void_log("[snd] default interpolation: linear (25) (port option off)");
        }
    }
    void_log("[snd] interpolation quality: config=%u snapshot=%u applied=%u",
             MEM8(SND_CONFIG + 0x1Cu), MEM8(SND_SNAPSHOT + 0x1Cu), MEM8(SND_QUALITY_APPLIED));
    if (start_mixer) {
        g_esp = sp - 16;                /* the parameter block, below the caller's frame */
        uint32_t params = g_esp;
        MEM32(params) = rate;
        MEM32(params + 4) = SND_VOICE_DONE;
        MEM8(params + 8) = MEM8(SND_VOICES);
        MEM8(params + 9) = 2;           /* channels */
        MEM8(params + 10) = 1;          /* more than one channel */
        MEM8(params + 11) = 0;
        void_call_guest(SND_MIXER_INIT, 1, &params, 0);
        g_esp = sp;
    }
    MEM32(SND_DS_PRIMARY) = 0;
    MEM32(SND_DS_BUFFER) = 0;
    void_log("[snd] native output: SND mixes %u voices at %u Hz (its default %u Hz), no DirectSound; opened by thread %u",
             MEM8(SND_VOICES), rate, asked, void_thread_id());
    g_eax = 0;
    g_esp = sp + 4;
}

/* close(int device, bool free_mixer) -> 0. */
void sub_A00E98CB_lifted(void);
void sub_A00E98CB(void)
{
    uint32_t free_mixer = ARG(1) & 0xFFu;
    void_audio_close();
    MEM32(SND_DS_PRIMARY) = 0;
    MEM32(SND_DS_BUFFER) = 0;
    if (free_mixer) void_call_guest(SND_MIXER_FREE, 0, NULL, 0);
    g_eax = 0;
    g_esp += 4;
}

/* The milliseconds of mixed PCM not yet heard (streams subtract it from their
 * elapsed time, so pictures and words follow what is audible). */
void sub_A00E9931_lifted(void);
void sub_A00E9931(void)
{
    g_eax = void_audio_pending_ms();
    g_esp += 4;
}

/* Who held SND's lock as the service thread asked for it, and since when
 * (the output's summary names the slowest). */
static uint32_t service_owner;
static uint64_t service_ns;

/* The fill, under SND's lock: render to the FIFO's high-water mark, in at most
 * two pieces where the FIFO wraps. */
void sub_A00E9E0D_lifted(void);
void sub_A00E9E0D(void)
{
    uint32_t sp = g_esp;
    if (service_ns) {
        void_audio_blocked_by(service_owner, void_monotonic_ns() - service_ns);
        service_ns = 0;
    }
    g_esp = sp - 16;
    uint32_t slot = g_esp;              /* the int16 * SND_RENDER reads */
    for (uint32_t want = void_audio_want(); want;) {
        uint32_t at, frames = void_audio_region(&at, want);
        if (!frames) break;
        MEM32(slot) = at;
        uint32_t args[2] = { slot, frames };
        void_call_guest(SND_RENDER, 2, args, 0);
        void_audio_commit(frames);
        want -= frames;
    }
    g_esp = sp + 4;
}

/* SND's service thread (stdcall, one parameter): instead of a 10 ms Sleep loop
 * it waits for the output, so SND mixes as the device consumes. */
void sub_A00EA0DD_lifted(void);
void sub_A00EA0DD(void)
{
    uint32_t sp = g_esp;
    void_log("[snd] service thread %u mixes on the output's demand", void_thread_id());
    while (MEM8(SND_THREAD_RUN)) {
        if (!void_audio_wait(20)) continue;
        uint32_t hook = MEM32(SND_SERVICE_PRE);
        if (hook) void_call_guest(hook, 0, NULL, 0);
        void_object *lock = void_handle_get(MEM32(SND_LOCK), VOID_OBJ_MUTEX);
        service_owner = lock ? __atomic_load_n(&lock->owner, __ATOMIC_RELAXED) : 0;
        service_ns = void_monotonic_ns();
        void_call_guest(SND_SERVICE, 0, NULL, 0);
        hook = MEM32(SND_SERVICE_POST);
        if (hook) void_call_guest(hook, 0, NULL, 0);
    }
    void_audio_producer_stopped();
    MEM8(SND_THREAD_ALIVE) = 0;
    g_eax = 0;
    g_esp = sp + 8;
}

#ifndef S2_LIFESTORIES_AUDIO
/* SND's SIMD four-point kernels (Base A00EF830 / CS 01077650) square t twice,
 * multiplying the cubic coefficient by t^4. Their scalar references
 * (Base A00EF761 / CS 01077581) correctly use t^3.
 * Keep its four-sample history contract and 16.16 phase, but evaluate the
 * scalar Catmull-Rom polynomial natively instead of the faulty SIMD path. */
void sub_A00EF830_lifted(void);
void sub_A00EF830(void)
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
        float t = (float)phase * 1.5258e-5f; /* original scalar phase coefficient */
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
    g_esp += 4;                       /* cdecl; the caller removes seven args */
}

#endif

/* dsound.dll #1. Its only caller was SND's PC driver, native above. */
#if defined(VOID_CASTAWAY_ONLY) || (!defined(S2_CASTAWAY_AUDIO) && !defined(S2_LIFESTORIES_AUDIO))
WINAPI_ORDINAL("dsound.dll", DirectSoundCreate, 1, 3)
{
    void_log("[snd] DirectSoundCreate from %08X: DirectSound is not provided", g_cur_func);
    if (ARG(1) && void_vm_writable(ARG(1), 4)) MEM32(ARG(1)) = 0;
    return 0x88780078u;                 /* DSERR_NODRIVER */
}
#endif
