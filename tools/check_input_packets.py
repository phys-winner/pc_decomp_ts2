"""Execute the actual atomic point producer, including stamp/capacity refusal."""
from pathlib import Path
from audio_probe import compile_probe
from check_virtual_query import function
root=Path(__file__).resolve().parents[1]
source=(root/'android/host/input.c').read_text(encoding='utf-8')
actual='\n'.join(function(source,name) for name in ('static uint64_t input_generation_locked(',
    'uint64_t void_input_generation(', 'int void_input_point_if_generation('))
prelude=r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
static int input_lock,pending_count,screen_w=1280,screen_h=720,cursor_x=400,cursor_y=300,mouse_dz;
static unsigned sequence,mouse_ring,ring_count;
static uint8_t mouse_buttons[8],mouse_latched[8],vk_down[256];
static struct {unsigned message,key,point;} messages[512];
static int pthread_mutex_lock(int *lock){assert(!*lock);*lock=1;return 0;}
static int pthread_mutex_unlock(int *lock){assert(*lock);*lock=0;return 0;}
static int pending_limit(void){return 512;}
static uint32_t mouse_key_state(void){return mouse_buttons[0]?1:0;}
static void pend(uint32_t message,uint32_t key,uint32_t point){assert(input_lock&&pending_count<512);messages[pending_count].message=message;messages[pending_count].key=key;messages[pending_count++].point=point;}
static void ring_push(unsigned *ring,unsigned offset,uint32_t data){assert(input_lock&&ring==&mouse_ring&&(offset==8||offset==12));(void)data;sequence++;ring_count++;}
'''
check=r'''
int main(void){
 uint64_t stamp=void_input_generation();assert(!input_lock);
 assert(void_input_point_if_generation(200,100,0,stamp));
 assert(pending_count==3&&ring_count==2&&cursor_x==200&&cursor_y==100&&mouse_latched[0]==0x80&&!mouse_buttons[0]&&!vk_down[1]);
 assert(messages[0].message==0x200&&messages[1].message==0x201&&messages[2].message==0x202);
 assert(messages[1].key==1&&!messages[2].key);
 for(unsigned i=0;i<3;i++)assert(messages[i].point==((100u<<16)|200u));
 assert(!void_input_point_if_generation(200,100,0,stamp)&&pending_count==3);
 pending_count=0;stamp=void_input_generation();sequence++;assert(!void_input_point_if_generation(201,101,0,stamp)&&!pending_count);
 stamp=void_input_generation();cursor_x++;assert(!void_input_point_if_generation(201,101,0,stamp)&&!pending_count);
 stamp=void_input_generation();assert(void_input_point_if_generation(800,500,-2,stamp));
 assert(pending_count==2&&messages[1].message==0x20A&&mouse_dz==-240&&ring_count==3);
 assert((int16_t)(messages[1].key>>16)==-240);
 pending_count=510;stamp=void_input_generation();assert(!void_input_point_if_generation(20,20,0,stamp)&&cursor_x==800&&pending_count==510);
 pending_count=0;mouse_buttons[2]=0x80;assert(!void_input_point_if_generation(20,20,0,stamp)&&!pending_count);mouse_buttons[2]=0;
 assert(!void_input_point_if_generation(-1,20,0,stamp));assert(!void_input_point_if_generation(1280,20,0,stamp));assert(!void_input_point_if_generation(20,20,9,stamp));
 puts("PASS actual atomic original point: one balanced click/wheel, Win32+DI state, producer stamp, physical move/sequence, held-button, bounds and full-queue refusal");return 0;
}
'''
compile_probe('input-packets',prelude+actual+check,{})
