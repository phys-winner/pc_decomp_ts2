/* Isolated LS bootstrap; no Legacy/CS/PS guest-address overrides. */
#ifdef VOID_LIFESTORIES
#define _GNU_SOURCE
#include "host.h"
#include "settings_policy.h"
#include "settings_commit.h"
#include "stories_lifetime.h"
#include "graphics_preset.h"
#include "cheat_registry.h"
#include "lifestories_bootstrap.h"
#include <sys/stat.h>
#include <unistd.h>
extern const char *void_command_line;
void void_files_std_init(void);
void s2r_lib_set_folder(const char *folder);
static int exiting;
__attribute__((weak)) void void_android_screen_size(int *w,int *h) { *w=0; *h=0; }
__attribute__((weak)) void void_android_game_exited(int code) { (void)code; }
__attribute__((weak)) void *void_android_window_acquire(uint32_t *serial) { *serial=0; return NULL; }
void void_process_exit(uint32_t code,int detach)
{
    if(!exiting && detach) { exiting=1; void_modules_detach_all(1); s2_lifetime_end(); }
    if(!void_files_flush_on_exit() && detach && !code) code=74;
    void_registry_flush(); void_heaptrack_dump();
    void_log("[lifestories] process exit %u",code); void_log_flush();
    void_android_game_exited((int)code); _exit((int)code);
}
static void registry_seed(uint32_t language)
{
    const char *key="HKLM\\Software\\Electronic Arts\\The Sims Life Stories";
    const char *app="HKLM\\Software\\Microsoft\\Windows\\CurrentVersion\\App Paths\\SimsLS.exe";
    void_reg_set_string(app,"",s2_game_image_path());
    void_reg_set_string(app,"Path",s2_game_root());
    void_reg_set_string(app,"Game Registry",key+5);
    void_reg_set_dword(app,"Installed",1);
    void_reg_set_string(key,"Install Dir",s2_game_root());
    void_reg_set_string(key,"DisplayName","The Sims Life Stories");
    void_reg_set_dword("HKLM\\Software\\Electronic Arts\\The Sims Life Stories\\1.0","Language",language);
}
int void_game_main(const char *game,const char *data,const char *images,int selftest)
{
    (void)selftest;
    void_install_fault_handlers(); mkdir(data,0775);
    struct lifestories_paths session; int main_session=lifestories_bootstrap_paths(&session);
    if(main_session<0) return 64;
    char path[1200]; snprintf(path,sizeof path,"%s/sims2.log",data);
    void_log_open(main_session?session.log:path);
    s2_setting_apply_runtime();
    if(main_session) void_log("[lifestories] %s runtime=%s archive=%s",S2_STORIES_BOOTSTRAP_V1,
        session.runtime,getenv("PORT_MOUNT_GAME")?"stored-zip":"folder");
    void_log("[lifestories] isolated LS bootstrap: game=%s profile=%s images=%s",game,data,images);
    if(!void_guest_reserve()) return 65;
    extern void s2_stories_display_init(const char *profile);
    s2_stories_display_init(data);
    snprintf(path,sizeof path,"%s/Documents/Electronic Arts/%s/Config/userProps.xml",data,s2_profile_game_name());
    s2_policy_fps_profile(path);
    s2_graphics_preset_init(path);
    snprintf(path,sizeof path,"%s/Documents/Electronic Arts/%s/Config/userStartup.cheat",data,s2_profile_game_name());
    s2_cheat_testing_sample(path);
    void_threads_init(); void_dispatch_init();
    if(!void_files_init(game,data)) return 66;
    void_files_std_init(); void_registry_init(data); registry_seed(s2_language_init(data));
    if(main_session) {
        snprintf(path,sizeof path,"%s/lifestories",session.runtime); void_files_overlay(path);
    }
    snprintf(path,sizeof path,"%s/shaders",main_session?session.runtime:images); s2r_lib_set_folder(path);
    if(!void_modules_init(images)) return 67;
    s2_lifetime_hooks_init();
    extern void s2_controls_init(void); s2_controls_init();
    extern void s2_material_flush_init(void); s2_material_flush_init();
    extern void s2_scene_start_init(void); s2_scene_start_init();
    extern void s2_tool_release_init(void); s2_tool_release_init();
    extern void void_input_script_start(void); void_input_script_start();
    void_machine_enter();
    uint32_t base=void_module_exe_base();
    uint32_t entry=base+MEM32(base+MEM32(base+0x3C)+0x28);
    if(base!=0x00400000u || entry!=0x00C225AAu) void_fatal("LS entry mismatch: %08X/%08X",base,entry);
    void_log("[lifestories] entering original CRT at %08X",entry);
    int code=(int)void_call_guest(entry,0,NULL,1);
    void_machine_leave(); void_log("[lifestories] CRT returned %d",code); void_log_flush(); return code;
}
#ifndef VOID_ANDROID_APP
int main(int argc,char **argv)
{
    const char *game="/sdcard/Sims2/lifestories", *data="/sdcard/Sims2/lifestories-userdata-qa-firstboot", *images=".";
    for(int i=1;i<argc;++i) {
        if(!strcmp(argv[i],"--game") && i+1<argc) game=argv[++i];
        else if(!strcmp(argv[i],"--data") && i+1<argc) data=argv[++i];
        else if(!strcmp(argv[i],"--images") && i+1<argc) images=argv[++i];
        else return 64;
    }
    setenv("PORT_DISTRIBUTION","lifestories",1);
    static char command[512]; snprintf(command,sizeof command,"\"%s\" -w",s2_game_image_path()); void_command_line=command;
    int code=void_game_main(game,data,images,0); void_process_exit((uint32_t)code,0); return code;
}
#endif
#endif
