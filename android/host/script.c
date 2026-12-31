/* Scripted input for unattended runs in an isolated userdata-qa-* profile.
 *
 * $VOID_INPUT names a file (default <data>/input.txt; absent = no script)
 * with one event per line, "<seconds> <action> [args]", timed from the
 * moment the script starts:
 *   key <vk>              press, hold 100 ms, release (vk in hex)
 *   down <vk> / up <vk>
 *   click <x> <y> [b]     cursor to (x, y) in game pixels, press and release button b (0 left)
 *   cursor <x> <y>        move the cursor to (x, y) in game pixels
 *   move <dx> <dy>        relative mouse motion
 *   warp <x> <y>          absolute cursor position; still queues WM_MOUSEMOVE
 *   bdown <b> / bup <b>   press / release mouse button b where the cursor is
 *   wheel <delta>
 *   memfind <word>        log guest addresses holding the word as UTF-16 (debugging)
 *   memdump <hex-va> <words>  read at most 256 guest dwords (QA debugging)
 *   shot                  dump the next presented frame to <data>/frames
 *   trace                 trace the next frame (see VOID_TRACE_FRAME in d3d9_gl.c)
 *   resourceskip 0|1      compare original/native DBPF group enumeration
 *   casnative 0|1         compare original/native CS CAS BC1 in one process
 *   cascenter 0|1         compare original/pane-centred CAS projection
 *   casquiet 0|1          compare immediate/quiet CAS thumbnail admission
 *   camerahover 0|1       compare original/touch-camera interaction preflight
 *   timescale <x>         run the game clock at x times real time (0.1 = slow motion)
 *   hud                   log what the last frame showed for the touch layer (hud.h)
 *   affinity big|next|union  A/B only this process's main guest CPU mask
 *   windowcheck batch|scalar|off|verify  A/B the host snapshot validator in place
 *   targetscan 0|1        compare dense/coarse Live tap area sampling
 *   windowprobe 0|1       compare per-probe anonymous-backing page reuse
 *   namemap 0|1           compare lifted/native Legacy UI name lookups
 *   windowplan 0|1        compare eight-search/single-walk CS timer plans
 *   pieptd 0|1            compare guarded CS CRT thread-data hot path
 *   piefold 0|1           compare exact CS CRT ASCII case folding
 *   piedelay 0|1          compare original 50ms/immediate live world dispatch
 *   csdispatch 0|1        compare unused CS return-classification lookup
 *   clockbatch off|on|verify  guarded CS timer search sharing
 *   clockstats             report timer sharing counters
 *   windowcounts 0|1       report per-frame window search IDs/nodes
 *   camget                log the town/lot camera's pose as a camset line (benchmarks)
 *   camset x y z yaw dist pitch  put the camera at that pose (benchmarks: the same view each run)
 *   profile               write the PGO profile (instrumented builds; LLVM_PROFILE_FILE)
 *   quit                  end the process (writing the profile first)
 * '#' starts a comment.
 *
 * $VOID_INPUT_LIVE names a file that is read as it grows, for exploring a
 * running game: each new line is "<action> [args]" without a time and runs
 * at once; "sleep <seconds>" paces a batch (adb shell "echo 'down 57' >> …").
 * Without the variable (the APK), <data>/live.txt is that file if it exists
 * when the game starts. */
#include "host.h"
#include "hud.h"
#include "input.h"
#include "sims2_settings.h"
#include "sims2_window_search.h"
#include "sims2_pie_timing.h"
#include <unistd.h>

_Atomic int s2_pie_timing_enabled;
static _Atomic uint64_t pie_timing_until;

void s2_pie_timing_begin(void)
{
    if (atomic_load_explicit(&s2_pie_timing_enabled, memory_order_relaxed))
        atomic_store(&pie_timing_until, void_monotonic_ns() + UINT64_C(1000000000));
}

void s2_pie_timing_stage(const char *stage, uint32_t token)
{
    uint64_t now = void_monotonic_ns();
    if (now < atomic_load(&pie_timing_until))
        void_log("[pie-stage] %s token=%u mono=%llu tid=%d", stage, token,
                 (unsigned long long)now, (int)gettid());
}
#include <time.h>
#include <unistd.h>
#include <errno.h>

