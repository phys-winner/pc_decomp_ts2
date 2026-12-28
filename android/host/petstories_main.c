/* PS-only console/bootstrap. Never included by the default engine build. */
#ifdef VOID_PETSTORIES
#define _GNU_SOURCE
#include "host.h"
#include "settings_policy.h"
#include "settings_commit.h"
#include "stories_lifetime.h"
#include "graphics_preset.h"
#include "cheat_registry.h"
#include "petstories_bootstrap.h"
#include <sys/stat.h>
#include <unistd.h>

extern const char *void_command_line;
void void_files_std_init(void);
void s2r_lib_set_folder(const char *folder);
static int exiting;
static uint32_t fixture_entry;
/* Explicit QA diagnostics only; never read game data as environment settings. */
static void diagnostics_init(const char *data)
{
    char path[1200],key[64],value[256];
    snprintf(path,sizeof path,"%s/ps-debug.env",data);
    FILE *file=fopen(path,"r");
    if(!file) return;
    while(fscanf(file,"%63s %255s",key,value)==2) {
        int hex=!strcmp(key,"VOID_TRACE_CALLS") || !strcmp(key,"PS_SNAPSHOT_ENTRY");
        int decimal=!strcmp(key,"PS_SNAPSHOT_NTH") || !strcmp(key,"PS_SNAPSHOT_EXIT") || !strcmp(key,"PS_TRACE_STACK");
        const char *allowed=hex?"0123456789abcdefABCDEF,":"0123456789";
        if((hex || decimal) && strspn(value,allowed)==strlen(value)) {
            setenv(key,value,1);
            void_log("[petstories] QA diagnostic %s=%s",key,value);
        }
    }
    fclose(file);
}
void petstories_fixture_run(uint32_t entry);
void petstories_cpuid_audit(void);
__attribute__((weak)) void void_android_screen_size(int *w, int *h) { *w = 0; *h = 0; }
__attribute__((weak)) void void_android_game_exited(int code) { (void)code; }
__attribute__((weak)) void *void_android_window_acquire(uint32_t *serial) { *serial = 0; return NULL; }
void void_process_exit(uint32_t code, int detach)
{
    if (!exiting && detach) { exiting = 1; void_modules_detach_all(1); s2_lifetime_end(); }
    if (!void_files_flush_on_exit() && detach && !code) code = 74;
    void_registry_flush(); void_heaptrack_dump();
    void_log("[petstories] process exit %u", code); void_log_flush();
    void_android_game_exited((int)code); _exit((int)code);
}
static void registry_seed(uint32_t language)
{
    const char *key = "HKLM\\Software\\Electronic Arts\\The Sims Pet Stories";
    const char *app = "HKLM\\Software\\Microsoft\\Windows\\CurrentVersion\\App Paths\\SimsPS.exe";
    void_reg_set_string(app, "", s2_game_image_path());
    void_reg_set_string(app, "Path", s2_game_root());
    void_reg_set_string(app, "Game Registry", key + 5);
    void_reg_set_dword(app, "Installed", 1);
    void_reg_set_string(key, "Install Dir", s2_game_root());
    void_reg_set_string(key, "DisplayName", "The Sims Pet Stories");
    void_reg_set_dword("HKLM\\Software\\Electronic Arts\\The Sims Pet Stories\\1.0", "Language", language);
}
int void_game_main(const char *game, const char *data, const char *images, int selftest)
{
    (void)selftest;
    void_install_fault_handlers();
    struct petstories_paths session; int main_session=petstories_bootstrap_paths(&session);
    if(main_session<0) return 64;
    mkdir(data, 0775);
    char path[1200]; snprintf(path,sizeof path,"%s/ps-trace-calls",data);
    if(!access(path,F_OK)) { setenv("VOID_TRACE_CALLS","00E004F8",0); setenv("PS_TRACE_STACK","1",0); }
    snprintf(path, sizeof path, "%s/sims2.log", data); void_log_open(main_session?session.log:path);
    s2_setting_apply_runtime();
    const char *archive=getenv("PORT_MOUNT_GAME");
    if(main_session) void_log("[petstories] %s runtime=%s archive=%s",S2_STORIES_BOOTSTRAP_V1,
        session.runtime,archive && *archive?"stored-zip":"folder");
    void_log("[petstories] PS-only bootstrap: game=%s profile=%s images=%s", game, data, images);
    diagnostics_init(data);
    if (!void_guest_reserve()) return 65;
    extern void s2_stories_display_init(const char *profile);
    s2_stories_display_init(data);
    snprintf(path,sizeof path,"%s/Documents/Electronic Arts/%s/Config/userProps.xml",data,s2_profile_game_name());
    s2_policy_fps_profile(path);
    s2_graphics_preset_init(path);
    snprintf(path,sizeof path,"%s/Documents/Electronic Arts/%s/Config/userStartup.cheat",data,s2_profile_game_name());
    s2_cheat_testing_sample(path);
    void_threads_init(); void_dispatch_init();
    if (!void_files_init(game, data)) return 66;
    void_files_std_init(); void_registry_init(data); registry_seed(s2_language_init(data));
    if (main_session) {
        snprintf(path, sizeof path, "%s/petstories", session.runtime); void_files_overlay(path);
    }
    snprintf(path, sizeof path, "%s/shaders", main_session?session.runtime:images); s2r_lib_set_folder(path);
    if (!void_modules_init(images)) return 67;
    s2_lifetime_hooks_init();
    extern void s2_controls_init(void); s2_controls_init();
    extern void s2_material_flush_init(void); s2_material_flush_init();
    extern void s2_scene_start_init(void); s2_scene_start_init();
    extern void s2_tool_release_init(void); s2_tool_release_init();
    extern void void_input_script_start(void); void_input_script_start();
    void_machine_enter();
    if (fixture_entry==0xFFFFFFFFu) petstories_cpuid_audit();
    if (fixture_entry) petstories_fixture_run(fixture_entry);
    uint32_t base = void_module_exe_base();
    uint32_t entry = base + MEM32(base + MEM32(base + 0x3C) + 0x28);
    if (base != 0x00400000u || entry != 0x00C8E46Au) void_fatal("PS entry mismatch: %08X/%08X", base, entry);
    void_log("[petstories] entering original CRT at %08X", entry);
    int code = (int)void_call_guest(entry, 0, NULL, 1);
    void_log("[petstories] original CRT returned %d", code);
    void_machine_leave(); void_log_flush(); return code;
}
#ifndef VOID_ANDROID_APP
int main(int argc, char **argv)
{
    const char *game = "/sdcard/Sims2/petstories", *data = "/sdcard/Sims2/petstories-userdata-qa-firstboot", *images = ".";
    for (int i = 1; i < argc; ++i) {
        if (!strcmp(argv[i], "--game") && i + 1 < argc) game = argv[++i];
        else if (!strcmp(argv[i], "--data") && i + 1 < argc) data = argv[++i];
        else if (!strcmp(argv[i], "--images") && i + 1 < argc) images = argv[++i];
        else if (!strcmp(argv[i], "--edition") && i + 1 < argc) { if (strcmp(argv[++i], "petstories")) return 64; }
        else if (!strcmp(argv[i], "--fixture") && i + 1 < argc) {
            fixture_entry = (uint32_t)strtoul(argv[++i], NULL, 16);
            if (fixture_entry != 0x0140D000u && fixture_entry != 0x0140D440u && fixture_entry != 0x01CE64F4u && fixture_entry != 0x0199D000u && fixture_entry != 0x0199F518u && fixture_entry != 0x01CD2452u) return 64;
        }
        else if (!strcmp(argv[i], "--cpuid-audit")) fixture_entry=0xFFFFFFFFu;
        else if (!strcmp(argv[i], "-v")) void_verbose = 1;
        else return 64;
    }
    setenv("PORT_DISTRIBUTION", "petstories", 1);
    static char command[512]; snprintf(command, sizeof command, "\"%s\" -w", s2_game_image_path()); void_command_line = command;
    int code = void_game_main(game, data, images, 0); void_process_exit((uint32_t)code, 0); return code;
}
#endif
#endif
