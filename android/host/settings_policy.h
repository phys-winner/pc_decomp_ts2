#ifndef S2_SETTINGS_POLICY_H
#define S2_SETTINGS_POLICY_H
int s2_policy_ui_scale(int fallback);
void s2_policy_committed(const char *,int);
int s2_policy_requested(const char *,int);
int s2_policy_minimal(int fallback);
const char *s2_policy_xml_property(const char *,const char *);
void s2_policy_fps_profile(const char *user_props_path);
int s2_policy_fps_limit(void);
int s2_policy_render_scale(void);
int s2_policy_msaa(void);
int s2_policy_aa(void);
int s2_policy_ui_filter(void); /* 0 off, 1 FSR 1, 2 SGSR 1 (default) */
void s2_policy_option_overrides(void);
/* QA only. The render thread applies these overrides between frames, without saving a choice. */
int s2_policy_test_scale(int configured);
int s2_policy_test_filter(int configured);
void s2_policy_test_update(void);
int s2_policy_upscaler(void);
#endif
