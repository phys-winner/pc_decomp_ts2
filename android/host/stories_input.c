/* Host-owned extent mailbox shared by both Stories NativeActivity owners. */
#include "host.h"
#include "stories_input.h"
static uint64_t pointer_extent;

void s2_stories_input_backbuffer(uint32_t width, uint32_t height)
{
    if (!width || !height || width > 0x7FFFFFFFu || height > 0x7FFFFFFFu) return;
    uint64_t extent = ((uint64_t)width << 32) | height;
    uint64_t previous = __atomic_exchange_n(&pointer_extent, extent, __ATOMIC_ACQ_REL);
    if (previous != extent)
        void_log("[stories-input] %s backbuffer=%ux%u", s2_edition()->distribution, width, height);
}

int s2_stories_input_extent(int *width, int *height)
{
    uint64_t extent = __atomic_load_n(&pointer_extent, __ATOMIC_ACQUIRE);
    if (!extent) return 0;
    *width = (int)(extent >> 32);
    *height = (int)(extent & 0xFFFFFFFFu);
    return 1;
}
