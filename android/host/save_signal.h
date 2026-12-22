#ifndef S2_SAVE_SIGNAL_H
#define S2_SAVE_SIGNAL_H
#include <stdint.h>
uint32_t s2_save_signal_server_global(void);
/* -1: unrelated message; 0/1: final original whole-Save failure/success. */
int s2_save_signal_result(uint32_t caller,uint32_t service,uint32_t frame,uint32_t message);
#endif
