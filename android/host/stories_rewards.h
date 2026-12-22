#ifndef S2_STORIES_REWARDS_H
#define S2_STORIES_REWARDS_H
#include <stdint.h>
#include "stories_catalog.h"
typedef struct {
    uint32_t thumbnail,window,manager,root,catalog,owner,product,index,cell;
} s2_reward_scope;
int s2_rewards_target(uint32_t window,uint32_t manager,uint32_t root,s2_reward_scope *out);
int s2_rewards_info(const s2_reward_scope *,s2_catalog_guard,void *);
#endif
