/* No Android window is ever published by the desktop pbuffer host. */
#ifndef S2_DESKTOP_NATIVE_WINDOW_H
#define S2_DESKTOP_NATIVE_WINDOW_H
#include <stdlib.h>
typedef struct ANativeWindow ANativeWindow;
static inline void ANativeWindow_release(ANativeWindow *window) { if (window) abort(); }
static inline int ANativeWindow_getWidth(ANativeWindow *window) { (void)window; abort(); }
static inline int ANativeWindow_getHeight(ANativeWindow *window) { (void)window; abort(); }
#endif
