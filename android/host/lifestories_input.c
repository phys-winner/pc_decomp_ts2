/* LS-only presentation metadata; no guest entry or address bindings. */
#ifdef VOID_LIFESTORIES
#include "stories_input.h"
int lifestories_input_extent(int *width,int *height)
{
    return s2_stories_input_extent(width, height);
}
#endif
