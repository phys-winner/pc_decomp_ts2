/* One presented-frame history for every Activity/engine. No guest bindings. */
#include "host.h"
#include "frame_stats.h"
static pthread_mutex_t frames_lock=PTHREAD_MUTEX_INITIALIZER;
static uint64_t intervals,pause_epoch,last_present;
static uint32_t times_us[S2_FRAME_TIMES];
static unsigned valid;
static char gpu[300];
void s2_frame_stats_present(void)
{
    pthread_mutex_lock(&frames_lock);
    uint64_t pause=void_audio_pause_state();
    if(pause_epoch!=pause){pause_epoch=pause;last_present=0;valid=0;}
    if(!(pause&1u)){
        uint64_t now=void_monotonic_ns();
        if(last_present){
            uint64_t us=(now-last_present)/1000u;
            times_us[intervals++%S2_FRAME_TIMES]=us>INT32_MAX?INT32_MAX:(uint32_t)us;
            if(valid<S2_FRAME_TIMES)++valid;
        }
        last_present=now;
    }
    pthread_mutex_unlock(&frames_lock);
}
uint64_t s2_frame_stats_read(uint32_t *values,unsigned count)
{
    if(count>S2_FRAME_TIMES)count=S2_FRAME_TIMES;
    pthread_mutex_lock(&frames_lock);
    uint64_t end=intervals;
    unsigned available=pause_epoch==void_audio_pause_state()?valid:0;
    for(unsigned i=0;i<count;++i){
        unsigned back=count-i;
        values[i]=back<=available?times_us[(end-back)%S2_FRAME_TIMES]:0;
    }
    pthread_mutex_unlock(&frames_lock);return end;
}
void s2_frame_stats_gpu_set(const char *renderer,const char *version)
{
    pthread_mutex_lock(&frames_lock);
    snprintf(gpu,sizeof gpu,"%s\n%s",renderer?renderer:"",version?version:"");
    for(char *p=gpu;*p;++p)if((unsigned char)*p>=0x80)*p='?';
    pthread_mutex_unlock(&frames_lock);
}
void s2_frame_stats_gpu_get(char text[300])
{pthread_mutex_lock(&frames_lock);memcpy(text,gpu,sizeof gpu);pthread_mutex_unlock(&frames_lock);}
