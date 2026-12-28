/* The native kernels of Legacy and Castaway in Pet Stories and Life Stories: the same sources, built under the
 * names and addresses that these editions give to the same functions (edition_va.h, stories_kernels.h). The
 * sources' other functions have no caller here and are dropped by the link. sims2_pie_crt.h (thread data, ASCII
 * folding) comes with threads.c. */
#include "host.h"
#include "edition_va.h"
#ifdef STORIES_KERNELS
#include "crt_native.c"
#include "sims2_load.c"
#include "sims2_fast.c"
#include "sims2_bc1.c"
#include "sims2_rgb24.c"
#include "sims2_pixels.c"
#include "sims2_shaderasm.c"
#include "sims2_normalmap.c"

#define STORIES_KERNEL_COPY(kernel, copy) void copy(void) { kernel(); }
STORIES_KERNEL_COPIES(STORIES_KERNEL_COPY)
#endif
