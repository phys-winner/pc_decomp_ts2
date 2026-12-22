#ifndef S2_PREVIEW_BUDGET_H
#define S2_PREVIEW_BUDGET_H
void s2_preview_budget_frame(void);
void s2_preview_budget_input(void);
void s2_preview_budget_quiet(int);
int s2_preview_budget_take(int pending,int input_ready);
void s2_preview_budget_hooks_init(void);
#endif
