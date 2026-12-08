/* Early reservation shared by the unpacker and runtime. No MAP_FIXED:
 * existing Android mappings must never be replaced. ARM32 callers only. */
#ifndef SIMS2_ARM32_IMAGE_WINDOW_H
#define SIMS2_ARM32_IMAGE_WINDOW_H
#include "arm32_image.h"
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/prctl.h>

#ifndef MAP_FIXED_NOREPLACE
#define MAP_FIXED_NOREPLACE 0x100000
#endif
#ifndef PR_SET_VMA
#define PR_SET_VMA 0x53564d41
#define PR_SET_VMA_ANON_NAME 0
#endif
#define S2_ARM32_WINDOW_NAME "sims2-image-window"
#define S2_ARM32_WINDOW_LOW 0x08000000u
#define S2_ARM32_WINDOW_HIGH 0x60000000u

static int s2_arm32_window_valid(uint64_t start, uint64_t end)
{
    /* This interval excludes SimsCS, ijl15, the guest thunk range and EP9. */
    return start >= S2_ARM32_WINDOW_LOW && end <= S2_ARM32_WINDOW_HIGH &&
        !(start & 0xFFFFu) && end - start == S2_ARM32_IMAGE_SIZE;
}
static uint32_t s2_arm32_window_try(uint32_t address)
{
    void *want = (void *)(uintptr_t)address;
    void *got = mmap(want, S2_ARM32_IMAGE_SIZE, PROT_NONE,
        MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE | MAP_FIXED_NOREPLACE, -1, 0);
    if (got != want) {
        if (got != MAP_FAILED) munmap(got, S2_ARM32_IMAGE_SIZE);
        return 0;
    }
    /* Without a name, the runtime cannot safely adopt this reservation. */
    if (prctl(PR_SET_VMA, PR_SET_VMA_ANON_NAME, (unsigned long)got,
              (unsigned long)S2_ARM32_IMAGE_SIZE, (unsigned long)S2_ARM32_WINDOW_NAME)) {
        munmap(got, S2_ARM32_IMAGE_SIZE);
        return 0;
    }
    return address;
}
static uint32_t s2_arm32_window_reserve(void)
{
    FILE *maps = fopen("/proc/self/maps", "re");
    if (!maps) return 0;
    char line[768];
    unsigned long long start, end;
    /* Adopt only our exact, still inaccessible early hold. */
    while (fgets(line, sizeof line, maps)) {
        char perms[8];
        if (sscanf(line, "%llx-%llx %7s", &start, &end, perms) == 3 &&
            !strncmp(perms, "---", 3) && strstr(line, "[anon:" S2_ARM32_WINDOW_NAME "]") &&
            s2_arm32_window_valid(start, end)) {
            fclose(maps);
            return (uint32_t)start;
        }
    }
    uint32_t placed = s2_arm32_window_try(0x50000000u);
    if (placed) { fclose(maps); return placed; }
    rewind(maps);
    uint64_t candidate = S2_ARM32_WINDOW_LOW;
    while (fgets(line, sizeof line, maps)) {
        if (sscanf(line, "%llx-%llx", &start, &end) != 2 || end <= candidate) continue;
        if (start >= candidate + S2_ARM32_IMAGE_SIZE &&
            candidate + S2_ARM32_IMAGE_SIZE <= S2_ARM32_WINDOW_HIGH) {
            placed = s2_arm32_window_try((uint32_t)candidate);
            if (placed) break;
        }
        candidate = (end + 0xFFFFu) & ~0xFFFFull;
        if (candidate + S2_ARM32_IMAGE_SIZE > S2_ARM32_WINDOW_HIGH) break;
    }
    if (!placed && candidate + S2_ARM32_IMAGE_SIZE <= S2_ARM32_WINDOW_HIGH)
        placed = s2_arm32_window_try((uint32_t)candidate);
    fclose(maps);
    return placed;
}
#endif
