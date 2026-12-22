/* The original cheat registry/parser, reached only through the UI owner's input fence. */
#include "host.h"
#include "input.h"
#include "sims2_settings.h"
#include "sims2_cheats.h"
#include "cheat_registry.h"
#include <stdlib.h>
#include <stdatomic.h>
#include <string.h>
#include <stdio.h>
#include <time.h>

/* The registry/parser workflow is shared; each executable owns its ABI. */
typedef s2_cheat_binding cheat_binding;
static const cheat_binding *cheat_bindings(void)
{ return s2_cheat_registry_binding(); }
static unsigned cheat_input_context(void)
{
    unsigned context = s2_touch_context();
#ifdef VOID_HAS_CASTAWAY
    if (s2_is_castaway() && !context) return s2_touch_cs_world_context();
#endif
    return context;
}

enum { CHEAT_IDLE, CHEAT_QUEUED, CHEAT_STARTED, CHEAT_DONE };
static pthread_mutex_t cheat_lock = PTHREAD_MUTEX_INITIALIZER;
static unsigned cheat_serial, cheat_state, cheat_result, cheat_context, cheat_epoch;
static int cheat_width, cheat_height;
static uint32_t cheat_manager;
static struct timespec cheat_expiry;
static char cheat_command[513];
static char **cheat_rows;
static unsigned cheat_count;
static atomic_int testing_cheats;
static atomic_int testing_shift;
static atomic_int testing_override;

static int testing_assignment(const char *command,int *enabled)
{ return s2_cheat_testing_assignment(command,enabled); }

/* Worker diagnostics are opt-in through the existing QA profile convention. */
static int qa_trace_enabled(void)
{
    const char *data = void_data_dir();
    return data && strstr(data, "userdata-qa-") != NULL;
}

static void testing_note_command(const char *command)
{
    int enabled = 0;
    int matched = testing_assignment(command, &enabled);
    if (qa_trace_enabled()) void_log("[cheats] note match=%d enabled=%d cmd=%.80s", matched, enabled, command ? command : "");
    if (!matched) return;
    atomic_store(&testing_override, 1);
    atomic_store(&testing_cheats, enabled);
}

#ifdef VOID_HAS_CASTAWAY
/* CS has no safe no-arg getter. Read the startup file once; a later console
 * command owns the flag so this file cannot clobber it. */
static void testing_sample_castaway(void)
{
    static int once;
    if (once || atomic_load(&testing_override)) return;
    const char *data = void_data_dir();
    if (!data || !*data) return;
    once = 1;
    char path[1024];
    snprintf(path, sizeof path, "%s/Documents/Electronic Arts/%s/Config/userStartup.cheat",
             data, s2_profile_game_name());
    FILE *f = fopen(path, "rb");
    if (!f) {
        if (qa_trace_enabled()) void_log("[cheats] startup missing %s", path);
        return;
    }
    char buf[4096];
    size_t n = fread(buf, 1, sizeof buf - 1, f);
    fclose(f);
    buf[n] = 0;
    for (char *line = buf; *line; ) {
        char *end = line;
        while (*end && *end != '\n' && *end != '\r') ++end;
        char saved = *end;
        *end = 0;
        int enabled = 0;
        if (testing_assignment(line, &enabled)) atomic_store(&testing_cheats, enabled);
        if (!saved) break;
        line = end + 1;
        if (saved == '\r' && *line == '\n') ++line;
    }
    if (qa_trace_enabled()) void_log("[cheats] startup testing=%d", atomic_load(&testing_cheats));
}
#endif

static void s2_cheats_set_testing_shift(int on)
{
    atomic_store(&testing_shift, on ? 1 : 0);
}

int s2_cheats_testing_shift(void)
{
    return atomic_load(&testing_shift) && atomic_load(&testing_cheats);
}

void s2_cheats_sample_testing(void)
{
#ifdef VOID_HAS_CASTAWAY
    if (s2_is_castaway()) { testing_sample_castaway(); return; }
#endif
    static uint32_t last;
    uint32_t now = void_tick_ms();
    if (now - last < 250) return;
    last = now;
    void_regs saved;
    void_regs_save(&saved);
    /* The guest reads the real boolProp, including changes from userStartup.cheat. */
    int enabled = (void_call_guest(0xA0C2CBA3u, 0, NULL, 0) & 255u) != 0;
    void_regs_load(&saved);
    atomic_store(&testing_cheats, enabled);
}

static int cheat_expired(void)
{
    struct timespec now;
    return clock_gettime(CLOCK_MONOTONIC, &now) || now.tv_sec > cheat_expiry.tv_sec ||
        (now.tv_sec == cheat_expiry.tv_sec && now.tv_nsec >= cheat_expiry.tv_nsec);
}

