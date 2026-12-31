/* Android application glue: JNI from GameActivity, the native window, the
 * game thread, touch input in DirectInput scan codes, and the activity's pause
 * state for the audio output (audio.c). */
#ifdef VOID_ANDROID_APP
#define _GNU_SOURCE
#include "host.h"
#include "game_alert.h"
#include "lifecycle_policy.h"
#include "stories_fill.h"
#include "stories_text.h"
#include "stories_tools.h"
#include "ui_tips.h"
#include "sims2_pie_timing.h"
#include "hud.h"
#include "input.h"
#ifdef VOID_HAS_CASTAWAY
#include "sims2_cs_drag.h"
#endif
#include "sims2_settings.h"
#include "settings_commit.h"
#include <android/native_window.h>
#include <android/native_window_jni.h>
#include <errno.h>
#include <jni.h>
#include <math.h>
#include <semaphore.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

int void_game_main(const char *game, const char *data, const char *images, int selftest);
void void_process_exit(uint32_t code, int run_detach);

static ANativeWindow *window;
static pthread_mutex_t window_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t window_cond = PTHREAD_COND_INITIALIZER;
static pthread_t game_thread;
static int game_started;
static char game_dir[512], data_dir[512], images_dir[512];
static JavaVM *jvm;
static jobject activity;

/* The activity's surface comes and goes (Home, the app switcher, the screen
 * turning off): window_serial counts the changes, and the renderer takes a
 * new one up at its next present (d3d9_gl.c), acknowledging the serial it
 * has switched to; a destroyed surface waits (briefly) for that. */
static uint32_t window_serial, window_acked;
static uint64_t audio_pause_state;

/* Raw Android contact precedes gesture recognition and synthetic mouse input.
 * One atomic word publishes both contact and the last transition timestamp:
 * an up/cancel must never expose an old idle timestamp to the guest thread. */
static uint64_t preview_touch_state;

static void preview_touch_contact(int active)
{
    uint64_t state = (void_monotonic_ns() & ~UINT64_C(1)) | (active ? 1u : 0u);
    __atomic_store_n(&preview_touch_state, state, __ATOMIC_RELEASE);
}

uint64_t void_android_preview_idle_ns(void)
{
    uint64_t state = __atomic_load_n(&preview_touch_state, __ATOMIC_ACQUIRE);
    if (!state) return UINT64_MAX; /* No touchscreen interaction in this process. */
    if (state & 1u) return 0;
    uint64_t now = void_monotonic_ns();
    return now >= state ? now - state : 0;
}

JNIEXPORT void JNICALL Java_org_sims2_port_GameActivity_nativePreviewContact(JNIEnv *env, jclass cls, jboolean active)
{
    (void)env; (void)cls;
    preview_touch_contact(active != JNI_FALSE);
}

uint64_t void_audio_pause_state(void)
{
    return __atomic_load_n(&audio_pause_state, __ATOMIC_ACQUIRE);
}

#include "frame_stats.h"
void void_android_frame_presented(void) { s2_frame_stats_present(); }
JNIEXPORT jlong JNICALL Java_org_sims2_port_GameActivity_nativeFrameTimes(JNIEnv *env,jclass cls,jintArray array)
{
    (void)cls;jsize count=array?(*env)->GetArrayLength(env,array):0;
    if(count>(jsize)S2_FRAME_TIMES)count=S2_FRAME_TIMES;
    uint32_t values[S2_FRAME_TIMES];uint64_t end=s2_frame_stats_read(values,(unsigned)count);
    if(count)(*env)->SetIntArrayRegion(env,array,0,count,(const jint *)values);return (jlong)end;
}
void void_android_gpu_strings(const char *renderer,const char *version)
{ s2_frame_stats_gpu_set(renderer,version); }
JNIEXPORT jstring JNICALL Java_org_sims2_port_GameActivity_nativeGpuStrings(JNIEnv *env,jclass cls)
{
    (void)cls;char text[300];s2_frame_stats_gpu_get(text);return (*env)->NewStringUTF(env,text);
}

JNIEXPORT jint JNICALL Java_org_sims2_port_GameActivity_nativeFpsLimit(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
    return s2_fps_limit();
}
JNIEXPORT void JNICALL Java_org_sims2_port_GameActivity_nativeDisplayMode(JNIEnv *env, jclass cls,
    jint mode, jfloat hz, jint fps, jint divisor)
{
    (void)env; (void)cls;
    void_log("[settings] display mode=%d panel=%.3f Hz target=%d fps divisor=%d swap interval=1 (native pacing)",
        (int)mode, (double)hz, (int)fps, (int)divisor);
}
JNIEXPORT jstring JNICALL Java_org_sims2_port_GameActivity_nativeNeighborhoodFailure(JNIEnv *env, jclass cls)
{
    (void)cls;
    char text[1024];
    snprintf(text, sizeof text, "%s", s2_neighborhood_failure_info());
    for (char *c = text; *c; ++c) if ((unsigned char)*c >= 0x80) *c = '?';
    return (*env)->NewStringUTF(env, text);
}
extern void __llvm_profile_set_filename(const char *) __attribute__((weak));

/* Keep the window alive past unlocking, when surfaceDestroyed can release it. */
void *void_android_window_current(uint32_t *serial, int wait)
{
    pthread_mutex_lock(&window_lock);
    while (wait && !window) pthread_cond_wait(&window_cond, &window_lock);
    ANativeWindow *w = window;
    if (w) ANativeWindow_acquire(w);
    *serial = window_serial;
    pthread_mutex_unlock(&window_lock);
    return w;
}

/* The screen the game is shown on (sims2_settings.c turns it and the UI
 * scale into the game's resolution): the activity's surface, landscape. */
void void_android_screen_size(int *w, int *h)
{
    pthread_mutex_lock(&window_lock);
    while (!window) pthread_cond_wait(&window_cond, &window_lock);
    *w = ANativeWindow_getWidth(window);
    *h = ANativeWindow_getHeight(window);
    pthread_mutex_unlock(&window_lock);
}

