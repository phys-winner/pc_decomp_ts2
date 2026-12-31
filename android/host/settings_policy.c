/* Host render policy is independent of every guest property/vtable ABI. */
#include "host.h"
#include "settings_policy.h"
#include "settings_xml.h"
#include <errno.h>
#ifdef __ANDROID__
#include <stdatomic.h>
#endif
#include <limits.h>
#include <stdio.h>
#ifdef __ANDROID__
#include <sys/system_properties.h>
#endif
static int profile_fps_limit=60;
static pthread_mutex_t policy_lock=PTHREAD_MUTEX_INITIALIZER;
static int committed_fps=-1,committed_render=-1,committed_msaa=-1,committed_ui=-1,committed_minimal=-1;
static int committed(int *field){pthread_mutex_lock(&policy_lock);int value=*field;pthread_mutex_unlock(&policy_lock);return value;}
void s2_policy_committed(const char *key,int value)
{
    pthread_mutex_lock(&policy_lock);
    if(!strcmp(key,"s2FrameRateLimit"))committed_fps=value;
    else if(!strcmp(key,"s2RenderScale"))committed_render=value;
    else if(!strcmp(key,"s2RenderMSAA"))committed_msaa=value;
    else if(!strcmp(key,"s2UIScale"))committed_ui=value;
    else if(!strcmp(key,"s2MinimalGraphics"))committed_minimal=value;
    pthread_mutex_unlock(&policy_lock);
}
const char *s2_policy_xml_property(const char *text,const char *name)
{
    char needle[96];snprintf(needle,sizeof needle,"key=\"%s\"",name);
    const char *at=text?strstr(text,needle):0;at=at?strchr(at,'>'):0;
    return at?at+1:0;
}
void s2_policy_fps_profile(const char *path)
{
    profile_fps_limit=60;
    char *text=path?s2_xml_read(path,0):0;if(!text)return;
    int number;
    if(s2_xml_uint(text,"s2FrameRateLimit",&number)&&number<=240)profile_fps_limit=number;
    free(text);
}
static int integer(const char *key,int fallback,int low,int high)
{
    const char *text=getenv(key);if(!text||!*text)return fallback;
    char *end;errno=0;long value=strtol(text,&end,10);
    return errno||*end||value<low||value>high?fallback:(int)value;
}
int s2_policy_ui_scale(int fallback)
{ int value=committed(&committed_ui);return value>=0?value:integer("PORT_CONTROL_UI_SCALE",fallback,100,300); }
int s2_policy_minimal(int fallback)
{ int value=committed(&committed_minimal);return value>=0?value:integer("PORT_OPTION_MINIMAL_GRAPHICS",fallback,0,1); }
int s2_policy_requested(const char *key,int fallback)
{
    if(!strcmp(key,"s2FrameRateLimit")){int value=committed(&committed_fps);return value>=0?value:integer("PORT_OPTION_FRAME_RATE_LIMIT",profile_fps_limit,0,240);}
    if(!strcmp(key,"s2RenderScale")){int value=committed(&committed_render);return value>=0?value:integer("PORT_OPTION_SCREEN_RESOLUTION",fallback,25,200);}
    return fallback;
}
int s2_policy_fps_limit(void)
{
    int value=s2_policy_requested("s2FrameRateLimit",profile_fps_limit);
    value=integer("S2_FPS_LIMIT",value,0,240);
    return value==0?0:value<5?5:value;
}
/* In a QA profile debug.s2.ui_test=50,2 permits matched pictures of a paused screen
 * at 50% scene resolution with SGSR. Clearing the property restores the launcher's values. */
#ifdef __ANDROID__
static _Atomic int test_scale, test_filter = -1;
void s2_policy_test_update(void)
{
    char v[PROP_VALUE_MAX] = "";
    int scale, filter;
    __system_property_get("debug.s2.ui_test", v);
    if (sscanf(v, "%d,%d", &scale, &filter) != 2 || scale < 25 || scale > 200 || filter < 0 || filter > 2) {
        scale = 0; filter = -1;
    }
    if (scale == test_scale && filter == test_filter) return;
    test_scale = scale; test_filter = filter;
    void_log("[settings] QA render scale %d%%, interface filter %d", scale, filter);
}
int s2_policy_test_scale(int configured) { int n = test_scale; return n ? n : configured; }
int s2_policy_test_filter(int configured) { int n = test_filter; return n < 0 ? configured : n; }
#else
void s2_policy_test_update(void) {}
int s2_policy_test_scale(int configured) { return configured; }
int s2_policy_test_filter(int configured) { return configured; }
#endif
int s2_policy_render_scale(void)
{
    int value=s2_policy_requested("s2RenderScale",100);
    return s2_policy_test_scale(integer("S2_RENDER_SCALE",value,25,200));
}
int s2_policy_msaa(void)
{
    int v=committed(&committed_msaa);if(v<0)v=integer("PORT_OPTION_RENDER_MSAA",0,0,4);return v==2||v==4?v:0;
}
int s2_policy_aa(void) { return integer("PORT_OPTION_RENDER_AA",0,0,1); }
/* The interface's image filter: 0 off, 1 FSR 1, 2 SGSR 1. A profile that never chose has no value. */
int s2_policy_ui_filter(void) { return integer("PORT_OPTION_UI_FSR",2,0,2); }
/* Development: debug.s2.options="render_msaa=4;render_upscaler=1;..." stands in for the launcher's
 * choices of this run (PORT_OPTION_<KEY>), for A/B runs started with adb on a phone without root. */
void s2_policy_option_overrides(void)
{
#ifdef __ANDROID__
    char value[92]="",*state=0;
    __system_property_get("debug.s2.options",value);
    for(char *item=strtok_r(value,";,",&state);item;item=strtok_r(0,";,",&state)) {
        char *eq=strchr(item,'=');
        if(!eq||eq==item||eq-item>40)continue;
        char name[64]="PORT_OPTION_";
        size_t n=strlen(name);
        for(const char *c=item;c<eq&&n+1<sizeof name;++c)name[n++]=(char)(*c>='a'&&*c<='z'?*c-32:*c);
        name[n]=0;
        setenv(name,eq+1,1);
        void_log("[settings] debug.s2.options: %s=%s",name,eq+1);
    }
#endif
}
int s2_policy_upscaler(void)
{ int v=integer("PORT_OPTION_RENDER_UPSCALER",0,0,3);return v==1||v==3?1:0; }
