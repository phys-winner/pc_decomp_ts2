"""Run two host threads through the actual input-pump C, with a paused batch."""
import ctypes
from pathlib import Path
import subprocess
import tempfile
import threading
import time

from build_android import CLANG, ROOT
from check_virtual_query import function


def queue_pressure(source):
    import audio_probe
    user = (ROOT / 'android/host/user32.c').read_text(encoding='utf-8')
    state = user[user.index('typedef struct {', user.index('/* ------------------------------------------------------------ messages */')):
                 user.index('static void timers_post_due(void);')]
    prelude = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "input.h"
#define void_log(...) ((void)0)
#define VLOG(...) ((void)0)
#define WM_QUIT 0x12
#define PTHREAD_MUTEX_INITIALIZER 0
typedef int pthread_mutex_t;
static pthread_mutex_t user_lock;
static void pthread_mutex_lock(int *p){assert(!*p);*p=1;}
static void pthread_mutex_unlock(int *p){assert(*p);*p=0;}
static void void_wait_broadcast(void){}
static void s2_touch_pump(void){}
static uint32_t void_tick_ms(void){return 1;}
static uint32_t main_window=1;
static uint32_t void_window_main(void){return main_window;}
typedef struct {uint32_t hwnd,thread;} window_t;
static window_t window={1,7};
static window_t *find_window(uint32_t h){return h==1?&window:NULL;}
static uint32_t dblclk_translate(window_t *w,uint32_t m,uint32_t lp){(void)w;(void)lp;return m;}
uint32_t void_vk_to_dik(uint32_t vk){(void)vk;assert(0);return 0;}
static unsigned ticket;
static uint64_t generation;
static int tool=3;
int s2_controls_drawing_take(unsigned id,int press,uint32_t *point,uint32_t *keys){
    assert(!user_lock);
    if(ticket!=id||tool!=3)return 0;
    *point=(90u<<16)|50;
    if(press)ticket=0;
    return void_input_drawing_edge(50,90,press,&generation,keys);
}
void s2_controls_drawing_drop(unsigned id){if(id==ticket)ticket=0;}
'''
    fifo = source[source.index('static pthread_mutex_t input_lock'):source.index('void void_input_screen_size(')]
    fifo += source[source.index('#define DRAWING_COOKIE'):source.index('int void_input_drawing_barrier(')]
    fifo += ''.join(function(source, sig) for sig in (
        'void void_input_cursor(', 'static void ring_push(', 'static uint32_t mouse_key_state(',
        'static void pend(', 'void void_input_key(', 'void void_input_mouse_button(', 'void void_input_mouse_warp(',
        'static uint64_t input_generation_locked(', 'int void_input_drawing_barrier(',
        'int void_input_drawing_edge(', 'int void_input_point_if_generation('))
    transport = ''.join(function(user, sig) for sig in (
        'static queue_t *queue_for(', 'static int queue_post(', 'int void_post_input_click(',
        'void void_post_message(', 'static int matches(', 'static int queue_first(',
        'static int queue_take(', 'static int queue_read('))
    tests = (ROOT / "tools/fixtures/input_cancel_pressure.h").read_text(encoding="utf-8") + r'''
int main(void){
    queue_t *q=queue_for(7);
    qmsg_t m;
    for(int count=1021;count<=1024;++count){
        q->count=count;q->head=1;
        assert(void_input_point_if_generation(40,70,0,input_generation_locked()));
        void_input_pump();
        assert(q->count==(count==1021?1024:count));
        if(count==1021)for(int i=0;i<3;i++)assert(q->items[(1+count+i)%1024].msg==0x200u+i);
    }
    cancel_pressure(q,0);
#if defined(VOID_PETSTORIES) || defined(VOID_LIFESTORIES)
    for(int scenario=0;scenario<5;scenario++){
        memset(q,0,sizeof *q);q->thread=7;tool=3;
        if(!scenario)q->count=1022;
        if(scenario==1)pend(0x100,0,0);
        ticket=10+scenario;assert(void_input_drawing_barrier(ticket,&generation));void_input_pump();
        if(!scenario){assert(!ticket&&q->count==1022);continue;}
        assert(!queue_read(q,0,0x202,0x202,1,&m));
        if(scenario==1){
            assert(!queue_read(q,0,0x200,0x202,1,&m));
            assert(queue_read(q,0,0,0,1,&m)&&m.msg==0x100);
            tool=5;
        }else{
            assert(!queue_read(q,0,0,0,0,&m));
            assert(queue_read(q,0,0,0,1,&m)&&m.msg==0x200&&m.x==50&&m.y==90);
            if(scenario==2)queue_post(7,1,0x400,0,0,0,0,1);
            if(scenario==2){assert(queue_read(q,0,0,0,1,&m)&&m.msg==0x400);tool=5;}
            if(scenario==3)ticket=0;
            if(scenario==4){
                assert(queue_read(q,0,0,0,1,&m)&&m.msg==0x201&&m.wparam==1);
                tool=5;assert(!ticket);
                for(int i=0;i<1024;++i)queue_post(7,1,0x200,0,0,1,0,0);
                assert(queue_read(q,0,0,0,1,&m)&&m.msg==0x202&&m.wparam==0&&m.x==50);
                continue;
            }
        }
        assert(!queue_read(q,0,0,0,1,&m)&&!ticket&&!q->count);
    }
#endif
    puts("PASS atomic clicks and ordered split Cancel/Up under pressure");
    return 0;
}
'''
    for edition in ('LEGACY', 'PETSTORIES', 'LIFESTORIES'):
        audio_probe.compile_probe('drawing-queue-' + edition, prelude + state + fifo + transport +
                                  function(source, 'void void_input_pump(') + tests,
                                  {'input.h': (ROOT / 'android/host/input.h').read_text(encoding='utf-8')},
                                  compiler_override=audio_probe.CLANG,
                                  extra_flags=('/DVOID_' + edition, '/clang:-Wno-unused-variable',
                                               '/clang:-Wno-unused-function'))


def main():
    source = (ROOT / 'android/host/input.c').read_text(encoding='utf-8')
    queue_pressure(source)
    state = source[source.index('typedef struct { uint32_t msg, wparam, lparam, warp_hwnd; } pending_t;'):
                   source.index('void void_input_screen_size(')]
    code = r'''