void *void_android_window_acquire(uint32_t *serial)
{
    return void_android_window_current(serial, 0);
}

int void_android_display_size(int *width, int *height)
{
    pthread_mutex_lock(&window_lock);
    *width = window ? ANativeWindow_getWidth(window) : 0;
    *height = window ? ANativeWindow_getHeight(window) : 0;
    pthread_mutex_unlock(&window_lock);
    return *width > 0 && *height > 0;
}

void s2_android_game_alert(const char *caption, const char *text, int fatal)
{
    s2_game_alert_relay(jvm, activity, caption, text, fatal);
}

void void_android_game_exited(int code)
{
    if (!jvm || !activity) return;
    JNIEnv *env = NULL;
    int attached = (*jvm)->GetEnv(jvm, (void **)&env, JNI_VERSION_1_6) != JNI_OK;
    if (attached && (*jvm)->AttachCurrentThread(jvm, &env, NULL) != JNI_OK) return;
    jclass cls = (*env)->GetObjectClass(env, activity);
    if (cls) {
        jmethodID method = (*env)->GetMethodID(env, cls, "nativeExited", "(I)V");
        if (method) (*env)->CallVoidMethod(env, activity, method, code);
        (*env)->DeleteLocalRef(env, cls);
    }
    if ((*env)->ExceptionCheck(env)) (*env)->ExceptionClear(env);
    if (attached) (*jvm)->DetachCurrentThread(jvm);
}

/* The selected renderer failed (android/render/s2r_core.c s2r_renderer_failed; `recorded`: the native record
 * is written): GameActivity.nativeRendererFailed opens the launcher and ends the process. Returns only when
 * Java could not be reached (the caller then exits). */
void void_android_renderer_failed(const char *reason, int device_lost, int recorded)
{
    if (!jvm || !activity) return;
    JNIEnv *env = NULL;
    int attached = (*jvm)->GetEnv(jvm, (void **)&env, JNI_VERSION_1_6) != JNI_OK;
    if (attached && (*jvm)->AttachCurrentThread(jvm, &env, NULL) != JNI_OK) return;
    jclass cls = (*env)->GetObjectClass(env, activity);
    if (cls) {
        jmethodID method = (*env)->GetMethodID(env, cls, "nativeRendererFailed", "(Ljava/lang/String;ZZ)V");
        /* the reason is ASCII from the renderers; NewStringUTF needs modified UTF-8 */
        char text[512];
        size_t n = 0;
        for (; reason && reason[n] && n + 1 < sizeof text; ++n) text[n] = (unsigned char)reason[n] < 0x80 ? reason[n] : '?';
        text[n] = 0;
        jstring message = (*env)->NewStringUTF(env, text);
        if (method && message)
            (*env)->CallVoidMethod(env, activity, method, message, device_lost ? JNI_TRUE : JNI_FALSE, recorded ? JNI_TRUE : JNI_FALSE);
        (*env)->DeleteLocalRef(env, cls);
    }
    if ((*env)->ExceptionCheck(env)) (*env)->ExceptionClear(env);
    if (attached) (*jvm)->DetachCurrentThread(jvm);
}

void void_android_window_ack(uint32_t serial)
{
    pthread_mutex_lock(&window_lock);
    window_acked = serial;
    pthread_cond_broadcast(&window_cond);
    pthread_mutex_unlock(&window_lock);
}

static void *game_main(void *arg)
{
    (void)arg;
    /* APKs have no writable working directory for LLVM's default.profraw. */
    static char profile_path[sizeof data_dir + sizeof "/sims2.profraw"];
    const char *profile_env = getenv("LLVM_PROFILE_FILE");
    if (__llvm_profile_set_filename && (!profile_env || !*profile_env)) {
        snprintf(profile_path, sizeof profile_path, "%s/sims2.profraw", data_dir);
        __llvm_profile_set_filename(profile_path);
    }
    void_audio_log_start();
    int code = void_game_main(game_dir, data_dir, images_dir, 0);
    void_log("[android] game thread finished with %d", code);
    void_process_exit((uint32_t)code, 0);
    return NULL;
}

JNIEXPORT jint JNI_OnLoad(JavaVM *vm, void *reserved)
{
    (void)reserved;
    jvm = vm;
    return JNI_VERSION_1_6;
}

extern const char *void_command_line;
static char command_line[2048];

int void_android_game_started(void) { return game_started; }

static int copy_start_string(JNIEnv *env, jstring value, char *out, size_t capacity)
{
    if (!value) return 0;
    jsize bytes = (*env)->GetStringUTFLength(env, value);
    if (bytes < 0 || (size_t)bytes >= capacity) return 0;
    (*env)->GetStringUTFRegion(env, value, 0, (*env)->GetStringLength(env, value), out);
    out[bytes] = 0;
    return !(*env)->ExceptionCheck(env);
}

JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeStart(JNIEnv *env, jobject self, jstring game,
    jstring data, jstring images, jstring args, jboolean verbose)
{
    if (game_started) return JNI_TRUE;
    if(!s2_setting_java_bind(env,self))return JNI_FALSE;
    size_t first_arg = (size_t)snprintf(command_line, sizeof command_line, "\"%s\" ", s2_game_image_path());
    if (!copy_start_string(env, game, game_dir, sizeof game_dir) ||
        !copy_start_string(env, data, data_dir, sizeof data_dir) ||
        !copy_start_string(env, images, images_dir, sizeof images_dir) ||
        !copy_start_string(env, args, command_line + first_arg, sizeof command_line - first_arg))
        return JNI_FALSE;
    activity = (*env)->NewGlobalRef(env, self);
    if (!activity) return JNI_FALSE;
    void_verbose = verbose ? 1 : 0;
    const char *default_command = void_command_line;
    if (command_line[first_arg]) {
        void_command_line = command_line;
    } else if (s2_is_castaway()) {
        void_command_line = command_line;
    }
    pthread_attr_t attr;
    int error = pthread_attr_init(&attr);
    if (!error) {
        error = pthread_attr_setstacksize(&attr, 64u << 20);
        if (!error) error = pthread_create(&game_thread, &attr, game_main, NULL);
        pthread_attr_destroy(&attr);
    }
    if (error) {
        void_log("[android] cannot start the game thread: %s", strerror(error));
        (*env)->DeleteGlobalRef(env, activity);
        activity = NULL;
        void_command_line = default_command;
        return JNI_FALSE;
    }
    game_started = 1;
    return JNI_TRUE;
}

