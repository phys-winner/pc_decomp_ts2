/* Shared camera policy extracted from the Castaway owner transaction. */
#include "host.h"
#include "camera_motion.h"
#include <math.h>
const s2_camera_layout s2_stories_camera_layout = {
    0xC0, 0xDC, 0x14C, 0x130, 0x168, 0x180, 0x1A4, 0x1F1, 0x1F0, 0x68, 0x6C
};

int s2_camera_ground_delta(const float matrix[9], float fov, float distance,
                           float dx, float dy, uint64_t size, float movement[2])
{
    if (!(uint32_t)size || !(uint32_t)(size >> 32)) return 0;
    float span = 2 * distance * tanf(fov * .5f);
    float aspect = (float)(uint32_t)size / (float)(uint32_t)(size >> 32);
    float down = matrix[7] < -.20f ? matrix[7] : -.20f;
    for (unsigned k = 0; k < 2; ++k) {
        float forward = matrix[k * 3 + 1];
        float right = matrix[k * 3] - forward * matrix[6] / down;
        float up = matrix[k * 3 + 2] - forward * matrix[8] / down;
        movement[k] = span * (-dx * right + dy / aspect * up);
        if (!isfinite(movement[k])) return 0;
    }
    return 1;
}
static float value(uint32_t address) { float f; memcpy(&f, GPTR(address), 4); return f; }
static void pair(uint32_t field, float f)
{
    memcpy(GPTR(field), &f, 4); memcpy(GPTR(field + 4), &f, 4); MEM8(field + 8) = 1;
}
int s2_camera_motion_apply(const s2_camera_access *a, const s2_camera_motion *m)
{
    const s2_camera_layout *l = a->layout;
    uint32_t c = a->camera;
    int zoom = m->absolute || m->zoom, pitch = m->absolute || m->pitch;
    if (!a->refresh(a->scope)) return 0;
    float angle = m->absolute ? m->pose[3] : value(c + l->yaw) + m->yaw;
    float distance = m->absolute ? m->pose[4] : value(c + l->distance);
    float tilt = m->absolute ? m->pose[5] : value(c + l->pitch) + m->pitch;
    if (!isfinite(angle) || !isfinite(distance) || distance <= 0 || distance > 10000 || (pitch && !isfinite(tilt))) return 0;
    if (zoom) {
        uint32_t levels = MEM32(c + l->levels), end = MEM32(c + l->levels + 4);
        if (!levels || end <= levels || end - levels > 256 || (end - levels) % 4 || !void_vm_readable(levels, end - levels)) return 0;
        float max = value(levels), min = value(end - 4);
        if (!isfinite(max) || !isfinite(min) || min <= 0 || max < min) return 0;
        distance = fmaxf(min, fminf(max, distance * expf(-m->zoom)));
    }
    angle = fmodf(angle, 6.283185307f);
    if (angle < 0) angle += 6.283185307f;
    tilt = fmaxf(0, fminf(1, tilt));
    if (m->absolute || m->dx || m->dy) {
        float position[3];
        if (m->absolute) memcpy(position, m->pose, sizeof position);
        else {
            float matrix[9], move[2], fov = value(c + l->fov);
            memcpy(position, GPTR(c + l->position), sizeof position);
            if (!isfinite(fov) || fov <= 0 || fov >= 3.141593f || !a->basis(a->scope, distance, matrix) ||
                !s2_camera_ground_delta(matrix, fov, distance, m->dx, m->dy, m->size, move)) return 0;
            position[0] += move[0]; position[1] += move[1];
        }
        for (unsigned i = 0; i < 3; ++i) if (!isfinite(position[i])) return 0;
        uint32_t sp = g_esp, scratch = sp - 16;
        if (sp < 16 || !void_vm_writable(scratch, 12) || !a->refresh(a->scope)) return 0;
        pthread_mutex_lock(a->lock);
        if (!a->snapshot(a->scope)) { pthread_mutex_unlock(a->lock); return 0; }
        memcpy(GPTR(scratch), position, 12); MEM8(c + l->immediate) = 0;
        pthread_mutex_unlock(a->lock);
        g_esp = scratch;
        void_call_guest_this(a->setter, c, 1, &scratch);
        g_esp = sp;
        if (!a->refresh(a->scope)) return 0;
    }
    pthread_mutex_lock(a->lock);
    int live = a->snapshot(a->scope);
    if (live) {
        pair(c + l->yaw, angle);
        if (m->absolute || m->yaw) MEM8(c + l->yaw_dirty) = 1;
        if (pitch) pair(c + l->pitch, tilt);
        memset(GPTR(c + l->velocity), 0, 12);
        if (zoom) {
            MEM8(c + l->zoom_dirty) = 1;
            memcpy(GPTR(c + l->zoom_value), &distance, 4);
            pair(c + l->distance, distance);
        }
    }
    pthread_mutex_unlock(a->lock);
    return live;
}
