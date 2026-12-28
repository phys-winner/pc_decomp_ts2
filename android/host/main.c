/* Command-line entry for adb-shell bring-up on the device:
 *   sims2-arm64 --game DIR --data DIR --images DIR [--args "-w ..."] [--selftest] [-v]
 * The APK uses the same initialization through void_game_main. */
#define _GNU_SOURCE
#include "readcache.h"
#include "host.h"
#include "settings_commit.h"
#include "sims2_packs.h"
#include "dircache.h"
#include "input.h"
#include "iostat.h"
#include "sims2_settings.h"
#include "sims2_extender.h"
#include <dirent.h>
#include <errno.h>
#include <sys/stat.h>
#include <unistd.h>

void void_files_std_init(void);
int s2_cs_overlay_prepare(const char *images, const char *game);
/* The activity's display size (android_main.c); the shell build has none. */
__attribute__((weak)) void void_android_screen_size(int *w, int *h) { *w = 0; *h = 0; }
extern const char *void_command_line;
static int exiting;
__attribute__((weak)) void void_android_game_exited(int code) { (void)code; }
#ifdef VOID_HAS_CASTAWAY
void void_castaway_lifetime_end(void);
#endif

void void_process_exit(uint32_t code, int run_detach)
{
    if (!exiting && run_detach) {
        exiting = 1;
        void_modules_detach_all(1);
#ifdef VOID_HAS_CASTAWAY
        void_castaway_lifetime_end();
#endif
    }
    if (!void_files_flush_on_exit() && run_detach && !code) code = 74;
    void_registry_flush();
    void_heaptrack_dump();
    void_android_game_exited((int)code);
    void_log("[void] process exit %u", code);
    void_log_flush();
    _exit((int)code);
}

static int self_test(void)
{
    int failures = 0;
    uint32_t h = void_module_load("ijl15.dll");
    if (!h) { void_log("[selftest] ijl15.dll: attach FAILED"); ++failures; }
    else {
        uint32_t init = void_module_proc(h, void_gstrdup("ijlInit"));
        void_log("[selftest] ijl15.dll attached at %08X, ijlInit %08X", h, init);
        if (!init) ++failures;
        if (!void_module_free(h)) { void_log("[selftest] ijl15.dll: detach FAILED"); ++failures; }
    }
    void_log("[selftest] %s: %d failures", failures ? "FAIL" : "PASS", failures);
    return failures ? 71 : 0;
}

/* What the Steam install script (3314070_install.vdf) writes for the game,
 * for the packs present under the game root: each pack's executable key
 * names its folder, plus the collection's display name and language. */
#define UC_KEY "HKCU\\Software\\Electronic Arts\\The Sims 2 Ultimate Collection 25"
static const char *packs[][2] = {
    {"Sims2EP1.exe", "EP1"}, {"Sims2EP2.exe", "EP2"}, {"Sims2EP3.exe", "EP3"}, {"Sims2SP1.exe", "SP1"},
    {"Sims2SP2.exe", "SP2"}, {"Sims2EP4.exe", "EP4"}, {"Sims2EP5.exe", "EP5"}, {"Sims2SP4.exe", "SP4"},
    {"Sims2SP5.exe", "SP5"}, {"Sims2EP6.exe", "EP6"}, {"Sims2SP6.exe", "SP6"}, {"Sims2EP7.exe", "EP7"},
    {"Sims2SP7.exe", "SP7"}, {"Sims2SP8.exe", "SP8"}, {"Sims2EP8.exe", "EP8"}, {"Sims2EP9.exe", "EP9"},
};
/* SP8 (IKEA Home Stuff) is not shipped with the Legacy Collection; it is
 * registered only when a mod (sims2-ikea-home-stuff.Sims2Pack) installed
 * SP8/TSData, like hiloyt/the-sims-2-legacy-ikea's 3314070_install.vdf. */

static int pack_present(const char *folder)
{
    if (!pack_enabled(folder)) return 0;
    char path[1200];
    snprintf(path, sizeof path, "%s/%s/TSData", void_root_dir(), folder);
    struct stat st;
    return !dircache_stat(path, &st) && S_ISDIR(st.st_mode);
}

