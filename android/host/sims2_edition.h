/* The selected edition is fixed by the launcher before loading the engine. */
#ifndef SIMS2_EDITION_H
#define SIMS2_EDITION_H

#include "edition_binding.h"

static inline int s2_is_castaway(void) { return s2_edition()->id == S2_EDITION_CS; }
static inline int s2_is_petstories(void) { return s2_edition()->id == S2_EDITION_PS; }
static inline int s2_is_lifestories(void) { return s2_edition()->id == S2_EDITION_LS; }
static inline int s2_is_stories(void) { return s2_edition()->id != S2_EDITION_BASE; }
static inline int s2_is_isolated_stories(void) { return s2_edition()->id >= S2_EDITION_PS; }
static inline const char *s2_game_root(void) { return s2_edition()->root; }
static inline const char *s2_game_bin(void) { return s2_edition()->bin; }
static inline const char *s2_game_exe(void) { return s2_edition()->exe; }
static inline const char *s2_game_image_path(void) { return s2_edition()->image; }
static inline const char *s2_profile_game_name(void) { return s2_edition()->profile; }

#endif
