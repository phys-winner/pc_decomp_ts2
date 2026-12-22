/* Host policy shared by all editions; guest-specific Extender flags stay separate. */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "host.h"
#include "settings_commit.h"
#ifdef __ANDROID__
#include <sched.h>
#endif
void s2_setting_apply_runtime(void)
{
    int logging=s2_setting_read("verboseLogging",-1);
    if(logging>=0)void_verbose=logging;
    int single=s2_setting_read("singleCore",0);
    if(!single)return;
#ifdef __ANDROID__
    cpu_set_t allowed;
    if(!sched_getaffinity(0,sizeof allowed,&allowed)){
        for(int cpu=0;cpu<CPU_SETSIZE;++cpu){
            if(!CPU_ISSET(cpu,&allowed))continue;
            CPU_ZERO(&allowed);CPU_SET(cpu,&allowed);
            int ok=!sched_setaffinity(0,sizeof allowed,&allowed);
            void_log("[settings] shared single-core CPU=%d applied=%d",cpu,ok);return;
        }
    }
    void_log("[settings] shared single-core unavailable for current CPU mask");
#endif
}