JNIEXPORT void JNICALL Java_org_sims2_port_GameActivity_nativeSurface(JNIEnv *env, jobject self, jobject surface)
{
    (void)self;
#ifdef VOID_HAS_CASTAWAY
    int castaway = s2_is_castaway();
    if (!castaway) s2_touch_reset_cas_pan();
#else
    s2_touch_reset_cas_pan();
#endif
    pthread_mutex_lock(&window_lock);
    ANativeWindow *old = window;
    window = surface ? ANativeWindow_fromSurface(env, surface) : NULL;
    uint32_t serial = ++window_serial;
#ifdef VOID_HAS_CASTAWAY
    if (castaway) s2_touch_cs_invalidate();
#endif
    pthread_cond_broadcast(&window_cond);
    if (!surface && old) {
        /* Android wants the EGL surface gone before surfaceDestroyed returns;
         * the game thread lets it go at its next present. A game busy
         * loading may not present for a while: do not hold the UI thread
         * long (EGL keeps its own reference to the window meanwhile). */
        struct timespec until;
        clock_gettime(CLOCK_REALTIME, &until);
        until.tv_sec += 1;
        while (window_acked != serial && pthread_cond_timedwait(&window_cond, &window_lock, &until) == 0) {}
    }
    pthread_mutex_unlock(&window_lock);
    if (old) ANativeWindow_release(old);
    if (surface) d3d_rt_window_changed();
}

#include "view_map.h"
static void request_pause_flush(void) { s2_lifecycle_pause_flush(); }

/* onPause/onResume: the game itself waits in its present while it has no
 * surface; the audio stream closes with the activity and the game's mixer
 * waits (audio.c), to resume in a new stream. */
JNIEXPORT void JNICALL Java_org_sims2_port_GameActivity_nativePause(JNIEnv *env, jobject self, jboolean paused)
{
    (void)env; (void)self;
    void_clock_pause(paused);
    uint64_t state = void_audio_pause_state(), next;
    /* Keep transitions even when Home and resume both fall between producer wake-ups. */
    do {
        if ((state & 1u) == (paused ? 1u : 0u)) break;
        next = ((state & ~UINT64_C(1)) + 2u) | (paused ? 1u : 0u);
    } while (!__atomic_compare_exchange_n(&audio_pause_state, &state, next, 0,
                                         __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE));
    void_audio_wake();
#ifdef VOID_HAS_CASTAWAY
    if (s2_is_castaway()) s2_touch_cs_invalidate();
    else
#endif
    if (paused) s2_touch_reset_cas_pan();
    if (!paused) d3d_rt_window_changed();
    if (paused) request_pause_flush();            /* Android may end a paused app */
    if (paused) void_registry_flush();
}

/* Scan code (DIK) based input from the touch layer. */
JNIEXPORT void JNICALL Java_org_sims2_port_GameActivity_nativeLowMemory(JNIEnv *env,jclass cls)
{
    (void)env;(void)cls;s2_touch_cancel_fling();s2_touch_cancel_text();s2_touch_reset_cas_pan();
    s2_lifecycle_low_memory();
}
static uint32_t dik_to_vk(uint32_t dik)
{
    for (uint32_t vk = 1; vk < 256; ++vk) if (void_vk_to_dik(vk) == dik) return vk;
    return 0;
}

/* The touch layer sends Windows virtual-key codes (the game reads window messages). */
JNIEXPORT void JNICALL Java_org_sims2_port_GameActivity_nativeKey(JNIEnv *env, jobject self, jint vk, jboolean down)
{
    (void)env; (void)self;
    if (down && (vk == 0x21 || vk == 0x22) && strstr(data_dir, "userdata-qa-")) {
        static unsigned floor_logs;
        if (floor_logs < 8) {
            ++floor_logs;
            void_log("[touch] floor key %02X", (unsigned)vk);
        }
    }
    if ((vk > 0 && vk < 256) || vk == VOID_KEY_DRAW_PAIR || vk == VOID_KEY_CANCEL_TOOL) void_input_key((uint32_t)vk, down);
}

JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeText(JNIEnv *env, jclass cls, jstring text)
{
    (void)cls;
    if (!text) return JNI_FALSE;
    jsize length = (*env)->GetStringLength(env, text);
    if (length > 128) return JNI_FALSE;
    const jchar *chars = (*env)->GetStringChars(env, text, NULL);
    if (!chars) return JNI_FALSE;
    int accepted = void_input_text(chars, (uint32_t)length);
    (*env)->ReleaseStringChars(env, text, chars);
    return accepted ? JNI_TRUE : JNI_FALSE;
}

JNIEXPORT void JNICALL Java_org_sims2_port_GameActivity_nativeMouseButton(JNIEnv *env, jobject self, jint button, jboolean down)
{
    (void)env; (void)self;
    if (!pointer_button(button, down)) return;
    if (s2_is_castaway()) s2_touch_floor_click(button, down);
    if (down && button >= 0 && button <= 7) s2_touch_camera_pointer_intent();
    void_input_mouse_button(button, down);
}

