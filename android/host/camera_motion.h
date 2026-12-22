#ifndef S2_CAMERA_MOTION_H
#define S2_CAMERA_MOTION_H
#include <stdint.h>
#include <pthread.h>
typedef struct {
    uint16_t yaw, distance, pitch, fov, position, immediate, velocity, yaw_dirty, zoom_dirty, zoom_value, levels;
} s2_camera_layout;
extern const s2_camera_layout s2_stories_camera_layout;
typedef struct {
    uint32_t entry,base,layout,setter;
    uint16_t adjustment;
} s2_camera_type;
typedef struct {
    float dx, dy, yaw, zoom, pitch, pose[6];
    int absolute;
    uint64_t size;
} s2_camera_motion;
typedef struct {
    uint32_t camera, setter;
    const s2_camera_layout *layout;
    pthread_mutex_t *lock;
    void *scope;
    int (*refresh)(void *scope);
    int (*snapshot)(void *scope);
    int (*basis)(void *scope, float distance, float matrix[9]);
} s2_camera_access;
int s2_camera_ground_delta(const float matrix[9], float fov, float distance,
                           float dx, float dy, uint64_t size, float movement[2]);
int s2_camera_motion_apply(const s2_camera_access *access, const s2_camera_motion *motion);
#endif