void d3d_request_frame_dump(void);
void d3d_request_trace(int frames);
void s2_resource_skip_enable(int enabled) __attribute__((weak));
void s2_cs_bc1_enable(int enabled) __attribute__((weak));
void s2_cas_input_quiet_enable(int enabled) __attribute__((weak));
void s2_touch_camera_hover_enable(int enabled) __attribute__((weak));
void s2_touch_camera_pointer_intent(void) __attribute__((weak));
/* QA script commands whose helpers the Stories engines may not link; guarded below. */
void s2_touch_request_pick(int x, int y) __attribute__((weak));
void s2_cas_center_enable(int enabled) __attribute__((weak));
void s2_touch_target_sampling(int enabled) __attribute__((weak));
void s2_pie_inspect(void) __attribute__((weak));
void s2_window_timer_plan(int enabled) __attribute__((weak));
void s2_window_probe_cache(int enabled) __attribute__((weak));
void s2_touch_camera_log(void) __attribute__((weak));
int s2_touch_camera_pose(const float pose[6]) __attribute__((weak));
/* Present in a build instrumented for PGO (tools/build_android.py --pgo-generate). */
extern int __llvm_profile_write_file(void) __attribute__((weak));
extern void __llvm_profile_set_filename(const char *) __attribute__((weak));

static void write_profile(void)
{
    if (!__llvm_profile_write_file) return;
    /* The Stories have no android_main.c, which names the file for Legacy. */
    static char path[1200];
    const char *chosen = getenv("LLVM_PROFILE_FILE");
    if (__llvm_profile_set_filename && (!chosen || !*chosen)) {
        snprintf(path, sizeof path, "%s/sims2.profraw", void_data_dir());
        __llvm_profile_set_filename(path);
    }
    void_log("[script] profile written (%d)", __llvm_profile_write_file());
}

typedef struct { double at; char action[16]; int a, b, c; double seconds; char text[32]; float pose[6]; int poses; } script_event;

static double now_seconds(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec / 1e9;
}

static void sleep_until(double t)
{
    for (;;) {
        double left = t - now_seconds();
        if (left <= 0) return;
        struct timespec ts = { (time_t)left, (long)((left - (double)(time_t)left) * 1e9) };
        nanosleep(&ts, NULL);
    }
}

static void hold(double seconds)
{
    sleep_until(now_seconds() + seconds);
}

static void dump_guest_words(uint32_t from, uint32_t words)
{
    if (!words || words > 256 || from > UINT32_MAX - words * 4u) {
        void_log("[script] memdump rejected");
        return;
    }
    void_machine_enter();
    if (!void_vm_readable(from, words * 4u)) {
        void_log("[script] memdump unreadable %08X (%u words)", from, words);
    } else {
        for (uint32_t i = 0; i < words; i += 4) {
            char line[40];
            size_t used = 0;
            for (uint32_t j = i; j < words && j < i + 4; ++j)
                used += (size_t)snprintf(line + used, sizeof line - used, "%08X ", MEM32(from + j * 4u));
            void_log("[script] memdump %08X: %s", from + i * 4u, line);
        }
    }
    void_machine_leave();
}