JNIEXPORT jint JNICALL Java_org_sims2_port_GameActivity_nativeTouchContext(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
    unsigned context = s2_touch_context();
#ifdef VOID_HAS_CASTAWAY
    if (s2_is_castaway()) {
        unsigned ui = s2_touch_cs_ui_context();
        unsigned world = s2_touch_cs_world_context();
        unsigned lot = s2_touch_cs_lot_context();
        unsigned merged = context | ui;
        unsigned blockers = S2_TOUCH_MODAL | S2_TOUCH_OPTIONS | S2_TOUCH_CHOOSER |
            S2_TOUCH_CAS | S2_TOUCH_FOCUSED_TEXT;
        unsigned world_bits = S2_TOUCH_TOWN | S2_TOUCH_LIVE | S2_TOUCH_BUY | S2_TOUCH_BUILD;
        /* A stuck loading flag must not hide an exact Live/Buy/Build lot. */
        if (lot && !(merged & blockers))
            merged = (merged & ~(S2_TOUCH_LOADING | S2_TOUCH_LOT_INFO | world_bits)) | lot;
        else if (!(merged & world_bits) && (world & world_bits))
            merged |= world & world_bits;
        context = merged;
    }
#endif
    return (jint)context;
}

JNIEXPORT jint JNICALL Java_org_sims2_port_GameActivity_nativeUiLayoutSet(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
    return (jint)s2_ui_layout_set();
}

JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeTouchRewards(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
    return s2_touch_rewards() ? JNI_TRUE : JNI_FALSE;
}

JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeTouchPhoto(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
    return s2_touch_photo() ? JNI_TRUE : JNI_FALSE;
}

JNIEXPORT jint JNICALL Java_org_sims2_port_GameActivity_nativeTouchUiScale(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
    return s2_ui_scale();
}

JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeTouchSetUiScale(JNIEnv *env, jclass cls, jint scale)
{
    (void)env; (void)cls;
    return s2_touch_ui_command(S2_UI_SCALE, (uint32_t)scale) ? JNI_TRUE : JNI_FALSE;
}

/* The picture in the window of this moment (view_map.h). */
static void view_open(struct view_map *v)
{
    int w, h;
    void_input_screen_size(&w, &h);
    pthread_mutex_lock(&window_lock);
    int width = window ? ANativeWindow_getWidth(window) : w;
    int height = window ? ANativeWindow_getHeight(window) : h;
    pthread_mutex_unlock(&window_lock);
    view_fit(v, w, h, width, height);
}

JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeTouchPanCas(JNIEnv *env, jclass cls, jfloat dy)
{
    (void)env; (void)cls;
    uint32_t value;
    struct view_map view;
    view_open(&view);
    if (view.bars && isfinite(dy)) dy = fmaxf(-1, fminf(1, dy * view.height / view.h));
    memcpy(&value, &dy, 4);
    return s2_touch_ui_command(S2_UI_CAS_PAN, value) ? JNI_TRUE : JNI_FALSE;
}

JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeTouchCamera(JNIEnv *env, jclass cls, jfloat dx, jfloat dy, jfloat radians, jfloat zoom, jfloat pitch)
{
    (void)env; (void)cls;
    struct view_map view;
    view_open(&view);
    if (view.bars) { dx = dx * view.width / view.w; dy = dy * view.height / view.h; }
    return s2_touch_camera(dx, dy, radians, zoom, pitch) ? JNI_TRUE : JNI_FALSE;
}

/* Moves both ends of a distance into 0..1. */
static float pan_shift(float a, float b)
{
    float low = fminf(a, b), high = fmaxf(a, b);
    return low < 0 ? -low : high > 1 ? 1 - high : 0;
}

JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeTouchPan(JNIEnv *env, jclass cls, jfloat from_x, jfloat from_y, jfloat to_x, jfloat to_y)
{
    (void)env; (void)cls;
    struct view_map view;
    view_open(&view);
    if (view.bars) {
        if (!(from_x >= 0 && from_x <= 1 && from_y >= 0 && from_y <= 1 && to_x >= 0 && to_x <= 1 && to_y >= 0 && to_y <= 1))
            return JNI_FALSE;
        view_in(&view, &from_x, &from_y);
        view_in(&view, &to_x, &to_y);
        /* The finger may go on beside the picture: the same distance, moved to the edge. */
        float sx = pan_shift(from_x, to_x), sy = pan_shift(from_y, to_y);
        from_x += sx; to_x += sx; from_y += sy; to_y += sy;
    }
    return s2_touch_pan(from_x, from_y, to_x, to_y) ? JNI_TRUE : JNI_FALSE;
}

JNIEXPORT void JNICALL Java_org_sims2_port_GameActivity_nativeTouchCameraContact(JNIEnv *env, jclass cls, jboolean active)
{
    (void)env; (void)cls;
    s2_touch_camera_contact(active != JNI_FALSE);
}

JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeTouchObjectPreview(JNIEnv *env,jclass cls,jlong token)
{
    (void)env;(void)cls;return s2_touch_object_preview((uint64_t)token)?JNI_TRUE:JNI_FALSE;
}

JNIEXPORT jint JNICALL Java_org_sims2_port_GameActivity_nativeTouchTool(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
    return s2_touch_tool();
}

JNIEXPORT jint JNICALL Java_org_sims2_port_GameActivity_nativeTouchObjectCost(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
    return s2_touch_object_cost();
}

JNIEXPORT jlong JNICALL Java_org_sims2_port_GameActivity_nativeTouchToolToken(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
    return (jlong)s2_touch_tool_token();
}

/* A point of the view in [0,1] as game pixels, undoing the present's
 * aspect-preserving fit (d3d9_gl.c). */
static int view_to_game(float x, float y, int *gx, int *gy)
{
    int w, h;
    *gx = *gy = -1;
    if (!isfinite(x) || !isfinite(y)) return 0;
    void_input_screen_size(&w, &h);
    if (w <= 0 || h <= 0) return 0;
    pthread_mutex_lock(&window_lock);
#ifdef VOID_HAS_CASTAWAY
    if (s2_is_castaway() && (!window || (void_audio_pause_state() & 1u))) {
        pthread_mutex_unlock(&window_lock);
        return 0;
    }
#endif
    float sw = window ? (float)ANativeWindow_getWidth(window) : (float)w;
    float sh = window ? (float)ANativeWindow_getHeight(window) : (float)h;
    pthread_mutex_unlock(&window_lock);
    if (sw <= 0 || sh <= 0) return 0;
    float scale = sw / (float)w < sh / (float)h ? sw / (float)w : sh / (float)h;
    float dx = (sw - (float)w * scale) / 2.0f, dy = (sh - (float)h * scale) / 2.0f;
    float fx = (x * sw - dx) / scale, fy = (y * sh - dy) / scale;
    int inside = fx >= 0 && fy >= 0 && fx < w && fy < h;
    *gx = (int)lroundf(fminf(fmaxf(fx, 0), (float)(w - 1)));
    *gy = (int)lroundf(fminf(fmaxf(fy, 0), (float)(h - 1)));
    return inside;
}

