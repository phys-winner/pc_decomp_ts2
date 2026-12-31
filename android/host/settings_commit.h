#ifndef S2_SETTINGS_COMMIT_H
#define S2_SETTINGS_COMMIT_H
#include <stdint.h>
typedef int (*s2_setting_store)(const char *,int,int,void *);
void s2_setting_store_bind(s2_setting_store,void *);
void s2_setting_batch_begin(int defaults);
int s2_setting_batch_decide(int accept);
void s2_setting_batch_end(void);
int s2_setting_batch_open(void);
void s2_setting_camera_begin(void);
void s2_setting_camera_end(void);
int s2_setting_applying(void);
void s2_setting_restore_quality(int value);
int s2_setting_commit(const char *,int,int);
int s2_setting_read(const char *,int);
double s2_setting_extender(const char *,double);
int s2_setting_graphics_valid(const char *,int);
int s2_setting_user_call(uint32_t,uint32_t);
int s2_setting_user_entry(uint32_t,uint32_t);
void s2_setting_observe(void (*)(const char *,uint32_t));
void s2_setting_property(void (*)(void),int,uint32_t);
void s2_setting_hooks_init(void);
void s2_setting_migrate_profile(const char *);
void s2_setting_apply_runtime(void);
void s2_setting_command_begin(void);
void s2_setting_command_end(void);
void s2_setting_internal_begin(void);
void s2_setting_internal_end(void);
#ifdef __ANDROID__
#include <jni.h>
int s2_setting_java_bind(JNIEnv *,jobject);
#endif
#endif
