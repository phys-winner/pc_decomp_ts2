#ifndef S2_CHEAT_REGISTRY_H
#define S2_CHEAT_REGISTRY_H
#include <stdint.h>
typedef struct {
    uint32_t service,interface_table,execute,parser,text_begin,text_end;
} s2_cheat_binding;
typedef int (*s2_cheat_guard)(void *);
const s2_cheat_binding *s2_cheat_registry_binding(void);
unsigned s2_cheat_registry_run(const s2_cheat_binding *,const char *,char ***,unsigned *,s2_cheat_guard,void *);
int s2_cheat_testing_assignment(const char *,int *);
void s2_cheat_testing_sample(const char *);
int s2_cheat_testing_enabled(void);
#endif