static void run_event(const script_event *e)
{
    if (!strcmp(e->action, "key")) {
        void_input_key((uint32_t)e->a, 1);
        hold(0.1);
        void_input_key((uint32_t)e->a, 0);
    } else if (!strcmp(e->action, "down")) {
        void_input_key((uint32_t)e->a, 1);
    } else if (!strcmp(e->action, "up")) {
        void_input_key((uint32_t)e->a, 0);
    } else if (!strcmp(e->action, "click")) {
        uint32_t x, y;
        void_input_cursor(&x, &y);
        if (s2_touch_camera_pointer_intent) s2_touch_camera_pointer_intent();
        void_input_mouse_move(e->a - (int)x, e->b - (int)y);
        hold(0.05);
        if (e->c >= 0 && e->c <= 7 && s2_touch_camera_pointer_intent) s2_touch_camera_pointer_intent();
        void_input_mouse_button(e->c, 1);
        hold(0.1);
        void_input_mouse_button(e->c, 0);
    } else if (!strcmp(e->action, "cursor")) {
        uint32_t x, y;
        void_input_cursor(&x, &y);
        if (s2_touch_camera_pointer_intent) s2_touch_camera_pointer_intent();
        void_input_mouse_move(e->a - (int)x, e->b - (int)y);
    } else if (!strcmp(e->action, "move")) {
        if ((e->a || e->b) && s2_touch_camera_pointer_intent) s2_touch_camera_pointer_intent();
        void_input_mouse_move(e->a, e->b);
    } else if (!strcmp(e->action, "warp")) {
        if (s2_touch_camera_pointer_intent) s2_touch_camera_pointer_intent();
        void_input_mouse_warp(e->a, e->b);
    } else if (!strcmp(e->action, "touchpick")) {
        if (s2_touch_request_pick) s2_touch_request_pick(e->a, e->b);
    } else if (!strcmp(e->action, "bdown")) {
        if (e->a >= 0 && e->a <= 7 && s2_touch_camera_pointer_intent) s2_touch_camera_pointer_intent();
        void_input_mouse_button(e->a, 1);
    } else if (!strcmp(e->action, "bup")) {
        void_input_mouse_button(e->a, 0);
    } else if (!strcmp(e->action, "wheel")) {
        if (e->a && s2_touch_camera_pointer_intent) s2_touch_camera_pointer_intent();
        void_input_mouse_wheel(e->a);
    } else if (!strcmp(e->action, "shot")) {
        d3d_request_frame_dump();
    } else if (!strcmp(e->action, "trace")) {
        d3d_request_trace(e->a);
    } else if (!strcmp(e->action, "resourceskip")) {
        if (s2_resource_skip_enable) {
            void_machine_enter();
            s2_resource_skip_enable(e->a);
            void_machine_leave();
        }
    } else if (!strcmp(e->action, "casnative")) {
        if (s2_cs_bc1_enable) {
            void_machine_enter();
            s2_cs_bc1_enable(e->a);
            void_machine_leave();
        }
    } else if (!strcmp(e->action, "cascenter")) {
        if (s2_cas_center_enable) {
            void_machine_enter();
            s2_cas_center_enable(e->a != 0);
            void_machine_leave();
        }
    } else if (!strcmp(e->action, "casquiet")) {
        if (s2_cas_input_quiet_enable) {
            void_machine_enter();
            s2_cas_input_quiet_enable(e->a);
            void_machine_leave();
        }
    } else if (!strcmp(e->action, "camerahover")) {
        if (s2_touch_camera_hover_enable) {
            void_machine_enter();
            s2_touch_camera_hover_enable(e->a);
            void_machine_leave();
        }
    } else if (!strcmp(e->action, "timescale")) {
        void_set_time_scale(e->seconds);
    } else if (!strcmp(e->action, "affinity")) {
        int mode = !strcmp(e->text, "big") ? 0 : !strcmp(e->text, "next") ? 1 : !strcmp(e->text, "union") ? 2 : -1;
        if (mode < 0 || !void_guest_affinity(mode)) void_log("[script] affinity '%s' rejected", e->text);
    } else if (!strcmp(e->action, "targetscan")) {
        if (s2_touch_target_sampling) {
            void_machine_enter();
            s2_touch_target_sampling(e->a != 0);
            void_log("[script] Live target sampling %s", e->a ? "coarse" : "dense");
            void_machine_leave();
        }
    } else if (!strcmp(e->action, "piehandoff")) {
#ifdef VOID_HAS_CASTAWAY
        extern void s2_cs_pie_handoff_enable(int enabled);
        void_machine_enter();
        s2_cs_pie_handoff_enable(e->a != 0);
        void_machine_leave();
#endif
    } else if (!strcmp(e->action, "pietrace")) {
        atomic_store(&s2_pie_timing_enabled, e->a != 0);
        void_log("[script] pie timing stages %s", e->a ? "on" : "off");
    } else if (!strcmp(e->action, "piedelay")) {
        char path[1200];
        int delay = e->a ? 0 : 50;
        if (snprintf(path, sizeof path, "%s/pie-delay-ms", void_data_dir()) < (int)sizeof path) {
            FILE *config = fopen(path, "w");
            if (config) {
                int wrote = fprintf(config, "%d\n", delay);
                int closed = fclose(config);
                if (wrote > 0 && !closed) void_log("[script] live pie dispatch delay %d ms", delay);
            }
        }
    } else if (!strcmp(e->action, "pieinspect")) {
        if (s2_pie_inspect) {
            void_machine_enter();
            s2_pie_inspect();
            void_machine_leave();
        }
    } else if (!strcmp(e->action, "pieptd") || !strcmp(e->action, "piefold")) {
#ifdef VOID_HAS_CASTAWAY
        extern void s2_pie_ptd_enable(int enabled);
        extern void s2_pie_fold_enable(int enabled);
        void_machine_enter();
        if (!strcmp(e->action, "pieptd")) s2_pie_ptd_enable(e->a != 0);
        else s2_pie_fold_enable(e->a != 0);
        void_machine_leave();
#endif
    } else if (!strcmp(e->action, "csdispatch")) {
#ifdef VOID_HAS_CASTAWAY
        extern void void_castaway_return_pruning(int enabled);
        void_machine_enter();
        void_castaway_return_pruning(e->a != 0);
        void_log("[script] CS return classification pruning %s", e->a ? "on" : "off");
        void_machine_leave();
#endif
    } else if (!strcmp(e->action, "namemap")) {
        extern void s2_name_lookup_mode(int) __attribute__((weak));
        if (s2_name_lookup_mode) {
            void_machine_enter();
            s2_name_lookup_mode(e->a != 0);
            void_log("[script] UI name lookup %s", e->a ? "native" : "lifted");
            void_machine_leave();
        }
    } else if (!strcmp(e->action, "windowplan")) {
        if (s2_window_timer_plan) {
            void_machine_enter();
            s2_window_timer_plan(e->a != 0);
            void_log("[script] timer plan builder %s", e->a ? "single walk" : "eight searches");
            void_machine_leave();
        }
    } else if (!strcmp(e->action, "windowprobe")) {
        if (s2_window_probe_cache) {
            void_machine_enter();
            s2_window_probe_cache(e->a != 0);
            void_log("[script] window probe backing cache %s", e->a ? "on" : "off");
            void_machine_leave();
        }
    } else if (!strcmp(e->action, "windowcheck")) {
        int mode = !strcmp(e->text, "batch") ? 1 : !strcmp(e->text, "verify") ? 2 : !strcmp(e->text, "scalar") ? 3 :
                   !strcmp(e->text, "off") ? -1 : 0;
        void_machine_enter();
        s2_window_state *state = &s2_base_window_state;
#ifdef VOID_HAS_CASTAWAY
        if (s2_is_castaway()) state = &s2_cs_window_state;
#endif
        if (mode && state->count_mode) {
            state->snapshot_mode = mode;
            void_log("[script] window validator %s", e->text);
        } else void_log("[script] window validator '%s' rejected (not initialized or unknown mode)", e->text);
        void_machine_leave();
    } else if (!strcmp(e->action, "clockbatch")) {
        int mode = !strcmp(e->text, "on") ? 1 : !strcmp(e->text, "verify") ? 2 : !strcmp(e->text, "off") ? -1 : 0;
        void_machine_enter();
#ifdef VOID_HAS_CASTAWAY
        if (mode && s2_is_castaway()) {
            s2_cs_window_state.clock_mode = mode;
            void_log("[script] timer batch %s", e->text);
        } else
#endif
            void_log("[script] timer batch '%s' rejected", e->text);
        void_machine_leave();
    } else if (!strcmp(e->action, "blendrow")) {
        void_machine_enter();
#ifdef VOID_HAS_CASTAWAY
        extern int s2_cs_blend_mode;
        extern unsigned s2_cs_blend_segments, s2_cs_blend_pixels;
        if (s2_is_castaway()) {
            if (!strcmp(e->text,"on")) s2_cs_blend_mode=1;
            if (!strcmp(e->text,"off")) s2_cs_blend_mode=-1;
            void_log("[script] CS blend row mode=%d segments=%u pixels=%u",s2_cs_blend_mode,s2_cs_blend_segments,s2_cs_blend_pixels);
        }
#endif
        void_machine_leave();
    } else if (!strcmp(e->action, "clockstats")) {
        void_machine_enter();
#ifdef VOID_HAS_CASTAWAY
        if (s2_is_castaway())
            void_log("[script] timer stats mode=%d hits=%u phases=%u fills=%u mismatches=%u",
                s2_cs_window_state.clock_mode, s2_cs_window_state.clock_counts[0], s2_cs_window_state.clock_counts[1],
                s2_cs_window_state.clock_counts[2], s2_cs_window_state.clock_counts[3]);
        if (s2_is_castaway()) void_log("[script] timer rejects context=%u methods=%u budget=%u visible=%u build=%u eligible=%u",
            s2_cs_window_state.clock_reject[0], s2_cs_window_state.clock_reject[1], s2_cs_window_state.clock_reject[2],
            s2_cs_window_state.clock_reject[3], s2_cs_window_state.clock_reject[4], s2_cs_window_state.clock_reject[7]);
#endif
        void_machine_leave();
    } else if (!strcmp(e->action, "windowcounts")) {
        void_machine_enter();
        s2_window_state *state = &s2_base_window_state;
#ifdef VOID_HAS_CASTAWAY
        if (s2_is_castaway()) state = &s2_cs_window_state;
#endif
        if (state->count_mode) {
            state->count_mode = e->a ? 1 : -1;
            void_log("[script] window counts %s", e->a ? "on" : "off");
        }
        void_machine_leave();
    } else if (!strcmp(e->action, "camget")) {
        if (s2_touch_camera_log) s2_touch_camera_log();
    } else if (!strcmp(e->action, "camset")) {
        if (e->poses != 6 || !s2_touch_camera_pose || !s2_touch_camera_pose(e->pose)) void_log("[script] camset rejected (%d values)", e->poses);
    } else if (!strcmp(e->action, "hud")) {
        uint32_t frame = 0, tags = void_hud_state(&frame);
        void_log("[hud] frame %u shows %X%s%s%s%s%s%s%s%s%s%s", frame, tags, tags & HUD_CURSOR ? " cursor" : "",
            tags & HUD_CURSOR_LYMPHA ? " cursor-lympha" : "",
            tags & HUD_USE ? " use" : "", tags & HUD_USE_ARROW ? " use-arrow" : "", tags & HUD_PAINT ? " paint" : "",
            tags & HUD_TRAP ? " trap" : "", tags & HUD_WAIT ? " wait" : "", tags & HUD_DEATH ? " death" : "",
            tags & HUD_NO_LYMPHA ? " no-lympha" : "", tags & HUD_QUESTLOG ? " questlog" : "");
    } else if (!strcmp(e->action, "sleep")) {
        hold(e->seconds);
    } else if (!strcmp(e->action, "memdump")) {
        dump_guest_words((uint32_t)e->a, (uint32_t)e->b);
    } else if (!strcmp(e->action, "memfind")) {
        /* Debugging: where guest memory holds the UTF-16 text (ASCII word),
         * with the 40 code units before it. */
        uint8_t pattern[64];
        uint32_t n = 0, hits[16];
        for (const unsigned char *c = (const unsigned char *)e->text; *c && n + 2 <= sizeof pattern;) {
            uint32_t u = *c++;                                     /* UTF-8 -> UTF-16 (BMP) */
            int extra = u >= 0xE0 ? 2 : u >= 0xC0 ? 1 : 0;
            if (extra) u &= 0x3Fu >> extra;
            while (extra-- && (*c & 0xC0) == 0x80) u = (u << 6) | (*c++ & 0x3Fu);
            pattern[n++] = (uint8_t)u;
            pattern[n++] = (uint8_t)(u >> 8);
        }
        void_machine_enter();   /* nothing unmaps guest pages under the scan */
        int found = void_vm_find(pattern, n, hits, 16);
        void_log("[script] memfind %s: %d hits", e->text, found);
        for (int h = 0; h < found; ++h) {
            char line[512];
            size_t at = 0;
            uint32_t from = hits[h] >= 80 ? hits[h] - 80 : 0;
            for (uint32_t va = from; va < hits[h] + n + 8 && at + 8 < sizeof line; va += 2) {
                if (!void_vm_readable(va, 2)) break;
                at += (size_t)snprintf(line + at, sizeof line - at, "%04X ", MEM16(va));
            }
            void_log("[script]   %08X: %s", hits[h], line);
        }
        void_machine_leave();
    } else if (!strcmp(e->action, "profile")) {
        write_profile();
    } else if (!strcmp(e->action, "quit")) {
        void_log("[script] quit");
        write_profile();
        if (void_heaptrack_enabled) {
            void_heaptrack_dump();
            void_log_flush();
        }
        _exit(0);
    } else {
        void_log("[script] unknown action '%s'", e->action);
    }
}