static void seed_registry(uint32_t language)
{
    if (s2_is_castaway()) {
        const char *key = "HKLM\\Software\\Electronic Arts\\The Sims Castaway Stories";
        const char *app = "HKLM\\Software\\Microsoft\\Windows\\CurrentVersion\\App Paths\\SimsCS.exe";
        void_reg_set_string(app, "", s2_game_image_path());
        void_reg_set_string(app, "Path", s2_game_root());
        void_reg_set_string(app, "Game Registry", key + 5); /* hive-relative, as installed on Windows */
        void_reg_set_dword(app, "Installed", 1);
        void_reg_set_string(key, "Install Dir", s2_game_root());
        void_reg_set_string(key, "DisplayName", "The Sims Castaway Stories");
        void_reg_set_dword("HKLM\\Software\\Electronic Arts\\The Sims Castaway Stories\\1.0", "Language", language);
        return;
    }
    char key[512], value[512], installed[1024] = "";
    char enabled[128] = "Base", disabled[128] = "";
    for (size_t i = 0; i < sizeof packs / sizeof packs[0]; ++i) {
        char *list = pack_enabled(packs[i][1]) ? enabled : disabled;
        size_t n = strlen(list);
        snprintf(list + n, 128 - n, "%s%s", n ? "," : "", packs[i][1]);
    }
    void_log("[packs] enabled=%s disabled=%s", enabled, *disabled ? disabled : "none");
    for (size_t i = 0; i < sizeof packs / sizeof packs[0]; ++i) {
        snprintf(key, sizeof key, "%s\\%s", UC_KEY, packs[i][0]);
        if (!pack_present(packs[i][1])) {
            void_reg_remove_tree(key);
            continue;
        }
        snprintf(value, sizeof value, "C:\\Games\\The Sims 2 Legacy\\%s", packs[i][1]);
        void_reg_set_string(key, "path", value);
        void_reg_set_dword(key, "Installed", 1);
        if (!strcmp(packs[i][0], "Sims2EP9.exe"))
            void_reg_seed_string(key, "Game Registry", "Electronic Arts\\The Sims 2 Ultimate Collection 25");
        size_t n = strlen(installed);
        snprintf(installed + n, sizeof installed - n, "%s%s", n ? "," : "", packs[i][0]);
        void_log("[void] pack %s (%s) installed", packs[i][1], packs[i][0]);
    }
    void_reg_set_string(UC_KEY, "EPsInstalled", installed);
    void_reg_seed_string(UC_KEY, "DisplayName", "The Sims 2 Legacy");
    void_reg_set_dword(UC_KEY "\\1.0", "language", language);
}

void s2r_lib_set_folder(const char *folder);