typedef unsigned int uint32_t;
typedef unsigned long long size_t;
typedef _Atomic unsigned pthread_mutex_t;
static pthread_mutex_t input_lock,pump_lock;
static _Atomic unsigned paused,release_first,second_blocked,posted_count;
static uint32_t posted[2];
#define VOID_TOUCH_QUERY_MESSAGE 0x7FFF0001u
#define VOID_TOUCH_QUERY_COOKIE 0x53325451u
static void pthread_mutex_lock(pthread_mutex_t *p){
    while(__c11_atomic_exchange(p,1,5))if(p==&pump_lock)__c11_atomic_store(&second_blocked,1,5);
}
static void pthread_mutex_unlock(pthread_mutex_t *p){__c11_atomic_store(p,0,5);}
static void *memcpy(void *d,const void *s,size_t n){char *o=d;const char *i=s;while(n--)*o++=*i++;return d;}
static void s2_touch_pump(void){}
static uint32_t void_window_main(void){return 1;}
static int void_post_input_click(uint32_t h,uint32_t p,uint32_t k,unsigned s){return 0;}
static void void_post_message(uint32_t hwnd,uint32_t msg,uint32_t wp,uint32_t lp){
    if(msg==0x202){__c11_atomic_store(&paused,1,5);while(!__c11_atomic_load(&release_first,5)){} }
    unsigned n=__c11_atomic_load(&posted_count,5);if(n<2)posted[n]=msg;
    __c11_atomic_store(&posted_count,n+1,5);
}
'''
    code += state + ''.join(function(source, name) for name in
                           ('static void pend(', 'int void_input_touch_barrier(', 'void void_input_pump('))
    code += r'''
__declspec(dllexport) void prepare(void){pend(0x202,0,0);}
__declspec(dllexport) void pump(void){void_input_pump();}
__declspec(dllexport) int enqueue(void){return void_input_touch_barrier(7);}
__declspec(dllexport) unsigned status(unsigned which){
    if(which==0)return __c11_atomic_load(&paused,5);
    if(which==1)return __c11_atomic_load(&second_blocked,5);
    return __c11_atomic_load(&posted_count,5);
}
__declspec(dllexport) void release(void){__c11_atomic_store(&release_first,1,5);}
__declspec(dllexport) int check(void){return posted_count==2 && posted[0]==0x202 && posted[1]==VOID_TOUCH_QUERY_MESSAGE;}
'''
    with tempfile.TemporaryDirectory(prefix='sims2-pump-order-') as directory:
        base = Path(directory)
        cfile, obj, library = base / 'check.c', base / 'check.obj', base / 'check.dll'
        cfile.write_text(code)
        subprocess.run([str(CLANG), '--target=x86_64-pc-windows-msvc', '-O2', '-fno-builtin',
                        '-fno-stack-protector', '-mno-stack-arg-probe', '-c', str(cfile), '-o', str(obj)], check=True)
        subprocess.run([str(CLANG.with_name('ld.lld.exe')), '-flavor', 'link', '/dll', '/noentry',
                        '/out:' + str(library), str(obj)], check=True)
        dll = ctypes.CDLL(str(library))
        workers = []
        try:
            def wait_status(index):
                deadline = time.monotonic() + 3
                while not dll.status(index):
                    assert time.monotonic() < deadline, ('C boundary not reached', index)
                    time.sleep(.001)

            dll.prepare()
            workers.append(threading.Thread(target=dll.pump, daemon=True)); workers[-1].start()
            wait_status(0)  # Earlier UP detached, first pump paused before posting it.
            assert dll.enqueue() == 1
            workers.append(threading.Thread(target=dll.pump, daemon=True)); workers[-1].start()
            wait_status(1)  # Later marker pump is actually blocked on the pump mutex.
            assert dll.status(2) == 0
            dll.release()
            for worker in workers:
                worker.join(3)
                assert not worker.is_alive(), 'input pump did not return'
            assert dll.check() == 1
        finally:
            dll.release()
            for worker in workers:
                worker.join(3)
            if all(not worker.is_alive() for worker in workers):
                ctypes.windll.kernel32.FreeLibrary.argtypes = [ctypes.c_void_p]
                ctypes.windll.kernel32.FreeLibrary(dll._handle)
    print('PASS actual input C with two host threads: detached catalog UP posts before a concurrently queued query sentinel')


if __name__ == '__main__':
    main()
