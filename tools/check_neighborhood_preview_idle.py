"""Run the production thumbnail scheduler with input and expensive callbacks."""
from pathlib import Path

from audio_probe import compile_probe
from check_thumbnail_queue import HOST
from preview_budget_fixture import insert

ROOT = Path(__file__).resolve().parents[1]

CASES = r"""
int main(void) {
 uint32_t family=0x140,second=0x240,bitmap=0x300;
 MEM32(family)=0xA0DDB040u;MEM32(family+12)=0x500;
 MEM32(family+20)=bitmap;MEM32(family+4)=8;
 MEM32(bitmap)=0xA0E54460u;MEM32(0x600+16)=5;MEM32(0x500+0xE8)=1;g_edi=family;
 now_ns=1000000000ull;
 s2_defer_family_preview();
 MEM32(second)=0xA0DDB040u;MEM32(second+12)=0x500;
 MEM32(second+20)=bitmap;MEM32(second+4)=9;g_edi=second;
 s2_defer_family_preview();s2_preview_frame_submitted();
 s2_preview_tick();assert(!draws&&refs==2); /* opening click already consumed */
 s2_preview_input_pending();s2_preview_tick();assert(!draws&&refs==2);
 now_ns+=299999999ull;s2_preview_tick();assert(!draws);
 now_ns+=1;work_ns=400000000ull;s2_preview_tick();
 assert(draws==1&&refs==1&&now_ns==1700000000ull);
 s2_preview_frame_submitted();
 s2_preview_tick();assert(draws==1&&refs==1);
 now_ns+=99999999ull;s2_preview_tick();assert(draws==1);
 now_ns+=1;work_ns=0;s2_preview_tick();assert(draws==2&&!refs);
 g_edi=family;MEM32(family+4)=10;s2_defer_family_preview();s2_preview_frame_submitted();
 now_ns+=200000000ull;
 main_thread=0;s2_preview_input_pending();main_thread=1;
 now_ns+=100000000ull;
 s2_preview_tick();assert(draws==3&&!refs); /* foreign pumps cannot delay work */
 MEM32(family+4)=11;s2_defer_family_preview();s2_preview_frame_submitted();
 s2_preview_input_pending();now_ns+=200000000ull;s2_preview_input_pending();
 now_ns+=299999999ull;s2_preview_tick();assert(draws==3&&refs==1);
 now_ns+=1;s2_preview_tick();assert(draws==4&&!refs);
 MEM32(family+4)=12;s2_defer_family_preview();s2_preview_frame_submitted();
 s2_preview_input_pending();g_ecx=family-8;sub_A05D8ED0();
 now_ns+=300000000ull;s2_preview_tick();assert(draws==4&&!refs&&!job_count);
 puts("PASS neighborhood previews: 300 ms input idle, 100 ms slow-job recovery, owner thread, cancellation");
 return 0;
}
"""

if __name__ == "__main__":
    host = HOST.replace("static uint64_t void_monotonic_ns(void) {return 0;}",
                        "static uint64_t now_ns, work_ns;\n"
                        "static uint64_t void_monotonic_ns(void) {return now_ns;}")
    # The callback consumes wall time without changing how its guest result is used.
    host = host.replace("last_key=*args;++draws;break;",
                        "last_key=*args;++draws;now_ns+=work_ns;break;")
    source = (ROOT / "android/host/sims2_previews.c").read_text(encoding="utf-8")
    source = insert(source.split('#include "host.h"', 1)[1])  # the actual shared admission policy
    compile_probe("neighborhood-preview-idle", host + source + CASES, {})
    user32 = (ROOT / "android/host/user32.c").read_text(encoding="utf-8")
    assert "if (input_pending || void_input_active()) s2_preview_input_pending();\n        s2_preview_tick();" in user32
    pump = user32.split("static void pump_host_input(void)", 1)[1].split("\n}\n", 1)[0]
    compile_probe("neighborhood-preview-message-priority", r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#define VOID_TOUCH_QUERY_MESSAGE 0x7FFF0001u
typedef struct { uint32_t msg; } qmsg_t;
typedef struct { qmsg_t items[1024]; int head,count; } queue_t;
static queue_t queue;
static int user_lock,held,work,main_thread=1,locks,pumps,fits,ticks,notes;
static void pthread_mutex_lock(int *p) {assert(p==&user_lock&&!locks++);}
static void pthread_mutex_unlock(int *p) {assert(p==&user_lock&&locks--==1);}
static queue_t *queue_for(uint32_t tid) {assert(tid==1&&locks==1);return &queue;}
static uint32_t void_thread_id(void) {return 1;}
static void void_input_pump(void) {++pumps;}
static int void_is_main_guest_thread(void) {return main_thread;}
static void s2_fit_tick(void) {++fits;}
static int s2_preview_pending(void) {return work;}
static int void_input_active(void) {assert(!locks);return held;}
static void s2_preview_input_pending(void) {assert(!locks);++notes;}
static void s2_preview_tick(void) {assert(!locks);++ticks;}
static void pump_host_input(void)
""" + pump + r"""
}
int main(void) {
 pump_host_input();assert(pumps==1&&fits==1&&!ticks&&!notes);
 work=1;pump_host_input();assert(ticks==1&&!notes);
 queue.head=1023;queue.count=2;queue.items[1023].msg=0xF;queue.items[0].msg=0x201;
 pump_host_input();assert(ticks==2&&notes==1&&queue.count==2);
 queue.items[0].msg=0x100;pump_host_input();assert(ticks==3&&notes==2);
 queue.items[0].msg=VOID_TOUCH_QUERY_MESSAGE;pump_host_input();assert(ticks==4&&notes==3);
 queue.count=0;held=1;pump_host_input();assert(ticks==5&&notes==4);
 held=0;pump_host_input();assert(ticks==6&&notes==4);
 main_thread=0;pump_host_input();assert(ticks==6&&notes==4&&!locks);
 puts("PASS neighborhood preview message priority: actual pump, wrapped FIFO, held input and owner guard");
 return 0;
}
""", {})
    input_source = (ROOT / "android/host/input.c").read_text(encoding="utf-8")
    function = input_source.split("int void_input_active(void)", 1)[1].split("\n}\n", 1)[0]
    compile_probe("neighborhood-preview-held-input", r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
static uint8_t vk_down[256],mouse_buttons[8];
static int pending_count,input_lock,locks;
static void pthread_mutex_lock(int *p) {assert(p==&input_lock);assert(!locks++);}
static void pthread_mutex_unlock(int *p) {assert(p==&input_lock);assert(locks--==1);}
int void_input_active(void)
""" + function + r"""
}
int main(void) {
 assert(!void_input_active()&&!locks);
 for(int i=0;i<256;++i) {
  vk_down[i]=1;assert(void_input_active()&&vk_down[i]==1&&!locks);vk_down[i]=0;
 }
 for(int i=0;i<8;++i) {
  mouse_buttons[i]=128;assert(void_input_active()&&mouse_buttons[i]==128&&!locks);mouse_buttons[i]=0;
 }
 pending_count=1;assert(void_input_active()&&pending_count==1&&!locks);
 pending_count=0;assert(!void_input_active()&&!locks);
 puts("PASS neighborhood preview input query: all held keys/buttons, pending events, no state consumption");
 return 0;
}
""", {})
