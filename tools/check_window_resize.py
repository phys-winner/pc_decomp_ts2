"""A window that changes its size while the game stays in front: the Vulkan swapchain follows it.

Runs the production window and swapchain functions against an Android surface model: a swapchain's images keep
their size, no present reports the change, and the surface learns the new size only with the next queued buffer."""
import re
import sys
from pathlib import Path
from audio_probe import compile_probe
from build_android import NDK
from check_virtual_query import function

root = Path(__file__).resolve().parents[1]
# another source for a counter-test (the version before a fix)
path = Path(sys.argv[1]) if len(sys.argv) > 1 else root / 'android/render/s2r_vulkan.c'
source = path.read_text(encoding='utf-8')

prelude = r'''
#define VK_NO_PROTOTYPES
#include "vulkan_core.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
struct AHardwareBuffer;
typedef struct ANativeWindow { int32_t w, h; int refs; } ANativeWindow;
#include "vulkan_android.h"
#define MAX_IMAGES 8
#define LOGVK(...) ((void)0)
#define VK_OK(x) assert((x) == VK_SUCCESS)
static struct {
    VkInstance instance; VkPhysicalDevice phys; VkDevice dev; VkPhysicalDeviceProperties props; int driver;
    ANativeWindow *window; uint32_t window_serial; VkSurfaceKHR surface; VkSwapchainKHR swapchain;
    VkFormat sc_format, present_format; VkExtent2D sc_extent; VkSurfaceTransformFlagBitsKHR sc_transform, sc_surface_transform;
    uint32_t sc_count; VkImage sc_images[MAX_IMAGES]; uint8_t sc_initialized[MAX_IMAGES];
    VkImageView sc_views[MAX_IMAGES]; VkFramebuffer sc_fbs[MAX_IMAGES]; VkSemaphore sc_done[MAX_IMAGES];
    int sc_dirty, sc_fifo, sc_suboptimal; uint32_t sc_retry_count, sc_retry_window_serial; uint64_t sc_retry_start;
    uint32_t qa_after; int qa_stale; uint32_t win_w, win_h; uint64_t win_checked;
    VkRenderPass present_rp; VkPipeline present_pipe; VkResult sc_result; const char *sc_failed;
} V;
static ANativeWindow windows[2] = {{2340, 1080, 1}, {2340, 1080, 1}}, *shown = &windows[0];
static uint32_t shown_serial = 1;
static uint64_t now_ns = 1000000000ull;
static VkExtent2D surface_size;   /* what the surface knows: refreshed by a connect or a queued buffer */
static VkSurfaceTransformFlagBitsKHR surface_transform = VK_SURFACE_TRANSFORM_IDENTITY_BIT_KHR;
static int size_queries, creates, idles, failures, acks;
static uintptr_t handles;
static uint64_t s2r_now_ns(void) { return now_ns; }
static int32_t ANativeWindow_getWidth(ANativeWindow *w) { assert(w->refs > 0); ++size_queries; return w->w; }
static int32_t ANativeWindow_getHeight(ANativeWindow *w) { assert(w->refs > 0); return w->h; }
static void ANativeWindow_release(ANativeWindow *w) { assert(w->refs > 0); --w->refs; }
static void *void_android_window_current(uint32_t *serial, int wait) { (void)wait; *serial = shown_serial; if (shown) ++shown->refs; return shown; }
static void *void_android_window_acquire(uint32_t *serial) { return void_android_window_current(serial, 0); }
static void void_android_window_ack(uint32_t serial) { assert(serial == shown_serial); ++acks; }
static void acquire_stall_end(void) {}
static void swapchain_retry(VkResult r, const char *what) { (void)r; (void)what; assert(0); }
static void s2r_renderer_failed(const char *why, int lost) { (void)why; (void)lost; ++failures; }
static const char *s2r_vk_driver_name(int d) { (void)d; return "test"; }
static void unusable(const char *why) { (void)why; assert(0); }
static void check(VkResult r, const char *what) { (void)what; assert(r == VK_SUCCESS); }
static int present_init(VkFormat f) { V.present_format = f; V.present_pipe = (VkPipeline)1; return 1; }
static VkResult vkDeviceWaitIdle(VkDevice d) { (void)d; ++idles; return VK_SUCCESS; }
static VkResult vkGetPhysicalDeviceSurfaceCapabilitiesKHR(VkPhysicalDevice p, VkSurfaceKHR s, VkSurfaceCapabilitiesKHR *c) {
    (void)p; assert(s); memset(c, 0, sizeof *c); c->minImageCount = 3; c->currentExtent = surface_size;
    c->minImageExtent.width = c->minImageExtent.height = 1; c->maxImageExtent.width = c->maxImageExtent.height = 4096;
    c->currentTransform = surface_transform; c->supportedCompositeAlpha = VK_COMPOSITE_ALPHA_INHERIT_BIT_KHR; return VK_SUCCESS; }
static VkResult vkGetPhysicalDeviceSurfaceFormatsKHR(VkPhysicalDevice p, VkSurfaceKHR s, uint32_t *n, VkSurfaceFormatKHR *f) {
    (void)p; (void)s; *n = 1; if (f) { f->format = VK_FORMAT_R8G8B8A8_UNORM; f->colorSpace = VK_COLOR_SPACE_SRGB_NONLINEAR_KHR; } return VK_SUCCESS; }
static VkResult vkGetPhysicalDeviceSurfacePresentModesKHR(VkPhysicalDevice p, VkSurfaceKHR s, uint32_t *n, VkPresentModeKHR *m) {
    (void)p; (void)s; *n = 1; if (m) *m = VK_PRESENT_MODE_FIFO_KHR; return VK_SUCCESS; }
static VkResult vkCreateSwapchainKHR(VkDevice d, const VkSwapchainCreateInfoKHR *ci, const VkAllocationCallbacks *a, VkSwapchainKHR *s) {
    (void)d; (void)a; assert(ci->imageExtent.width && ci->imageExtent.height && ci->oldSwapchain == V.swapchain);
    ++creates; *s = (VkSwapchainKHR)++handles; return VK_SUCCESS; }
static void vkDestroySwapchainKHR(VkDevice d, VkSwapchainKHR s, const VkAllocationCallbacks *a) { (void)d; (void)a; assert(s); }
static VkResult vkGetSwapchainImagesKHR(VkDevice d, VkSwapchainKHR s, uint32_t *n, VkImage *i) { (void)d; (void)s; *n = 3; memset(i, 1, 3 * sizeof *i); return VK_SUCCESS; }
#define MAKE(name, info, type) \
static VkResult vkCreate##name(VkDevice d, const info *ci, const VkAllocationCallbacks *a, type *o) { (void)d; (void)ci; (void)a; *o = (type)++handles; return VK_SUCCESS; } \
static void vkDestroy##name(VkDevice d, type o, const VkAllocationCallbacks *a) { (void)d; (void)a; assert(o); }
MAKE(ImageView, VkImageViewCreateInfo, VkImageView)
MAKE(Framebuffer, VkFramebufferCreateInfo, VkFramebuffer)
MAKE(Semaphore, VkSemaphoreCreateInfo, VkSemaphore)
static VkResult vkCreateAndroidSurfaceKHR(VkInstance i, const VkAndroidSurfaceCreateInfoKHR *ci, const VkAllocationCallbacks *a, VkSurfaceKHR *s) {
    (void)i; (void)a; surface_size.width = (uint32_t)ci->window->w; surface_size.height = (uint32_t)ci->window->h;
    *s = (VkSurfaceKHR)++handles; return VK_SUCCESS; }
static void vkDestroySurfaceKHR(VkInstance i, VkSurfaceKHR s, const VkAllocationCallbacks *a) { (void)i; (void)a; assert(s); }
'''
checks = r'''
/* One presented frame of 16 ms, with the production steps of vk_present; the driver may answer SUBOPTIMAL. */
static void frame(int suboptimal) {
    follow_window();
    REFRESH
    if (V.swapchain && shown) {
        if (suboptimal) SUBOPTIMAL
        surface_size.width = (uint32_t)shown->w; surface_size.height = (uint32_t)shown->h;
    }
    now_ns += 16000000ull;
}
static void frames(int n) { while (n--) frame(0); }
#define EXPECT(c) do { if (!(c)) { printf("line %d: %s (swapchain %ux%u, fitted to %ux%u, %d created)\n", __LINE__, #c, \
    V.sc_extent.width, V.sc_extent.height, V.win_w, V.win_h, creates); return 1; } } while (0)
#define FITS(x, y) (V.sc_extent.width == (x) && V.sc_extent.height == (y) && V.win_w == shown->w && V.win_h == shown->h)
int main(void) {
    follow_window(); EXPECT(FITS(2340, 1080) && creates == 1 && acks == 1);
    /* full screen: 10 s of frames make nothing and ask for the size at most four times a second */
    size_queries = idles = 0; frames(625);
    EXPECT(creates == 1 && !idles && size_queries <= 40);
    /* into split screen, along it, and back, with the game in front all the time */
    shown->w = 1118; frames(20); EXPECT(FITS(1118, 1080) && creates == 2);
    frames(300); EXPECT(creates == 2);
    shown->w = 700; frames(20); EXPECT(FITS(700, 1080) && creates == 3);
    shown->w = 2340; frames(20); EXPECT(FITS(2340, 1080) && creates == 4);
    /* a change while nothing is presented (loading): the first present has it, although the surface does not know it */
    shown->w = 1118; now_ns += 5000000000ull; frame(0); EXPECT(FITS(1118, 1080) && creates == 5);
    /* no size for a while: the last picture stays, nothing fails */
    shown->w = shown->h = 0; frames(40); EXPECT(V.swapchain && V.sc_extent.width == 1118 && creates == 5 && !failures);
    shown->w = 2340; shown->h = 1080; frames(20); EXPECT(FITS(2340, 1080) && creates == 6);
    /* the display turned: one new swapchain, its images in the panel's orientation */
    surface_transform = VK_SURFACE_TRANSFORM_ROTATE_90_BIT_KHR; frame(1); frame(0);
    EXPECT(V.sc_extent.width == 1080 && V.sc_extent.height == 2340 && V.win_w == 2340 && creates == 7);
    surface_transform = VK_SURFACE_TRANSFORM_ROTATE_270_BIT_KHR; frame(1); frame(0);
    EXPECT(creates == 8 && V.sc_transform == VK_SURFACE_TRANSFORM_ROTATE_270_BIT_KHR);
    /* a driver that always says SUBOPTIMAL: no swapchain a frame, and a new size is still followed */
    for (int i = 0; i < 300; ++i) frame(1);
    EXPECT(creates <= 9);
    int before = creates; shown->w = 1118; for (int i = 0; i < 40; ++i) frame(1);
    EXPECT(V.sc_extent.width == 1080 && V.sc_extent.height == 1118 && creates == before + 1);
    /* Home and return: the window goes, another comes, first without a size */
    shown = NULL; ++shown_serial; frames(40); EXPECT(!V.swapchain && !V.surface);
    windows[1].w = windows[1].h = 0; shown = &windows[1]; ++shown_serial; frames(5);
    EXPECT(!V.swapchain && !failures);
    shown->w = 2340; shown->h = 1080; frames(2); EXPECT(V.swapchain && V.win_w == 2340 && V.sc_extent.height == 2340);
    EXPECT(windows[0].refs == 1 && windows[1].refs == 2 && !failures);
    puts("PASS Vulkan window resize: split screen in, along and out, during loading, without a size, rotation, constant SUBOPTIMAL, a new window");
    return 0;
}
'''
present = function(source, 'static int vk_present(' if 'static int vk_present(' in source else 'static void vk_present(')
new = 'static void swapchain_refresh(void)\n{' in source
if new:
    assert present.index('follow_window();') < present.index('swapchain_refresh();') < present.index('vkAcquireNextImageKHR(')
    assert len(re.findall(r'r == VK_SUBOPTIMAL_KHR\) swapchain_suboptimal\(\);', present)) == 2
    assert 'vkDeviceWaitIdle' not in present