JNIEXPORT jint JNICALL Java_org_sims2_port_GameActivity_nativeDecorationToken(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
    return (jint)s2_decoration_token();
}

JNIEXPORT jint JNICALL Java_org_sims2_port_GameActivity_nativeRemoveDecoration(JNIEnv *env, jclass cls,
    jint token, jfloat x, jfloat y, jlong size, jlong epoch, jint probe)
{
    (void)env; (void)cls;
    int gx = -1, gy = -1;
    if ((uint64_t)epoch > UINT32_MAX || ((token & 3) == S2_DECO_HAND && !view_to_game(x, y, &gx, &gy))) return 0;
    return (jint)s2_decoration_remove(token, gx, gy, size, epoch, probe);
}

JNIEXPORT jint JNICALL Java_org_sims2_port_GameActivity_nativeDecorationResult(JNIEnv *env, jclass cls, jint serial)
{
    (void)env; (void)cls;
    return s2_decoration_result(serial);
}

JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeCsPoint(JNIEnv *env, jclass cls,
    jfloat x, jfloat y, jint detents, jlong epoch, jlong expected)
{
    (void)env; (void)cls;
#ifdef VOID_HAS_CASTAWAY
    int gx, gy;
    if (s2_is_castaway() && epoch == s2_touch_layout_epoch() && view_to_game(x, y, &gx, &gy) &&
        s2_touch_cs_packet(gx, gy, detents, (unsigned)epoch, (uint64_t)expected)) return JNI_TRUE;
#else
    (void)x; (void)y; (void)detents; (void)epoch; (void)expected;
#endif
    return JNI_FALSE;
}

JNIEXPORT void JNICALL Java_org_sims2_port_GameActivity_nativeCsCancelPoint(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
#ifdef VOID_HAS_CASTAWAY
    if (s2_is_castaway()) s2_touch_cs_cancel_packet();
#endif
}

JNIEXPORT jint JNICALL Java_org_sims2_port_GameActivity_nativeCsDragBegin(JNIEnv *env, jclass cls,
    jint key, jfloat x, jfloat y, jlong epoch)
{
    (void)env; (void)cls;
#ifdef VOID_HAS_CASTAWAY
    int gx, gy;
    if (s2_is_castaway() && epoch == s2_touch_layout_epoch() && view_to_game(x, y, &gx, &gy))
        return (jint)s2_cs_drag_begin(key, gx, gy, (unsigned)epoch);
#else
    (void)key; (void)x; (void)y; (void)epoch;
#endif
    return 0;
}

JNIEXPORT void JNICALL Java_org_sims2_port_GameActivity_nativeCsDragSample(JNIEnv *env, jclass cls,
    jint id, jint phase, jfloat x, jfloat y, jfloat dx, jfloat dy)
{
    (void)env; (void)cls;
#ifdef VOID_HAS_CASTAWAY
    if (!s2_is_castaway() || !id) return;
    int gx, gy, ax, ay;
    if (phase == CS_DRAG_MOVE && isfinite(x) && isfinite(y) && isfinite(dx) && isfinite(dy)) {
        view_to_game(x, y, &ax, &ay);
        view_to_game(x + dx, y + dy, &gx, &gy);
        if (gx < 0 || gy < 0 || ax < 0 || ay < 0) phase = CS_DRAG_CANCEL;
        s2_cs_drag_sample((unsigned)id, phase, gx, gy, gx - ax, gy - ay);
    } else if (phase == CS_DRAG_UP || phase == CS_DRAG_CANCEL) {
        s2_cs_drag_sample((unsigned)id, phase, 0, 0, 0, 0);
    }
#else
    (void)id; (void)phase; (void)x; (void)y; (void)dx; (void)dy;
#endif
}

JNIEXPORT jint JNICALL Java_org_sims2_port_GameActivity_nativeTouchHitKind(JNIEnv *env, jclass cls, jfloat x, jfloat y)
{
    (void)env; (void)cls;
#ifdef VOID_HAS_CASTAWAY
    if (s2_is_castaway()) {
        int gx, gy;
        unsigned epoch = s2_touch_layout_epoch();
        if (!view_to_game(x, y, &gx, &gy)) return 0;
        int kind = s2_touch_pick(gx, gy);
        return epoch == s2_touch_layout_epoch() ? kind : 0;
    }
#endif
    if (!isfinite(x) || !isfinite(y)) return 1;
    if (s2_touch_context() & S2_TOUCH_LOADING) return 1;
    int gx, gy;
    if (!view_to_game(x, y, &gx, &gy)) return 1;
    return s2_touch_pick(gx, gy);
}

