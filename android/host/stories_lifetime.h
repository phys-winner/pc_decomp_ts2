#ifndef S2_STORIES_LIFETIME_H
#define S2_STORIES_LIFETIME_H
void s2_lifetime_hooks_init(void);
void s2_lifetime_allocator(void (*original)(void));
void s2_lifetime_server_destroy(void (*original)(void));
void s2_lifetime_unsubscribe(void (*original)(void));
void s2_lifetime_end(void);
#endif
