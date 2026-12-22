/* Forced only in opt-in support builds/consumers. The export map narrows Mojo's
 * public declarations to the three C functions actually used by the roots. */
#ifdef S2_SHARED_SUPPORT
#pragma GCC visibility push(default)
#include "mojoshader.h"
#pragma GCC visibility pop
#include "s2_support.h"
#include "s2r_translate.h"
#ifdef __cplusplus
extern "C" {
#endif
S2_SHADER_API int s2r_glslang_compile(int pixel, const char *source, uint32_t **words,
    uint32_t *count, char *log, size_t log_cap);
#ifdef __cplusplus
}
#endif
#endif
