#ifndef S2_STORIES_FILL_H
#define S2_STORIES_FILL_H
#include <stdint.h>
#include "stories_tools.h"
struct s2_control_binding;
unsigned s2_fill_kind(uint32_t tool);
int s2_fill_direct(void); /* 1 while the fill sends its own exact pixel to the tool input */
void s2_fill_publish(uint32_t tool,uint64_t token);
unsigned s2_fill_visible(void);
void s2_fill_cancel(void);
uint64_t s2_fill_request(int x,int y,uint64_t token,unsigned context,uint64_t size,unsigned epoch);
uint64_t s2_fill_status(unsigned serial);
void s2_fill_pump(const struct s2_control_binding *,uint32_t manager,uint32_t root,uint32_t scene,unsigned context,uint64_t token,unsigned epoch,unsigned (*epoch_now)(void));
#endif
