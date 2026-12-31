#ifndef S2_LIFECYCLE_POLICY_H
#define S2_LIFECYCLE_POLICY_H
/* Coalesced host-file flush; guest saving is never initiated here. */
void s2_lifecycle_pause_flush(void);
void s2_lifecycle_low_memory(void);
/* Wake the renderer after publishing a usable window or resuming. */
void d3d_rt_window_changed(void);
#endif
