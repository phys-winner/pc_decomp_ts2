#ifndef S2_STORIES_INPUT_H
#define S2_STORIES_INPUT_H
#include <stdint.h>
void s2_stories_input_backbuffer(uint32_t width, uint32_t height);
int s2_stories_input_extent(int *width, int *height);

/* Keep a pointer position inside the game rect [0,width-1]x[0,height-1]. The legacy NativeActivity handlers
 * (petstories_android.c, lifestories_android.c) call it before computing the relative step to the Win32 cursor: the
 * cursor is then moved by exactly the step the DirectInput mouse sees, and the guest never receives a coordinate
 * outside the window (a swipe starting at the screen edge gave x=-17 before). */
static inline void s2_stories_clamp_pointer(int *x, int *y, int width, int height)
{
    if (width > 0) *x = *x < 0 ? 0 : *x >= width ? width - 1 : *x;
    if (height > 0) *y = *y < 0 ? 0 : *y >= height ? height - 1 : *y;
}
#endif
