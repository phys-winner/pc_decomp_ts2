/* Original direct-call entries retained by the existing module override pipeline. */
#ifndef S2_STORIES_ORIGINALS_H
#define S2_STORIES_ORIGINALS_H
#include <stdint.h>
typedef void (*s2_original_fn)(void);
s2_original_fn s2_original_find(uint32_t address);
#endif
