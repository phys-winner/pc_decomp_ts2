/* LS main-launcher contract; dev mode remains independent. */
#ifndef LIFESTORIES_BOOTSTRAP_H
#define LIFESTORIES_BOOTSTRAP_H
struct lifestories_paths {
    const char *data, *profile, *images, *log, *runtime;
};
/* 0 standalone, 1 complete main session, -1 malformed main session. */
int lifestories_bootstrap_paths(struct lifestories_paths *paths);
extern const char S2_STORIES_BOOTSTRAP_V1[];
#endif
