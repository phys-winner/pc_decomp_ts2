/* Host input state shared by user32, DirectInput and the Android layer. */
#ifndef VOID_INPUT_H
#define VOID_INPUT_H
#include <stdint.h>

/* Screen ("desktop") size the guest sees. */
void void_input_screen_size(int *w, int *h);
void void_input_set_screen_size(int w, int h);
/* Cursor in screen coordinates. */
void void_input_cursor(uint32_t *x, uint32_t *y);
void void_input_set_cursor(int x, int y);
/* GetKeyState: bit 15 down, bit 0 toggled. */
int16_t void_input_key_state(uint32_t vk);
/* Character a WM_KEYDOWN of vk produces (TranslateMessage), 0 if none. */
uint32_t void_input_vk_char(uint32_t vk);
/* Called from message APIs: moves queued host events into guest queues. */
void void_input_pump(void);
/* One stationary WM_MOUSEMOVE / button / release. A nonzero serial
 * reserves placeholders for an owner-validated Stories drawing ticket. */
int void_post_input_click(uint32_t hwnd, uint32_t point, uint32_t keys, unsigned serial);
int void_input_drawing_barrier(unsigned serial, uint64_t *generation);
int void_input_drawing_edge(int x, int y, int press, uint64_t *generation, uint32_t *keys);
int s2_controls_drawing_take(unsigned serial, int press, uint32_t *point, uint32_t *keys);
void s2_controls_drawing_drop(unsigned serial);
/* Read-only: pending events or a held key/button; never consumes DI state. */
int void_input_active(void);
/* Private read-only query marker, consumed by host DispatchMessage only. */
#define VOID_TOUCH_QUERY_MESSAGE 0x7FFF0001u
#define VOID_TOUCH_QUERY_COOKIE 0x53325451u
int void_input_touch_barrier(uint32_t serial);
/* A key code of the port's own touch layer: "Cancel" for the drag of a build or buy tool. It becomes a marker with this
 * cookie, in order with the mouse button that follows (tool_cancel.c). */
#define VOID_KEY_CANCEL_TOOL 0x21Bu
#define VOID_KEY_DRAW_PAIR 0x21Cu
#define VOID_TOOL_CANCEL_COOKIE 0x53324343u

#ifdef VOID_HAS_CASTAWAY
/* Castaway originals: point click or a signed number of wheel detents. */
#define VOID_CS_POINT_COOKIE 0x43535054u
int void_input_cs_point_barrier(unsigned serial);
void s2_touch_cs_point_barrier(unsigned serial);
void s2_touch_cs_drop_point(unsigned serial);
unsigned s2_touch_cs_world_context(void);
unsigned s2_touch_cs_ui_context(void); /* Java options affordance only */
unsigned s2_touch_cs_lot_context(void); /* Live/Buy/Build/Town from the lot owner */
void s2_touch_cs_observe(void);
void s2_touch_cs_ui_layout(int width, int height);
int s2_touch_cs_packet(int x, int y, int detents, unsigned epoch, uint64_t expected);
void s2_touch_cs_cancel_packet(void);
int s2_touch_cs_packet_start(unsigned serial, int sx, int sy);
int void_cs_queue_point(unsigned serial, int x, int y, int detents);
uint32_t void_cs_input_window(void);
uint64_t void_input_cs_idle_generation(void);
uint64_t void_input_cs_point_generation(uint32_t keys);
uint32_t void_input_cs_held_keys(void); /* MK_SHIFT | MK_CONTROL */
int void_input_cs_position(uint64_t generation, int width, int height, int x, int y);
void void_input_cs_recenter(uint32_t hwnd, int x, int y);
void void_cs_post_recenter(uint32_t hwnd, uint32_t wp, uint32_t point);
int void_cs_post_input(uint32_t hwnd, uint32_t msg, uint32_t wp, uint32_t lp);
#endif

/* Host side (any thread): record events from Android. */
void void_input_key(uint32_t vk, int down);
int void_input_text(const uint16_t *text, uint32_t length);
void void_input_mouse_move(int dx, int dy);
void void_input_mouse_warp(int x, int y);   /* cursor only: no DirectInput motion */
void void_input_mouse_button(int button, int down);
void void_input_mouse_wheel(int delta);
/* Value stamp: event sequence plus cursor. The owner may commit one whole
 * original point only while the producer snapshot still matches. */
uint64_t void_input_generation(void);
int void_input_point_if_generation(int x,int y,int detents,uint64_t generation);

/* DirectInput snapshots. */
void void_input_keyboard_snapshot(uint8_t keys[256]);
void void_input_mouse_snapshot(int32_t *dx, int32_t *dy, int32_t *dz, uint8_t buttons[8]);
/* Buffered DirectInput events: returns count copied (dwOfs, dwData, dwTimeStamp, dwSequence). */
typedef struct { uint32_t ofs, data, time, seq; } void_input_event;
int void_input_keyboard_events(void_input_event *out, int max, int peek);
int void_input_mouse_events(void_input_event *out, int max, int peek);
uint32_t void_vk_to_dik(uint32_t vk);

/* Scripted input from $VOID_INPUT or <data>/input.txt, if present (script.c). */
void void_input_script_start(void);

#endif
