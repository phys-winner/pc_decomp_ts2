/* Host render policy is independent of every guest property/vtable ABI. */
#include "host.h"
#include "settings_policy.h"
#include "settings_xml.h"
#include <errno.h>
#include <limits.h>
#include <stdio.h>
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
int s2_policy_render_scale(void)
{
    int value=s2_policy_requested("s2RenderScale",100);
    return integer("S2_RENDER_SCALE",value,25,200);
}
int s2_policy_msaa(void)
{
    int v=committed(&committed_msaa);if(v<0)v=integer("PORT_OPTION_RENDER_MSAA",0,0,4);return v==2||v==4?v:0;
}
int s2_policy_aa(void) { return integer("PORT_OPTION_RENDER_AA",0,0,1); }
int s2_policy_ui_fsr(void) { return integer("PORT_OPTION_UI_FSR",0,0,1); }
int s2_policy_upscaler(void)
{ int v=integer("PORT_OPTION_RENDER_UPSCALER",0,0,3);return v==1||v==3?1:0; }
