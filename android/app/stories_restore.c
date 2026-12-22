/* Cold framework restoration has no in-memory prepared request. NativeActivity still
 * requires a valid onCreate entry; this support library finishes without loading a game. */
#include <android/native_activity.h>
__attribute__((visibility("default")))
void ANativeActivity_onCreate(ANativeActivity *activity, void *saved, size_t size) {
    (void)saved; (void)size;
    ANativeActivity_finish(activity);
}
