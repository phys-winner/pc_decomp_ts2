/* PS-only presentation metadata; no guest entry or address bindings. */
#ifdef VOID_PETSTORIES
#include "stories_input.h"
int petstories_input_extent(int *width,int *height)
{
    return s2_stories_input_extent(width, height);
}
#endif
