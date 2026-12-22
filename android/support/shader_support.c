#include "../render/s2_support.h"
#include <stdlib.h>
unsigned s2_support_abi(void) { return 1; }
void s2_support_free(void *memory) { free(memory); }