names = ['static void swapchain_destroy('] + (['static int window_measure('] if new else []) + [
    'static int swapchain_create(void)\n{', 'static void swapchain_failure_check('] + (
    ['static void swapchain_refresh(', 'static void swapchain_suboptimal('] if new else []) + ['static void follow_window(']
checks = checks.replace('REFRESH', 'swapchain_refresh();' if new else
                        'if (V.surface && (!V.swapchain || V.sc_dirty)) { vkDeviceWaitIdle(V.dev); swapchain_create(); swapchain_failure_check(); }')
checks = checks.replace(' SUBOPTIMAL\n', ' swapchain_suboptimal();\n' if new else ' V.sc_dirty = 1;\n')
vk_include = NDK / 'toolchains/llvm/prebuilt/windows-x86_64/sysroot/usr/include/vulkan'
headers = {p.name: p.read_text(encoding='utf-8') for p in vk_include.glob('*.h')}
(root / 'build/tests/window-resize/vk_video').mkdir(parents=True, exist_ok=True)
headers.update({'vk_video/' + p.name: p.read_text(encoding='utf-8') for p in (vk_include.parent / 'vk_video').glob('*.h')})
compile_probe('window-resize', prelude + '\n'.join(function(source, n) for n in names) + checks, headers,
              extra_flags=('/wd4152', '/wd4204', '/wd4221', '/wd4389', '/wd4018'))

