/* A native kernel names guest addresses of the edition it was written for (Legacy 0xA0......, Castaway 0x0.......).
 * Pet Stories and Life Stories link the same library code at other addresses: stories_kernels.h, written by
 * tools/map_stories_kernels.py, maps them. */
#pragma once
#if defined(VOID_PETSTORIES) || defined(VOID_LIFESTORIES)
#include "stories_kernels.h"
#define STORIES_KERNELS 1
#define EDITION_VA(address) stories_va(address)
#else
#define EDITION_VA(address) (address)
#endif
