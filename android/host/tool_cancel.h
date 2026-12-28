#ifndef S2_TOOL_CANCEL_H
#define S2_TOOL_CANCEL_H
/* Gives the current tool the games' own command "Cancel": the running drag ends and builds nothing, the tool stays
 * chosen. Call it on the guest thread that owns the window. 0 = no tool manager is known and nothing was done. */
int s2_tool_cancel(void);
/* From then on the release of a cancelled drag builds nothing, in every game. Call it once, before the game starts. */
void s2_tool_release_init(void);
#endif
