/* PS main-launcher contract; dev mode remains independent. */
#ifndef PETSTORIES_BOOTSTRAP_H
#define PETSTORIES_BOOTSTRAP_H
struct petstories_paths {
    const char *data, *profile, *images, *log, *runtime;
};
/* 0 standalone, 1 complete main session, -1 malformed main session. */
int petstories_bootstrap_paths(struct petstories_paths *paths);
extern const char S2_STORIES_BOOTSTRAP_V1[];
#endif
