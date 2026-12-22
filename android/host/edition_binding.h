/* Host identity only. Guest feature bindings require independent ABI witnesses. */
#ifndef S2_EDITION_BINDING_H
#define S2_EDITION_BINDING_H
#include <stdlib.h>
#include <string.h>

enum s2_edition_id { S2_EDITION_BASE, S2_EDITION_CS, S2_EDITION_PS, S2_EDITION_LS };
typedef struct {
    enum s2_edition_id id;
    const char *distribution, *root, *bin, *exe, *image, *profile, *neighborhoods;
    unsigned preserve_scaled_targets;
} s2_edition_identity;

static inline const s2_edition_identity *s2_edition(void)
{
    static const s2_edition_identity editions[] = {
        { S2_EDITION_BASE, "legacy", "C:\\Games\\The Sims 2 Legacy",
          "C:\\Games\\The Sims 2 Legacy\\EP9\\TSBin", "Sims2EP9.exe",
          "C:\\Games\\The Sims 2 Legacy\\EP9\\TSBin\\Sims2EP9.exe", "The Sims 2 Legacy",
          "/Documents/EA Games/The Sims 2 Legacy/Neighborhoods", 0 },
        { S2_EDITION_CS, "castaway", "C:\\Games\\The Sims 2\\Castaway Stories",
          "C:\\Games\\The Sims 2\\Castaway Stories\\TSBin", "SimsCS.exe",
          "C:\\Games\\The Sims 2\\Castaway Stories\\TSBin\\SimsCS.exe", "The Sims Castaway Stories",
          "/Documents/Electronic Arts/The Sims Castaway Stories/Neighborhoods", 1 },
        { S2_EDITION_PS, "petstories", "C:\\Games\\The Sims 2\\Pet Stories",
          "C:\\Games\\The Sims 2\\Pet Stories\\TSBin", "SimsPS.exe",
          "C:\\Games\\The Sims 2\\Pet Stories\\TSBin\\SimsPS.exe", "The Sims Pet Stories",
          "/Documents/Electronic Arts/The Sims Pet Stories/Neighborhoods", 1 },
        { S2_EDITION_LS, "lifestories", "C:\\Games\\The Sims 2\\Life Stories",
          "C:\\Games\\The Sims 2\\Life Stories\\TSBin", "SimsLS.exe",
          "C:\\Games\\The Sims 2\\Life Stories\\TSBin\\SimsLS.exe", "The Sims Life Stories",
          "/Documents/Electronic Arts/The Sims Life Stories/Neighborhoods", 0 },
    };
#ifdef S2_COMMON_HOST
    /* Common services borrow the root's exact process identity, including a
     * Castaway-only root started without PORT_DISTRIBUTION. No guest addresses. */
    extern unsigned s2_host_edition_v1(void);
    return &editions[s2_host_edition_v1()];
#endif
#ifdef VOID_CASTAWAY_ONLY
    return &editions[S2_EDITION_CS];
#endif
    const char *selected = getenv("PORT_DISTRIBUTION");
    for (unsigned i = 1; selected && i < sizeof editions / sizeof *editions; ++i)
        if (!strcmp(selected, editions[i].distribution)) return &editions[i];
    return &editions[S2_EDITION_BASE];
}
#endif
