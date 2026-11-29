/* The selected edition is fixed by the launcher before loading the engine. */
#ifndef SIMS2_EDITION_H
#define SIMS2_EDITION_H

#include <stdlib.h>
#include <string.h>

static inline int s2_is_castaway(void)
{
    const char *edition = getenv("PORT_DISTRIBUTION");
    return edition && !strcmp(edition, "castaway");
}

static inline const char *s2_game_root(void)
{
    return s2_is_castaway() ? "C:\\Games\\The Sims 2\\Castaway Stories" : "C:\\Games\\The Sims 2 Legacy";
}

static inline const char *s2_game_bin(void)
{
    return s2_is_castaway() ? "C:\\Games\\The Sims 2\\Castaway Stories\\TSBin" : "C:\\Games\\The Sims 2 Legacy\\EP9\\TSBin";
}

static inline const char *s2_game_exe(void)
{
    return s2_is_castaway() ? "SimsCS.exe" : "Sims2EP9.exe";
}

static inline const char *s2_game_image_path(void)
{
    return s2_is_castaway() ? "C:\\Games\\The Sims 2\\Castaway Stories\\TSBin\\SimsCS.exe"
                            : "C:\\Games\\The Sims 2 Legacy\\EP9\\TSBin\\Sims2EP9.exe";
}

static inline const char *s2_profile_game_name(void)
{
    return s2_is_castaway() ? "The Sims Castaway Stories" : "The Sims 2 Legacy";
}

#endif