JNIEXPORT jobjectArray JNICALL Java_org_sims2_port_GameActivity_nativeTouchTargets(JNIEnv *env, jclass cls,
    jfloat x, jfloat y, jint radius)
{
    (void)cls;
    int gx, gy;
    if (!view_to_game(x, y, &gx, &gy)) return NULL;
    s2_pie_timing_begin();
    S2_PIE_TIMING("targets_in", 0);
    s2_world_targets targets;
    if (!s2_touch_world_targets(gx, gy, radius, &targets)) {
        S2_PIE_TIMING("targets_failed", 0);
        return NULL;
    }
    S2_PIE_TIMING("targets_out", targets.count);

    jclass type = (*env)->FindClass(env, "org/sims2/port/GameActivity$WorldTarget");
    if (!type) return NULL;
    jmethodID ctor = (*env)->GetMethodID(env, type, "<init>", "(IIIIJ[B)V");
    if (!ctor) return NULL;
    jobjectArray result = (*env)->NewObjectArray(env, (jsize)targets.count, type, NULL);
    if (!result) return NULL;
    for (unsigned i = 0; i < targets.count; ++i) {
        s2_world_target *item = &targets.items[i];
        jsize length = (jsize)strlen(item->name);
        jbyteArray name = (*env)->NewByteArray(env, length);
        if (!name) return NULL;
        (*env)->SetByteArrayRegion(env, name, 0, length, (const jbyte *)item->name);
        jobject target = (*env)->NewObject(env, type, ctor, item->x, item->y, item->anchor_x, item->anchor_y, (jlong)item->key, name);
        (*env)->DeleteLocalRef(env, name);
        if (!target) return NULL;
        if (item->untested) {
            jclass layer = (*env)->FindClass(env, "org/sims2/port/TouchLayer");
            if (!layer) return NULL;
            jmethodID mark = (*env)->GetStaticMethodID(env, layer, "markUntested",
                "(Lorg/sims2/port/GameActivity$WorldTarget;)V");
            if (!mark) return NULL;
            (*env)->CallStaticVoidMethod(env, layer, mark, target);
            (*env)->DeleteLocalRef(env, layer);
            if ((*env)->ExceptionCheck(env)) return NULL;
        }
        (*env)->SetObjectArrayElement(env, result, (jsize)i, target);
        (*env)->DeleteLocalRef(env, target);
    }
    return result;
}

JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeTouchConfirmTarget(JNIEnv *env, jclass cls,
    jint x, jint y, jlong key)
{
    (void)env; (void)cls;
    int w, h;
    void_input_screen_size(&w, &h);
    return x >= 0 && x < w && y >= 0 && y < h && s2_touch_world_confirm(x, y, (uint64_t)key);
}

JNIEXPORT jfloatArray JNICALL Java_org_sims2_port_GameActivity_nativeTouchUiPick(JNIEnv *env, jclass cls, jfloat x, jfloat y, jfloat diameter)
{
    (void)cls;
    int gx, gy, edge_x, edge_y, kind = (s2_touch_context() & S2_TOUCH_LOADING) ? 1 : 0;
    float values[3] = {0, x, y};
    int cs = s2_is_castaway();
    unsigned epoch = s2_touch_layout_epoch();
    if (cs) kind = 0;
    int w, h;
    void_input_screen_size(&w, &h);
    pthread_mutex_lock(&window_lock);
    float sw = window ? (float)ANativeWindow_getWidth(window) : (float)w;
    float sh = window ? (float)ANativeWindow_getHeight(window) : (float)h;
    pthread_mutex_unlock(&window_lock);
    /* Back asks with one pixel in the corner of the view (TouchLayer.back). In split screen the corner can lie in a
     * bar, and one pixel can be several of the game: the question stays, at the nearest corner of the picture. */
    int back = isfinite(diameter) && diameter > 0 && diameter * sw < 2;
    /* Both editions keep the same target diameter and game/view projection. */
    if (!kind && isfinite(diameter) && diameter > 0 && diameter <= .25f &&
        (view_to_game(x, y, &gx, &gy) || (back && gx >= 0 && gy >= 0))) {
        view_to_game(x < .5f ? x + diameter : x - diameter, y, &edge_x, &edge_y);
        uint64_t point = (uint64_t)(uint32_t)gy << 32 | (uint32_t)gx;
        int side = abs(edge_x - gx);
        if (back && (side < 1 || side > 2)) side = 1;      /* what touch_drawer_query knows as Back */
        kind = s2_touch_ui_pick(gx, gy, side, &point);
        if (w > 0 && h > 0 && sw > 0 && sh > 0) {
            float scale = fminf(sw / w, sh / h);
            values[1] = ((uint32_t)point * scale + (sw - w * scale) * .5f) / sw;
            values[2] = ((uint32_t)(point >> 32) * scale + (sh - h * scale) * .5f) / sh;
        }
    }
    if (cs && epoch != s2_touch_layout_epoch()) kind = 0;
    values[0] = kind;
    jfloatArray result = (*env)->NewFloatArray(env, 3);
    if (result) (*env)->SetFloatArrayRegion(env, result, 0, 3, values);
    return result;
}

JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeTouchScroll(JNIEnv *env, jclass cls,
    jfloat x, jfloat y, jint amount, jint context, jlong size, jlong epoch)
{
    (void)env; (void)cls;
    int gx, gy;
    if ((uint64_t)epoch > UINT32_MAX || !view_to_game(x, y, &gx, &gy)) return JNI_FALSE;
    return s2_touch_scroll(gx, gy, amount, (unsigned)context, (uint64_t)size, (unsigned)epoch) ? JNI_TRUE : JNI_FALSE;
}

JNIEXPORT jlong JNICALL Java_org_sims2_port_GameActivity_nativeTouchScrollOwner(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
    return (jlong)s2_touch_scroll_owner();
}

JNIEXPORT void JNICALL Java_org_sims2_port_GameActivity_nativeTouchStopFling(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
    s2_touch_cancel_fling();
}

JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeTouchFling(JNIEnv *env, jclass cls,
    jfloat x, jfloat y, jint amount, jint context, jlong size, jlong epoch, jlong owner)
{
    (void)env; (void)cls;
    int gx, gy;
    if ((uint64_t)epoch > UINT32_MAX || !view_to_game(x, y, &gx, &gy)) return JNI_FALSE;
    return s2_touch_fling(gx, gy, amount, (unsigned)context, (uint64_t)size, (unsigned)epoch, (uint64_t)owner) ? JNI_TRUE : JNI_FALSE;
}

JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeTouchCatalogInfo(JNIEnv *env, jclass cls,
    jfloat x, jfloat y, jint context, jlong size, jlong epoch)
{
    (void)env; (void)cls;
    int gx, gy;
    if ((uint64_t)epoch > UINT32_MAX || !view_to_game(x, y, &gx, &gy)) return JNI_FALSE;
    return s2_touch_catalog_info(gx, gy, (unsigned)context, (uint64_t)size, (unsigned)epoch) ? JNI_TRUE : JNI_FALSE;
}

JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeTouchClearCatalog(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
    return s2_touch_ui_command(S2_UI_CLEAR_CATALOG, 0) ? JNI_TRUE : JNI_FALSE;
}

JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeTouchToolMenu(JNIEnv *env, jclass cls,
    jint action, jint context, jlong size, jlong epoch)
{
    (void)env; (void)cls;
    if ((uint64_t)epoch > UINT32_MAX) return JNI_FALSE;
    return s2_touch_tool_menu(action, (unsigned)context, (uint64_t)size, (unsigned)epoch) ? JNI_TRUE : JNI_FALSE;
}

JNIEXPORT jbyteArray JNICALL Java_org_sims2_port_GameActivity_nativeTouchReadText(JNIEnv *env, jclass cls, jfloat x, jfloat y)
{
    (void)cls;
    int gx, gy;
    uint8_t value[S2_TEXT_BYTES + 1];
    unsigned length;
    if (!view_to_game(x, y, &gx, &gy) || !s2_touch_text_read(gx, gy, value, &length)) return NULL;
    jbyteArray result = (*env)->NewByteArray(env, (jsize)length);
    if (!result) { s2_touch_cancel_text(); return NULL; }
    if (length) (*env)->SetByteArrayRegion(env, result, 0, (jsize)length, (const jbyte *)value);
    if ((*env)->ExceptionCheck(env)) { s2_touch_cancel_text(); return NULL; }
    return result;
}

JNIEXPORT jint JNICALL Java_org_sims2_port_GameActivity_nativeTextLimit(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
    return (jint)s2_touch_text_limit();
}

JNIEXPORT jlong JNICALL Java_org_sims2_port_GameActivity_nativeTouchReplaceText(JNIEnv *env, jclass cls, jbyteArray value)
{
    (void)cls;
    if (!value) return S2_SLIDER_REJECTED;
    jsize length = (*env)->GetArrayLength(env, value);
    if (length > S2_TEXT_BYTES) return S2_SLIDER_REJECTED;
    uint8_t bytes[S2_TEXT_BYTES + 1];
    if (length) (*env)->GetByteArrayRegion(env, value, 0, length, (jbyte *)bytes);
    if ((*env)->ExceptionCheck(env)) return S2_SLIDER_REJECTED;
    return (jlong)s2_touch_text_replace(bytes, (unsigned)length);
}

JNIEXPORT jlong JNICALL Java_org_sims2_port_GameActivity_nativeTouchReplaceTextStatus(JNIEnv *env, jclass cls, jint serial)
{
    (void)env; (void)cls;
    return (jlong)s2_touch_text_status((unsigned)serial);
}

JNIEXPORT void JNICALL Java_org_sims2_port_GameActivity_nativeTouchCancelText(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
    s2_touch_cancel_text();
}

JNIEXPORT jlong JNICALL Java_org_sims2_port_GameActivity_nativeTouchSliderStep(JNIEnv *env, jclass cls, jfloat x, jfloat y, jint delta)
{
    (void)env; (void)cls;
    int gx, gy;
    if ((delta != -1 && delta != 1) || !view_to_game(x, y, &gx, &gy)) return S2_SLIDER_REJECTED;
    return (jlong)s2_touch_slider_step(gx, gy, delta);
}

JNIEXPORT jlong JNICALL Java_org_sims2_port_GameActivity_nativeTouchSliderStepStatus(JNIEnv *env, jclass cls, jint serial)
{
    (void)env; (void)cls;
    return (jlong)s2_touch_slider_status((unsigned)serial);
}

JNIEXPORT jlong JNICALL Java_org_sims2_port_GameActivity_nativeTouchLayoutEpoch(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
    return (jlong)s2_touch_layout_epoch();
}

JNIEXPORT jlong JNICALL Java_org_sims2_port_GameActivity_nativeTouchSwipeFeedback(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
    return (jlong)s2_touch_swipe_feedback();
}

JNIEXPORT jlong JNICALL Java_org_sims2_port_GameActivity_nativeTouchRotateObject(JNIEnv *env, jclass cls,
    jfloat x, jfloat y, jlong tool, jint context, jlong size, jlong epoch, jint direction)
{
    (void)env; (void)cls;
    int gx, gy;
    if ((uint64_t)epoch > UINT32_MAX || !view_to_game(x, y, &gx, &gy)) return S2_SLIDER_REJECTED;
    return (jlong)s2_touch_rotate_object(gx, gy, (uint64_t)tool, (unsigned)context, (uint64_t)size, (unsigned)epoch, direction);
}

JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeTouchObjectHeightCapable(JNIEnv *env, jclass cls, jlong token)
{
    (void)env; (void)cls;
    return s2_touch_object_height_capable((uint64_t)token) ? JNI_TRUE : JNI_FALSE;
}

JNIEXPORT jlong JNICALL Java_org_sims2_port_GameActivity_nativeTouchHeightObject(JNIEnv *env, jclass cls,
    jfloat x, jfloat y, jlong tool, jint context, jlong size, jlong epoch, jint direction)
{
    (void)env; (void)cls;
    int gx, gy;
    if ((uint64_t)epoch > UINT32_MAX || !view_to_game(x, y, &gx, &gy)) return S2_SLIDER_REJECTED;
    return (jlong)s2_touch_height_object(gx, gy, (uint64_t)tool, (unsigned)context, (uint64_t)size, (unsigned)epoch, direction);
}

JNIEXPORT jlong JNICALL Java_org_sims2_port_GameActivity_nativeTouchRotateObjectStatus(JNIEnv *env, jclass cls, jint serial)
{
    (void)env; (void)cls;
    uint64_t result = s2_touch_slider_status((unsigned)serial);
    return (jlong)(result ? result : (uint64_t)(unsigned)serial << 32);
}

