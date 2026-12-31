/* Host-only policy: test real frame history and launcher-option parsing. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef int pthread_mutex_t;
#define PTHREAD_MUTEX_INITIALIZER 0
static int pthread_mutex_lock(int *p){assert(!*p);*p=1;return 0;}
static int pthread_mutex_unlock(int *p){assert(*p);*p=0;return 0;}
static uint64_t fixture_now=1000,fixture_pause;
static uint64_t void_monotonic_ns(void){return fixture_now;}
static uint64_t void_audio_pause_state(void){return fixture_pause;}
/* INSERT PRODUCTION */
int main(void)
{
    uint32_t values[S2_FRAME_TIMES];
    assert(s2_frame_stats_read(values,4)==0);
    for(unsigned i=0;i<4;++i)assert(!values[i]);
    s2_frame_stats_present();fixture_now+=16666000;s2_frame_stats_present();
    assert(s2_frame_stats_read(values,4)==1&&values[3]==16666&&!values[2]);
    fixture_pause=3;assert(s2_frame_stats_read(values,4)==1&&!values[3]);
    s2_frame_stats_present();fixture_pause=4;fixture_now+=1000000000;s2_frame_stats_present();
    assert(s2_frame_stats_read(values,4)==1&&!values[3]);
    for(unsigned i=0;i<320;++i){fixture_now+=20000000;s2_frame_stats_present();}
    assert(s2_frame_stats_read(values,S2_FRAME_TIMES)==321);
    for(unsigned i=0;i<S2_FRAME_TIMES;++i)assert(values[i]==20000);
    char text[300];s2_frame_stats_gpu_set("GPU","API");s2_frame_stats_gpu_get(text);
    assert(!strcmp(text,"GPU\nAPI"));
    const char *keys[]={"PORT_OPTION_FRAME_RATE_LIMIT","S2_FPS_LIMIT","PORT_OPTION_SCREEN_RESOLUTION",
        "S2_RENDER_SCALE","PORT_OPTION_RENDER_MSAA","PORT_OPTION_RENDER_AA","PORT_OPTION_UI_FSR","PORT_OPTION_RENDER_UPSCALER"};
    for(unsigned i=0;i<sizeof keys/sizeof *keys;++i)assert(!_putenv_s(keys[i],""));
    _putenv_s("PORT_CONTROL_UI_SCALE","");assert(s2_policy_ui_scale(160)==160);
    _putenv_s("PORT_CONTROL_UI_SCALE","275");assert(s2_policy_ui_scale(160)==275);
    _putenv_s("PORT_CONTROL_UI_SCALE","300x");assert(s2_policy_ui_scale(160)==160);
    assert(s2_policy_fps_limit()==60&&s2_policy_render_scale()==100&&s2_policy_msaa()==0);
    const char *profile="control-policy-profile.xml";FILE *profile_file=fopen(profile,"wb");assert(profile_file);
    fputs("<cGZPropertySetString><AnyUint32 key=\"s2FrameRateLimit\">45</AnyUint32></cGZPropertySetString>",profile_file);assert(!fclose(profile_file));
    s2_policy_fps_profile(profile);assert(s2_policy_fps_limit()==45);
    _putenv_s(keys[0],"default");assert(s2_policy_fps_limit()==45);_putenv_s(keys[0],"30");assert(s2_policy_fps_limit()==30);
    _putenv_s(keys[1],"120");assert(s2_policy_fps_limit()==120);_putenv_s(keys[1],"");_putenv_s(keys[0],"");
    profile_file=fopen(profile,"wb");assert(profile_file);fputs("<cGZPropertySetString><AnyUint32 key=\"s2FrameRateLimit\">0</AnyUint32></cGZPropertySetString>",profile_file);assert(!fclose(profile_file));
    s2_policy_fps_profile(profile);assert(s2_policy_fps_limit()==0);
    profile_file=fopen(profile,"wb");assert(profile_file);fputs("<cGZPropertySetString><AnyUint32 key=\"s2FrameRateLimit\">60oops</AnyUint32></cGZPropertySetString>",profile_file);assert(!fclose(profile_file));
    s2_policy_fps_profile(profile);assert(s2_policy_fps_limit()==60);
    const char *profiles[]={
        "<cGZPropertySetString><!-- <AnyUint32 key=\"s2FrameRateLimit\">30</AnyUint32> --><AnyUint32 key=\"s2FrameRateLimit\">144</AnyUint32></cGZPropertySetString>",
        "<cGZPropertySetString><!-- <AnyUint32 key=\"s2FrameRateLimit\">30</AnyUint32> --></cGZPropertySetString>",
        "<cGZPropertySetString><nested><AnyUint32 key=\"s2FrameRateLimit\">30</AnyUint32></nested></cGZPropertySetString>",
        "<cGZPropertySetString><AnyUint32 key=\"s2FrameRateLimit\">30</AnyUint32><AnyUint32 key=\"s2FrameRateLimit\">144</AnyUint32></cGZPropertySetString>",
        "<cGZPropertySetString><AnyUint32 key=\"s2FrameRateLimit\">30",
        "<cGZPropertySetString><AnyBoolean key=\"s2FrameRateLimit\">true</AnyBoolean></cGZPropertySetString>",
        "<cGZPropertySetString><AnyUint32 key=\"s2FrameRateLimit\">241</AnyUint32></cGZPropertySetString>"};
    for(unsigned i=0;i<sizeof profiles/sizeof *profiles;++i){
        profile_file=fopen(profile,"wb");assert(profile_file);fputs(profiles[i],profile_file);assert(!fclose(profile_file));
        s2_policy_fps_profile(profile);assert(s2_policy_fps_limit()==(i?60:144));
    }
    assert(!remove(profile));
    s2_policy_fps_profile(profile);assert(s2_policy_fps_limit()==60);

    _putenv_s(keys[0],"120");assert(s2_policy_fps_limit()==120);
    _putenv_s(keys[1],"0");assert(s2_policy_fps_limit()==0);
    _putenv_s(keys[1],"2");assert(s2_policy_fps_limit()==5);
    _putenv_s(keys[1],"240oops");assert(s2_policy_fps_limit()==120);
    _putenv_s(keys[2],"50");assert(s2_policy_render_scale()==50);
    _putenv_s(keys[2],"75");assert(s2_policy_render_scale()==75);
    _putenv_s(keys[3],"150");assert(s2_policy_render_scale()==150);
    _putenv_s(keys[3],"999999999999999999999");assert(s2_policy_render_scale()==75);
    _putenv_s(keys[4],"2");assert(s2_policy_msaa()==2);
    _putenv_s(keys[4],"4");assert(s2_policy_msaa()==4);
    _putenv_s(keys[4],"3");assert(s2_policy_msaa()==0);
    _putenv_s(keys[5],"1");_putenv_s(keys[6],"1");assert(s2_policy_aa()&&s2_policy_ui_filter()==1);
    /* the interface filter: an explicit choice stays, a profile that never chose (or a broken value) gets SGSR 1 */
    _putenv_s(keys[6],"0");assert(s2_policy_ui_filter()==0);
    _putenv_s(keys[6],"2");assert(s2_policy_ui_filter()==2);
    _putenv_s(keys[6],"3");assert(s2_policy_ui_filter()==2);
    _putenv_s(keys[6],"on");assert(s2_policy_ui_filter()==2);
    _putenv_s(keys[6],"");assert(s2_policy_ui_filter()==2);
    _putenv_s(keys[7],"3");assert(s2_policy_upscaler()==1);
    _putenv_s(keys[7],"2");assert(s2_policy_upscaler()==0);
    puts("PASS shared frame ring: 304 intervals, wrap, pause epoch, resume baseline, GPU strings; global render/FPS/MSAA policy and malformed input");
    return 0;
}
