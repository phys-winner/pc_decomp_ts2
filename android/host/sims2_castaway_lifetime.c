/* Existing CS override entry names delegate to the shared runtime core. */
#include "host.h"
#include "stories_lifetime.h"
#ifdef VOID_HAS_CASTAWAY
void sub_00E4AFF0_lifted(void);
void sub_00E4AFF0(void){s2_lifetime_allocator(sub_00E4AFF0_lifted);}
void sub_00E53162_lifted(void);
void sub_00E53162(void){s2_lifetime_server_destroy(sub_00E53162_lifted);}
void sub_0040FB70_lifted(void);
void sub_0040FB70(void){s2_lifetime_unsubscribe(sub_0040FB70_lifted);}
void void_castaway_lifetime_end(void){s2_lifetime_end();}
#endif