/* One line into an event; `timed` lines start with their time in seconds. */
static int parse_line(char *line, script_event *e, int timed)
{
    char *hash = strchr(line, '#');
    if (hash) *hash = 0;
    memset(e, 0, sizeof *e);
    char a[32] = "", b[32] = "", c[32] = "";
    if (timed) {
        if (sscanf(line, "%lf %15s %31s %31s %31s", &e->at, e->action, a, b, c) < 2) return 0;
    } else if (sscanf(line, "%15s %31s %31s %31s", e->action, a, b, c) < 1) {
        return 0;
    }
    int hex = !strcmp(e->action, "key") || !strcmp(e->action, "down") || !strcmp(e->action, "up");
    e->a = (int)strtol(a, NULL, hex ? 16 : 10);
    e->b = (int)strtol(b, NULL, 10);
    e->c = (int)strtol(c, NULL, 10);
    e->seconds = strtod(a, NULL);
    snprintf(e->text, sizeof e->text, "%s", a);
    if (!strcmp(e->action, "memdump")) {
        char *end;
        errno = 0;
        unsigned long long address = strtoull(a, &end, 16);
        if (errno || end == a || *end || address > UINT32_MAX) return 0;
        unsigned long count = strtoul(b, &end, 10);
        if (errno || end == b || *end || !count || count > 256) return 0;
        e->a = (int)(uint32_t)address;
        e->b = (int)count;
    }
    if (!strcmp(e->action, "camset")) {
        char name[16];
        const char *rest = line;
        if (timed) { double t; int used = 0; if (sscanf(rest, "%lf%n", &t, &used) == 1) rest += used; }
        e->poses = sscanf(rest, "%15s %f %f %f %f %f %f", name, &e->pose[0], &e->pose[1], &e->pose[2], &e->pose[3],
            &e->pose[4], &e->pose[5]) - 1;
    }
    return 1;
}