static void cheat_clear_rows(void)
{
    for (unsigned i = 0; i < cheat_count; ++i) free(cheat_rows[i]);
    free(cheat_rows); cheat_rows = NULL; cheat_count = 0;
}

static int cheat_world(unsigned context)
{
#ifdef VOID_HAS_CASTAWAY
    /* CS publishes its world context after an original world pick. Registry
     * access from the native options button can precede that first pick;
     * the owner still requires a live, nonmodal, uncaptured CS manager. */
    if (s2_is_castaway() && !context) return 1;
#endif
    unsigned world = context & ~S2_TOUCH_OPTIONS;
    return context == S2_TOUCH_OPTIONS || world == S2_TOUCH_TOWN || world == S2_TOUCH_LIVE ||
        world == S2_TOUCH_BUY || world == S2_TOUCH_BUILD;
}

static uint64_t cheat_request(const char *command)
{
    unsigned context = cheat_input_context();
    if (!cheat_world(context) || (command && (!*command || strlen(command) > 512 ||
        strpbrk(command, "\r\n\t")))) return S2_SLIDER_REJECTED;
    pthread_mutex_lock(&cheat_lock);
    if (cheat_state == CHEAT_QUEUED && cheat_expired()) { cheat_state = CHEAT_DONE; cheat_result = S2_SLIDER_CANCELLED; }
    if (cheat_state == CHEAT_QUEUED || cheat_state == CHEAT_STARTED) {
        pthread_mutex_unlock(&cheat_lock); return S2_SLIDER_BUSY;
    }
    if (clock_gettime(CLOCK_MONOTONIC, &cheat_expiry)) { pthread_mutex_unlock(&cheat_lock); return S2_SLIDER_FAILED; }
    cheat_expiry.tv_sec += 2;
    if (!++cheat_serial) ++cheat_serial;
    cheat_context = context; cheat_epoch = s2_touch_layout_epoch();
    /* The owner binds catalog reads; execution retains that catalog's manager. */
    if (!command) cheat_manager = 0;
    void_input_screen_size(&cheat_width, &cheat_height);
    cheat_command[0] = 0; if (command) strcpy(cheat_command, command);
    cheat_clear_rows(); cheat_state = CHEAT_QUEUED; cheat_result = S2_SLIDER_IN_PROGRESS;
    if (!s2_touch_ui_command(S2_UI_CHEAT, cheat_serial)) { cheat_state = CHEAT_DONE; cheat_result = S2_SLIDER_BUSY; }
    uint64_t result = (uint64_t)cheat_serial << 32 | cheat_result;
    pthread_mutex_unlock(&cheat_lock);
    return result;
}

static uint64_t cheat_status(unsigned serial)
{
    pthread_mutex_lock(&cheat_lock);
    if (serial == cheat_serial && cheat_state == CHEAT_QUEUED && cheat_expired()) {
        cheat_state = CHEAT_DONE; cheat_result = S2_SLIDER_CANCELLED;
    }
    uint64_t result = (uint64_t)serial << 32 | (serial == cheat_serial ? cheat_result : S2_SLIDER_UNKNOWN);
    pthread_mutex_unlock(&cheat_lock);
    return result;
}

static void cheat_cancel(void)
{
    pthread_mutex_lock(&cheat_lock);
    if (cheat_state == CHEAT_QUEUED) { cheat_state = CHEAT_DONE; cheat_result = S2_SLIDER_CANCELLED; }
    pthread_mutex_unlock(&cheat_lock);
}

static int cheat_encode(const uint16_t *units, unsigned length, char text[513])
{
    if (!units || !length || length > 128) return 0;
    size_t used = 0;
    for (unsigned i = 0; i < length; ++i) {
        uint32_t c = units[i];
        if (!c) return 0;
        if (c >= 0xD800 && c <= 0xDBFF) {
            if (++i == length || units[i] < 0xDC00 || units[i] > 0xDFFF) return 0;
            c = 0x10000u + ((c - 0xD800u) << 10) + (units[i] - 0xDC00u);
        } else if (c >= 0xDC00 && c <= 0xDFFF) return 0;
        used += void_utf8_encode(c, text + used);
    }
    text[used] = 0;
    return 1;
}

