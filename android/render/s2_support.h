/* CPU-independent shader ABI. No C++ objects cross this boundary. */
#ifndef S2_SUPPORT_H
#define S2_SUPPORT_H
#include <stddef.h>
#include <stdint.h>
/* Shared ABI ownership: MOJOSHADER results use MOJOSHADER_freeParseData;
 * translations use s2r_translation_free; glslang word buffers use s2_support_free.
 * Default allocation/release implementations live in support. Mojo custom callback
 * pairs retain their existing contract. No C++ object crosses this boundary. */
#ifdef S2_SHARED_SUPPORT
#define S2_SHADER_API __attribute__((visibility("default")))
#ifdef __cplusplus
extern "C" {
#endif
S2_SHADER_API unsigned s2_support_abi(void);
/* Buffers returned by glslang_compile are released here. Translation and Mojo
 * results use s2r_translation_free and MOJOSHADER_freeParseData respectively. */
S2_SHADER_API void s2_support_free(void *memory);
#ifdef __cplusplus
}
#endif
#else
#define S2_SHADER_API
#define s2_support_free free
#endif
#endif
