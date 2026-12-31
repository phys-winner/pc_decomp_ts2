"""Actual Stories scale policy plus checked user32 resize queue, without a renderer."""
from pathlib import Path
import audio_probe,check_touch
root=Path(__file__).resolve().parents[1]
policy=(root/'android/host/stories_scale.c').read_text(encoding='utf-8')
policy='\n'.join(line for line in policy.splitlines() if not line.startswith('#include "') and line!='#include <stdatomic.h>')
user=(root/'android/host/user32.c').read_text(encoding='utf-8')
resize=check_touch.method(user,'int s2_ui_scale_resize(')+'\n'+check_touch.method(user,'void s2_ui_scale_requested(')
fixture=r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#define WM_SIZE 5
/* QUEUE TYPES */
typedef struct {uint32_t hwnd,thread;int w,h;} window_t;
static queue_t queue;
static window_t window={1,7,1280,720};static int present=1,input_w=1280,input_h=720,physical_w=2424,physical_h=1080;
static uint32_t main_window=1,ui_scale_resize_size;static int user_lock,notifications,commits;
static void pthread_mutex_lock(int *p){assert(!*p);*p=1;}
static void pthread_mutex_unlock(int *p){assert(*p);*p=0;}
static queue_t *queue_for(uint32_t thread){assert(user_lock&&thread==7);return &queue;}
static window_t *find_window(uint32_t hwnd){assert(hwnd==main_window);return present?&window:0;}
static void void_input_set_screen_size(int w,int h){input_w=w;input_h=h;}
static void void_wait_broadcast(void){assert(!user_lock);++notifications;}
static uint32_t void_tick_ms(void){return 123;}
static void void_log(const char *format,...){(void)format;}
static void s2_physical_size(int *w,int *h){*w=physical_w;*h=physical_h;}
static void s2_policy_committed(const char *key,int value){assert(!strcmp(key,"s2UIScale")&&value>=100&&value<=300);++commits;}
void s2_stories_scale_resolution(int *,int *);
static void s2_game_resolution(int *w,int *h){s2_stories_scale_resolution(w,h);}
/* PRODUCTION */
int main(void){
 for(unsigned ed=0;ed<2;++ed){
  _putenv_s("PORT_DISTRIBUTION",ed?"lifestories":"petstories");_putenv_s("S2_UI_SCALE","");
  int displays[][2]={{640,360},{1280,720},{2424,1080},{4096,2160}};
  for(unsigned d=0;d<4;++d){physical_w=displays[d][0];physical_h=displays[d][1];int old_w=100000,old_h=100000;
   for(int scale=100;scale<=300;scale+=10){s2_stories_scale_start(scale);int w,h;s2_stories_scale_resolution(&w,&h);
    assert(w>=1024&&h>=600&&!(w&1)&&!(h&1)&&w<=old_w&&h<=old_h);
    assert(fabs((double)w*physical_h/physical_w-h)<3);old_w=w;old_h=h;
   }
  }
  physical_w=2424;physical_h=1080;s2_stories_scale_start(300);queue=(queue_t){0};
  assert(s2_stories_scale_apply(100)&&s2_stories_scale_value()==100&&window.w==2424&&window.h==1080&&queue.count==1);
  assert(s2_stories_scale_apply(200)&&queue.count==1&&window.w<2424&&window.w==input_w&&window.h==input_h);
  assert(queue.items[queue.head].lparam==((uint32_t)window.h<<16|(uint32_t)window.w));
  queue=(queue_t){.count=1024};int w=window.w,h=window.h,before=commits;
  assert(!s2_stories_scale_apply(100)&&s2_stories_scale_value()==200&&window.w==w&&window.h==h&&input_w==w&&input_h==h&&commits==before);
  // Empty physical slots can still be owed to accepted button releases.
  queue=(queue_t){.count=1022,.release_slots=2};before=commits;
  assert(!s2_stories_scale_apply(100)&&s2_stories_scale_value()==200&&queue.count==1022&&queue.release_slots==2);
  assert(window.w==w&&window.h==h&&input_w==w&&input_h==h&&commits==before);
  queue=(queue_t){.count=1021,.release_slots=2};
  assert(s2_stories_scale_apply(100)&&queue.count==1022&&queue.release_slots==2);
  assert(s2_stories_scale_apply(200)&&queue.count==1022&&queue.release_slots==2);
  queue=(queue_t){0};present=0;assert(!s2_stories_scale_apply(150)&&s2_stories_scale_value()==200);present=1;
  _putenv_s("S2_UI_SCALE","250");assert(s2_stories_scale_value()==250&&!s2_stories_scale_apply(100));_putenv_s("S2_UI_SCALE","");
  assert(!s2_stories_scale_apply(99)&&!s2_stories_scale_apply(301));
  puts("PASS actual Stories live scale: minimum/even/aspect geometry, global request vs QA, coalesced original WM_SIZE, pointer/window agreement and full-queue/no-window rollback");
 }
 _putenv_s("PORT_DISTRIBUTION","legacy");assert(!s2_stories_scale_apply(150));return 0;
}
'''
edition=(root/'android/host/edition_binding.h').as_posix()
# Include the actual queue layout, including reserved release slots.
queue_types=user[user.index('typedef struct {\n    uint32_t hwnd, msg, wparam'):
                 user.index('static queue_t queues[32];')]
source=fixture.replace('/* QUEUE TYPES */',queue_types).replace('/* PRODUCTION */',f'#include "{edition}"\n'+policy+'\n'+resize)
audio_probe.ROOT=root/'build/gen114/parityport/out/host-fixtures'
audio_probe.compile_probe('story-scale',source,{},compiler_override=audio_probe.CLANG,
    extra_flags=['/clang:--target=x86_64-pc-windows-msvc','/clang:-Wno-unused-function'])
