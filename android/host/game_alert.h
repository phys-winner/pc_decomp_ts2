/* A guest MessageBox may be followed immediately by ExitProcess. Deliver
 * the bytes synchronously, without waiting for the UI or changing its reply. */
#ifndef S2_GAME_ALERT_H
#define S2_GAME_ALERT_H
#include <string.h>

/* log_queue.inc has a 2048-byte line. Split at UTF-8 boundaries. */
static inline void s2_log_alert(const char *kind, const char *s)
{
    size_t left = strlen(s);
    do {
        size_t n = left < 1800 ? left : 1800;
        size_t cut = n;
        while (cut && ((unsigned char)s[cut] & 0xC0) == 0x80) --cut;
        if (cut) n = cut;
        void_log("[void] %s [%s] %.*s", kind, s2_profile_game_name(), (int)n, s);
        left -= n;
        s += n;
    } while (left);
}

#ifdef VOID_ANDROID_APP
#include <jni.h>

void s2_android_game_alert(const char *caption, const char *text, int fatal);

static inline void s2_game_alert_relay(JavaVM *vm, jobject activity, const char *caption,
                                       const char *text, int fatal)
{
    if (!vm || !activity) return;
    JNIEnv *env = NULL;
    jint status = (*vm)->GetEnv(vm, (void **)&env, JNI_VERSION_1_6);
    if (status == JNI_EDETACHED) {
        if ((*vm)->AttachCurrentThread(vm, (void *)&env, NULL) != JNI_OK) return;
    } else if (status != JNI_OK) return;
    if ((*env)->PushLocalFrame(env, 4) == JNI_OK) {
        jclass cls = (*env)->GetObjectClass(env, activity);
        jmethodID method = cls ? (*env)->GetMethodID(env, cls, "nativeGameAlert", "(Ljava/lang/String;[BZ)V") : NULL;
        /* Edition names are ASCII. Guest strings are standard UTF-8, which
         * differs from JNI modified UTF-8 for supplementary characters. */
        jstring edition = method ? (*env)->NewStringUTF(env, s2_profile_game_name()) : NULL;
        size_t a = strlen(caption), b = strlen(text);
        int newline = a && b;
        if (edition && a <= INT32_MAX && b < INT32_MAX - a) {
            jbyteArray bytes = (*env)->NewByteArray(env, (jsize)(a + newline + b));
            if (bytes) {
                if (a) (*env)->SetByteArrayRegion(env, bytes, 0, a, (const jbyte *)caption);
                if (newline) (*env)->SetByteArrayRegion(env, bytes, a, 1, (const jbyte *)"\n");
                if (b) (*env)->SetByteArrayRegion(env, bytes, a + newline, b, (const jbyte *)text);
                (*env)->CallVoidMethod(env, activity, method, edition, bytes, fatal ? JNI_TRUE : JNI_FALSE);
            }
        }
        (*env)->PopLocalFrame(env, NULL);
    }
    if ((*env)->ExceptionCheck(env)) {
        (*env)->ExceptionClear(env);
        void_log("[void] %s alert delivery failed", s2_profile_game_name());
    }
    if (status == JNI_EDETACHED) (*vm)->DetachCurrentThread(vm);
}
#endif
#endif
