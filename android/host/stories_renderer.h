#ifndef S2_STORIES_RENDERER_H
#define S2_STORIES_RENDERER_H
#include <jni.h>
#include <stddef.h>
#include "../launcher/native/replacements/renderer_failure.h"

/* Both private NativeActivity owners use the same record and Java failure offer.
 * Preserve a native first-present timestamp; Java writes only as a last resort. */
static inline void s2_stories_renderer_relay(JavaVM *vm, jobject activity,
        const char *reason, int lost, int recorded)
{
    if (!recorded) recorded = port_renderer_failed(reason, lost) == 0;
    if (!vm || !activity) return;
    JNIEnv *env = NULL;
    int attached = 0;
    jint status = (*vm)->GetEnv(vm, (void **)&env, JNI_VERSION_1_6);
    if (status == JNI_EDETACHED) {
        if ((*vm)->AttachCurrentThread(vm, &env, NULL) != JNI_OK) return;
        attached = 1;
    } else if (status != JNI_OK) return;
    jclass cls = (*env)->GetObjectClass(env, activity);
    jmethodID method = cls ? (*env)->GetMethodID(env, cls, "storiesRendererFailed", "(Ljava/lang/String;ZZ)V") : NULL;
    char text[512];
    size_t n = 0;
    for (; reason && reason[n] && n + 1 < sizeof text; ++n)
        text[n] = (unsigned char)reason[n] < 0x80 ? reason[n] : '?';
    text[n] = 0;
    jstring message = method ? (*env)->NewStringUTF(env, text) : NULL;
    if (message) {
        (*env)->CallVoidMethod(env, activity, method, message,
            lost ? JNI_TRUE : JNI_FALSE, recorded ? JNI_TRUE : JNI_FALSE);
        (*env)->DeleteLocalRef(env, message);
    }
    if (cls) (*env)->DeleteLocalRef(env, cls);
    if ((*env)->ExceptionCheck(env)) (*env)->ExceptionClear(env);
    if (attached) (*vm)->DetachCurrentThread(vm);
}
#endif
