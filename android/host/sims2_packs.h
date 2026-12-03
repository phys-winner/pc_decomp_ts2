/* Launcher pack switches: only an explicit zero disables a known optional pack.
 * No cache: fixed environment in game processes, easy to exercise in host fixtures. */
#ifndef SIMS2_PACKS_H
#define SIMS2_PACKS_H
#include "sims2_edition.h"
#include <stdio.h>
#include <strings.h>

static inline int pack_enabled(const char *folder)
{
    static const char *const optional[] = {
        "EP1", "EP2", "EP3", "EP4", "EP5", "EP6", "EP7", "EP8",
        "SP1", "SP2", "SP4", "SP5", "SP6", "SP7"
    };
    if (s2_is_castaway()) return 1;
    for (size_t i = 0; i < sizeof optional / sizeof optional[0]; ++i) {
        if (!strcasecmp(folder, optional[i])) {
            char key[64];
            snprintf(key, sizeof key, "PORT_OPTION_PACK_%s", optional[i]);
            const char *value = getenv(key);
            return !value || strcmp(value, "0");
        }
    }
    return 1; /* Base, EP9 and unknown folders are mandatory/unrelated. */
}

/* The caller supplies a normalized path relative to the Legacy game root. */
static inline int pack_path_enabled_n(const char *relative, size_t length)
{
    size_t n = 0;
    while (n < length && relative[n] != '/' && relative[n] != '\\') ++n;
    char folder[16];
    if (!n || n >= sizeof folder) return 1;
    memcpy(folder, relative, n); folder[n] = 0;
    return pack_enabled(folder);
}

static inline int pack_path_enabled(const char *relative)
{
    while (*relative == '/' || *relative == '\\') ++relative;
    return pack_path_enabled_n(relative, strlen(relative));
}
#endif