# OpenGL ES: EGL sizes the window's buffers itself and the picture is fitted to the surface's size at every present.
gles = function((root / 'android/render/s2r_gles.c').read_text(encoding='utf-8'), 'static int gl_present(')
assert gles.index('eglQuerySurface(G.display, surface, EGL_WIDTH') < gles.index('s2r_fit(') < gles.index('eglSwapBuffers(')
# Nothing may pin the buffers' size, and no edition's activity restarts for a new size.
for p in [*root.glob('android/host/*.c'), *root.glob('android/render/*.c'), *root.glob('android/app/src/**/*.java')]:
    text = p.read_text(encoding='utf-8', errors='replace')
    assert 'ANativeWindow_setBuffersGeometry' not in text and '.setFixedSize(' not in text, p
manifest = (root / 'android/app/AndroidManifest.xml').read_text(encoding='utf-8')
for name in ('GameActivity', 'CastawayActivity', 'PetStoriesNativeActivity', 'LifeStoriesNativeActivity'):
    entry = manifest[manifest.index(f'android:name=".{name}"'):]
    changes = re.search(r'android:configChanges="([^"]+)"', entry).group(1).split('|')
    assert {'orientation', 'screenSize', 'smallestScreenSize', 'screenLayout'} <= set(changes), (name, changes)
print('PASS OpenGL ES fits every present to the EGL surface; no fixed buffer size; four activities keep running through a resize')
