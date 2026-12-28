#ifndef S2_STORIES_CONTROLS_H
#define S2_STORIES_CONTROLS_H
#include <stdint.h>
void s2_controls_init(void);
void s2_controls_pump(void);
void s2_controls_cancel(void);
void s2_controls_low_memory(void);
int s2_controls_context(void);
int s2_controls_scene_hold(void); /* no dialog over the 3D window */
unsigned s2_controls_epoch(void);
int s2_controls_camera_projection(float projection[3]);
#ifdef __ANDROID__
#include <jni.h>
int s2_controls_register(JavaVM *vm, jobject activity);
#endif
#endif