static void *script_thread(void *arg)
{
    script_event *events = (script_event *)arg;
    double start = now_seconds();
    for (script_event *e = events; e->action[0]; ++e) {
        sleep_until(start + e->at);
        void_log("[script] %.1fs %s %d %d %d", e->at, e->action, e->a, e->b, e->c);
        run_event(e);
    }
    free(events);
    return NULL;
}

static void *live_thread(void *arg)
{
    char *path = (char *)arg;
    long offset = 0;
    char pending[512];
    size_t used = 0;
    for (;;) {
        FILE *f = fopen(path, "r");
        if (f) {
            if (fseek(f, offset, SEEK_SET) == 0) {
                int ch;
                while ((ch = fgetc(f)) != EOF) {
                    ++offset;
                    if (ch != '\n') {
                        if (used + 1 < sizeof pending) pending[used++] = (char)ch;
                        continue;
                    }
                    pending[used] = 0;
                    used = 0;
                    script_event e;
                    if (!parse_line(pending, &e, 0)) continue;
                    void_log("[live] %s %d %d %d", e.action, e.a, e.b, e.c);
                    run_event(&e);
                }
            }
            fclose(f);
        }
        hold(0.05);
    }
    return NULL;
}

static void start_detached(void *(*fn)(void *), void *arg)
{
    pthread_t thread;
    pthread_attr_t attr;
    pthread_attr_init(&attr);
    pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED);
    if (pthread_create(&thread, &attr, fn, arg)) void_log("[script] thread start failed");
    pthread_attr_destroy(&attr);
}