JNIEXPORT jint JNICALL Java_org_sims2_port_GameActivity_nativeTouchFillKind(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
    return s2_touch_fill_kind();
}

JNIEXPORT jint JNICALL Java_org_sims2_port_GameActivity_nativeBuildToolMode(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
    return (jint)s2_build_mode_shown();
}

JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeTouchTooltip(JNIEnv *env, jclass cls, jfloat x, jfloat y, jboolean hold)
{
    (void)env; (void)cls;
    int gx, gy;
    if (!view_to_game(x, y, &gx, &gy) || !s2_ui_tip_request(gx, gy, hold)) return 0;
    void_wait_broadcast();
    return 1;
}

JNIEXPORT jlong JNICALL Java_org_sims2_port_GameActivity_nativeTouchFillRoom(JNIEnv *env, jclass cls,
    jfloat x, jfloat y, jlong tool, jint context, jlong size, jlong epoch)
{
    (void)env; (void)cls;
    int gx, gy;
    if ((uint64_t)epoch > UINT32_MAX || !view_to_game(x, y, &gx, &gy)) return S2_SLIDER_REJECTED;
    return (jlong)s2_touch_fill_room(gx, gy, (uint64_t)tool, (unsigned)context, (uint64_t)size, (unsigned)epoch);
}

JNIEXPORT jlong JNICALL Java_org_sims2_port_GameActivity_nativeTouchFillRoomStatus(JNIEnv *env, jclass cls, jint serial)
{
    (void)env; (void)cls;
    if(s2_is_castaway())return (jlong)s2_fill_status((unsigned)serial);
    uint64_t result = s2_touch_slider_status((unsigned)serial);
    return (jlong)(result ? result : (uint64_t)(unsigned)serial << 32);
}

/* Logical cursor dimensions for Java's fractional relative-motion remainder. */
JNIEXPORT jlong JNICALL Java_org_sims2_port_GameActivity_nativeTouchGameSize(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
    int w, h;
    void_input_screen_size(&w, &h);
    return w > 0 && h > 0 ? (jlong)((uint64_t)(uint32_t)h << 32 | (uint32_t)w) : 0;
}

/* Actual clamped game cursor projected back through the presentation fit.
 * Low/high words are view-normalized x/y in millionths. */
JNIEXPORT jlong JNICALL Java_org_sims2_port_GameActivity_nativeTouchCursor(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
    int w, h;
    uint32_t x, y;
    void_input_screen_size(&w, &h);
    if (w <= 0 || h <= 0) return 0;
    void_input_cursor(&x, &y);
    pthread_mutex_lock(&window_lock);
    float sw = window ? (float)ANativeWindow_getWidth(window) : (float)w;
    float sh = window ? (float)ANativeWindow_getHeight(window) : (float)h;
    pthread_mutex_unlock(&window_lock);
    if (sw <= 0 || sh <= 0) return 0;
    float scale = fminf(sw / (float)w, sh / (float)h);
    uint32_t nx = (uint32_t)lroundf(((float)x * scale + (sw - (float)w * scale) * 0.5f) / sw * 1000000.0f);
    uint32_t ny = (uint32_t)lroundf(((float)y * scale + (sh - (float)h * scale) * 0.5f) / sh * 1000000.0f);
    return (jlong)(((uint64_t)ny << 32) | nx);
}

static void pointer_place(float x, float y)
{
    struct view_map view;
    view_open(&view);
    pointer_in_bar = !view_in(&view, &x, &y);
}

/* Relative motion in game pixels, or an absolute position in [0,1]. */
JNIEXPORT void JNICALL Java_org_sims2_port_GameActivity_nativeMouseMove(JNIEnv *env, jobject self, jfloat x, jfloat y, jboolean relative)
{
    (void)env; (void)self;
    if (!isfinite(x) || !isfinite(y)) return;
    if (relative) {
        if (x < -2147483648.0f || x >= 2147483648.0f || y < -2147483648.0f || y >= 2147483648.0f) return;
        int dx = (int)x, dy = (int)y;
        pointer_in_bar = 0;
        if (dx || dy) s2_touch_camera_pointer_intent();
        void_input_mouse_move(dx, dy);
    } else {
        int nx, ny;
        uint32_t cx, cy;
        view_to_game(x, y, &nx, &ny);
        if (nx < 0 || ny < 0) return;
        pointer_place(x, y);
        s2_touch_camera_pointer_intent();
        void_input_cursor(&cx, &cy);
        void_input_mouse_move(nx - (int)cx, ny - (int)cy);
    }
}

JNIEXPORT void JNICALL Java_org_sims2_port_GameActivity_nativeMouseWheel(JNIEnv *env, jobject self, jint delta)
{
    (void)env; (void)self;
    if (delta) s2_touch_camera_pointer_intent();
    void_input_mouse_wheel(delta);
}

/* What the last presented frame showed (hud.h): the cursor and the helper
 * icons, in the low 32 bits; the count of presented frames in the high ones. */
JNIEXPORT jlong JNICALL Java_org_sims2_port_GameActivity_nativeHudState(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
    uint32_t frame = 0, tags = void_hud_state(&frame);
    return (jlong)(((uint64_t)frame << 32) | tags);
}

JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeTouchFloorButtonUsed(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
    return s2_touch_floor_button_used() ? JNI_TRUE : JNI_FALSE;
}

/* Put the cursor at a point of the view in [0,1] without mouse motion (a
 * paint stroke starts under the finger instead of turning the camera). */
JNIEXPORT void JNICALL Java_org_sims2_port_GameActivity_nativeMouseWarp(JNIEnv *env, jobject self, jfloat x, jfloat y)
{
    (void)env; (void)self;
    int nx, ny;
    view_to_game(x, y, &nx, &ny);
    if (nx < 0 || ny < 0) return;
    pointer_place(x, y);
    s2_touch_camera_pointer_intent();
    void_input_mouse_warp(nx, ny);
}
#endif
