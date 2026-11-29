/* Desktop tests execute the production GLES backend and never load a Vulkan driver. */
#include "../../android/render/s2r_internal.h"

void *void_android_window_acquire(uint32_t *serial) { *serial = 0; return NULL; }
static int unavailable(s2r_device *device)
{
    (void)device;
    s2r_fail_note("The desktop test build includes OpenGL ES only");
    return 0;
}
const s2r_backend s2r_vulkan_backend = { .init = unavailable };
void s2r_set_vk_kind(int kind) { (void)kind; }
void s2r_set_vk_driver(int kind, const char *path) { (void)kind; (void)path; }
int s2r_vk_driver(void) { return S2R_VK_SYSTEM; }
int s2r_vk_active_driver(void) { return S2R_VK_SYSTEM; }