void void_input_script_start(void)
{
    const char *profile = strrchr(void_data_dir(), '/');
    profile = profile ? profile + 1 : void_data_dir();
    int qa = !strncmp(profile, "userdata-qa-", 12) && profile[12];
    if (s2_is_castaway()) qa |= !strncmp(profile, "castaway-userdata-qa-", 21) && profile[21];
    if (!qa) qa = !strncmp(profile, "lifestories-userdata-qa-", 24) && profile[24];
    if (!qa) qa = !strncmp(profile, "petstories-userdata-qa-", 23) && profile[23];
    if (!qa) return;
    const char *live = getenv("VOID_INPUT_LIVE");
    char live_default[1024];
    if (!live || !*live) {
        /* The APK takes no environment: a live.txt in the data folder, if
         * present at start, is the live command file (development). */
        snprintf(live_default, sizeof live_default, "%s/live.txt", void_data_dir());
        if (access(live_default, F_OK) == 0) live = live_default;
    }
    if (live && *live) {
        void_log("[live] reading commands from %s", live);
        start_detached(live_thread, strdup(live));
    }
    char path[1024];
    const char *env = getenv("VOID_INPUT");
    if (env && *env) snprintf(path, sizeof path, "%s", env);
    else snprintf(path, sizeof path, "%s/input.txt", void_data_dir());
    FILE *f = fopen(path, "r");
    if (!f) return;
    script_event *events = (script_event *)calloc(1025, sizeof *events);
    int count = 0;
    char line[256];
    while (count < 1024 && fgets(line, sizeof line, f))
        if (parse_line(line, &events[count], 1)) ++count;
    fclose(f);
    void_log("[script] %d events from %s", count, path);
    start_detached(script_thread, events);
}
