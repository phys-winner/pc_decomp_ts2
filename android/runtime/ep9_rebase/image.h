/* ARM32 EP9 guest/host identity. Build and startup enforce the fixed range. */
#ifndef SIMS2_ARM32_IMAGE_H
#define SIMS2_ARM32_IMAGE_H
#if !defined(__arm__) || defined(__aarch64__) || !defined(RECOMP_EP9_REBASE) || !RECOMP_EP9_REBASE
#error "EP9 identity header requires the certified ARM32 rebase cohort"
#endif
#include <stdint.h>
#include <stddef.h>
#define S2_ARM32_IMAGE_BASE 0x04000000u
#define S2_ARM32_IMAGE_SIZE 0x0120F000u
/* memory.c tracks whole 64 KiB allocation granules, including the final
 * otherwise unused 4 KiB page. Own that page before marking its granule. */
#define S2_ARM32_IMAGE_RESERVE_SIZE 0x01210000u
extern __attribute__((visibility("hidden"))) uint32_t s2_arm32_image_delta;
static inline uint32_t s2_arm32_image_host(void) { return S2_ARM32_IMAGE_BASE; }
static inline uintptr_t s2_arm32_addr(uint32_t va) { return (uintptr_t)va; }
static inline uint32_t s2_arm32_gva(uintptr_t pointer) { return (uint32_t)pointer; }
static inline int s2_arm32_image_alias(uint32_t va,uint32_t size) { (void)va;(void)size;return 0; }
#endif
