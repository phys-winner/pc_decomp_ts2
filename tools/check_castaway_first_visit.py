"""The first start of a Castaway profile: the game asks for a 1024x768 window in the middle of the desktop while the picture fills
the screen. The main window must report the whole picture, or every tap outside that rectangle is refused (the island took no
tap until a restart). Runs the production window and tap-queue functions of user32.c; another file may be named for a counter-test.

And a refused tap leaves one bounded log line with its reason."""
import re
import sys
from pathlib import Path
from audio_probe import CLANG, compile_probe
from check_virtual_query import function

root = Path(__file__).resolve().parents[1]
path = Path(sys.argv[1]) if len(sys.argv) > 1 else root / 'android/host/user32.c'
source = path.read_text(encoding='utf-8')
harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define WM_WINDOWPOSCHANGED 0x47
#define WM_SIZE 5
#define WM_MOVE 3
#define _Atomic
#define atomic_fetch_add(p, n) (*(p) += (n))
typedef struct { uint32_t hwnd, wndproc, userdata; int x, y, w, h, visible; uint32_t thread; } window_t;
typedef struct { uint32_t hwnd, msg, wparam, lparam, time; int x, y, host_mouse; unsigned point_serial; } qmsg_t;
typedef struct { qmsg_t items[1024]; int head, count, release_slots; uint32_t mouse_keys; } queue_t;
static window_t window = {0x10010, 0x0066FD40u, 1, 0, 0, 2340, 1080, 1, 7};
static queue_t queue;
static uint32_t main_window = 0x10010, focus_window = 0x10010, capture_window, drag_capture, memory[16], sent_size;
static int castaway, user_lock;
static uint64_t cs_point_sequence;
#define MEM32(a) memory[((a) - 0x1000) / 4]
static uint32_t void_galloc(uint32_t n) { (void)n; return 0x1000; }
static void void_gfree(uint32_t p) { (void)p; }
static int s2_is_castaway(void) { return castaway; }
static void s2_game_resolution(int *w, int *h) { *w = 2340; *h = 1080; }
static void void_log(const char *f, ...) { (void)f; }
static void send_message(uint32_t hwnd, uint32_t msg, uint32_t wp, uint32_t lp) { (void)hwnd; (void)wp; if (msg == WM_SIZE) sent_size = lp; }
static window_t *find_window(uint32_t hwnd) { return hwnd == window.hwnd ? &window : NULL; }
static uint32_t void_thread_id(void) { return 7; }
static uint32_t void_tick_ms(void) { return 1; }
static queue_t *queue_for(uint32_t thread) { return thread == 7 ? &queue : NULL; }
static void pthread_mutex_lock(int *m) { (void)m; }
static void pthread_mutex_unlock(int *m) { (void)m; }
int s2_touch_cs_point_shift(unsigned serial) { (void)serial; return 0; }
/* PRODUCTION */
int main(void)
{
    /* The size and place of the first start (measured), then the margin of the later starts. */
    static const int asked[2][4] = {{658, 156, 1024, 768}, {5, 5, 2330, 1070}};
    static const int taps[4][2] = {{1449, 297}, {1106, 420}, {2339, 1079}, {0, 0}};
    for (int start = 0; start < 2; ++start) {
        castaway = 1;
        window.x = asked[start][0]; window.y = asked[start][1]; window.w = asked[start][2]; window.h = asked[start][3];
        notify_geometry(&window);
        for (int n = 0; n < 4; ++n) {
            memset(&queue, 0, sizeof queue);
            int ok = void_cs_queue_point(1, taps[n][0], taps[n][1], 0);
            if (!ok || queue.count != 3 || queue.items[queue.head].x != taps[n][0] || queue.items[queue.head].y != taps[n][1]) {
                printf("start %d: the tap at %d,%d is %s; the window is %dx%d at %d,%d\n", start + 1, taps[n][0], taps[n][1],
                    ok ? "moved" : "refused", window.w, window.h, window.x, window.y);
                return 1;
            }
        }
        assert(sent_size == (1080u << 16 | 2340u) && !window.x && !window.y);
    }
    /* Legacy keeps what it asked for. */
    castaway = 0; window.x = 40; window.y = 30; window.w = 800; window.h = 600; notify_geometry(&window);
    assert(window.x == 40 && window.y == 30 && window.w == 800 && window.h == 600 && sent_size == (600u << 16 | 800u));
    puts("PASS Castaway main window: the whole picture on the first and on later starts, 8 taps reach the game, Legacy unchanged");
    return 0;
}
'''
production = '\n'.join(function(source, 'static void notify_geometry(window_t *w)') if name == 'geometry' else function(source, name)
                       for name in ('geometry', 'uint32_t void_cs_drag_window(unsigned id)')) + \
    '\nuint32_t void_cs_input_window(void) { return void_cs_drag_window(0); }\n' + \
    function(source, 'int void_cs_queue_point(unsigned serial')
assert 'uint32_t void_cs_input_window(void) { return void_cs_drag_window(0); }' in source
compile_probe('castaway-first-visit', harness.replace('/* PRODUCTION */', production), {}, compiler_override=CLANG,
              extra_flags=['/clang:--target=x86_64-pc-windows-msvc', '/clang:-Wno-unused-function', '/clang:-Wno-missing-prototypes', '/DVOID_HAS_CASTAWAY'])

touch = Path(sys.argv[2]).read_text(encoding='utf-8') if len(sys.argv) > 2 else (root / 'android/host/sims2_touch.c').read_text(encoding='utf-8')
assert 'static void cs_packet_refused(' in touch, 'a refused Castaway tap leaves no log line'
logger = function(touch, 'static void cs_packet_refused(')
assert re.search(r'lines\+\+ < \d+\) void_log\("\[touch-drop\] Castaway tap', logger), 'unbounded or silent refusal log'
for name in ('int s2_touch_cs_packet(', 'void s2_touch_cs_point_barrier(', 'int s2_touch_cs_packet_start('):
    body = function(touch, name)
    assert 'cs_packet_refused(why' in body, name + ') refuses without a reason'
print('PASS a refused Castaway tap names its reason at all three stages, 64 lines at most')