static int cheat_valid(uint32_t manager)
{
    int width, height;
    void_input_screen_size(&width, &height);
#ifdef VOID_HAS_CASTAWAY
    if (s2_is_castaway()) return manager && (!cheat_manager || manager == cheat_manager) &&
        manager == s2_touch_cs_owner_manager() && void_vm_readable(manager, 0x180) && !MEM32(manager + 0x30) &&
        cheat_input_context() == cheat_context && cheat_world(cheat_context) &&
        s2_touch_layout_epoch() == cheat_epoch && width == cheat_width && height == cheat_height;
#endif
    return manager && (!cheat_manager || manager == cheat_manager) && manager == s2_touch_owner_manager() &&
        void_vm_readable(manager, 0x48) && !MEM32(manager + 0x34) &&
        s2_touch_context() == cheat_context && cheat_world(cheat_context) &&
        s2_touch_layout_epoch() == cheat_epoch && width == cheat_width && height == cheat_height;
}

static int cheat_owner_current(void *scope)
{ return cheat_valid(*(const uint32_t *)scope); }
static unsigned cheat_run(uint32_t manager,const char *command,char ***rows,unsigned *count)
{ return s2_cheat_registry_run(cheat_bindings(),command,rows,count,cheat_owner_current,&manager); }

void s2_cheats_owner(unsigned serial, uint32_t manager)
{
    char command[513];
    pthread_mutex_lock(&cheat_lock);
    if (serial != cheat_serial || cheat_state != CHEAT_QUEUED) { pthread_mutex_unlock(&cheat_lock); return; }
    if (cheat_expired() || !cheat_valid(manager)) {
        cheat_state = CHEAT_DONE; cheat_result = S2_SLIDER_CANCELLED;
        pthread_mutex_unlock(&cheat_lock); return;
    }
    if (!cheat_manager) cheat_manager = manager;
    cheat_state = CHEAT_STARTED; strcpy(command, cheat_command);
    pthread_mutex_unlock(&cheat_lock);
    char **rows = NULL; unsigned count = 0;
    unsigned result = cheat_run(manager, command, &rows, &count);
    if (result == S2_SLIDER_CHANGED) testing_note_command(command);
    pthread_mutex_lock(&cheat_lock);
    cheat_rows = rows; cheat_count = count; cheat_result = result; cheat_state = CHEAT_DONE;
    pthread_mutex_unlock(&cheat_lock);
    void_log("[cheats] serial=%u kind=%s result=%u count=%u", serial, *command ? "execute" : "catalog", result, count);
}

#ifdef __ANDROID__
#include <jni.h>
JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeTestingCheats(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls; return atomic_load(&testing_cheats) != 0;
}
JNIEXPORT void JNICALL Java_org_sims2_port_GameActivity_nativeTestingCheatsShift(JNIEnv *env, jclass cls, jboolean on)
{
    (void)env; (void)cls; s2_cheats_set_testing_shift(on);
}
JNIEXPORT jlong JNICALL Java_org_sims2_port_GameActivity_nativeCheatsRequest(JNIEnv *env, jclass cls, jstring command)
{
    (void)cls;
    if (!command) return (jlong)cheat_request(NULL);
    jsize units = (*env)->GetStringLength(env, command);
    if (units <= 0 || units > 128) return S2_SLIDER_REJECTED;
    const jchar *chars = (*env)->GetStringChars(env, command, NULL);
    if (!chars) return S2_SLIDER_FAILED;
    char text[513]; int valid = cheat_encode(chars, (unsigned)units, text);
    (*env)->ReleaseStringChars(env, command, chars);
    uint64_t result = valid ? cheat_request(text) : S2_SLIDER_REJECTED;
    return (jlong)result;
}
JNIEXPORT jlong JNICALL Java_org_sims2_port_GameActivity_nativeCheatsStatus(JNIEnv *env, jclass cls, jint serial)
{
    (void)env; (void)cls; return (jlong)cheat_status((unsigned)serial);
}
JNIEXPORT void JNICALL Java_org_sims2_port_GameActivity_nativeCheatsCancel(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls; cheat_cancel();
}
JNIEXPORT jobjectArray JNICALL Java_org_sims2_port_GameActivity_nativeCheatsRows(JNIEnv *env, jclass cls, jint serial)
{
    (void)cls;
    pthread_mutex_lock(&cheat_lock);
    jobjectArray result = NULL;
    if ((unsigned)serial == cheat_serial && cheat_state == CHEAT_DONE && cheat_result == S2_SLIDER_CHANGED && !*cheat_command) {
        jclass type = (*env)->FindClass(env, "java/lang/String");
        if (type) result = (*env)->NewObjectArray(env, (jsize)cheat_count, type, NULL);
        for (unsigned i = 0; result && i < cheat_count; ++i) {
            jstring row = (*env)->NewStringUTF(env, cheat_rows[i]);
            if (!row) break;
            (*env)->SetObjectArrayElement(env, result, (jsize)i, row); (*env)->DeleteLocalRef(env, row);
        }
    }
    pthread_mutex_unlock(&cheat_lock);
    return result;
}
#endif
