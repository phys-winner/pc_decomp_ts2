#ifndef S2_CS_DRAG_H
#define S2_CS_DRAG_H
#include <stdint.h>

struct cs_packet_world {
    uint32_t manager, root, scene, owner, mode, mode_object, router, service;
    uint32_t view, backend, index, entry, context, hwnd;
};

enum { CS_DRAG_DOWN = 4, CS_DRAG_MOVE = 3, CS_DRAG_UP = 5, CS_DRAG_CANCEL = 6 };
unsigned s2_cs_drag_begin(int key, int x, int y, unsigned epoch);
void s2_cs_drag_sample(unsigned id, int phase, int x, int y, int dx, int dy);
int s2_cs_drag_world(struct cs_packet_world *out, unsigned epoch);
int s2_cs_drag_same(const struct cs_packet_world *world, unsigned epoch, uint32_t capture, unsigned id);
int s2_cs_drag_hit(const struct cs_packet_world *world, int x, int y);
int s2_cs_drag_view_same(const struct cs_packet_world *world);
void s2_cs_drag_tick(int offer);
void s2_cs_drag_interrupt(uint32_t manager);

/* Win32 queue/dispatch. Only the owner guest thread calls these. */
int void_cs_drag_queue(unsigned id, uint32_t hwnd, int key, int phase, int x, int y);
uint32_t void_cs_drag_window(unsigned id);
int void_cs_drag_capture(unsigned id, uint32_t hwnd);
void void_cs_drag_clear(unsigned id, unsigned mk);
int s2_cs_drag_take(unsigned id, int phase, int sx, int sy);
void s2_cs_drag_dispatched(unsigned id);
int s2_cs_drag_dispatch_ok(unsigned id);
int s2_cs_drag_busy(void);
int s2_cs_drag_pump(void);
int s2_cs_drag_defer(void);
unsigned s2_cs_drag_wnd(unsigned id);
unsigned s2_cs_drag_os_capture(uint32_t hwnd);
int s2_cs_drag_owned_warp(int x, int y);

/* Checked lifted callsites; guest-facing values here are passed explicitly
 * so these hooks also work in bodies with localized guest registers. */
uint32_t s2_cs_drag_translator(unsigned msg);
int s2_cs_drag_translate_ok(unsigned msg);
uint32_t s2_cs_drag_raw(uint32_t payload);
int s2_cs_drag_post(uint32_t payload, uint32_t object, uint32_t target, uint32_t *previous);
int s2_cs_drag_manager(uint32_t object, uint32_t manager, uint32_t event, uint32_t *previous);
int s2_cs_drag_router(uint32_t scene, uint32_t router, uint32_t event, uint32_t *previous);
void s2_cs_drag_restore(unsigned scope, uint32_t previous);
int s2_cs_drag_append(uint32_t deque, uint32_t record);
void s2_cs_drag_replace(uint32_t deque);
unsigned s2_cs_drag_pop(uint32_t deque);
int s2_cs_drag_route(unsigned phase, uint32_t router, uint32_t frame, unsigned *previous);
void s2_cs_drag_route_done(unsigned phase, unsigned previous);
int s2_cs_drag_callback(uint32_t target, uint32_t tool, uint32_t args, uint32_t frame, int high);
int s2_cs_drag_no_pick(uint32_t tool, uint32_t frame);
int s2_cs_drag_pan_detached(uint32_t tool, uint32_t frame);
int s2_cs_drag_pan_stopped(uint32_t tool, uint32_t frame);
int s2_cs_drag_router_end(uint32_t router, unsigned key);
int s2_cs_drag_no_reselect(uint32_t router);
int s2_cs_drag_skip_camera(uint32_t tool);
void s2_cs_drag_widget_capture(uint32_t manager, uint32_t widget);
int s2_cs_drag_widget_release(uint32_t manager, uint32_t widget);
#endif