int void_game_main(const char *game, const char *data, const char *images, int selftest)
{
#ifndef VOID_HAS_CASTAWAY
    if (s2_is_castaway()) {
        void_log("[void] Castaway engine is not included in this build");
        return 77;
    }
#endif
    void_install_fault_handlers();
    mkdir(data, 0775);
    char log_path[1024];
    snprintf(log_path, sizeof log_path, "%s/sims2.log", data);
    void_log_open(log_path);
#if defined(__aarch64__)
    const char *host_abi = "ARM64";
#elif defined(__arm__)
    const char *host_abi = "ARMv7";
#else
    const char *host_abi = "unknown";
#endif
    void_log("[void] The Sims 2 %s host: game=%s data=%s images=%s", host_abi, game, data, images);
    void_log("[void] command line: %s", void_command_line);
    if (!s2_is_castaway()) s2_extender_init(data);
    s2_setting_apply_runtime();
    void_stat_start();
    if (!void_guest_reserve()) return 65;
    void_threads_init();
    void_dispatch_init();
    if (!void_files_init(game, data)) return 66;
    void_files_std_init();
    if (s2_is_castaway() && !s2_cs_overlay_prepare(images, game)) return 66;
    char overlay[1100];
    snprintf(overlay, sizeof overlay, "%s/overlay", images);
    void_files_overlay(overlay);
    /* The native renderers' shader library (runtime.zip: shaders/s2r_shaderlib.bin). */
    char shaders[1100];
    snprintf(shaders, sizeof shaders, "%s/shaders", images);
    s2r_lib_set_folder(shaders);
    void_registry_init(data);
    /* The screen the game is shown on: the activity's window, or S2_SCREEN
     * (WxH) for a shell run; the UI scale turns it into the game's size. */
    int screen_w = 0, screen_h = 0;
    const char *screen = getenv("S2_SCREEN");
    if (screen) sscanf(screen, "%dx%d", &screen_w, &screen_h);
    else void_android_screen_size(&screen_w, &screen_h);
    s2_settings_init(data, screen_w, screen_h);
    seed_registry(s2_language_init(data));
    const char *time_scale = getenv("VOID_TIME_SCALE");
    if (time_scale) void_set_time_scale(strtod(time_scale, NULL));
    char binaries[1100];
    snprintf(binaries, sizeof binaries, "%s/%s", game, s2_is_castaway() ? "TSBin" : "EP9/TSBin");
    if (!void_modules_init(binaries)) return 67;
    extern void s2_material_flush_init(void); s2_material_flush_init();
    extern void s2_scene_start_init(void); s2_scene_start_init();
    extern void s2_tool_release_init(void); s2_tool_release_init();
    void_machine_enter();
    if (!s2_is_castaway()) s2_extender_guest_init();
    int code;
    if (!s2_is_castaway() && getenv("S2_PROBE_MEMCMP")) {
        /* Differential probe of the lifted CRT memcmp (0xA0826B4B) against
         * the host's, over equal and differing buffers of every length 0..80. */
        uint32_t a = void_galloc(128), b = void_galloc(128);
        int bad = 0;
        for (uint32_t n = 0; n <= 80; ++n) {
            for (int diff = -1; diff < (int)n && diff < 40; diff += (diff < 0 ? 1 : 7)) {
                for (uint32_t i = 0; i < 128; ++i) MEM8(a + i) = MEM8(b + i) = (uint8_t)('A' + i % 26);
                if (diff >= 0) MEM8(b + (uint32_t)diff) = (uint8_t)(MEM8(b + (uint32_t)diff) + 1);
                uint32_t args[3] = { a, b, n };
                int32_t got = (int32_t)void_call_guest(0xA0826B4Bu, 3, args, 0);
                int want = memcmp(GPTR(a), GPTR(b), n);
                if ((got < 0) != (want < 0) || (got > 0) != (want > 0)) {
                    void_log("[probe] memcmp n=%u diff=%d: lifted %d, host %d", n, diff, got, want);
                    ++bad;
                }
            }
        }
        void_log("[probe] memcmp: %d mismatches", bad);
    }
    if (selftest) {
        code = self_test();
    } else {
        void_input_script_start();
        uint32_t base = void_module_exe_base();
        uint32_t entry = base + MEM32(base + MEM32(base + 0x3C) + 0x28);
        void_log("[void] starting lifted %s at %08X", s2_game_exe(), entry);
        code = (int)void_call_guest(entry, 0, NULL, 1);
        void_log("[void] %s entry returned %d", s2_game_exe(), code);
    }
    void_machine_leave();
    void_log_flush();
    return code;
}

#ifndef VOID_ANDROID_APP
__attribute__((weak)) void *void_android_window_acquire(uint32_t *serial)
{
    *serial = 0;
    return NULL;
}

int main(int argc, char **argv)
{
    const char *game = NULL, *data = NULL;
    const char *images = ".";
    const char *args = NULL;
    int selftest = 0;
    for (int i = 1; i < argc; ++i) {
        if (!strcmp(argv[i], "--game") && i + 1 < argc) game = argv[++i];
        else if (!strcmp(argv[i], "--data") && i + 1 < argc) data = argv[++i];
        else if (!strcmp(argv[i], "--images") && i + 1 < argc) images = argv[++i];
        else if (!strcmp(argv[i], "--args") && i + 1 < argc) args = argv[++i];
        else if (!strcmp(argv[i], "--selftest")) selftest = 1;
        else if (!strcmp(argv[i], "--edition") && i + 1 < argc) {
            const char *edition = argv[++i];
            if (strcmp(edition, "legacy") && strcmp(edition, "castaway")) return 64;
            setenv("PORT_DISTRIBUTION", edition, 1);
        }
        else if (!strcmp(argv[i], "-v")) void_verbose = 1;
        else { fprintf(stderr, "unknown option %s\n", argv[i]); return 64; }
    }
    if (!game) game = s2_is_castaway() ? "/sdcard/Sims2/castaway" : "/sdcard/Sims2/game";
    if (!data) data = s2_is_castaway() ? "/sdcard/Sims2/castaway-userdata" : "/sdcard/Sims2/userdata";
    static char line[2048];
    snprintf(line, sizeof line, "\"%s\" %s", s2_game_image_path(), args ? args : "");
    void_command_line = line;
    setvbuf(stderr, NULL, _IONBF, 0);
    int code = void_game_main(game, data, images, selftest);
    void_process_exit((uint32_t)code, 0);
    return code;
}
#endif
