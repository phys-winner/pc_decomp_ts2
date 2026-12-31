/* Files: Windows paths over host directories, file handles, directory
 * enumeration and file mappings.
 *
 * The guest sees one drive. "C:\Games\The Sims 2 Legacy" is the read-mostly game
 * installation; profile folders and the rest of C: are writable directories
 * under the host data root. Every component is resolved case-insensitively,
 * as NTFS lookups are. */
#define _GNU_SOURCE
#include "host.h"
#include "sims2_packs.h"
#include "iostat.h"
#include "dircache.h"
#include "readcache.h"
#include "zip_files.h"
#include "sims2_extender.h"
#include "save_signal.h"
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <fnmatch.h>
#include <strings.h>
#include <sys/stat.h>
#include <sys/file.h>
#include <time.h>
#include <unistd.h>
#include <sys/statvfs.h>
#include <sys/syscall.h>
#include <sys/resource.h>
#include <sys/sysmacros.h>
#ifdef __ANDROID__
#include <android/api-level.h>
#include <dlfcn.h>
#include <linux/stat.h>
#endif
#ifdef VOID_ANDROID_APP
#include <jni.h>
#endif

#define WIN_MAX_PATH 260

typedef struct { const char *win; char host[1024]; } mount_t;
static mount_t mounts[8];
static int mount_count;
static char game_root[1024], data_root[1024];

/* Runtime-owned descriptor accounting: live and peak counts of the host
 * descriptors this file layer keeps for the guest - file and directory
 * handles, mapping objects, duplicated neighborhood views, the package probe
 * pool, write-back duplicates. The process's other descriptors (audio,
 * driver, log, the launcher's archive mount) are excluded by construction:
 * this measures file-layer pressure and leaks, not total descriptor usage.
 * A live count that only grows across repeated load/save cycles is a leak.
 * The iostat reporter prints both (void_fs_handle_stats). */
static uint32_t fs_live_fds, fs_peak_fds;

void void_fs_fd_opened(void)
{
    uint32_t n = __atomic_add_fetch(&fs_live_fds, 1u, __ATOMIC_RELAXED);
    uint32_t peak = __atomic_load_n(&fs_peak_fds, __ATOMIC_RELAXED);
    while (n > peak && !__atomic_compare_exchange_n(&fs_peak_fds, &peak, n, 1u,
                                                    __ATOMIC_RELAXED, __ATOMIC_RELAXED)) {}
}

void void_fs_fd_closed(void)
{
    __atomic_sub_fetch(&fs_live_fds, 1u, __ATOMIC_RELAXED);
}

void void_fs_handle_stats(uint32_t *live, uint32_t *peak)
{
    if (live) *live = __atomic_load_n(&fs_live_fds, __ATOMIC_RELAXED);
    if (peak) *peak = __atomic_load_n(&fs_peak_fds, __ATOMIC_RELAXED);
}
typedef struct game_path_log { char *path; struct game_path_log *next; } game_path_log_t;
static game_path_log_t *refused_paths;
static game_path_log_t *created_paths;

/* Resolved paths below game_root are originals. Overlay resolutions point
 * elsewhere; userdata and data-root mounts are rooted outside game_root. */
static int path_below(const char *path, const char *root)
{
    if (!path || !root) return 0;
    size_t n = strlen(root), length = strlen(path);
    while (n > 1 && root[n - 1] == '/') --n;
    return n && length >= n && !strncmp(path, root, n) &&
        (length == n || path[n] == '/');
}

static int original_game_path(const char *path);

static void log_game_path_once(const char *path, int refused)
{
    if (!path) return;
    game_path_log_t **list = refused ? &refused_paths : &created_paths;
    for (game_path_log_t *entry = *list; entry; entry = entry->next)
        if (!strcmp(entry->path, path)) return;
    game_path_log_t *entry = calloc(1, sizeof *entry);
    if (entry && (entry->path = strdup(path))) {
        entry->next = *list;
        *list = entry;
    } else {
        free(entry);
    }
    void_log(refused ? "[files] refused write to game data: %s" :
        "[files] new file in game data: %s", path);
}

static int refuse_game_path(const char *path)
{
    if (!original_game_path(path)) return 0;
    log_game_path_once(path, 1);
    void_set_last_error(ERROR_ACCESS_DENIED_);
    return 1;
}
/* <data>/pathtrace present at start: every resolution with its time (diagnostics). */
static FILE *path_trace;
/* <data>/iotrace present at start: every file call (diagnostics):
 *   O handle access disposition us path | R/W handle size offset(-1: position) position us | S handle distance method result | C handle */
static FILE *io_trace;
static pthread_mutex_t io_trace_lock = PTHREAD_MUTEX_INITIALIZER;
#define IOTRACE(...) do { if (io_trace) { pthread_mutex_lock(&io_trace_lock); fprintf(io_trace, __VA_ARGS__); \
    pthread_mutex_unlock(&io_trace_lock); } } while (0)
static char cwd[WIN_MAX_PATH] = "C:\\Games\\The Sims 2 Legacy\\EP9\\TSBin";
static pthread_mutex_t cwd_lock = PTHREAD_MUTEX_INITIALIZER;

const char *void_root_dir(void) { return game_root; }
const char *void_data_dir(void) { return data_root; }

static void mkdirs(const char *path)
{
    char tmp[1024];
    snprintf(tmp, sizeof tmp, "%s", path);
    for (char *p = tmp + 1; *p; ++p) {
        if (*p == '/') { *p = 0; mkdir(tmp, 0775); *p = '/'; }
    }
    mkdir(tmp, 0775);
}

static void add_mount(const char *win, const char *host_fmt, const char *base)
{
    mount_t *m = &mounts[mount_count++];
    m->win = win;
    snprintf(m->host, sizeof m->host, host_fmt, base);
    mkdirs(m->host);
}

int void_files_init(const char *game, const char *data)
{
    /* The game root must exist before anything is created: the mounts below
     * include the root itself, so a wrong or untranslated path would otherwise
     * be silently materialized here and only fail at the stat further down.
     * (Ordering idea from B's void_files_init; see THIRD_PARTY_NOTICES.md.)
     * A launcher-mounted game archive provides the root without a directory
     * on disk, so only its sidecar and descriptors matter there; writable
     * userdata directories under the data root are still created after this
     * check passes, unchanged for every edition. */
    if (!s2_zip_init(game)) return 0;
    struct stat root_status;
    if (!s2_zip_mounted() && (stat(game, &root_status) || !S_ISDIR(root_status.st_mode))) {
        void_log("[void] game root %s is missing", game);
        return 0;
    }
    snprintf(game_root, sizeof game_root, "%s", game);
    snprintf(data_root, sizeof data_root, "%s", data);
    snprintf(cwd, sizeof cwd, "%s", s2_game_bin());
    /* Longest prefixes first. */
    add_mount("C:\\Users\\Player\\AppData\\Local\\Temp", "%s/Temp", data);
    add_mount("C:\\Users\\Player\\Documents", "%s/Documents", data);
    add_mount("C:\\Users\\Player\\AppData", "%s/AppData", data);
    add_mount("C:\\Users\\Public\\Documents", "%s/PublicDocuments", data);
    add_mount("C:\\ProgramData", "%s/ProgramData", data);
    add_mount(s2_game_root(), "%s", game);
    add_mount("C:", "%s/drive_c", data);
    /* The drive root lists what a Windows C: has above the mounts (the game
     * walks a path from the root, testing each directory by enumerating it). */
    static const char *const root_dirs[] = {"Games", "ProgramData", "Users", "Users/Player", "Users/Public", "Windows"};
    for (size_t i = 0; i < sizeof root_dirs / sizeof root_dirs[0]; ++i) {
        char path[1200];
        snprintf(path, sizeof path, "%s/drive_c/%s", data, root_dirs[i]);
        mkdirs(path);
    }
    if (s2_is_stories()) {
        char parent[1200];
        snprintf(parent, sizeof parent, "%s/drive_c/Games/The Sims 2", data);
        mkdirs(parent);
    }
    struct stat st;
    if (stat(game_root, &st) || !S_ISDIR(st.st_mode)) {
        void_log("[void] game root %s is missing", game_root);
        return 0;
    }
    char trace[1100];
    snprintf(trace, sizeof trace, "%s/iotrace", data);
    if (!access(trace, F_OK)) {
        snprintf(trace, sizeof trace, "%s/iotrace.log", data);
        io_trace = fopen(trace, "w");
        if (io_trace) setvbuf(io_trace, NULL, _IOFBF, 1 << 18);
    }
    snprintf(trace, sizeof trace, "%s/pathtrace", data);
    if (!access(trace, F_OK)) {
        snprintf(trace, sizeof trace, "%s/pathtrace.log", data);
        path_trace = fopen(trace, "w");
        if (path_trace) setvbuf(path_trace, NULL, _IOFBF, 1 << 16);
    }
    return 1;
}

/* Port overlays: a file under the overlay directory replaces the game's file
 * at the same path below the game root (tools/build_overlay.py: the UI
 * package with the port's settings). Exact file paths only: a directory
 * listing still shows the original, which has the same name. */
typedef struct { char win[600]; char host[1100]; } overlay_t;
static overlay_t overlays[64];
static int overlay_count;

static int original_game_path(const char *path)
{
    if (!path_below(path, game_root) || path_below(path, data_root)) return 0;
    for (int i = 0; i < overlay_count; ++i)
        if (!strcmp(path, overlays[i].host)) return 0;
    return 1;
}

static int original_game_object(const char *path)
{
    if (!original_game_path(path)) return 0;
    struct stat st;
    return !lstat(path, &st) || s2_zip_find(path) != NULL;
}

/* A full stock Materials overlay must not replace a player's edited package.
 * Hidden APK-owned source bytes provide an exact, collision-free comparison.
 * Downloads packages still override these ordinary TSData resources in-game. */
/* A game file by its original names, before the guest machine runs. */
static int early_game_path(char *path, size_t size, const char *const *parts, unsigned count)
{
    snprintf(path, size, "%s", game_root);
    for (unsigned i = 0; i < count; ++i) {
        char component[256]; snprintf(component, sizeof component, "%s", parts[i]);
        DIR *directory = opendir(path);
        if (directory) {
            struct dirent *entry;
            while ((entry = readdir(directory))) if (!strcasecmp(entry->d_name, parts[i])) {
                snprintf(component, sizeof component, "%s", entry->d_name); break;
            }
            closedir(directory);
        }
        size_t used = strlen(path);
        if (snprintf(path + used, size - used, "/%s", component) >= (int)(size - used)) return 0;
    }
    return 1;
}

static int shadow_overlay_matches(const char *host)
{
    const char *name = strrchr(host, '/');
    if (!name || strcasecmp(name + 1, "Materials.package")) return 1;
    char guard[1200], path[1200];
    snprintf(guard, sizeof guard, "%.*s/.Materials.package.source", (int)(name - host), host);
    FILE *saved = fopen(guard, "rb");
    if (!saved) return errno == ENOENT;
    static const char *const parts[] = { "TSData", "Res", "Materials", "Materials.package" };
    int ok = 0;
    FILE *original = NULL;
    if (!early_game_path(path, sizeof path, parts, 4)) goto done;
    original = fopen(path, "rb");
    const zm_entry *zip = original ? NULL : s2_zip_find(path);
    if (!original && !zip) goto done;
    unsigned char expected[16384], actual[16384];
    uint64_t at = 0;
    size_t count;
    while ((count = fread(expected, 1, sizeof expected, saved)) != 0) {
        if (original) {
            if (fread(actual, 1, count, original) != count) goto done;
        } else if (s2_zip_read(zip, actual, count, at) != (long long)count) goto done;
        if (memcmp(expected, actual, count)) goto done;
        at += count;
    }
    ok = at && !ferror(saved) && (original ? fgetc(original) == EOF && !ferror(original) : at == zip->size);
done:
    if (original) fclose(original);
    fclose(saved);
    if (!ok) void_log("[shadow-overlay] keeping edited, missing or unsupported original Materials.package");
    return ok;
}

static void scan_overlay(const char *host_dir, const char *win_dir)
{
    DIR *d = opendir(host_dir);
    if (!d) return;
    struct dirent *e;
    while ((e = readdir(d))) {
        if (e->d_name[0] == '.') continue;
        char host[1100], win[600];
        snprintf(host, sizeof host, "%s/%s", host_dir, e->d_name);
        snprintf(win, sizeof win, "%s\\%s", win_dir, e->d_name);
        struct stat st;
        if (stat(host, &st)) continue;
        if (S_ISDIR(st.st_mode)) {
            scan_overlay(host, win);
        } else if (overlay_count < (int)(sizeof overlays / sizeof overlays[0])) {
            if (!shadow_overlay_matches(host)) continue;
            snprintf(overlays[overlay_count].win, sizeof overlays[0].win, "%s", win);
            snprintf(overlays[overlay_count].host, sizeof overlays[0].host, "%s", host);
            ++overlay_count;
            void_log("[void] overlay %s -> %s", win, host);
        }
    }
    closedir(d);
}

/* Pet Stories and Life Stories read the player's own globalProps.xml. Give them
 * the camera defaults which tools/build_overlay.py (patch_camera_defaults) puts
 * into the Legacy and Castaway overlays: no edge scrolling, and no idle drift
 * camera, which pulled the neighbourhood view back about 2 s after a swipe. */
static int stories_camera_off(char *text, const char *key)
{
    char name[64];
    snprintf(name, sizeof name, "key=\"%s\"", key);
    char *at = strstr(text, name), *value = at ? strchr(at, '>') : NULL;
    if (!value || strstr(at + 1, name)) return 0;
    value += 1 + strspn(value + 1, " \t\r\n");
    if (!strncmp(value, "false<", 6)) return 1;
    if (strncmp(value, "true<", 5)) return 0;
    memmove(value + 5, value + 4, strlen(value + 4) + 1);
    memcpy(value, "false", 5);
    return 1;
}

static void stories_camera_defaults(void)
{
    static const char *const folders[] = {"Config", "CSConfig"};
    for (unsigned i = 0; i < sizeof folders / sizeof *folders; ++i) {
        char win[600], host[1100], part[1110];
        snprintf(win, sizeof win, "%s\\TSData\\Res\\%s\\globalProps.xml", s2_game_root(), folders[i]);
        if (void_overlay_path(win) || overlay_count >= (int)(sizeof overlays / sizeof *overlays)) continue;
        size_t size = 0;
        const char *const parts[] = {"TSData", "Res", folders[i], "globalProps.xml"};
        uint8_t *data = early_game_path(host, sizeof host, parts, 4) ? s2_read_file(host, &size) : NULL;
        /* Two values may each grow by one byte. */
        char *text = data && size && size < 1u << 20 ? malloc(size + 3) : NULL;
        if (text) { memcpy(text, data, size); text[size] = 0; }
        free(data);
        int ok = text && strlen(text) == size && stories_camera_off(text, "edgeScrolling") &&
            stories_camera_off(text, "CameraDriftCamEnabled");
        if (ok) {
            snprintf(host, sizeof host, "%s/port-%s-globalProps.xml", data_root, folders[i]);
            snprintf(part, sizeof part, "%s.part", host);
            FILE *f = fopen(part, "wb");
            size = strlen(text);
            ok = f && fwrite(text, 1, size, f) == size;
            if (f && fclose(f)) ok = 0;
            ok = ok && !rename(part, host);
        }
        free(text);
        if (ok) {
            snprintf(overlays[overlay_count].win, sizeof overlays[0].win, "%s", win);
            snprintf(overlays[overlay_count].host, sizeof overlays[0].host, "%s", host);
            ++overlay_count;
        }
        void_log("[void] camera defaults %s: %s", win, ok ? "edge scrolling and drift camera off" : "unchanged");
    }
}

void void_files_overlay(const char *dir)
{
    if (s2_is_isolated_stories()) {
        scan_overlay(dir, s2_game_root());
        stories_camera_defaults();
        return;
    }
    scan_overlay(dir, "C:\\Games\\The Sims 2 Legacy");
    if (s2_is_castaway()) {
        char castaway[1200];
        snprintf(castaway, sizeof castaway, "%s/../castaway", dir);
        scan_overlay(castaway, s2_game_root());
    }
}

const char *void_overlay_path(const char *windows_path)
{
    for (int i = 0; i < overlay_count; ++i)
        if (!strcasecmp(windows_path, overlays[i].win)) return overlays[i].host;
    return NULL;
}

/* Normalize a Windows path to "C:\a\b" (no trailing separator, no . or ..).
 * Returns 0 if it cannot be represented. */
static int normalize(const char *in, char *out, size_t cap)
{
    char work[1024];
    size_t n = 0;
    const char *p = in;
    if (!strncmp(p, "\\\\?\\", 4)) p += 4;
    if (((p[0] | 0x20) >= 'a' && (p[0] | 0x20) <= 'z') && p[1] == ':') {
        if (p[2] == '\\' || p[2] == '/') {
            snprintf(work, sizeof work, "C:%s", p + 2);
        } else {
            pthread_mutex_lock(&cwd_lock);
            snprintf(work, sizeof work, "%s\\%s", cwd, p + 2);
            pthread_mutex_unlock(&cwd_lock);
        }
    } else if (p[0] == '\\' || p[0] == '/') {
        snprintf(work, sizeof work, "C:%s", p);
    } else {
        pthread_mutex_lock(&cwd_lock);
        snprintf(work, sizeof work, "%s\\%s", cwd, p);
        pthread_mutex_unlock(&cwd_lock);
    }
    /* Split and rebuild. */
    char *parts[128];
    int count = 0;
    for (char *s = work; *s; ++s) if (*s == '/') *s = '\\';
    char *save = NULL;
    char *tok = strtok_r(work + 2, "\\", &save);
    while (tok) {
        if (!strcmp(tok, ".") || !*tok) {
        } else if (!strcmp(tok, "..")) {
            if (count) --count;
        } else {
            /* Windows strips trailing dots and spaces from components. */
            size_t len = strlen(tok);
            while (len > 1 && (tok[len - 1] == '.' || tok[len - 1] == ' ')) tok[--len] = 0;
            if (count == 128) return 0;
            parts[count++] = tok;
        }
        tok = strtok_r(NULL, "\\", &save);
    }
    n = (size_t)snprintf(out, cap, "C:");
    for (int i = 0; i < count; ++i) {
        n += (size_t)snprintf(out + n, n < cap ? cap - n : 0, "\\%s", parts[i]);
        if (n >= cap) return 0;
    }
    if (count == 0) snprintf(out, cap, "C:\\");
    return 1;
}

/* Append component `name` to host path `base`, matching an existing entry
 * case-insensitively. Returns 1 if the entry exists (*type: its DT_* type,
 * DT_UNKNOWN when not known), 0 if not, -1 when `cached_only` and its folder
 * has no cached listing yet (dircache.c). */
static int resolve_component(char *base, size_t cap, const char *name, unsigned char *type, int cached_only)
{
    size_t len = strlen(base);
    char actual[512];
    int cached = dircache_lookup(len ? base : "/", name, actual, sizeof actual, type, cached_only);
    if (cached == DC_FOUND) { snprintf(base + len, cap - len, "/%s", actual); return 1; }
    if (cached == DC_ABSENT) { snprintf(base + len, cap - len, "/%s", name); return 0; }
    if (cached == DC_NOT_LOADED) return -1;
    *type = DT_UNKNOWN;
    snprintf(base + len, cap - len, "/%s", name);
    struct stat st;
    if (!lstat(base, &st)) return 1;
    base[len] = 0;
    DIR *d = opendir(len ? base : "/");
    int found = 0;
    if (d) {
        struct dirent *e;
        while ((e = readdir(d))) {
            if (!strcasecmp(e->d_name, name)) {
                snprintf(base + len, cap - len, "/%s", e->d_name);
                found = 1;
                break;
            }
        }
        closedir(d);
    }
    if (!found) snprintf(base + len, cap - len, "/%s", name);
    return found;
}

/* Windows path (UTF-8) -> host path. *exists_parent reports whether every
 * component but the last exists (ERROR_PATH_NOT_FOUND vs FILE_NOT_FOUND). */
static char *to_host_uncounted(const char *windows_path, int *parent_exists, char *normalized_out, int *type);
static pthread_mutex_t path_trace_lock = PTHREAD_MUTEX_INITIALIZER;
/* *type (optional): the final component's DT_* type, DT_UNKNOWN when it
 * exists but its type is not known, -1 when it does not exist. */
static char *to_host_typed(const char *windows_path, int *parent_exists, char *normalized_out, int *type)
{
    VSTAT_BEGIN(start);
    int ok = 0, kind = -1;
    char *host = to_host_uncounted(windows_path, &ok, normalized_out, &kind);
    if (parent_exists) *parent_exists = ok;
    if (type) *type = kind;
    uint64_t ns = void_stat_now() - start;
    void_stat_add(VS_PATH, ns, 0);
    if (path_trace) {
        struct stat st;
        int exists = host && !lstat(host, &st);
        pthread_mutex_lock(&path_trace_lock);
        fprintf(path_trace, "%llu %d %d %s\n", (unsigned long long)(ns / 1000), ok, exists, windows_path ? windows_path : "(null)");
        pthread_mutex_unlock(&path_trace_lock);
    }
    return host;
}

static char *to_host(const char *windows_path, int *parent_exists, char *normalized_out)
{
    return to_host_typed(windows_path, parent_exists, normalized_out, NULL);
}

/* One pass over the components; -1 when `cached_only` met an uncached folder. */
static int walk_components(char *host, const char *rest, int cached_only, int *ok_out, int *type)
{
    int ok = 1, found = 1;
    unsigned char last_type = DT_DIR;     /* the mount's own folder */
    char component[512];
    while (*rest) {
        while (*rest == '\\') ++rest;
        if (!*rest) break;
        size_t k = 0;
        while (rest[k] && rest[k] != '\\' && k < sizeof component - 1) { component[k] = rest[k]; ++k; }
        component[k] = 0;
        rest += k;
        int last = !*rest || (rest[0] == '\\' && !rest[1]);
        if (!ok) {
            size_t len = strlen(host);
            snprintf(host + len, 2048 - len, "/%s", component);
            found = 0;
        } else {
            unsigned char t = DT_UNKNOWN;
            int exists = resolve_component(host, 2048, component, &t, cached_only);
            if (exists < 0) return -1;
            if (!exists && !last) ok = 0;
            found = exists;
            last_type = t;
        }
    }
    *ok_out = ok;
    *type = found ? last_type : -1;
    return 0;
}

static char *to_host_uncounted(const char *windows_path, int *parent_exists, char *normalized_out, int *type)
{
    char norm[1024];
    if (!windows_path || !normalize(windows_path, norm, sizeof norm)) return NULL;
    if (normalized_out) snprintf(normalized_out, 1024, "%s", norm);
    if ((s2_extender_flags & S2_EXTENDER_GROUPS) &&
        !strcasecmp(norm, "C:\\Users\\Player\\Documents\\EA Games\\The Sims 2 Legacy\\Groups.cache")) return NULL;
    const char *root = s2_game_root();
    size_t root_len = strlen(root);
    if (!strncasecmp(norm, root, root_len) && norm[root_len] == '\\' &&
        !pack_path_enabled(norm + root_len + 1)) return NULL;
    const char *overlay = void_overlay_path(norm);
    if (overlay) {
        if (parent_exists) *parent_exists = 1;
        if (type) *type = DT_REG;
        return strdup(overlay);
    }
    const mount_t *best = NULL;
    size_t best_len = 0;
    for (int i = 0; i < mount_count; ++i) {
        size_t l = strlen(mounts[i].win);
        if (!strncasecmp(norm, mounts[i].win, l) && (norm[l] == 0 || norm[l] == '\\') && l > best_len) {
            best = &mounts[i];
            best_len = l;
        }
    }
    if (!best) return NULL;
    char *host = (char *)malloc(2048);
    const char *rest = norm + best_len;
    int ok = 1, kind = -1;
    /* Folders already listed answer from memory while holding the machine;
     * any other lookup touches FUSE, which must not hold off the guest audio
     * decoder: then the whole walk runs again with the machine released. */
    snprintf(host, 2048, "%s", best->host);
    if (walk_components(host, rest, 1, &ok, &kind) < 0) {
        snprintf(host, 2048, "%s", best->host);
        void_blocking_begin();
        walk_components(host, rest, 0, &ok, &kind);
        void_blocking_end();
    }
    if (kind == -1 && s2_extender_download_name(0)) {
        size_t prefix = strlen(s2_extender_downloads_dir);
        if (!strncasecmp(norm, s2_extender_downloads_dir, prefix) && norm[prefix] == '\\') {
            const char *package = s2_extender_download_path(norm + prefix + 1);
            if (package) {
                free(host);
                host = strdup(package);
                ok = 1;
                kind = DT_REG;
            }
        }
    }
    if (parent_exists) *parent_exists = ok;
    if (type) *type = kind;
    return host;
}

char *void_path_to_host(const char *windows_path) { return to_host(windows_path, NULL, NULL); }

/* The diagnostics traces reach the disk every few seconds (iostat.c), as the process ends by a kill. */
void void_files_trace_flush(void)
{
    if (io_trace) { pthread_mutex_lock(&io_trace_lock); fflush(io_trace); pthread_mutex_unlock(&io_trace_lock); }
    if (path_trace) { pthread_mutex_lock(&path_trace_lock); fflush(path_trace); pthread_mutex_unlock(&path_trace_lock); }
}

uint32_t void_cwd_get(char *out, uint32_t cap)
{
    pthread_mutex_lock(&cwd_lock);
    uint32_t n = (uint32_t)snprintf(out, cap, "%s", cwd);
    pthread_mutex_unlock(&cwd_lock);
    return n;
}

int void_cwd_set(const char *windows_path)
{
    char norm[1024];
    if (!normalize(windows_path, norm, sizeof norm)) return 0;
    char *host = to_host(norm, NULL, NULL);
    struct stat st;
    int ok = host && !dircache_stat(host, &st) && S_ISDIR(st.st_mode);
    free(host);
    if (!ok) return 0;
    pthread_mutex_lock(&cwd_lock);
    snprintf(cwd, sizeof cwd, "%s", norm);
    pthread_mutex_unlock(&cwd_lock);
    return 1;
}

uint32_t void_errno_to_win32(int e)
{
    switch (e) {
    case ENOENT: return ERROR_FILE_NOT_FOUND_;
    case ENOTDIR: return ERROR_PATH_NOT_FOUND_;
    case EACCES: case EPERM: case EROFS: return ERROR_ACCESS_DENIED_;
    case EEXIST: return ERROR_FILE_EXISTS_;
    case ENOMEM: return ERROR_NOT_ENOUGH_MEMORY_;
    case EBADF: return ERROR_INVALID_HANDLE_;
    case EINVAL: return ERROR_INVALID_PARAMETER_;
    case ENOSPC: return 112u;          /* ERROR_DISK_FULL */
    case ENOTEMPTY: return 145u;       /* ERROR_DIR_NOT_EMPTY */
    default: return ERROR_ACCESS_DENIED_;
    }
}

/* Imported Downloads are input, including empty/in-progress copies. Only an
 * inode exclusively created by this guest process can become writable. Keep
 * this independent of directory/stat caches: an external copy can appear
 * after a cached miss. The guest machine owns the table. */
typedef struct package_path {
    char *path;
    dev_t dev;
    ino_t ino;
    int created, created_fd, checked, denied, unusable;
    struct stat checked_stat; /* cache key: path, inode, size and nanosecond mtime */
    uint64_t mutation; /* guest-machine protected; invalidates probes that released it */
    int damaged_candidate;
    unsigned char damaged_magic[4];
    int probe_fd, probe_slot;
    unsigned char *prefix;
    size_t prefix_size;
    off_t direct_size;
    struct package_path *next;
} package_path;
static package_path *package_paths[2048];
static unsigned package_denials, package_warnings;
static package_path *package_probes[2048];
static unsigned package_probe_next, package_probe_limit;
static void package_forget(const char *path);

#ifdef __ANDROID__
static int package_statx_allowed(void)
{
    /* The library links at API 26; this libc entry point was added in 29. */
    static int allowed = -1;
    if (allowed < 0) {
        int (*get_api)(void) = dlsym(RTLD_DEFAULT, "android_get_device_api_level");
        allowed = get_api && get_api() >= 30;
    }
    return allowed;
}
#endif

static const char *profile_data_relative(const char *path)
{
    if (!path_below(path, data_root)) return NULL;
    const char *relative = path + strlen(data_root);
    static const char *const roots[] = {
        "/Documents/EA Games/The Sims 2 Legacy/",
        "/Documents/EA Games/The Sims 2/",
        "/Documents/Electronic Arts/The Sims Castaway Stories/"
    };
    for (unsigned i = 0; i < sizeof roots / sizeof *roots; ++i)
        if (!strncasecmp(relative, roots[i], strlen(roots[i])))
            return relative + strlen(roots[i]);
    return NULL;
}

static const char *profile_package(const char *path)
{
    const char *extension = path ? strrchr(path, '.') : NULL;
    return extension && !strcasecmp(extension, ".package") ? profile_data_relative(path) : NULL;
}

static int package_creation_candidate(const char *path)
{
    const char *relative = profile_data_relative(path);
    return (relative && !strncasecmp(relative, "Downloads/", 10)) ||
        (path_below(path, data_root) && !strncasecmp(path + strlen(data_root), "/Temp/", 6));
}

static int downloads_package(const char *path)
{
    const char *relative = profile_package(path);
    return relative && !strncasecmp(relative, "Downloads/", 10);
}


/* Only rejected Downloads probes enter here. The worker owns all report I/O;
 * neither enumeration nor the render/guest threads open a package again. */
#define DAMAGED_PACKAGE_LIMIT 200
typedef struct {
    char *relative, *path;
    off_t size;
    struct stat identity;
} damaged_package;
static damaged_package damaged_packages[DAMAGED_PACKAGE_LIMIT];
static unsigned damaged_count;
static int damaged_dirty, damaged_worker_started;
static pthread_mutex_t damaged_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t damaged_changed = PTHREAD_COND_INITIALIZER;

/* Metadata is sampled on the descriptor before and after the existing read.
 * Do not turn a copy in progress into a permanent damaged-file diagnosis. */
static int package_metadata_equal(const struct stat *a, const struct stat *b)
{
    return a->st_dev == b->st_dev && a->st_ino == b->st_ino &&
        a->st_size == b->st_size && a->st_mtim.tv_sec == b->st_mtim.tv_sec &&
        a->st_mtim.tv_nsec == b->st_mtim.tv_nsec;
}

static int damaged_probe_candidate(const struct stat *before, const struct stat *after,
    const struct stat *current, const unsigned char *header, ssize_t got, size_t probe_size)
{
    off_t expected = before->st_size < (off_t)probe_size ? before->st_size : (off_t)probe_size;
    return got >= 4 && got >= expected && memcmp(header, "DBPF", 4) &&
        package_metadata_equal(before, after) && package_metadata_equal(after, current);
}

static int damaged_metadata_old(const struct stat *st)
{
    struct timespec now;
    clock_gettime(CLOCK_REALTIME, &now);
    return now.tv_sec > st->st_mtim.tv_sec + 10 ||
        (now.tv_sec == st->st_mtim.tv_sec + 10 && now.tv_nsec >= st->st_mtim.tv_nsec);
}

static unsigned damaged_retry_delay(unsigned delay, int success)
{
    return success ? 1 : delay >= 150 ? 300 : delay * 2;
}

static int damaged_compare(const void *a, const void *b)
{
    return strcmp(((const damaged_package *)a)->relative, ((const damaged_package *)b)->relative);
}

/* Only the report worker calls this: source checks never add path I/O to
 * valid-package opens. Recheck even unchanged metadata to catch a repaired
 * header whose size/mtime were restored by the copying tool. */
enum { DAMAGED_INCONCLUSIVE = -1, DAMAGED_REPAIRED = 0, DAMAGED_CONFIRMED = 1 };

static int damaged_entry_current(const damaged_package *entry)
{
    int fd = open(entry->path, O_RDONLY | O_CLOEXEC | O_NONBLOCK);
    if (fd < 0) return errno == ENOENT ? DAMAGED_REPAIRED : DAMAGED_INCONCLUSIVE;
    struct stat before, after, named;
    unsigned char magic[4];
    int verdict = DAMAGED_INCONCLUSIVE;
    if (fstat(fd, &before)) {
        if (errno == ENOENT) verdict = DAMAGED_REPAIRED;
        goto done;
    }
    if (!S_ISREG(before.st_mode) || !package_metadata_equal(&before, &entry->identity)) {
        verdict = DAMAGED_REPAIRED; goto done;
    }
    if (!damaged_metadata_old(&before)) goto done;
    ssize_t got = pread(fd, magic, sizeof magic, 0);
    /* EINTR and every other inconclusive read are retried by the bounded worker backoff. */
    if (got < 0) {
        if (errno == ENOENT) verdict = DAMAGED_REPAIRED;
        goto done;
    }
    if (got != sizeof magic) goto done;
    if (!memcmp(magic, "DBPF", 4)) { verdict = DAMAGED_REPAIRED; goto done; }
    if (fstat(fd, &after)) {
        if (errno == ENOENT) verdict = DAMAGED_REPAIRED;
        goto done;
    }
    if (!package_metadata_equal(&before, &after)) { verdict = DAMAGED_REPAIRED; goto done; }
    if (stat(entry->path, &named)) {
        if (errno == ENOENT) verdict = DAMAGED_REPAIRED;
        goto done;
    }
    verdict = package_metadata_equal(&after, &named) ? DAMAGED_CONFIRMED : DAMAGED_REPAIRED;
done:
    close(fd);
    return verdict;
}

static void damaged_discard_snapshot(const damaged_package *entry)
{
    pthread_mutex_lock(&damaged_lock);
    for (unsigned i = 0; i < damaged_count; ++i) {
        if (strcmp(damaged_packages[i].path, entry->path) ||
                !package_metadata_equal(&damaged_packages[i].identity, &entry->identity)) continue;
        /* A newer finding for this path must survive an older snapshot's removal. */
        free(damaged_packages[i].relative);
        free(damaged_packages[i].path);
        damaged_packages[i] = damaged_packages[--damaged_count];
        break;
    }
    pthread_mutex_unlock(&damaged_lock);
}

static void *damaged_report_worker(void *unused)
{
    (void)unused;
    unsigned retry_delay = 1;
    for (;;) {
        damaged_package snapshot[DAMAGED_PACKAGE_LIMIT];
        pthread_mutex_lock(&damaged_lock);
        while (!damaged_dirty) pthread_cond_wait(&damaged_changed, &damaged_lock);
        /* Coalesce findings; never publish more than once per second. */
        struct timespec deadline;
        clock_gettime(CLOCK_REALTIME, &deadline);
        deadline.tv_sec += retry_delay;
        while (pthread_cond_timedwait(&damaged_changed, &damaged_lock, &deadline) != ETIMEDOUT) {}
        unsigned count = damaged_count;
        for (unsigned i = 0; i < count; ++i) {
            snapshot[i] = damaged_packages[i];
            snapshot[i].relative = strdup(damaged_packages[i].relative);
            snapshot[i].path = strdup(damaged_packages[i].path);
            /* Escape record separators only in the report, preserving dedupe identity. */
            if (snapshot[i].relative)
                for (char *c = snapshot[i].relative; *c; ++c)
                    if (*c == '\t' || *c == '\n' || *c == '\r') *c = ' ';
        }
        damaged_dirty = 0;
        pthread_mutex_unlock(&damaged_lock);

        char destination[2048], temporary[2048];
        snprintf(destination, sizeof destination, "%s/damaged-packages.txt", data_root);
        snprintf(temporary, sizeof temporary, "%s/damaged-packages.txt.tmp", data_root);
        int ok = 1;
        for (unsigned i = 0; i < count; ++i) if (!snapshot[i].relative || !snapshot[i].path) ok = 0;
        if (ok) {
            unsigned kept = 0;
            for (unsigned i = 0; i < count; ++i) {
                int verdict = damaged_entry_current(&snapshot[i]);
                if (verdict == DAMAGED_INCONCLUSIVE) {
                    /* Keep the live entry and retry the complete set; do not publish uncertainty. */
                    ok = 0;
                    snapshot[kept++] = snapshot[i];
                } else if (verdict == DAMAGED_CONFIRMED) snapshot[kept++] = snapshot[i];
                else {
                    damaged_discard_snapshot(&snapshot[i]);
                    free(snapshot[i].relative);
                    free(snapshot[i].path);
                }
            }
            count = kept;
        }
        if (ok) qsort(snapshot, count, sizeof *snapshot, damaged_compare);
        /* Retraction of the final entry removes the report rather than publishing an empty list. */
        if (!count) ok = !unlink(destination) || errno == ENOENT;
        FILE *report = ok && count ? fopen(temporary, "wb") : NULL;
        if (count && !report) ok = 0;
        if (report) {
            for (unsigned i = 0; i < count; ++i)
                if (fprintf(report, "%s\t%lld\n", snapshot[i].relative, (long long)snapshot[i].size) < 0) ok = 0;
            if (fclose(report)) ok = 0;
            if (ok && rename(temporary, destination)) ok = 0;
        }
        for (unsigned i = 0; i < count; ++i) {
            free(snapshot[i].relative);
            free(snapshot[i].path);
        }
        retry_delay = damaged_retry_delay(retry_delay, ok);
        if (!ok) {
            pthread_mutex_lock(&damaged_lock);
            damaged_dirty = 1;
            pthread_mutex_unlock(&damaged_lock);
        }
    }
    return NULL;
}

static void damaged_package_remove(const char *path)
{
    const char *relative = profile_package(path);
    if (!relative || strncasecmp(relative, "Downloads/", 10)) return;
    relative += 10;
    pthread_mutex_lock(&damaged_lock);
    for (unsigned i = 0; i < damaged_count; ++i) {
        if (strcmp(damaged_packages[i].relative, relative)) continue;
        free(damaged_packages[i].relative);
        free(damaged_packages[i].path);
        damaged_packages[i] = damaged_packages[--damaged_count];
        damaged_dirty = 1;
        pthread_cond_signal(&damaged_changed);
        break;
    }
    pthread_mutex_unlock(&damaged_lock);
}

static void damaged_package_record(const char *path, off_t size, const unsigned char *header, ssize_t got,
    const struct stat *identity)
{
    if (got < 4 || !memcmp(header, "DBPF", 4)) return;
    const char *relative = profile_package(path);
    if (!relative || strncasecmp(relative, "Downloads/", 10)) return;
    relative += 10;
    pthread_mutex_lock(&damaged_lock);
    unsigned i;
    for (i = 0; i < damaged_count; ++i)
        if (!strcmp(damaged_packages[i].relative, relative)) break;
    if (i == damaged_count) {
        if (damaged_count == DAMAGED_PACKAGE_LIMIT) { pthread_mutex_unlock(&damaged_lock); return; }
        char *copy = strdup(relative), *full_path = strdup(path);
        if (!copy || !full_path) {
            free(copy); free(full_path); pthread_mutex_unlock(&damaged_lock); return;
        }
        damaged_packages[i].relative = copy;
        damaged_packages[i].path = full_path;
        ++damaged_count;
        unsigned char magic[4] = {0};
        for (unsigned j = 0; j < 4 && (ssize_t)j < got; ++j) magic[j] = header[j];
        void_log("[downloads] damaged package skipped: %s (%lld bytes, magic %02x%02x%02x%02x)",
            copy, (long long)size, magic[0], magic[1], magic[2], magic[3]);
    } else if (damaged_packages[i].size == size &&
            !strcmp(damaged_packages[i].path, path) &&
            package_metadata_equal(&damaged_packages[i].identity, identity)) {
        pthread_mutex_unlock(&damaged_lock); return;
    } else if (strcmp(damaged_packages[i].path, path)) {
        char *full_path = strdup(path);
        if (!full_path) { pthread_mutex_unlock(&damaged_lock); return; }
        free(damaged_packages[i].path);
        damaged_packages[i].path = full_path;
    }
    damaged_packages[i].size = size;
    damaged_packages[i].identity = *identity;
    damaged_dirty = 1;
    if (!damaged_worker_started) {
        pthread_t worker;
        if (!pthread_create(&worker, NULL, damaged_report_worker, NULL)) {
            damaged_worker_started = 1;
            pthread_detach(worker);
        }
    }
    pthread_cond_signal(&damaged_changed);
    pthread_mutex_unlock(&damaged_lock);
}

static package_path *package_record(const char *path, int create)
{
    uint32_t hash = 2166136261u;
    for (const unsigned char *p = (const unsigned char *)path; *p; ++p) hash = (hash ^ *p) * 16777619u;
    package_path **bucket = &package_paths[hash % 2048];
    for (package_path *p = *bucket; p; p = p->next)
        if (!strcmp(p->path, path)) return p;
    if (!create) return NULL;
    package_path *p = calloc(1, sizeof *p);
    if (!p) return NULL;
    p->created_fd = -1;
    p->probe_fd = p->probe_slot = -1;
    p->direct_size = -1;
    p->path = strdup(path);
    if (!p->path) { free(p); return NULL; }
    p->next = *bucket;
    return *bucket = p;
}

static void package_probe_mutated(const char *path)
{
    package_path *p = path ? package_record(path, 0) : NULL;
    if (p) ++p->mutation;
}

static int package_created_inode(const char *path, const struct stat *st)
{
    package_path *p = package_record(path, 0);
    return p && p->created && p->dev == st->st_dev && p->ino == st->st_ino;
}

static void package_note_created(const char *path, int fd)
{
    struct stat st;
    if (!package_creation_candidate(path) || fstat(fd, &st)) return;
    package_path *p = package_record(path, 1);
    if (p && p->created && p->dev == st.st_dev && p->ino == st.st_ino) return;
    if (p) {
        ++p->mutation;
        /* Retain the inode: an externally unlinked file must not grant its
         * writable capability to an unrelated file reusing the inode number. */
        if (p->created_fd >= 0) { close(p->created_fd); void_fs_fd_closed(); }
        p->created_fd = fcntl(fd, F_DUPFD_CLOEXEC, 0);
        p->created = p->created_fd >= 0;
        if (p->created) void_fs_fd_opened();
        p->dev = st.st_dev; p->ino = st.st_ino;
        p->direct_size = -1;
        p->unusable = 0;
    }
}

static void package_note_removed(const char *path)
{
    package_path *p = package_record(path, 0);
    if (!p) return;
    if (p->created_fd >= 0) { close(p->created_fd); void_fs_fd_closed(); }
    p->created_fd = -1;
    p->created = p->checked = 0;
    p->direct_size = -1;
    package_forget(path);
}

static void package_note_moved(const char *from, const char *to)
{
    package_path *source = package_record(from, 0);
    struct stat st;
    if (!source || !source->created || stat(to, &st) || source->dev != st.st_dev || source->ino != st.st_ino) return;
    package_path *target = package_record(to, 1);
    if (target) {
        ++target->mutation;
        if (target->created_fd >= 0) { close(target->created_fd); void_fs_fd_closed(); }
        target->created_fd = source->created_fd;
        source->created_fd = -1;
        target->created = 1; target->dev = st.st_dev; target->ino = st.st_ino;
    }
    package_note_removed(from);
}

static int package_deny(const char *path)
{
    package_path *p = package_record(path, 1);
    if ((!p || !p->denied) && package_denials < 20) {
        ++package_denials;
        void_log("[downloads] refused write: %s", path);
    }
    if (p) p->denied = 1;
    void_set_last_error(ERROR_ACCESS_DENIED_);
    return 1;
}

static int refuse_download(const char *path)
{
    struct stat st;
    if (!downloads_package(path)) return 0;
    if (!stat(path, &st)) {
        if (package_created_inode(path, &st)) return 0;
        return package_deny(path);
    }
    /* A failed access check does not authorize creation/replacement. */
    return errno != ENOENT && errno != ENOTDIR ? package_deny(path) : 0;
}

/* Linux has no unlink-by-fd; an external rename can still race this final check. */
static int package_refuse_unlink(const char *path)
{
    if (!downloads_package(path)) return 0;
    package_path *p = package_record(path, 0);
    struct stat held, current;
    if (!p || !p->created || p->created_fd < 0 || fstat(p->created_fd, &held) ||
            lstat(path, &current) || held.st_dev != p->dev || held.st_ino != p->ino ||
            current.st_dev != held.st_dev || current.st_ino != held.st_ino)
        return package_deny(path);
    return 0;
}

/* Avoid the check/open race for destinations under Downloads. In particular,
 * never pass O_TRUNC to open before checking the descriptor's real inode. */
static int package_open_destination(const char *path, int flags)
{
    if (!downloads_package(path)) {
        struct stat st;
        int fresh = package_creation_candidate(path) && stat(path, &st) && errno == ENOENT;
        int fd = open(path, flags | (fresh ? O_EXCL : 0), 0664);
        if (fd >= 0 && fresh) package_note_created(path, fd);
        return fd;
    }
    struct stat st;
    int exists = !stat(path, &st);
    if (exists && !package_created_inode(path, &st)) { errno = EACCES; return -1; }
    int safe = (flags & ~O_TRUNC) | O_NOFOLLOW;
    if (!exists) safe |= O_EXCL;
    int fd = open(path, safe, 0664);
    if (fd < 0) { if (errno == EEXIST && !exists) errno = EACCES; return -1; }
    if (!exists) package_note_created(path, fd);
    if (fstat(fd, &st) || !package_created_inode(path, &st)) {
        close(fd); errno = EACCES; return -1;
    }
    if ((flags & O_TRUNC) && ftruncate(fd, 0)) { int e = errno; close(fd); errno = e; return -1; }
    return fd;
}

static uint32_t package_u32(const unsigned char *p)
{
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

static int package_incomplete(const unsigned char *header, ssize_t got, off_t size)
{
    if (got < 96) return 1;
    if (memcmp(header, "DBPF", 4)) return 0;
    uint64_t end = (uint64_t)package_u32(header + 40) + package_u32(header + 44);
    return end > (uint64_t)size;
}

static int package_direct_size(const char *path, off_t *size)
{
    if (!profile_package(path)) return 0;
    package_path *p = package_record(path, 0);
    if (!p || p->created || p->direct_size < 0) return 0;
    if (size) *size = p->direct_size;
    return 1;
}

static void package_fix_stat(const char *path, struct stat *st)
{
    off_t size;
    if (package_direct_size(path, &size) && st->st_size < size) st->st_size = size;
}

/* FUSE above old sdcardfs can retain i_size=0 even after SETATTR. O_DIRECT
 * bypasses that upper inode's EOF check. Some lower file systems also require
 * aligned reads, so handle arbitrary guest offsets through a bounce block. */
static ssize_t package_direct_pread(int fd, void *out, size_t size, off_t offset)
{
    ssize_t n;
    do { n = pread(fd, out, size, offset); } while (n < 0 && errno == EINTR);
    if (n >= 0 || errno != EINVAL || !size) return n;
    void *block = NULL;
    if (posix_memalign(&block, 4096, 4096)) { errno = ENOMEM; return -1; }
    size_t total = 0;
    while (total < size) {
        off_t at = offset + (off_t)total, aligned = at & ~(off_t)4095;
        size_t skip = (size_t)(at - aligned);
        n = pread(fd, block, 4096, aligned);
        if (n < 0 && errno == EINTR) continue;
        if (n < 0) { int e = errno; free(block); errno = e; return -1; }
        if ((size_t)n <= skip) break;
        size_t take = (size_t)n - skip;
        if (take > size - total) take = size - total;
        memcpy((char *)out + total, (char *)block + skip, take);
        total += take;
        if (n < 4096) break;
    }
    free(block);
    return (ssize_t)total;
}

static int copy_fd_contents(int in, int out, int direct)
{
    char bytes[65536];
    off_t offset = 0;
    for (;;) {
        ssize_t n;
        do { n = direct ? package_direct_pread(in, bytes, sizeof bytes, offset) : read(in, bytes, sizeof bytes); }
        while (n < 0 && errno == EINTR);
        if (n <= 0) return n < 0 ? errno : 0;
        size_t written = 0;
        while (written < (size_t)n) {
            ssize_t count = write(out, bytes + written, (size_t)n - written);
            if (count < 0 && errno == EINTR) continue;
            if (count <= 0) return count < 0 ? errno : EIO;
            written += (size_t)count;
        }
        offset += n;
    }
}

static int package_measure_direct(int fd, const unsigned char *header, ssize_t got, off_t *size)
{
    if (got < 0) return 0;
    if (got < 4096) { *size = got; return 1; }
    uint64_t guess = 4096;
    if (!memcmp(header, "DBPF", 4)) {
        uint64_t index_end = (uint64_t)package_u32(header + 40) + package_u32(header + 44);
        if (index_end > guess) guess = index_end;
    }
    unsigned char byte;
    uint64_t low = 4096, high = guess;
    for (;;) {
        ssize_t n = package_direct_pread(fd, &byte, 1, (off_t)high);
        if (n < 0) return 0;
        if (!n) break;
        low = high + 1;
        if (high > (uint64_t)INT64_MAX / 2) return 0;
        high *= 2;
    }
    /* A DBPF index normally ends exactly at EOF: prove it in two byte probes. */
    if (high > low && package_direct_pread(fd, &byte, 1, (off_t)(high - 1)) == 1) {
        *size = (off_t)high; return 1;
    }
    while (low < high) {
        uint64_t middle = low + (high - low) / 2;
        ssize_t n = package_direct_pread(fd, &byte, 1, (off_t)middle);
        if (n < 0) return 0;
        if (n) low = middle + 1; else high = middle;
    }
    *size = (off_t)low;
    return 1;
}

/* Reuse the enumeration probe for the first real read. Otherwise checking
 * 1000 mods adds 1000 FUSE opens and header reads to startup. Keep a bounded
 * pool, leaving descriptor room for the rest of the engine on older Android. */
static void package_keep_probe(package_path *p, int fd, const unsigned char *bytes, ssize_t got)
{
    if (!package_probe_limit) {
        struct rlimit limit;
        unsigned available = !getrlimit(RLIMIT_NOFILE, &limit) && limit.rlim_cur < 8192
            ? (limit.rlim_cur >= 4 ? (unsigned)limit.rlim_cur / 4 : 1) : 2048;
        package_probe_limit = available;
    }
    if (p->probe_fd >= 0) {
        close(p->probe_fd); free(p->prefix);
        void_fs_fd_closed();
        package_probes[p->probe_slot] = NULL;
    }
    unsigned slot = package_probe_next++ % package_probe_limit;
    package_path *old = package_probes[slot];
    if (old) { close(old->probe_fd); free(old->prefix); void_fs_fd_closed(); old->probe_fd = old->probe_slot = -1; old->prefix = NULL; old->prefix_size = 0; }
    p->probe_fd = fd; p->probe_slot = (int)slot; p->prefix = NULL; p->prefix_size = 0;
    if (fd >= 0) void_fs_fd_opened();
    if (got > 0 && (p->prefix = malloc((size_t)got))) { memcpy(p->prefix, bytes, (size_t)got); p->prefix_size = (size_t)got; }
    package_probes[slot] = p;
}

static int package_take_probe(const char *path, unsigned char **prefix, size_t *size)
{
    package_path *p = package_record(path, 0);
    if (!p || p->created || p->probe_fd < 0) return -1;
    struct stat identity;
    if (!p->checked || fstat(p->probe_fd, &identity) ||
            !package_metadata_equal(&identity, &p->checked_stat)) {
        /* Cached bytes must follow the same metadata key as the verdict. */
        damaged_package_remove(path);
        package_forget(path);
        return -1;
    }
    int fd = p->probe_fd;
    *prefix = p->prefix; *size = p->prefix_size;
    package_probes[p->probe_slot] = NULL;
    p->probe_fd = p->probe_slot = -1; p->prefix = NULL; p->prefix_size = 0;
    return fd;
}

static void package_forget(const char *path)
{
    package_path *p = package_record(path, 0);
    if (!p) return;
    if (p->probe_fd >= 0) {
        close(p->probe_fd); free(p->prefix);
        void_fs_fd_closed();
        package_probes[p->probe_slot] = NULL;
        p->probe_fd = p->probe_slot = -1; p->prefix = NULL; p->prefix_size = 0;
    }
    ++p->mutation;
    p->checked = 0; p->direct_size = -1; p->unusable = 0; p->damaged_candidate = 0;
}

static int package_cached_metadata(const char *path, int fd, const struct stat *result,
    struct stat *identity, struct stat *current)
{
    if (fd >= 0) {
        if (fstat(fd, identity)) return 0;
        *current = *identity;
        return 1;
    }
    if (result) *identity = *result;
    else if (stat(path, identity)) return 0;
    return !stat(path, current);
}

/* One header probe per imported package, including enumeration before open.
 * Only suspicious files need a kernel refresh. Never issue statx on API <30:
 * those app seccomp filters may kill the process rather than return ENOSYS. */
static int package_prepare(const char *path, int fd, struct stat *result, off_t *direct_result)
{
    if (direct_result) *direct_result = -1;
    if (result && !S_ISREG(result->st_mode)) return 0;
    if (!profile_package(path)) return 0;
    package_path *p = package_record(path, 1);
    if (p && p->created) return 0;
    if (p && p->checked) {
        struct stat identity, current;
        int ok = package_cached_metadata(path, fd, result, &identity, &current);
        if (ok && package_metadata_equal(&identity, &p->checked_stat) &&
                package_metadata_equal(&current, &p->checked_stat)) {
            if (result) package_fix_stat(path, result);
            if (direct_result) *direct_result = p->direct_size;
            return p->unusable;
        }
        /* A changed input is no longer evidence for the old diagnosis. */
        damaged_package_remove(path);
        package_forget(path);
    }
    int own_fd = fd < 0;
    struct stat st, before = {0};
    unsigned char header[4096];
    size_t probe_size = downloads_package(path) ? sizeof header : 96;
    ssize_t got = -1, notice_got = -1;
    int saw_dbpf = 0;
    off_t old_size = -1;
    int direct = 0;
    off_t measured = -1;
    uint64_t mutation = p ? p->mutation : 0;
    /* Caller outputs and package/handle fields remain untouched while the machine is released. */
    struct stat requested = {0};
    if (result) requested = *result;
    void_blocking_begin();
    if (own_fd) fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd >= 0 && !fstat(fd, &st) && S_ISREG(st.st_mode)) {
        before = st;
        old_size = st.st_size;
        got = pread(fd, header, probe_size, 0);
        notice_got = got;
        saw_dbpf |= got >= 4 && !memcmp(header, "DBPF", 4);
        if (package_incomplete(header, got, st.st_size)) {
#ifdef __ANDROID__
            if (package_statx_allowed()) {
                struct statx sx;
                syscall(__NR_statx, fd, "", AT_EMPTY_PATH | AT_STATX_FORCE_SYNC, STATX_SIZE, &sx);
            }
#endif
            fstat(fd, &st);
            /* Some Android 4.14 FUSE/sdcardfs stacks ignore FORCE_SYNC.
             * An atime-only SETATTR asks the daemon for the current inode
             * attributes without changing contents, length or mtime. */
            if (st.st_size == old_size && package_incomplete(header, got, st.st_size)) {
                struct timespec times[2] = {{0, UTIME_NOW}, {0, UTIME_OMIT}};
                if (!futimens(fd, times)) fstat(fd, &st);
            }
            got = pread(fd, header, probe_size, 0);
            notice_got = got;
            saw_dbpf |= got >= 4 && !memcmp(header, "DBPF", 4);
            if (package_incomplete(header, got, st.st_size)) {
                char descriptor[64];
                snprintf(descriptor, sizeof descriptor, "/proc/self/fd/%d", fd);
                int bypass = open(own_fd ? path : descriptor, O_RDONLY | O_CLOEXEC | O_DIRECT);
                struct stat probe_st;
                if (bypass >= 0 && (fstat(bypass, &probe_st) ||
                        probe_st.st_dev != st.st_dev || probe_st.st_ino != st.st_ino)) {
                    close(bypass); bypass = -1;
                }
                if (bypass >= 0) {
                    ssize_t actual = package_direct_pread(bypass, header, sizeof header, 0);
                    /* This read overwrites header even if direct measurement fails.
                     * Never diagnose its partial/error bytes using an earlier read's length. */
                    notice_got = actual;
                    saw_dbpf |= actual >= 4 && !memcmp(header, "DBPF", 4);
                    if (package_measure_direct(bypass, header, actual, &measured) &&
                            (measured != st.st_size || actual > got)) {
                        direct = 1; st.st_size = measured; got = actual;
                        if (own_fd) { close(fd); fd = bypass; bypass = -1; }
                    }
                    if (bypass >= 0) close(bypass);
                }
            }
        }
    }
    struct stat identity, current;
    int same_fd = old_size >= 0 && !fstat(fd, &identity) &&
        identity.st_dev == st.st_dev && identity.st_ino == st.st_ino;
    /* A refresh can outlive a rename. Keep the measurement on the open
     * descriptor but never publish the old inode's size under the new name. */
    int refresh = same_fd && (direct || st.st_size != old_size);
    int cacheable = same_fd &&
        (!own_fd && !refresh ? (current = identity, 1) : !stat(path, &current)) &&
        current.st_dev == st.st_dev && current.st_ino == st.st_ino &&
        (!own_fd || !result || (requested.st_dev == st.st_dev && requested.st_ino == st.st_ino));
    void_blocking_end();
    /* Another guest operation may have truncated, written, removed or re-created this input. */
    if (p && (p->mutation != mutation || p->created)) {
        if (own_fd && fd >= 0) close(fd);
        return 0;
    }
    if (!cacheable) {
        if (!own_fd && same_fd && direct && direct_result) *direct_result = measured;
        if (same_fd && refresh) {
            dircache_changed(path);
            void_readcache_changed(path);
        }
        if (own_fd && fd >= 0) close(fd);
        package_forget(path);
        return 0;
    }
    if (direct_result && direct) *direct_result = measured;
    if (p) {
        off_t expected = before.st_size < (off_t)probe_size ? before.st_size : (off_t)probe_size;
        p->checked = notice_got >= 4 && notice_got >= expected &&
            (!saw_dbpf || !memcmp(header, "DBPF", 4)) && package_metadata_equal(&before, &identity) &&
            package_metadata_equal(&identity, &current);
        p->dev = st.st_dev; p->ino = st.st_ino;
        p->checked_stat = identity;
        /* Only complete magic from a metadata-stable read may support a notice.
         * The enumeration rejection below is the sole publication point. */
        p->damaged_candidate = !saw_dbpf &&
            damaged_probe_candidate(&before, &identity, &current, header, notice_got, probe_size);
        if (notice_got >= 4) memcpy(p->damaged_magic, header, 4);
        if (direct) p->direct_size = measured;
    }
    if (saw_dbpf) damaged_package_remove(path);
    if (own_fd && fd >= 0) {
        if (p && old_size >= 0 && downloads_package(path)) package_keep_probe(p, fd, header, got);
        else close(fd);
    }
    if (old_size < 0) return 0;
    if (st.st_size != old_size) {
        dircache_changed(path);
        void_readcache_changed(path);
        dircache_refreshed(path, &st);
        void_log("[packages] refreshed %lld -> %lld: %s", (long long)old_size, (long long)st.st_size, path);
    }
    if (result) *result = st;
    int unusable = 0;
    if (downloads_package(path)) {
        const char *reason = got >= 12 && !memcmp(header, "DBPF", 4) && package_u32(header + 4) == 2
            ? "DBPF 2.x (The Sims 3/4)"
            : package_incomplete(header, got, st.st_size) ? "incomplete (index outside the file)"
            : st.st_size == 96 && !memcmp(header, "DBPF", 4) && !package_u32(header + 36) ? "empty 96-byte package"
            : got >= 96 && memcmp(header, "DBPF", 4) ? "not a DBPF package"
            : got >= 96 && package_u32(header + 4) != 1 ? "unsupported DBPF version"
            : got >= 96 && !package_u32(header + 36) ? "empty package (no index entries)"
            : got >= 96 && !memcmp(header, "DBPF", 4) && package_u32(header + 32) == 7 && !package_u32(header + 60)
                ? "unsupported DBPF index 7.0" : NULL;
        unusable = reason != NULL;
        if (p) p->unusable = unusable;
        if (reason && package_warnings < 20) { ++package_warnings; void_log("[downloads] %s: %s", reason, path); }
    }
    return unusable;
}

/* ----------------------------------------------------------- file objects */
typedef struct file_t {
    int fd;
    int std_stream;       /* 0 none, 1 stdin, 2 stdout, 3 stderr */
    int is_dir;
    char *host_path;
    int delete_on_close;
    int writable;         /* counted in the directory cache's writers */
    int game_readonly;    /* guest requested writes to an existing original */
    int mod_readonly;     /* existing Downloads input, including empty files */
    int direct_read_fd;
    off_t direct_size;    /* inode identity follows retained handles across rename */
    unsigned char *package_prefix;
    size_t package_prefix_size;
    char line[512];       /* buffered guest console output */
    size_t line_len;
    /* Sequential WriteFile data not yet handed to the file system (see
     * file_flush): the game saves a package in thousands of small writes,
     * each a ~0.25 ms MediaProvider round trip on FUSE. */
    uint8_t *wbuf;
    uint32_t wlen;
    int werr;             /* errno of a failed flush, reported once */
    struct file_t *wnext; /* the dirty list */
    int wlisted;
    uint64_t path_key;    /* readcache.c: the host path's hash (0: no path) */
    int cached_reads;     /* readable: small reads go through readcache.c */
    /* Not opened yet (fd -1): create_file_uncounted defers the open of an
     * existing file to its first read or write (file_open_now). */
    int lazy;
    int lazy_flags;       /* open(2) flags for then */
    off_t lazy_pos;       /* the file position until then */
    uint64_t neighborhood_pending; /* mutation sequence of this handle's last write, not open mode */
    int cache_wrote;      /* wrote into readcache.c's blocks: written back when closed */
    int gallery_snapshot; /* CreateFile with write access, never the CopyFile template path */
    int gallery_written;  /* at least one successful nonempty WriteFile */
    int gallery_write_failed; /* sticky, including errors already reported to the guest */
    const zm_entry *zip_entry;
    struct file_t *file_next;
} file_t;

#define WBUF_CAP (256u << 10)
static file_t *dirty_files;           /* handles holding buffered writes (machine held) */
static file_t *live_files;            /* machine held; identities follow renamed paths */
static int file_handles_ready;        /* published by the first guest file open */
static pthread_mutex_t zip_copy_lock = PTHREAD_MUTEX_INITIALIZER;

static void file_package_stat(file_t *f, struct stat *st)
{
    if (f->direct_size >= 0 && st->st_size < f->direct_size) st->st_size = f->direct_size;
}

static void file_package_truncated(const char *path, int fd)
{
    struct stat target;
    if (!fstat(fd, &target)) for (file_t *f = live_files; f; f = f->file_next) {
        struct stat opened;
        int same = f->lazy ? !strcmp(f->host_path, path) : f->fd >= 0 && !fstat(f->fd, &opened) &&
            opened.st_dev == target.st_dev && opened.st_ino == target.st_ino;
        if (same && f->direct_size >= 0) f->direct_size = 0;
    }
    package_forget(path);
}

/* All save state is protected by the guest machine, including the lifecycle query.
 * Package renames are intermediate publications. The game's successful whole-Save
 * result, followed by flushing and syncing, commits all neighborhood/lot/character
 * writes. Later neighborhood mutations invalidate it before doing I/O.
 * Deleting obsolete TempDBSegmentPackedFile scratch files is only cleanup.
 * Only unpublished live neighborhood writes block clean-on-background. Retained
 * compaction handles are not pending saves. Active shared writable views block it
 * while their inode is still linked (stores bypass WriteFile).
 * Revoking a previously clean marker must succeed BEFORE another mutation proceeds.
 */
static int neighborhood_saved, neighborhood_clean, neighborhood_inflight;
static uint64_t neighborhood_last_save, neighborhood_last_mutation;
static uint64_t neighborhood_sequence, neighborhood_save_sequence;
static void neighborhood_install_save_signal(void);
static void neighborhood_save_post(void);
static void_fn neighborhood_original_post;
static char neighborhood_mutation_path[1200];
typedef struct neighborhood_view {
    uint32_t address;
    int fd;
    struct neighborhood_view *next;
} neighborhood_view;
static neighborhood_view *neighborhood_views;

static uint64_t neighborhood_millis(void)
{
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (uint64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

static int neighborhood_mapping_count(void)
{
    int count = 0;
    for (neighborhood_view *v = neighborhood_views; v; v = v->next) {
        struct stat st;
        if (fstat(v->fd, &st) || st.st_nlink) ++count;
    }
    return count;
}

static int neighborhood_path(const char *path)
{
    const char *suffix = s2_edition()->neighborhoods;
    size_t root = strlen(data_root), n = strlen(suffix);
    return path && root && strlen(path) >= root + n && !strncmp(path, data_root, root)
        && !strncasecmp(path + root, suffix, n) && (!path[root + n] || path[root + n] == '/');
}

static int neighborhood_scratch(const char *path)
{
    const char *name = path ? strrchr(path, '/') : NULL;
    return name && !strncasecmp(name + 1, "TempDBSegmentPackedFile", 23);
}

static int neighborhood_marker(const char *state)
{
    char temp[1200], marker[1200];
    snprintf(temp, sizeof temp, "%s/Backups/Neighborhoods.session.native.tmp", data_root);
    snprintf(marker, sizeof marker, "%s/Backups/Neighborhoods.session.properties", data_root);
    int fd = open(temp, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC | O_NOFOLLOW, 0664);
    if (fd < 0) return 0;
    char text[32];
    int size = snprintf(text, sizeof text, "state=%s\n", state);
    int ok = write(fd, text, (size_t)size) == size && !fsync(fd);
    if (close(fd)) ok = 0;
    if (ok) ok = !rename(temp, marker);
    if (!ok) unlink(temp);
    return ok;
}

static int neighborhood_mutation(const char *path, file_t *file)
{
    if (!neighborhood_path(path) && !(path_below(path, data_root) && neighborhood_scratch(path))) return 1;
    neighborhood_install_save_signal();
    if (neighborhood_clean) {
        if (!neighborhood_marker("running")) {
            void_set_last_error(ERROR_ACCESS_DENIED_);
            void_log("[files] cannot invalidate clean neighborhood session; write refused");
            return 0;
        }
        neighborhood_clean = 0;
    }
    neighborhood_saved = 0;
    neighborhood_last_mutation = neighborhood_millis();
    snprintf(neighborhood_mutation_path, sizeof neighborhood_mutation_path, "%s", path ? path : "(input)");
    ++neighborhood_sequence;
    if (file) file->neighborhood_pending = neighborhood_sequence;
    return 1;
}

/* The last DBPF publication in the save sequence is the candidate commit; it
 * remains valid only while no later neighborhood/scratch write has begun.
 */
static void neighborhood_publish(const char *from, const char *to, int durable)
{
    size_t size = to ? strlen(to) : 0;
    if (!durable || !neighborhood_path(to) || !neighborhood_scratch(from)
            || size < 8 || strcasecmp(to + size - 8, ".package")) return;
    for (file_t *f = live_files; f; f = f->file_next)
        if (f->host_path && !strcmp(f->host_path, to)) f->neighborhood_pending = 0;
    neighborhood_install_save_signal();
    // A package publication is only one phase: the character files are written
    // directly afterwards. The game's successful whole-Save result commits it.
    void_log("[files] neighborhood package published: %s (sequence=%llu)", to,
        (unsigned long long)neighborhood_sequence);
}

#ifdef VOID_ANDROID_APP
/* Input can change the lot without touching a save file. Conservatively require
 * a new completed save after subsequent interaction, and rearm on foreground
 * before simulation resumes following a clean background transition. */
int void_files_neighborhood_active(int interaction)
{
    if (!__atomic_load_n(&file_handles_ready, __ATOMIC_ACQUIRE)) return 1;
    void_machine_enter();
    int ok = !neighborhood_clean || neighborhood_marker("running");
    if (ok && (interaction || neighborhood_clean)) {
        neighborhood_clean = neighborhood_saved = 0;
        neighborhood_last_mutation = neighborhood_millis();
        snprintf(neighborhood_mutation_path, sizeof neighborhood_mutation_path, "%s",
            interaction ? "(interaction after save; possible unsaved state)" : "(foreground simulation resumed)");
    }
    if (!ok) void_log("[files] cannot rearm neighborhood session before activity resumes");
    void_machine_leave();
    return ok;
}
JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeNeighborhoodActive(JNIEnv *env, jclass cls, jboolean interaction)
{
    (void)env;(void)cls;
    return void_files_neighborhood_active(interaction!=0)?JNI_TRUE:JNI_FALSE;
}

JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeNeighborhoodInput(JNIEnv *env, jclass cls, jstring source)
{
    if (!__atomic_load_n(&file_handles_ready, __ATOMIC_ACQUIRE)) return JNI_TRUE;
    const char *reason = source ? (*env)->GetStringUTFChars(env, source, NULL) : NULL;
    if (!reason) return JNI_FALSE;
    // Keep the gate and source publication in one machine transaction.
    void_machine_enter();
    int candidate = neighborhood_saved || neighborhood_clean;
    int ok = !neighborhood_clean || neighborhood_marker("running");
    if (ok) {
        neighborhood_clean = neighborhood_saved = 0;
        neighborhood_last_mutation = neighborhood_millis();
        snprintf(neighborhood_mutation_path, sizeof neighborhood_mutation_path, "player %s", reason);
        if (candidate) void_log("[files] neighborhood player input invalidated save: %s", reason);
    }
    void_machine_leave();
    (*env)->ReleaseStringUTFChars(env, source, reason);
    (void)cls;
    return ok ? JNI_TRUE : JNI_FALSE;
}

JNIEXPORT jboolean JNICALL Java_org_sims2_port_GameActivity_nativeNeighborhoodBackground(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
    int complete = 0;
    if (!__atomic_load_n(&file_handles_ready, __ATOMIC_ACQUIRE)) {
        void_log("[files] neighborhood background: handles not initialized");
        return JNI_FALSE;
    }
    void_machine_enter();
    int pending = 0, historical = 0, mapped = neighborhood_mapping_count();
    const char *pending_path = "";
    for (file_t *f = live_files; f; f = f->file_next) {
        if (!neighborhood_path(f->host_path) || neighborhood_scratch(f->host_path)) continue;
        if (f->neighborhood_pending > neighborhood_save_sequence || f->wlen || f->werr || f->gallery_write_failed) {
            ++pending;
            pending_path = f->host_path;
        } else if (f->neighborhood_pending) ++historical;
    }
    if (neighborhood_saved && !mapped && !neighborhood_inflight && !pending) {
        complete = neighborhood_clean || neighborhood_marker("clean");
        if (complete && !neighborhood_clean) {
            neighborhood_clean = 1;
            void_log("[files] neighborhood session clean on background after completed save");
        }
    }
    void_log("[files] neighborhood background: clean=%d saved=%d last_save_ms=%llu last_mutation_ms=%llu mutation=%s pending=%d pending_path=%s mappings=%d inflight=%d historical=%d save_sequence=%llu sequence=%llu",
        complete, neighborhood_saved, (unsigned long long)neighborhood_last_save,
        (unsigned long long)neighborhood_last_mutation, neighborhood_mutation_path,
        pending, pending_path, mapped, neighborhood_inflight, historical,
        (unsigned long long)neighborhood_save_sequence, (unsigned long long)neighborhood_sequence);
    void_machine_leave();
    return complete ? JNI_TRUE : JNI_FALSE;
}
#endif

/* Write the buffered data at the descriptor's position: every operation
 * that reads or moves that position flushes first, so it is still where
 * the first buffered byte belongs. Returns 0, or -1 with errno set. */
static int file_flush(file_t *f)
{
    if (!f || !f->wlen) return 0;
    VSTAT_BEGIN(start);
    uint32_t done = 0;
    int rc = 0;
    while (done < f->wlen) {
        ssize_t n = write(f->fd, f->wbuf + done, f->wlen - done);
        if (n < 0) {
            if (errno == EINTR) continue;
            f->werr = errno;
            rc = -1;
            break;
        }
        if (n == 0) { f->werr = ENOSPC; rc = -1; break; }
        done += (uint32_t)n;
    }
    VSTAT_END(start, VS_WRITE, done);
    f->wlen = 0;
    if (done && f->path_key) void_readcache_changed_key(f->path_key);
    if (rc) f->gallery_write_failed = 1;
    if (rc) { errno = f->werr; void_log("[files] buffered write to %s failed: %s", f->host_path ? f->host_path : "?", strerror(f->werr)); }
    return rc;
}

/* Combine the two 32-bit halves of the Win32 OVERLAPPED file offset. */
static off_t overlapped_offset(uint32_t overlapped)
{
    uint64_t at = (uint64_t)MEM32(overlapped + 8) | ((uint64_t)MEM32(overlapped + 12) << 32);
    return (off_t)at;
}

/* Where the next byte goes: the descriptor's position plus the buffered bytes. */
static off_t file_logical_position(file_t *f)
{
    off_t pos = lseek(f->fd, 0, SEEK_CUR);
    return pos < 0 ? pos : pos + (off_t)f->wlen;
}

/* A seek that leaves the position where it is (a "tell", or a seek to the
 * current end of the buffered data) keeps the buffer: the game asks for the
 * position between its small writes while saving a package. Returns the
 * position, or -1 when the seek moves (the caller flushes then seeks). */
static off_t file_seek_in_place(file_t *f, int64_t distance, int whence)
{
    if (!f->wlen) return -1;
    off_t logical = file_logical_position(f);
    if (logical < 0) return -1;
    if (whence == SEEK_CUR && distance == 0) return logical;
    if (whence == SEEK_SET && distance == (int64_t)logical) return logical;
    return -1;
}

/* Before anything another handle or a path can observe. */
static int files_flush_all(void)
{
    int ok = 1;
    file_t **link = &dirty_files;
    while (*link) {
        file_t *f = *link;
        if (file_flush(f)) ok = 0;
        f->wlisted = 0;
        *link = f->wnext;
        f->wnext = NULL;
    }
    return ok;
}

/* Return an errno and measure only time spent in the sync syscall. */
static int sync_file_data(int fd, uint64_t *ns)
{
    uint64_t start = ns ? void_stat_now() : 0;
    int result;
    do { result = fsync(fd); } while (result < 0 && errno == EINTR);
    int error = result < 0 ? errno : 0;
    /* These say that the storage has no fsync at all, not that data was lost;
     * a save must not fail there. EIO, ENOSPC, EDQUOT and the rest are real. */
    if (error == EINVAL || error == ENOSYS || error == EOPNOTSUPP) error = 0;
    if (ns) *ns += void_stat_now() - start;
    return error;
}

static void log_sync_failure_once(int *logged, const char *operation, int error)
{
    if (error && !__atomic_exchange_n(logged, 1, __ATOMIC_RELAXED))
        void_log("[files] %s failed: %s", operation, strerror(error));
}

static int files_flush_writes(void)
{
    int ok = files_flush_all();
    void_readcache_flush_all();
    return ok;
}

static int file_can_sync(const file_t *f)
{
    return f->fd >= 0 && !f->is_dir && (f->lazy_flags & O_ACCMODE) != O_RDONLY;
}

/* A09C5A89 returns the message server at A10F519C. Every post in the normal
 * Save result path is an indirect call through server vtable slot 10, so a
 * dispatch wrapper observes it without changing generated code or guest data.
 * A0C360C9 posts 6CCE5438 only after hood and lot result messages exist; this
 * is the same verified result chain used by sims2_safe_quit.c, including the
 * character writes that follow the lot's DBPF rename.
 */
static void neighborhood_install_save_signal(void)
{
    uint32_t global=s2_save_signal_server_global();
    if(!global && !s2_is_stories())global=0xA10F519Cu;
    if (neighborhood_original_post || !global || !void_vm_readable(global,4)) return;
    uint32_t server = MEM32(global);
    if (!server || !void_vm_readable(server, 4)) return;
    uint32_t table = MEM32(server);
    if (!table || !void_vm_readable(table, 0x14)) return;
    uint32_t target = MEM32(table + 0x10);
    void_fn original = void_dispatch_find(target);
    if (!original || original == neighborhood_save_post) return;
    neighborhood_original_post = original;
    void_dispatch_add(target, neighborhood_save_post);
    void_log("[files] installed normal Save completion signal: post=%08x", target);
}

static void neighborhood_save_post(void)
{
    int completion = 0, success = 0;
    uint32_t caller = g_cur_func, message = ARG(0), hood = 0, lot = 0;
    int stories_result=s2_save_signal_result(caller,g_ecx,g_ebp,message);
    if(stories_result>=0){
        completion=1;success=stories_result;
        void_log("[files] Stories whole Save result: edition=%s caller=%08x success=%d",s2_edition()->distribution,caller,success);
    }
    if ((caller == 0xA0C31A9Eu || caller == 0xA0C31AA2u)
            && message && void_vm_readable(message, 0x28)
            && MEM32(message) == 0xA0DA4064u && MEM32(message + 0xc) == 0x6CCE5438u
            && void_vm_readable(g_ebp, 0x74)) {
        completion = 1;
        hood = MEM32(g_ebp + 0x70);
        lot = MEM32(g_ebp + 0x44);
        uint32_t manager = g_edi - 4;
        uint32_t hood14 = 0xffffffffu, lot14 = 0xffffffffu, lot18 = 0xffffffffu;
        uint32_t manager_mode = void_vm_readable(manager, 0x18) ? MEM32(manager + 0x14) : 0xffffffffu;
        if (hood && lot && void_vm_readable(hood, 0x28) && void_vm_readable(lot, 0x28)) {
            hood14 = MEM32(hood + 0x14);
            lot14 = MEM32(lot + 0x14);
            lot18 = MEM32(lot + 0x18);
            success = MEM32(hood) == 0xA0DA4064u && MEM32(lot) == 0xA0DA4064u
                && MEM32(hood + 0xc) == 0xED51D9B3u && MEM32(lot + 0xc) == 0x2D0D20ADu
                && MEM32(hood + 0x24) == lot && hood14 == 1
                && lot14 == 1 && lot18 == 1;
        }
        void_log("[files] normal Save result: caller=%08x success=%d hood=%08x lot=%08x hood14=%08x lot14=%08x lot18=%08x manager_mode=%08x",
            caller, success, hood, lot, hood14, lot14, lot18, manager_mode);
    }
    neighborhood_original_post(); // Preserve the original queueing and guest ABI.
    if (completion) void_files_neighborhood_save_result(success);
}

/* Both editions reach this only after the original whole-Save result. */
void void_files_neighborhood_save_result(int success)
{
    neighborhood_saved = 0;
    void_log("[files] normal Save completion: edition=%s success=%d",
        s2_edition()->distribution, success);
    if (!success) return;
    void_regs registers;
    void_regs_save(&registers);
    int durable = files_flush_writes() && !neighborhood_mapping_count() && !neighborhood_inflight;
    for (file_t *f = live_files; f; f = f->file_next) {
        if (!neighborhood_path(f->host_path) || neighborhood_scratch(f->host_path)) continue;
        if (f->werr || f->wlen || f->gallery_write_failed) durable = 0;
        if (file_can_sync(f) && sync_file_data(f->fd, NULL)) durable = 0;
    }
    if (durable) {
        neighborhood_saved = 1;
        neighborhood_last_save = neighborhood_millis();
        neighborhood_save_sequence = neighborhood_sequence;
        void_log("[files] neighborhood save complete: game Save finished (sequence=%llu)",
            (unsigned long long)neighborhood_save_sequence);
    } else void_log("[files] normal Save result not durable; keeping neighborhood session running");
    void_regs_load(&registers);
}

int void_files_flush_on_exit(void)
{
    if (!__atomic_load_n(&file_handles_ready, __ATOMIC_ACQUIRE)) return 1;
    void_machine_enter();
    int ok = files_flush_writes();
    for (file_t *f = live_files; f; f = f->file_next) {
        if (!file_can_sync(f)) continue;
        int error = sync_file_data(f->fd, NULL);
        if (error) {
            void_log("[files] exit flush of %s failed: %s", f->host_path, strerror(error));
            ok = 0;
        }
        if (f->werr) ok = 0;
    }
    void_machine_leave();
    return ok;
}

void void_files_flush_for_pause(void)
{
    static int sync_failed;
    uint64_t ns = 0;
    size_t count = 0;
    if (__atomic_load_n(&file_handles_ready, __ATOMIC_ACQUIRE)) {
        void_machine_enter();
        files_flush_writes();
        size_t capacity = 0;
        for (file_t *f = live_files; f; f = f->file_next)
            if (file_can_sync(f)) ++capacity;
        int *fds = capacity ? calloc(capacity, sizeof *fds) : NULL;
        for (file_t *f = live_files; f; f = f->file_next) {
            if (!file_can_sync(f)) continue;
            int fd = fds ? fcntl(f->fd, F_DUPFD_CLOEXEC, 0) : -1;
            if (fd >= 0) {
                fds[count++] = fd;
            } else {
                /* Still sync if memory or the process's fd table is full. */
                log_sync_failure_once(&sync_failed, "pause fsync", sync_file_data(f->fd, &ns));
            }
        }
        void_machine_leave();

        /* A duplicate keeps the inode pinned if the game closes or renames
         * the handle after resume. Keep the machine free during storage I/O. */
        for (size_t i = 0; i < count; ++i) {
            log_sync_failure_once(&sync_failed, "pause fsync", sync_file_data(fds[i], &ns));
            close(fds[i]);
        }
        free(fds);
    }
    VLOG("[files] pause fsync %.3f ms", ns / 1000000.0);
}

static void file_unlist(file_t *f)
{
    if (!f->wlisted) return;
    for (file_t **link = &dirty_files; *link; link = &(*link)->wnext)
        if (*link == f) { *link = f->wnext; break; }
    f->wnext = NULL;
    f->wlisted = 0;
}

int s2_gallery_marker_name(const char *name)
{
    return name && !strcmp(name, ".nomedia");
}

/* Match the Java walk: game/image or game/Neighborhoods/hood/image. */
static int gallery_image_folder(const char *path)
{
    if (!path_below(path, data_root)) return 0;
    const char *relative = path + strlen(data_root);
    const char *publishers[] = { "/Documents/EA Games/", "/Documents/Electronic Arts/" };
    const char *game = NULL;
    for (unsigned i = 0; i < sizeof publishers / sizeof publishers[0]; ++i)
        if (!strncasecmp(relative, publishers[i], strlen(publishers[i])))
            game = relative + strlen(publishers[i]);
    if (!game || !*game) return 0;
    const char *folder = strchr(game, '/');
    if (!folder || folder == game) return 0;
    ++folder;
    if (!strncasecmp(folder, "Neighborhoods/", 14)) {
        const char *hood = folder + 14;
        folder = strchr(hood, '/');
        if (!folder || folder == hood) return 0;
        ++folder;
    }
    static const char *names[] = { "SC4Terrains", "Paintings", "Thumbnails", "Storytelling" };
    for (unsigned i = 0; i < sizeof names / sizeof names[0]; ++i)
        if (!strcasecmp(folder, names[i])) return 1;
    return 0;
}

static void gallery_mark_directory(const char *path)
{
    char resolved[4096], root[4096], marker[4096];
    if (!gallery_image_folder(path) || !realpath(path, resolved) ||
            !realpath(data_root, root) || !path_below(resolved, root)) return;
    if (snprintf(marker, sizeof marker, "%s/.nomedia", resolved) >= (int)sizeof marker) return;
    int fd = open(marker, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0664);
    if (fd >= 0) close(fd);
    /* Markers are deliberately absent from the guest directory cache. */
}

static int gallery_snapshot_path(const char *path)
{
    if (!path_below(path, data_root)) return 0;
    const char *name = strrchr(path, '/');
    if (!name || strncasecmp(name + 1, "snapshot_", 9)) return 0;
    size_t length = strlen(name + 1);
    if (length <= 13 || strcasecmp(name + 1 + length - 4, ".jpg")) return 0;
    const char *parent = name;
    while (parent > path && parent[-1] != '/') --parent;
    char folder[4096];
    if ((size_t)(name - path) >= sizeof folder) return 0;
    memcpy(folder, path, (size_t)(name - path));
    folder[name - path] = 0;
    return gallery_image_folder(folder) && (size_t)(name - parent) == strlen("Storytelling") &&
        !strncasecmp(parent, "Storytelling", strlen("Storytelling"));
}

#define GALLERY_MAX_BYTES (8u << 20)
#define GALLERY_COMPARE_LIMIT (8u << 20)
#define GALLERY_MAX_NAMES 100u

static void gallery_export_failure(const char *reason)
{
    void_log("[gallery] snapshot export failed: %.120s", reason);
}

/* Capture bounded, immutable bytes from the inode owned by this handle. */
static unsigned char *gallery_read_snapshot(file_t *f, size_t *size)
{
    struct stat identity, input, after;
    char source[4096], root[4096];
    const char *failure = "source identity changed";
    unsigned char *bytes = NULL;
    int in = -1;
    if (fstat(f->fd, &identity) || !realpath(f->host_path, source) ||
            !realpath(data_root, root) || !path_below(source, root)) goto failed;
    in = open(source, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (in < 0 || fstat(in, &input) || !S_ISREG(input.st_mode) ||
            input.st_dev != identity.st_dev || input.st_ino != identity.st_ino) goto failed;
    failure = "source JPEG size outside 4 bytes..8 MiB";
    if (input.st_size < 4 || input.st_size > GALLERY_MAX_BYTES) goto failed;
    *size = (size_t)input.st_size;
    failure = "source snapshot allocation failed";
    bytes = malloc(*size);
    if (!bytes) goto failed;
    failure = "source snapshot read failed";
    for (size_t at = 0; at < *size;) {
        ssize_t got = pread(in, bytes + at, *size - at, (off_t)at);
        if (got < 0 && errno == EINTR) continue;
        if (got <= 0) goto failed;
        at += (size_t)got;
    }
    failure = "source snapshot changed while reading";
    if (fstat(in, &after) || after.st_size != input.st_size ||
            after.st_mtim.tv_sec != input.st_mtim.tv_sec || after.st_mtim.tv_nsec != input.st_mtim.tv_nsec)
        goto failed;
    failure = "incomplete source JPEG";
    if (bytes[0] != 0xff || bytes[1] != 0xd8 || bytes[*size - 2] != 0xff || bytes[*size - 1] != 0xd9)
        goto failed;
    if (close(in)) { in = -1; failure = "source read descriptor close failed"; goto failed; }
    return bytes;
failed:
    if (in >= 0) close(in);
    free(bytes);
    gallery_export_failure(failure);
    return NULL;
}

static void gallery_unique_name(char *name, size_t capacity, const char *original)
{
    static unsigned serial;
    struct timespec now = {0};
    clock_gettime(CLOCK_REALTIME, &now);
    unsigned long long millis = (unsigned long long)now.tv_sec * 1000u + (unsigned long long)now.tv_nsec / 1000000u;
    snprintf(name, capacity, "%.*s_%llu_%u.jpg", (int)strlen(original) - 4, original, millis, ++serial);
}

/* A pending name is never a public JPEG. Only remove the inode we created. */
static void gallery_unlink_part(int directory, const char *part, const struct stat *owned)
{
    struct stat current;
    if (!fstatat(directory, part, &current, AT_SYMLINK_NOFOLLOW) &&
            current.st_dev == owned->st_dev && current.st_ino == owned->st_ino)
        unlinkat(directory, part, 0);
}

/* Keep lookup and publication anchored to the same album descriptor. */
static int gallery_publish(int directory, const char *part, const char *name)
{
    int result = (int)syscall(SYS_renameat2, directory, part, directory, name, 1u); /* RENAME_NOREPLACE */
    if (!result) return 0;
    if (errno != EINVAL && errno != ENOSYS && errno != EPERM) return -1;
    struct stat target;
    if (!fstatat(directory, name, &target, AT_SYMLINK_NOFOLLOW)) { errno = EEXIST; return -1; }
    if (errno != ENOENT) return -1;
    return renameat(directory, part, directory, name);
}

/* Atomic no-replace first; older FUSE falls back to checked flag-free renameat. */
static void gallery_export_snapshot(const char *path, const unsigned char *bytes, size_t size)
{
#ifdef __ANDROID__
    static const char album[] = "/sdcard/Pictures/The Sims 2";
    char pictures[4096], resolved[4096], expected[4096], name[512] = "", part[520];
    const char *failure = "public album unavailable";
    int directory = -1, out = -1, partial = 0, owned_valid = 0, selected = 0;
    struct stat owned, target;
    if ((mkdir("/sdcard/Pictures", 0775) && errno != EEXIST) ||
            !realpath("/sdcard/Pictures", pictures)) goto failed;
    if (snprintf(expected, sizeof expected, "%s/The Sims 2", pictures) >= (int)sizeof expected) goto failed;
    if ((mkdir(album, 0775) && errno != EEXIST) || !realpath(album, resolved) || strcmp(resolved, expected))
        goto failed;
    directory = open(album, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
    if (directory < 0) goto failed;
    const char *original = strrchr(path, '/');
    if (!original || !gallery_snapshot_path(path)) { failure = "invalid capture path"; goto failed; }
    ++original;
    size_t compared = 0;
    for (unsigned suffix = 1; suffix <= GALLERY_MAX_NAMES; ++suffix) {
        int length = suffix == 1 ? snprintf(name, sizeof name, "%s", original) :
            snprintf(name, sizeof name, "%.*s_%u.jpg", (int)strlen(original) - 4, original, suffix);
        failure = "public snapshot name too long";
        if (length < 0 || length >= (int)sizeof name) goto failed;
        if (fstatat(directory, name, &target, AT_SYMLINK_NOFOLLOW)) {
            if (errno == ENOENT) { selected = 1; break; }
            failure = "public snapshot lookup failed"; goto failed;
        }
        int existing = openat(directory, name, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        if (existing < 0) continue;
        struct stat output;
        int identical = !fstat(existing, &output) && S_ISREG(output.st_mode) && output.st_size == (off_t)size;
        unsigned char other[16384];
        for (size_t at = 0; identical && at < size;) {
            size_t want = size - at < sizeof other ? size - at : sizeof other;
            if (want > GALLERY_COMPARE_LIMIT - compared) {
                close(existing); goto unique_name;
            }
            ssize_t got = pread(existing, other, want, (off_t)at);
            if (got < 0 && errno == EINTR) continue;
            compared += want;
            if (got != (ssize_t)want || memcmp(bytes + at, other, want)) identical = 0;
            at += want;
        }
        close(existing);
        if (identical) { close(directory); return; }
    }
unique_name:
    if (!selected) gallery_unique_name(name, sizeof name, original);
    snprintf(part, sizeof part, ".%s.part", name);
    out = openat(directory, part, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0664);
    if (out < 0 && errno == EEXIST) {
        gallery_unique_name(name, sizeof name, original);
        snprintf(part, sizeof part, ".%s.part", name);
        out = openat(directory, part, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0664);
    }
    failure = "exclusive pending snapshot creation failed";
    if (out < 0) goto failed;
    partial = 1;
    failure = "pending snapshot identity unavailable";
    if (fstat(out, &owned)) goto failed;
    owned_valid = 1;
    failure = "public snapshot copy failed";
    for (size_t at = 0; at < size;) {
        ssize_t put = write(out, bytes + at, size - at);
        if (put < 0 && errno == EINTR) continue;
        if (put <= 0) goto failed;
        at += (size_t)put;
    }
    failure = "public snapshot fsync failed";
    if (sync_file_data(out, NULL)) goto failed;
    if (close(out)) { out = -1; failure = "public snapshot close failed"; goto failed; }
    out = -1;
    failure = "pending snapshot identity changed";
    if (fstatat(directory, part, &target, AT_SYMLINK_NOFOLLOW) ||
            target.st_dev != owned.st_dev || target.st_ino != owned.st_ino) goto failed;
    failure = "public snapshot publication failed";
    for (unsigned attempt = 0; attempt < GALLERY_MAX_NAMES; ++attempt) {
        if (!gallery_publish(directory, part, name)) goto published;
        if (errno != EEXIST) goto failed;
        gallery_unique_name(name, sizeof name, original);
    }
    failure = "public snapshot publication collisions exhausted";
    goto failed;
published:
    close(directory);
    void_log("[gallery] exported %s %lld", name, (long long)size);
    return;
failed:
    if (out >= 0) {
        if (!fstat(out, &owned)) owned_valid = 1;
        close(out);
    }
    if (partial && owned_valid) gallery_unlink_part(directory, part, &owned);
    if (directory >= 0) close(directory);
    gallery_export_failure(failure);
#else
    (void)path; (void)bytes; (void)size;
#endif
}

static void file_destroy(void_object *o)
{
    file_t *f = (file_t *)o->data;
    for (file_t **link = &live_files; *link; link = &(*link)->file_next)
        if (*link == f) { *link = f->file_next; break; }
    int flush_failed = file_flush(f);
    if (f->cache_wrote) void_readcache_flush_key(f->path_key);
    unsigned char *gallery_bytes = NULL;
    size_t gallery_size = 0;
    off_t dirty_size;
    if (f->gallery_snapshot && !f->delete_on_close && (f->gallery_written || f->gallery_write_failed)) {
        if (flush_failed || f->werr || f->gallery_write_failed || void_readcache_size(f->path_key, &dirty_size))
            gallery_export_failure("source write/finalization failed");
        else if (sync_file_data(f->fd, NULL))
            gallery_export_failure("source fsync failed");
        else gallery_bytes = gallery_read_snapshot(f, &gallery_size);
    }
    file_unlist(f);
    free(f->wbuf);
    free(f->package_prefix);
    if (f->direct_read_fd >= 0 && f->direct_read_fd != f->fd) { close(f->direct_read_fd); void_fs_fd_closed(); }
    f->wbuf = NULL;
    int source_close_failed = 0;
    if (f->fd >= 0 && !f->std_stream) {
        VSTAT_BEGIN(start); source_close_failed = close(f->fd); void_fs_fd_closed(); VSTAT_END(start, VS_CLOSE, 0);
    }
    if (gallery_bytes) {
        if (source_close_failed) gallery_export_failure("source close failed");
        else gallery_export_snapshot(f->host_path, gallery_bytes, gallery_size);
        free(gallery_bytes);
    }
    if (f->writable && f->host_path) dircache_writer(f->host_path, -1);
    if (f->delete_on_close && f->host_path && !refuse_download(f->host_path) &&
            (neighborhood_scratch(f->host_path) || neighborhood_mutation(f->host_path, NULL)) &&
            !package_refuse_unlink(f->host_path) && !unlink(f->host_path)) {
        package_note_removed(f->host_path);
        dircache_removed(f->host_path);
        void_readcache_changed(f->host_path);
    }
    free(f->host_path);
}

static uint32_t file_handle(int fd, char *host_path, int std_stream)
{
    void_object *o = void_object_new(VOID_OBJ_FILE, sizeof(file_t));
    file_t *f = (file_t *)o->data;
    f->direct_read_fd = -1;
    f->direct_size = -1;
    f->fd = fd;
    if (fd >= 0 && !std_stream) void_fs_fd_opened();
    f->std_stream = std_stream;
    f->host_path = host_path;
    if (f->host_path) {
        f->file_next = live_files;
        live_files = f;
        if (!__atomic_load_n(&file_handles_ready, __ATOMIC_RELAXED))
            __atomic_store_n(&file_handles_ready, 1, __ATOMIC_RELEASE);
    }
    o->destroy = file_destroy;
    o->signaled = 1;
    return void_handle_new(o);
}

static file_t *file_get(uint32_t h)
{
    void_object *o = void_handle_get(h, VOID_OBJ_FILE);
    return o ? (file_t *)o->data : NULL;
}

/* File operations that yield the guest machine keep the descriptor alive through CloseHandle. */
static void release_file_operation(void_object **o)
{
    void_object_release(*o);
}

static uint64_t file_path_key(const char *path)
{
    /* JPEG writes must report failures to their handle, never void cache writeback. */
    if (gallery_snapshot_path(path)) return 0;
    size_t root = strlen(data_root);
    const char *name = strrchr(path, '/');
    if (root && name && !strncmp(path, data_root, root) && path[root] == '/') {
        const char *extension = strrchr(name, '.');
        /* The thumbnail caches (CAS and the four other packages) are regenerable,
         * independent of neighborhood save transactions. Admit only the canonical
         * cache filenames directly under the profile's Thumbnails/ folder. */
        if (void_readcache_cas_path(path, data_root) || void_readcache_thumbnail_path(path, data_root)) {
            static int disabled = -1;
            if (disabled < 0) {
                char flag[1200];
                snprintf(flag, sizeof flag, "%s/nocaswritecache", data_root);
                disabled = strstr(data_root, "userdata-qa-") && !access(flag, F_OK);
                void_log("[cas-writeback] enabled=%d limit=1048576", !disabled);
            }
            if (!disabled) return void_readcache_key(path);
        }
        /* DBPF saves and their compaction files go through the descriptor, not block write-back. */
        if ((extension && !strcasecmp(extension, ".package")) ||
            !strncasecmp(name + 1, "TempDBSegmentPackedFile_", sizeof "TempDBSegmentPackedFile_" - 1)) return 0;
    }
    return void_readcache_key(path);
}

/* For each package it uses the game opens up to four handles: one for
 * FILE_READ_ATTRIBUTES, two GENERIC_WRITE probes that only ask for the
 * position, a GENERIC_READ one it closes unused, and the read/write handle it
 * reads through. On Android's shared storage each open is a MediaProvider
 * round trip (1-2 ms; ~15 ms when OPEN_ALWAYS makes it a CREATE), ~25 s over
 * a start and the first load of a town. Handles to existing files therefore
 * open on their first read or write; times, sizes and positions come from
 * the directory cache until then. S2_LAZYOPEN=0 (or <data>/nolazyopen)
 * opens at CreateFile. */
static int files_lazy_open(void)
{
    static int state;                  /* 0 unknown, 1 on, 2 off */
    if (!state) {
        const char *env = getenv("S2_LAZYOPEN");
        char flag[1200];
        snprintf(flag, sizeof flag, "%s/nolazyopen", void_data_dir());
        state = (env && *env == '0') || !access(flag, F_OK) ? 2 : 1;
        void_log("[files] lazy opens %s", state == 1 ? "on" : "off");
    }
    return state == 1;
}

/* Open a lazy handle's descriptor (machine held; released meanwhile).
 * Returns 0, or -1 with errno set. */
static int file_open_now(file_t *f, uint32_t h)
{
    while (f->zip_entry) {
        if (!f->host_path || (f->lazy_flags & O_ACCMODE) == O_RDONLY) { errno = EACCES; return -1; }
        const zm_entry *entry = f->zip_entry;
        char *path = strdup(f->host_path);
        if (!path) { errno = ENOMEM; return -1; }
        void_blocking_begin();
        pthread_mutex_lock(&zip_copy_lock);
        struct stat st;
        int copied = 0;
        if (stat(path, &st)) {
            char parent[2048];
            snprintf(parent, sizeof parent, "%s", path);
            char *slash = strrchr(parent, '/');
            if (slash) { *slash = 0; mkdirs(parent); }
            copied = s2_zip_copy(entry, path);
        }
        int error = errno;
        pthread_mutex_unlock(&zip_copy_lock);
        void_blocking_end();
        if (copied) { free(path); errno = error; return -1; }
        for (file_t *other = live_files; other; other = other->file_next)
            if (!strcmp(other->host_path, path)) other->zip_entry = NULL;
        dircache_created(path, 0);
        void_readcache_changed(path);
        free(path);
    }
    while (f->lazy) {
        if (!f->host_path) { errno = EBADF; return -1; }
        char *path = strdup(f->host_path);
        if (!path) { errno = ENOMEM; return -1; }
        int flags = f->lazy_flags;
        if ((flags & O_ACCMODE) == O_RDONLY && (f->direct_size >= 0 || package_direct_size(path, NULL))) flags |= O_DIRECT;
        VSTAT_BEGIN(start);
        int fd = (flags & O_ACCMODE) == O_RDONLY
            ? package_take_probe(path, &f->package_prefix, &f->package_prefix_size) : -1;
        int e = 0;
        if (fd < 0) {
            void_blocking_begin();
            fd = open(path, flags, 0664);
            if (fd >= 0) void_fs_fd_opened();     /* a fresh open enters runtime ownership */
            e = errno;
            void_blocking_end();
        }
        VSTAT_END(start, VS_OPEN, 0);
        IOTRACE("M %08X %08X %llu %s\n", h, (unsigned)flags,
            (unsigned long long)((void_stat_now() - start) / 1000), path);
        off_t direct_size = -1;
        if (fd >= 0) package_prepare(path, fd, NULL, &direct_size);
        int same_path = f->host_path && !strcmp(path, f->host_path);
        free(path);
        if (!f->lazy || !same_path || (f->lazy_flags & ~O_DIRECT) != (flags & ~O_DIRECT)) {
            if (fd >= 0) { close(fd); void_fs_fd_closed(); }
            continue;
        }
        if (fd < 0) {
            VLOG("[void] deferred open of %s failed: %s", f->host_path, strerror(e));
            errno = e;
            return -1;
        }
        if (f->lazy_pos && lseek(fd, f->lazy_pos, SEEK_SET) < 0) {
            e = errno;
            close(fd);
            void_fs_fd_closed();
            errno = e;
            return -1;
        }
        if (direct_size >= 0) { f->direct_size = direct_size; f->path_key = 0; }
        f->fd = fd;
        if (flags & O_DIRECT) f->direct_read_fd = fd;
        f->lazy = 0;
        if ((flags & O_ACCMODE) != O_RDONLY) {
            f->writable = 1;
            dircache_writer(f->host_path, 1);
        }
    }
    return 0;
}

static off_t lazy_seek(file_t *f, int64_t distance, int whence);

/* SetFilePointer: the end of a file counts its dirty blocks (readcache.c). */
static off_t file_seek(file_t *f, int64_t distance, int whence)
{
    if (f->lazy) return lazy_seek(f, distance, whence);
    off_t logical;
    if (whence == SEEK_END && f->direct_size >= 0) {
        logical = f->direct_size;
        struct stat st;
        if (!fstat(f->fd, &st) && st.st_size > logical) logical = st.st_size;
        if (logical + (off_t)distance < 0) { errno = EINVAL; return -1; }
        return lseek(f->fd, logical + (off_t)distance, SEEK_SET);
    }
    if (whence == SEEK_END && void_readcache_size(f->path_key, &logical)) {
        struct stat st;
        if (!fstat(f->fd, &st) && st.st_size > logical) logical = st.st_size;
        if (logical + (off_t)distance < 0) { errno = EINVAL; return -1; }
        return lseek(f->fd, logical + (off_t)distance, SEEK_SET);
    }
    return lseek(f->fd, (off_t)distance, whence);
}

/* SetFilePointer on a lazy handle. */
static off_t lazy_seek(file_t *f, int64_t distance, int whence)
{
    off_t base = 0;
    if (whence == SEEK_CUR) base = f->lazy_pos;
    else if (whence == SEEK_END) {
        struct stat st;
        if (f->zip_entry) st.st_size = (off_t)f->zip_entry->size;
        else if (dircache_stat(f->host_path, &st)) return -1;
        file_package_stat(f, &st);
        base = st.st_size;
        off_t logical;
        if (void_readcache_size(f->path_key, &logical) && logical > base) base = logical;
    }
    off_t pos = base + (off_t)distance;
    if (pos < 0) { errno = EINVAL; return -1; }
    f->lazy_pos = pos;
    return pos;
}

int void_file_host_fd(uint32_t h)
{
    void_object *object __attribute__((cleanup(release_file_operation))) = void_handle_acquire(h, VOID_OBJ_FILE);
    file_t *f = object ? object->data : NULL;
    if (f) file_flush(f);
    if (f && file_open_now(f, h)) return -1;
    if (f) void_readcache_flush_key(f->path_key);
    return f && void_handle_get(h, VOID_OBJ_FILE) == object ? f->fd : -1;
}

static uint32_t std_handles[3];

static int file_direct_reader(file_t *f)
{
    if (f->direct_read_fd >= 0) return f->direct_read_fd;
    char path[64];
    snprintf(path, sizeof path, "/proc/self/fd/%d", f->fd);
    void_blocking_begin();
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_DIRECT);
    int e = errno;
    void_blocking_end();
    if (fd < 0) { errno = e; return -1; }
    if (f->direct_read_fd >= 0) { close(fd); return f->direct_read_fd; }
    void_fs_fd_opened();                     /* stored as the handle's direct reader */
    return f->direct_read_fd = fd;
}

void void_files_std_init(void)
{
    std_handles[0] = file_handle(0, NULL, 1);
    std_handles[1] = file_handle(1, NULL, 2);
    std_handles[2] = file_handle(2, NULL, 3);
}

#define GENERIC_READ_ 0x80000000u
#define GENERIC_WRITE_ 0x40000000u
#define FILE_WRITE_DATA_ 0x0002u
#define FILE_APPEND_DATA_ 0x0004u
#define CREATE_NEW_ 1u
#define CREATE_ALWAYS_ 2u
#define OPEN_EXISTING_ 3u
#define OPEN_ALWAYS_ 4u
#define TRUNCATE_EXISTING_ 5u
#define FILE_FLAG_DELETE_ON_CLOSE_ 0x04000000u
#define FILE_FLAG_BACKUP_SEMANTICS_ 0x02000000u

static uint32_t create_file_uncounted(const char *path, uint32_t access, uint32_t disposition, uint32_t flags);
static uint32_t create_file(const char *path, uint32_t access, uint32_t disposition, uint32_t flags)
{
    files_flush_all();
    VSTAT_BEGIN(start);
    uint32_t h = create_file_uncounted(path, access, disposition, flags);
    if (h != WIN_INVALID_HANDLE && s2_extender_download_name(0))
        s2_extender_note_package_open(path);
    VSTAT_END(start, VS_OPEN, 0);
    IOTRACE("O %08X %08X %u %llu %s\n", h, access, disposition, (unsigned long long)((void_stat_now() - start) / 1000), path ? path : "");
    return h;
}

static uint32_t create_file_uncounted(const char *path, uint32_t access, uint32_t disposition, uint32_t flags)
{
    if (!path || !*path) { void_set_last_error(ERROR_PATH_NOT_FOUND_); return WIN_INVALID_HANDLE; }
    if (!strncasecmp(path, "\\\\.\\", 4) || !strcasecmp(path, "CONOUT$") || !strcasecmp(path, "CONIN$")) {
        void_log("[void] CreateFile(%s): device paths are not supported", path);
        void_set_last_error(ERROR_FILE_NOT_FOUND_);
        return WIN_INVALID_HANDLE;
    }
    int parent_ok = 0, type = -1;
    char *host = to_host_typed(path, &parent_ok, NULL, &type);
    if (!host) { void_set_last_error(ERROR_PATH_NOT_FOUND_); return WIN_INVALID_HANDLE; }
    struct stat st;
    int exists = type != -1, is_dir = type == DT_DIR;
    if (exists && type != DT_DIR && type != DT_REG) {
        exists = !dircache_stat(host, &st);
        is_dir = exists && S_ISDIR(st.st_mode);
    }
    if (exists && is_dir) {
        if (!(flags & FILE_FLAG_BACKUP_SEMANTICS_)) {
            free(host);
            void_set_last_error(ERROR_ACCESS_DENIED_);
            return WIN_INVALID_HANDLE;
        }
        int fd = open(host, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
        int virtual_dir = fd < 0 && !s2_zip_stat(host, &st) && S_ISDIR(st.st_mode);
        uint32_t h = fd >= 0 || virtual_dir ? file_handle(fd, host, 0) : WIN_INVALID_HANDLE;
        if (h != WIN_INVALID_HANDLE) { file_get(h)->is_dir = 1; file_get(h)->lazy = virtual_dir; }
        else { void_set_last_error(void_errno_to_win32(errno)); free(host); }
        return h;
    }
    int write = (access & (GENERIC_WRITE_ | FILE_WRITE_DATA_ | FILE_APPEND_DATA_ | 0x10000000u)) != 0;
    int download = downloads_package(host);
    if (download && (write || (access & (0x00010000u | 0x00000100u | 0x00000010u | 0x00040000u | 0x00080000u)) ||
            disposition == CREATE_ALWAYS_ || disposition == TRUNCATE_EXISTING_ ||
            (flags & FILE_FLAG_DELETE_ON_CLOSE_)) && refuse_download(host)) {
        free(host); return WIN_INVALID_HANDLE;
    }
    const zm_entry *archived = s2_zip_find(host);
    /* exists comes from the directory cache: no extra lstat on the hot read-open path. */
    int original_exists = (exists || archived) && original_game_path(host);
    int existing_original_write = original_exists && !is_dir && write &&
        (disposition == OPEN_EXISTING_ || disposition == OPEN_ALWAYS_);
    if (original_exists && !is_dir &&
        (disposition == CREATE_ALWAYS_ || disposition == TRUNCATE_EXISTING_)) {
        refuse_game_path(host); free(host); return WIN_INVALID_HANDLE;
    }
    if (!exists && original_game_path(host) && (disposition == CREATE_NEW_ ||
        disposition == CREATE_ALWAYS_ || disposition == OPEN_ALWAYS_)) log_game_path_once(host, 0);
    if ((flags & FILE_FLAG_DELETE_ON_CLOSE_) && original_game_path(host)) {
        refuse_game_path(host); free(host); return WIN_INVALID_HANDLE;
    }
    if (existing_original_write) write = 0;
    int read = (access & (GENERIC_READ_ | 0x0001u | 0x10000000u)) != 0 || !write;
    int oflags = O_CLOEXEC | (write ? (read ? O_RDWR : O_WRONLY) : O_RDONLY);
    switch (disposition) {
    case CREATE_NEW_: oflags |= O_CREAT | O_EXCL; break;
    case CREATE_ALWAYS_: oflags |= O_CREAT | O_TRUNC; break;
    case OPEN_EXISTING_: break;
    case OPEN_ALWAYS_: oflags |= O_CREAT; break;
    case TRUNCATE_EXISTING_: oflags |= O_TRUNC; break;
    default:
        free(host);
        void_set_last_error(ERROR_INVALID_PARAMETER_);
        return WIN_INVALID_HANDLE;
    }
    if ((oflags & O_CREAT) && !write) oflags = (oflags & ~O_ACCMODE) | O_RDWR;
    if (!exists && (oflags & O_CREAT) && package_creation_candidate(host)) oflags |= O_EXCL;
    /* An existing file needs no O_CREAT: on Android's FUSE an O_CREAT open of
     * a name the kernel has not looked up yet is a CREATE request, which
     * MediaProvider answers in ~15 ms instead of ~1 ms. */
    int regular = exists && !is_dir && (type == DT_REG || (type != DT_DIR && S_ISREG(st.st_mode)));
    if ((regular || existing_original_write) &&
        (disposition == OPEN_EXISTING_ || disposition == OPEN_ALWAYS_)) {
        oflags &= ~O_CREAT;
        if (!write) oflags = (oflags & ~O_ACCMODE) | O_RDONLY;
    }
    if (archived && !stat(host, &st)) archived = NULL;
    if (archived && disposition == CREATE_NEW_) {
        free(host); void_set_last_error(ERROR_FILE_EXISTS_); return WIN_INVALID_HANDLE;
    }
    if (archived && !(oflags & O_TRUNC) && !(flags & FILE_FLAG_DELETE_ON_CLOSE_)) {
        uint32_t h = file_handle(-1, host, 0);
        file_t *f = file_get(h);
        f->zip_entry = archived;
        f->game_readonly = existing_original_write;
        f->path_key = file_path_key(host);
        f->cached_reads = (oflags & O_ACCMODE) != O_WRONLY;
        f->lazy = 1;
        f->lazy_flags = oflags;
        void_set_last_error(disposition == OPEN_ALWAYS_ ? ERROR_ALREADY_EXISTS_ : 0);
        return h;
    }
    if (archived) {
        char parent[2048];
        snprintf(parent, sizeof parent, "%s", host);
        char *slash = strrchr(parent, '/');
        if (slash) { *slash = 0; mkdirs(parent); }
        oflags |= O_CREAT;
    }
    if (((oflags & (O_CREAT | O_TRUNC)) || (flags & FILE_FLAG_DELETE_ON_CLOSE_))
            && !neighborhood_mutation(host, NULL)) { free(host); return WIN_INVALID_HANDLE; }
    /* OPEN_ALWAYS must prove creation rather than trust a potentially stale listing. */
    int gallery_exclusive = write && disposition == OPEN_ALWAYS_ && !exists && gallery_snapshot_path(host);
    if (gallery_exclusive) oflags |= O_EXCL;
    int fd, lazy = 0;
    if (oflags & O_TRUNC) package_probe_mutated(host);
    errno = 0;
    if (!exists && !original_exists && !(oflags & O_CREAT)) {
        /* Known absent (dircache.c): a FUSE open of a missing name costs ~0.5 ms. */
        fd = -1;
        errno = ENOENT;
    } else if ((regular || existing_original_write) && !(oflags & (O_CREAT | O_TRUNC)) &&
               !(flags & FILE_FLAG_DELETE_ON_CLOSE_) && !(download && write) && files_lazy_open()) {
        fd = -1;                        /* see files_lazy_open */
        lazy = 1;
    } else {
        /* Before a truncation: written back blocks would land after it. */
        if (exists && (oflags & O_TRUNC)) void_readcache_flush_path(host);
        /* A lifecycle check must not pass while an untracked new handle is opening. */
        int saving = neighborhood_path(host) || (path_below(host, data_root) && neighborhood_scratch(host));
        if (saving) ++neighborhood_inflight;
        /* Opening through FUSE waits on MediaProvider; the guest state is not touched. */
        int e;
        if (download && (write || (oflags & (O_CREAT | O_TRUNC)))) {
            fd = package_open_destination(host, oflags);
            e = errno;
        } else {
            void_blocking_begin();
            fd = open(host, oflags, 0664);
            if (fd < 0 && errno == EEXIST && gallery_exclusive) {
                exists = 1;
                oflags &= ~(O_CREAT | O_EXCL);
                fd = open(host, oflags, 0664);
            }
            e = errno;
            void_blocking_end();
        }
        if (saving) --neighborhood_inflight;
        errno = e;
    }
    if (fd < 0 && !lazy) {
        int e = errno;
        uint32_t code = void_errno_to_win32(e);
        if (e == ENOENT && !parent_ok) code = ERROR_PATH_NOT_FOUND_;
        VLOG("[void] CreateFile(%s -> %s) failed: %s", path, host, strerror(e));
        free(host);
        void_set_last_error(code);
        return WIN_INVALID_HANDLE;
    }
    if (oflags & O_TRUNC) file_package_truncated(host, fd);
    if (fd >= 0 && (oflags & O_EXCL)) package_note_created(host, fd);
    uint32_t h = file_handle(fd, host, 0);
    file_t *f = file_get(h);
    struct stat mod_st;
    f->mod_readonly = download && (fd < 0 || fstat(fd, &mod_st) || !package_created_inode(host, &mod_st));
    if (exists && !(oflags & O_TRUNC)) {
        void_object *held __attribute__((cleanup(release_file_operation))) = void_handle_acquire(h, VOID_OBJ_FILE);
        char *probe_path = strdup(host);
        off_t direct_size = -1, previous_size = f->direct_size;
        if (probe_path) package_prepare(probe_path, fd, NULL, &direct_size);
        int same = held && void_handle_get(h, VOID_OBJ_FILE) == held && f->fd == fd &&
            f->host_path && probe_path && !strcmp(f->host_path, probe_path);
        free(probe_path);
        if (!held || void_handle_get(h, VOID_OBJ_FILE) != held) {
            void_set_last_error(ERROR_INVALID_HANDLE_); return WIN_INVALID_HANDLE;
        }
        if (same && f->direct_size == previous_size && direct_size >= 0) f->direct_size = direct_size;
        host = f->host_path;
    }
    if (oflags & O_TRUNC)
        for (file_t *other = live_files; other; other = other->file_next)
            if (!strcmp(other->host_path, host)) other->zip_entry = NULL;
    if (flags & FILE_FLAG_DELETE_ON_CLOSE_) f->delete_on_close = 1;
    f->game_readonly = existing_original_write;
    if (!exists || gallery_exclusive) dircache_created(host, 0);
    f->gallery_snapshot = write && gallery_snapshot_path(host);
    if (!(disposition == CREATE_NEW_ || disposition == CREATE_ALWAYS_ ||
            disposition == TRUNCATE_EXISTING_ || (disposition == OPEN_ALWAYS_ && !exists)))
        f->gallery_snapshot = 0;
    f->path_key = f->direct_size >= 0 ? 0 : file_path_key(host);
    f->cached_reads = (oflags & O_ACCMODE) != O_WRONLY;
    f->lazy = lazy;
    f->lazy_flags = oflags;
    if (!exists || (oflags & O_TRUNC)) void_readcache_changed(host);
    if (!lazy && (oflags & O_ACCMODE) != O_RDONLY) {
        f->writable = 1;
        dircache_writer(host, 1);
    }
    const char *name = strrchr(host, '/');
    if (name && !strcasecmp(name + 1, "savedProps.txt"))
        void_log("[settings] save whitelist %s -> %s", path, host);
    VLOG("[void] CreateFile(%s) -> %s handle %08X", path, host, h);
    void_set_last_error((exists && (disposition == CREATE_ALWAYS_ || disposition == OPEN_ALWAYS_)) ? ERROR_ALREADY_EXISTS_ : 0);
    return h;
}

#define K32 "kernel32.dll"

WINAPI_EXPORT(K32, CreateFileA, 7)
{
    char *path = void_astr_utf8(ARG(0));
    uint32_t h = create_file(path, ARG(1), ARG(4), ARG(5));
    free(path);
    return h;
}

WINAPI_EXPORT(K32, CreateFileW, 7)
{
    char *path = void_wstr_utf8(ARG(0));
    uint32_t h = create_file(path, ARG(1), ARG(4), ARG(5));
    free(path);
    return h;
}

static void console_write(file_t *f, const uint8_t *data, uint32_t n)
{
    for (uint32_t i = 0; i < n; ++i) {
        char c = (char)data[i];
        if (c == '\n' || f->line_len == sizeof f->line - 1) {
            f->line[f->line_len] = 0;
            void_log("[guest-%s] %s", f->std_stream == 3 ? "stderr" : "stdout", f->line);
            f->line_len = 0;
            if (c == '\n') continue;
        }
        if (c != '\r') f->line[f->line_len++] = c;
    }
}

WINAPI_EXPORT(K32, ReadFile, 5)
{
    uint32_t h = ARG(0), buffer = ARG(1), size = ARG(2), read_out = ARG(3), overlapped = ARG(4);
    void_object *object __attribute__((cleanup(release_file_operation))) = void_handle_acquire(h, VOID_OBJ_FILE);
    file_t *f = object ? object->data : NULL;
    if ((read_out && !void_vm_writable(read_out, 4)) || (overlapped && !void_vm_writable(overlapped, 16))) {
        void_set_last_error(998u); return 0;
    }
    if (read_out) MEM32(read_out) = 0;
    if (!f || f->is_dir) { void_set_last_error(ERROR_INVALID_HANDLE_); return 0; }
    if (f->std_stream) return 1;
    if (size && !void_vm_writable(buffer, size)) { void_set_last_error(998u); return 0; }  /* ERROR_NOACCESS */
    if (f->zip_entry) {
        const zm_entry *entry = f->zip_entry;
        uint64_t at = overlapped ? (uint64_t)MEM32(overlapped + 8) | ((uint64_t)MEM32(overlapped + 12) << 32) : (uint64_t)f->lazy_pos;
        void_blocking_begin();
        long long got = s2_zip_read(entry, GPTR(buffer), size, at);
        int error = errno;
        void_blocking_end();
        if (got < 0) { void_set_last_error(void_errno_to_win32(error)); return 0; }
        if (!overlapped) f->lazy_pos += got;
        if (read_out) MEM32(read_out) = (uint32_t)got;
        if (overlapped) { MEM32(overlapped) = 0; MEM32(overlapped + 4) = (uint32_t)got; }
        return 1;
    }
    if (f->wlen && file_flush(f)) { void_set_last_error(void_errno_to_win32(f->werr)); f->werr = 0; return 0; }
    /* Another handle's buffered writes to this file come first. */
    for (file_t *d = dirty_files; d; d = d->wnext)
        if (d != f && d->wlen && d->path_key == f->path_key) file_flush(d);
    if (f->path_key && f->cached_reads && size) {
        VSTAT_BEGIN(cached_start);
        off_t at = overlapped ? overlapped_offset(overlapped)
                 : f->lazy ? f->lazy_pos : lseek(f->fd, 0, SEEK_CUR);
        int cfd = f->fd;                /* -1 while lazy: blocks in memory only */
        ssize_t got = at < 0 ? -2 : void_readcache_pread(cfd, f->path_key, GPTR(buffer), size, at);
        if (got == -3) {
            if (file_open_now(f, h)) { void_set_last_error(void_errno_to_win32(errno)); return 0; }
            cfd = f->fd;
            got = void_readcache_pread(cfd, f->path_key, GPTR(buffer), size, at);
        }
        if (got != -2) {
            int e = errno;
            if (got >= 0 && !overlapped) {
                if (f->lazy) f->lazy_pos = at + got;
                else lseek(cfd, at + got, SEEK_SET);
            }
            VSTAT_END(cached_start, VS_READ, got > 0 ? (uint64_t)got : 0);
            IOTRACE("C %08X %u %lld %lld %llu\n", h, size, overlapped ? (long long)at : -1LL, (long long)(at + (got > 0 ? got : 0)),
                (unsigned long long)((void_stat_now() - cached_start) / 1000));
            if (got < 0) { void_set_last_error(void_errno_to_win32(e)); return 0; }
            if (read_out) MEM32(read_out) = (uint32_t)got;
            if (overlapped) { MEM32(overlapped) = 0; MEM32(overlapped + 4) = (uint32_t)got; }
            return 1;
        }
    }
    if (file_open_now(f, h)) { void_set_last_error(void_errno_to_win32(errno)); return 0; }
    if (f->package_prefix && size) {
        off_t at = overlapped ? overlapped_offset(overlapped) : lseek(f->fd, 0, SEEK_CUR);
        if (at >= 0 && (uint64_t)at <= f->package_prefix_size && size <= f->package_prefix_size - (size_t)at) {
            if (!overlapped && lseek(f->fd, at + size, SEEK_SET) < 0) { void_set_last_error(void_errno_to_win32(errno)); return 0; }
            memcpy(GPTR(buffer), f->package_prefix + at, size);
            if (read_out) MEM32(read_out) = size;
            if (overlapped) { MEM32(overlapped) = 0; MEM32(overlapped + 4) = size; }
            IOTRACE("P %08X %u %lld %lld\n", h, size, (long long)at, (long long)(at + size));
            return 1;
        }
    }
    void_readcache_flush_key(f->path_key);
    int fd = f->fd;
    int direct = f->direct_size >= 0;
    int direct_fd = direct ? file_direct_reader(f) : -1;
    if (direct && direct_fd < 0) { void_set_last_error(void_errno_to_win32(errno)); return 0; }
    off_t offset = overlapped ? overlapped_offset(overlapped) : direct ? lseek(fd, 0, SEEK_CUR) : 0;
    ssize_t got;
    int blocking = size != 0;
    VSTAT_BEGIN(start);
    if (blocking) void_blocking_begin();
    if (direct) {
        got = package_direct_pread(direct_fd, GPTR(buffer), size, offset);
        if (got >= 0 && !overlapped && lseek(fd, offset + got, SEEK_SET) < 0) got = -1;
    } else if (overlapped) {
        got = pread(fd, GPTR(buffer), size, offset);
    } else {
        size_t total = 0;
        got = 0;
        while (total < size) {
            ssize_t r = read(fd, (uint8_t *)GPTR(buffer) + total, size - total);
            if (r < 0) { if (errno == EINTR) continue; got = -1; break; }
            if (r == 0) break;
            total += (size_t)r;
        }
        if (got >= 0) got = (ssize_t)total;
    }
    int e = errno;
    if (blocking) void_blocking_end();
    VSTAT_END(start, VS_READ, got > 0 ? (uint64_t)got : 0);
    IOTRACE("R %08X %u %lld %lld %llu\n", h, size, overlapped ? (long long)offset : -1LL,
        io_trace ? (long long)lseek(fd, 0, SEEK_CUR) : 0LL, (unsigned long long)((void_stat_now() - start) / 1000));
    if (got < 0) { void_set_last_error(void_errno_to_win32(e)); return 0; }
    if (read_out) MEM32(read_out) = (uint32_t)got;
    if (overlapped) { MEM32(overlapped) = 0; MEM32(overlapped + 4) = (uint32_t)got; }
    return 1;
}

WINAPI_EXPORT(K32, WriteFile, 5)
{
    uint32_t h = ARG(0), buffer = ARG(1), size = ARG(2), written_out = ARG(3), overlapped = ARG(4);
    void_object *object __attribute__((cleanup(release_file_operation))) = void_handle_acquire(h, VOID_OBJ_FILE);
    file_t *f = object ? object->data : NULL;
    int previous_failure = f ? f->gallery_write_failed : 0;
    if (f) f->gallery_write_failed = 1; /* every early failure is sticky */
    if ((size && !void_vm_readable(buffer, size)) || (written_out && !void_vm_writable(written_out, 4)) ||
        (overlapped && !void_vm_readable(overlapped, 16))) {
        void_set_last_error(998u); return 0;
    }
    if (written_out) MEM32(written_out) = 0;
    if (!f || f->is_dir) { void_set_last_error(ERROR_INVALID_HANDLE_); return 0; }
    if (f->std_stream) {
        console_write(f, (const uint8_t *)GPTR(buffer), size);
        if (written_out) MEM32(written_out) = size;
        f->gallery_write_failed = previous_failure;
        return 1;
    }
    if (f->game_readonly) { refuse_game_path(f->host_path); return 0; }
    if (f->mod_readonly) { package_deny(f->host_path); return 0; }
    if (size && !neighborhood_mutation(f->host_path, f)) return 0;
    if (file_open_now(f, h)) { void_set_last_error(void_errno_to_win32(errno)); return 0; }
    if (size) package_probe_mutated(f->host_path);
    IOTRACE("W %08X %u %lld %lld %u\n", h, size, overlapped ? (long long)overlapped_offset(overlapped) : -1LL,
        io_trace ? (long long)lseek(f->fd, 0, SEEK_CUR) + f->wlen : 0LL, f->wlen);
    if (f->werr) {
        /* A buffered write failed after an earlier WriteFile reported success. */
        void_set_last_error(void_errno_to_win32(f->werr));
        f->werr = 0;
        return 0;
    }
    if (f->path_key && size && (f->lazy_flags & O_ACCMODE) != O_RDONLY && void_readcache_active()) {
        off_t at = overlapped ? overlapped_offset(overlapped) : lseek(f->fd, 0, SEEK_CUR);
        ssize_t put = at < 0 ? -2 : void_readcache_pwrite(f->fd, f->path_key, f->host_path, GPTR(buffer), size, at);
        if (put >= 0) {
            if (!overlapped) lseek(f->fd, at + put, SEEK_SET);
            f->cache_wrote = 1;
            if (put > 0) f->gallery_written = 1;
            if (written_out) MEM32(written_out) = (uint32_t)put;
            f->gallery_write_failed = previous_failure || (put != (ssize_t)size);
            return 1;
        }
        if (put == -1) { void_set_last_error(void_errno_to_win32(errno)); return 0; }
        void_readcache_flush_key(f->path_key);      /* a big write lands after the dirty blocks */
    }
    /* DBPF handles must share writes immediately even with the block cache off. */
    if (f->path_key && !overlapped && size && size < WBUF_CAP / 2 && !void_readcache_active()) {
        if (f->wlen + size > WBUF_CAP && file_flush(f)) { void_set_last_error(void_errno_to_win32(f->werr)); f->werr = 0; return 0; }
        if (!f->wbuf) f->wbuf = (uint8_t *)malloc(WBUF_CAP);
        if (f->wbuf) {
            memcpy(f->wbuf + f->wlen, GPTR(buffer), size);
            f->wlen += size;
            f->gallery_written = 1;
            if (!f->wlisted) { f->wnext = dirty_files; dirty_files = f; f->wlisted = 1; }
            if (written_out) MEM32(written_out) = size;
            f->gallery_write_failed = previous_failure;
            return 1;
        }
    }
    if (f->wlen && file_flush(f)) { void_set_last_error(void_errno_to_win32(f->werr)); f->werr = 0; return 0; }
    ssize_t put;
    VSTAT_BEGIN(start);
    if (overlapped) {
        off_t offset = overlapped_offset(overlapped);
        put = pwrite(f->fd, GPTR(buffer), size, offset);
    } else {
        put = write(f->fd, GPTR(buffer), size);
    }
    VSTAT_END(start, VS_WRITE, put > 0 ? (uint64_t)put : 0);
    uint64_t elapsed = void_stat_now() - start;
    if (elapsed >= UINT64_C(50000000) && strstr(void_data_dir(), "userdata-qa-"))
        void_log("[file-write] size=%u wall_ms=%.1f path=%s", size, elapsed / 1e6,
            f->host_path ? f->host_path : "<unlinked>");
    if (put > 0) f->gallery_written = 1;
    if (put > 0 && f->path_key) void_readcache_changed_key(f->path_key);
    if (put < 0) { void_set_last_error(void_errno_to_win32(errno)); return 0; }
    if (written_out) MEM32(written_out) = (uint32_t)put;
    f->gallery_write_failed = previous_failure || (put != (ssize_t)size);
    return 1;
}

WINAPI_EXPORT(K32, SetFilePointer, 4)
{
    file_t *f = file_get(ARG(0));
    if (!f) { void_set_last_error(ERROR_INVALID_HANDLE_); return 0xFFFFFFFFu; }
    int64_t distance = ARG(2) ? (int64_t)(((uint64_t)MEM32(ARG(2)) << 32) | ARG(1)) : (int64_t)(int32_t)ARG(1);
    int whence = ARG(3) == 0 ? SEEK_SET : ARG(3) == 1 ? SEEK_CUR : SEEK_END;
    if (f->std_stream) return 0;
    off_t kept = file_seek_in_place(f, distance, whence);
    if (kept >= 0) {
        if (ARG(2)) MEM32(ARG(2)) = (uint32_t)((uint64_t)kept >> 32);
        void_set_last_error(0);
        return (uint32_t)kept;
    }
    if (f->wlen && file_flush(f)) { void_set_last_error(void_errno_to_win32(f->werr)); f->werr = 0; return 0xFFFFFFFFu; }
    off_t pos = file_seek(f, distance, whence);
    IOTRACE("S %08X %lld %u %lld\n", ARG(0), (long long)distance, ARG(3), (long long)pos);
    if (pos < 0) { void_set_last_error(131u); return 0xFFFFFFFFu; }   /* ERROR_NEGATIVE_SEEK */
    if (ARG(2)) MEM32(ARG(2)) = (uint32_t)((uint64_t)pos >> 32);
    void_set_last_error(0);
    return (uint32_t)pos;
}

WINAPI_EXPORT(K32, SetFilePointerEx, 5)
{
    file_t *f = file_get(ARG(0));
    if (!f) { void_set_last_error(ERROR_INVALID_HANDLE_); return 0; }
    int64_t distance = (int64_t)(((uint64_t)ARG(2) << 32) | ARG(1));
    int whence = ARG(4) == 0 ? SEEK_SET : ARG(4) == 1 ? SEEK_CUR : SEEK_END;
    off_t kept = file_seek_in_place(f, distance, whence);
    if (kept >= 0) {
        if (ARG(3)) { MEM32(ARG(3)) = (uint32_t)kept; MEM32(ARG(3) + 4) = (uint32_t)((uint64_t)kept >> 32); }
        return 1;
    }
    if (f->wlen && file_flush(f)) { void_set_last_error(void_errno_to_win32(f->werr)); f->werr = 0; return 0; }
    off_t pos = file_seek(f, distance, whence);
    IOTRACE("S %08X %lld %u %lld\n", ARG(0), (long long)distance, ARG(4), (long long)pos);
    if (pos < 0) { void_set_last_error(131u); return 0; }
    if (ARG(3)) { MEM32(ARG(3)) = (uint32_t)pos; MEM32(ARG(3) + 4) = (uint32_t)((uint64_t)pos >> 32); }
    return 1;
}

static int file_size_of(file_t *f, struct stat *st)
{
    if (!f) return -1;
    if (f->zip_entry) return s2_zip_stat(f->host_path, st);
    if (f->lazy ? dircache_stat(f->host_path, st) : fstat(f->fd, st)) return -1;
    file_package_stat(f, st);
    off_t logical;
    if (void_readcache_size(f->path_key, &logical) && logical > st->st_size) st->st_size = logical;
    if (f->wlen) {
        off_t end = file_logical_position(f);
        if (end > st->st_size) st->st_size = end;
    }
    return 0;
}

WINAPI_EXPORT(K32, GetFileSize, 2)
{
    file_t *f = file_get(ARG(0));
    struct stat st;
    if (!f || file_size_of(f, &st)) { void_set_last_error(ERROR_INVALID_HANDLE_); return 0xFFFFFFFFu; }
    if (ARG(1)) MEM32(ARG(1)) = (uint32_t)((uint64_t)st.st_size >> 32);
    void_set_last_error(0);
    return (uint32_t)st.st_size;
}

WINAPI_EXPORT(K32, GetFileSizeEx, 2)
{
    file_t *f = file_get(ARG(0));
    struct stat st;
    if (!f || file_size_of(f, &st)) { void_set_last_error(ERROR_INVALID_HANDLE_); return 0; }
    MEM32(ARG(1)) = (uint32_t)st.st_size;
    MEM32(ARG(1) + 4) = (uint32_t)((uint64_t)st.st_size >> 32);
    return 1;
}

WINAPI_EXPORT(K32, GetFileType, 1)
{
    file_t *f = file_get(ARG(0));
    if (!f) { void_set_last_error(ERROR_INVALID_HANDLE_); return 0; }
    return f->std_stream ? 2u : 1u;    /* FILE_TYPE_CHAR / FILE_TYPE_DISK */
}

/* Write the cache's dirty blocks of a file back, and with `size` >= 0 make
 * it that long, with the machine released: up to 16 MB go to FUSE storage,
 * which held off the audio producer for 50-200 ms while a neighborhood was
 * created. The cache touches no guest state; the caller holds the handle, so
 * the descriptor stays open. Returns 0, or an errno. */
static int write_back_released(int fd, uint64_t key, off_t size)
{
    int error = 0;
    void_blocking_begin();
    void_readcache_flush_key(key);
    if (size >= 0) {
        if (ftruncate(fd, size)) error = errno;
        else if (key) void_readcache_changed_key(key);
    }
    void_blocking_end();
    return error;
}

WINAPI_EXPORT(K32, FlushFileBuffers, 1)
{
    void_object *object __attribute__((cleanup(release_file_operation))) = void_handle_acquire(ARG(0), VOID_OBJ_FILE);
    file_t *f = object ? object->data : NULL;
    if (!f) return 0;
    if (file_flush(f)) { void_set_last_error(void_errno_to_win32(f->werr)); f->werr = 0; return 0; }
    if (f->lazy && (f->lazy_flags & O_ACCMODE) != O_RDONLY && file_open_now(f, ARG(0))) {
        f->gallery_write_failed = 1;
        void_set_last_error(void_errno_to_win32(errno));
        return 0;
    }
    if (f->path_key) write_back_released(f->fd, f->path_key, -1);
    if (file_can_sync(f)) {
        int fd = f->fd;
        void_blocking_begin();
        int error = sync_file_data(fd, NULL);
        void_blocking_end();
        if (error) {
            f->gallery_write_failed = 1;
            void_set_last_error(void_errno_to_win32(error));
            return 0;
        }
    }
    return 1;
}

WINAPI_EXPORT(K32, SetEndOfFile, 1)
{
    void_object *object __attribute__((cleanup(release_file_operation))) = void_handle_acquire(ARG(0), VOID_OBJ_FILE);
    file_t *f = object ? object->data : NULL;
    if (!f) { void_set_last_error(ERROR_INVALID_HANDLE_); return 0; }
    if (original_game_path(f->host_path)) { refuse_game_path(f->host_path); return 0; }
    if (f->mod_readonly) { package_deny(f->host_path); return 0; }
    if (!neighborhood_mutation(f->host_path, f)) return 0;
    if (f->wlen && file_flush(f)) { void_set_last_error(void_errno_to_win32(f->werr)); f->werr = 0; return 0; }
    if (file_open_now(f, ARG(0))) { f->gallery_write_failed = 1; void_set_last_error(void_errno_to_win32(errno)); return 0; }
    package_probe_mutated(f->host_path);
    off_t pos = lseek(f->fd, 0, SEEK_CUR);
    if (pos < 0) { f->gallery_write_failed = 1; void_set_last_error(void_errno_to_win32(errno)); return 0; }
    /* The DBPF writer makes the file longer up to the end of each resource it
     * is about to write, ~31,000 times in the first load of a town: the cache
     * keeps that like a write (an end where the file already ends changes
     * nothing). A shorter file is truncated here. */
    int kept = f->path_key && (f->lazy_flags & O_ACCMODE) != O_RDONLY
        ? void_readcache_set_end(f->fd, f->path_key, f->host_path, pos) : 1;
    IOTRACE("E %08X %lld %d\n", ARG(0), (long long)pos, kept);
    if (!kept) { f->cache_wrote = 1; return 1; }
    int error = write_back_released(f->fd, f->path_key, pos);
    if (error) { f->gallery_write_failed = 1; void_set_last_error(void_errno_to_win32(error)); return 0; }
    package_path *package = f->host_path ? package_record(f->host_path, 0) : NULL;
    if (package && package->direct_size >= 0) package->direct_size = pos;
    if (f->direct_size >= 0) f->direct_size = pos;
    return 1;
}

WINAPI_EXPORT(K32, LockFile, 5) { return 1; }
WINAPI_EXPORT(K32, UnlockFile, 5) { return 1; }
WINAPI_EXPORT(K32, LockFileEx, 6) { return 1; }

WINAPI_EXPORT(K32, GetStdHandle, 1)
{
    switch (ARG(0)) {
    case 0xFFFFFFF6u: return std_handles[0];
    case 0xFFFFFFF5u: return std_handles[1];
    case 0xFFFFFFF4u: return std_handles[2];
    default: void_set_last_error(ERROR_INVALID_HANDLE_); return WIN_INVALID_HANDLE;
    }
}

WINAPI_EXPORT(K32, SetStdHandle, 2)
{
    switch (ARG(0)) {
    case 0xFFFFFFF6u: std_handles[0] = ARG(1); return 1;
    case 0xFFFFFFF5u: std_handles[1] = ARG(1); return 1;
    case 0xFFFFFFF4u: std_handles[2] = ARG(1); return 1;
    default: return 0;
    }
}

static uint32_t attributes_of_uncounted(const char *path);
static uint32_t attributes_of(const char *path)
{
    files_flush_all();
    VSTAT_BEGIN(start);
    uint32_t r = attributes_of_uncounted(path);
    VSTAT_END(start, VS_ATTR, 0);
    return r;
}

static uint32_t attributes_of_uncounted(const char *path)
{
    if (!path) { void_set_last_error(ERROR_PATH_NOT_FOUND_); return 0xFFFFFFFFu; }
    int parent_ok = 0, type = -1;
    char *host = to_host_typed(path, &parent_ok, NULL, &type);
    struct stat st;
    if (host && (type == DT_DIR || type == DT_REG)) {
        free(host);
        return type == DT_DIR ? 0x10u : 0x20u;
    }
    if (!host || type == -1 || dircache_stat(host, &st)) {
        void_set_last_error(parent_ok ? ERROR_FILE_NOT_FOUND_ : ERROR_PATH_NOT_FOUND_);
        VLOG("[void] GetFileAttributes(%s): missing", path);
        free(host);
        return 0xFFFFFFFFu;
    }
    free(host);
    if (S_ISDIR(st.st_mode)) return 0x10u;
    return 0x20u;                       /* FILE_ATTRIBUTE_ARCHIVE */
}

WINAPI_EXPORT(K32, GetFileAttributesA, 1)
{
    char *path = void_astr_utf8(ARG(0));
    uint32_t r = attributes_of(path);
    free(path);
    return r;
}

WINAPI_EXPORT(K32, GetFileAttributesW, 1)
{
    char *path = void_wstr_utf8(ARG(0));
    uint32_t r = attributes_of(path);
    free(path);
    return r;
}

static uint32_t delete_file(const char *path)
{
    files_flush_all();
    VSTAT_BEGIN(start);
    char *host = to_host(path, NULL, NULL);
    if (host && refuse_download(host)) {
        IOTRACE("D denied %08X %08X %s\n", g_cur_func, void_vm_readable(g_esp, 4) ? MEM32(g_esp) : 0, host);
        free(host); return 0;
    }
    int ok = 0, error = errno;
    if (host && original_game_object(host) && refuse_game_path(host)) {
        error = ERROR_ACCESS_DENIED_;
    } else if (host) {
        if (!neighborhood_scratch(host) && !neighborhood_mutation(host, NULL)) { free(host); return 0; }
        /* An unlink on FUSE storage took 20-30 ms while a neighborhood loaded:
         * not with the machine, which the audio producer waits for. The caches
         * keep their own locks; the last error goes to the guest afterwards. */
        int saving = neighborhood_path(host) && !neighborhood_scratch(host);
        if (saving) ++neighborhood_inflight;
        int download = downloads_package(host);
        if (!download) void_blocking_begin();
        if (download && package_refuse_unlink(host)) error = EACCES;
        else { ok = !unlink(host); error = errno; }
        if (ok) { dircache_removed(host); void_readcache_changed(host); }
        if (!download) void_blocking_end();
        if (ok) package_note_removed(host);
        if (saving) { --neighborhood_inflight; neighborhood_saved = 0; }
    }
    VSTAT_END(start, VS_DIROP, 0);
    if (!ok) void_set_last_error(void_errno_to_win32(error));
    free(host);
    return ok;
}

WINAPI_EXPORT(K32, DeleteFileA, 1) { char *p = void_astr_utf8(ARG(0)); uint32_t r = delete_file(p); free(p); return r; }
WINAPI_EXPORT(K32, DeleteFileW, 1) { char *p = void_wstr_utf8(ARG(0)); uint32_t r = delete_file(p); free(p); return r; }

/* A later successful fsync cannot repair a short DBPF write. WriteFile,
 * SetEndOfFile and FlushFileBuffers already retain that failure on the handle. */
static int neighborhood_source_error(const char *path)
{
    for (file_t *f = live_files; f; f = f->file_next)
        if (!strcmp(f->host_path, path) && (f->werr || f->gallery_write_failed))
            return f->werr ? f->werr : EIO;
    return 0;
}

static int sync_move_source(const char *path, const struct stat *source, uint64_t *ns)
{
    for (file_t *f = live_files; f; f = f->file_next) {
        struct stat opened;
        if (file_can_sync(f) && !strcmp(f->host_path, path) && !fstat(f->fd, &opened) &&
            opened.st_dev == source->st_dev && opened.st_ino == source->st_ino)
            return sync_file_data(f->fd, ns);
    }
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK);
    if (fd < 0) return errno;
    int error = sync_file_data(fd, ns);
    close(fd);
    return error;
}

static int sync_move_directory(const char *path, uint64_t *ns)
{
    const char *slash = strrchr(path, '/');
    char *parent = slash && slash != path ? strndup(path, (size_t)(slash - path)) : NULL;
    if (slash && slash != path && !parent) return ENOMEM;
    int fd = open(parent ? parent : slash ? "/" : ".", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    int error = fd < 0 ? errno : sync_file_data(fd, ns);
    if (fd >= 0) close(fd);
    free(parent);
    return error;
}

/* Old sdcardfs rejects RENAME_NOREPLACE and hard links. For a closed file
 * exclusively created by this process, publish through an exclusive output
 * descriptor. Never replace a pathname that another process may have filled.
 * Refuse outstanding descriptors/views: copying cannot preserve their inode. */
static int package_move_created_copy(const char *from, const char *to, uint64_t *ns)
{
    int in = open(from, O_RDONLY | O_CLOEXEC | O_NOFOLLOW), out = -1;
    int error = in < 0 ? errno : 0;
    struct stat source, target, current;
    package_path *cap = package_record(from, 0);
    if (!error && (fstat(in, &source) || !S_ISREG(source.st_mode) || !package_created_inode(from, &source))) error = EACCES;
    DIR *fds = !error ? opendir("/proc/self/fd") : NULL;
    if (!error && !fds) error = errno;
    struct dirent *entry;
    while (!error && (entry = readdir(fds))) {
        char *end;
        unsigned long value = strtoul(entry->d_name, &end, 10);
        if (*end || value > INT32_MAX || (int)value == in || (int)value == cap->created_fd) continue;
        if (!fstat((int)value, &current) && current.st_dev == source.st_dev && current.st_ino == source.st_ino) error = EBUSY;
    }
    if (fds) closedir(fds);
    FILE *maps = !error ? fopen("/proc/self/maps", "r") : NULL;
    if (!error && !maps) error = errno;
    char line[4096];
    while (!error && fgets(line, sizeof line, maps)) {
        unsigned device_major, device_minor;
        unsigned long long inode;
        if (sscanf(line, "%*s %*s %*s %x:%x %llu", &device_major, &device_minor, &inode) == 3 &&
            inode == source.st_ino && device_major == major(source.st_dev) && device_minor == minor(source.st_dev)) error = EBUSY;
    }
    if (maps) fclose(maps);
    if (!error) { out = package_open_destination(to, O_WRONLY | O_CREAT | O_EXCL); if (out < 0) error = errno; }
    if (!error) error = copy_fd_contents(in, out, 0);
    if (!error) error = sync_file_data(out, ns);
    if (!error && (fstat(out, &target) || stat(to, &current) || current.st_dev != target.st_dev || current.st_ino != target.st_ino)) error = EACCES;
    if (!error && (stat(from, &current) || current.st_dev != source.st_dev || current.st_ino != source.st_ino)) error = EACCES;
    if (!error && unlink(from)) error = errno;
    if (!error) package_note_removed(from);
    if (out >= 0) close(out);
    if (in >= 0) close(in);
    if (error) { errno = error; return -1; }
    return 0;
}

static uint32_t move_file(const char *from, const char *to, int replace)
{
    VSTAT_BEGIN(start);
    char *a = to_host(from, NULL, NULL), *b = to_host(to, NULL, NULL);
    if ((a && refuse_download(a)) || (b && refuse_download(b))) { free(a); free(b); return 0; }
    if (!neighborhood_mutation(a, NULL) || !neighborhood_mutation(b, NULL)) { free(a); free(b); return 0; }
    /* Path resolution may yield the machine. Drain writes after it returns. */
    files_flush_all();
    struct stat st;
    int ok = 0;
    struct moved_file { file_t *file; char *path; } *moved = NULL;
    size_t count = 0;
    if (a && b && ((original_game_object(a) && refuse_game_path(a)) ||
                   (original_game_object(b) && refuse_game_path(b)))) goto done;
    if (a && b) {
        int exists = !lstat(b, &st);
        if (exists && (!replace || S_ISDIR(st.st_mode))) {
            void_set_last_error(ERROR_ALREADY_EXISTS_);
            goto done;
        }
        if (exists && !strcmp(a, b)) { ok = 1; goto done; }
        size_t prefix = strlen(a);
        for (file_t *f = live_files; f; f = f->file_next)
            if (!strncmp(f->host_path, a, prefix) && (!f->host_path[prefix] || f->host_path[prefix] == '/')) ++count;
        if (count && !(moved = calloc(count, sizeof *moved))) {
            void_set_last_error(ERROR_NOT_ENOUGH_MEMORY_);
            goto done;
        }
        size_t i = 0;
        for (file_t *f = live_files; f; f = f->file_next) {
            if (strncmp(f->host_path, a, prefix) || (f->host_path[prefix] && f->host_path[prefix] != '/')) continue;
            moved[i].file = f;
            moved[i].path = malloc(strlen(b) + strlen(f->host_path + prefix) + 1);
            if (!moved[i].path) { void_set_last_error(ERROR_NOT_ENOUGH_MEMORY_); goto done; }
            strcpy(moved[i].path, b);
            strcat(moved[i].path, f->host_path + prefix);
            ++i;
        }
        void_readcache_flush_all();
        if (exists) {
            /* Let a deferred reader keep the old destination's inode across an atomic replace. */
            for (file_t *f = live_files; f; f = f->file_next) {
                if (!f->lazy || f->zip_entry || strcmp(f->host_path, b)) continue;
                int fd = open(b, f->lazy_flags, 0664);
                if (fd < 0 || (f->lazy_pos && lseek(fd, f->lazy_pos, SEEK_SET) < 0)) {
                    int error = errno;
                    if (fd >= 0) close(fd);
                    void_set_last_error(void_errno_to_win32(error));
                    goto done;
                }
                f->fd = fd;
                void_fs_fd_opened();
                f->lazy = 0;
                if ((f->lazy_flags & O_ACCMODE) != O_RDONLY) {
                    f->writable = 1;
                    dircache_writer(b, 1);
                }
            }
        }
        uint64_t sync_ns = 0;
        int sync_move = 0, sync_ok = 1;
        if (path_below(a, data_root)) {
            static int source_sync_failed;
            struct stat source;
            if (lstat(a, &source)) {
                int error = errno;
                if (error != ENOENT)
                    log_sync_failure_once(&source_sync_failed, "rename source stat", error);
                if (neighborhood_path(b)) {
                    void_set_last_error(void_errno_to_win32(error));
                    goto done;
                }
            } else if (S_ISREG(source.st_mode)) {
                sync_move = 1;
                int saving = neighborhood_path(b);
                int error = saving ? neighborhood_source_error(a) : 0;
                if (!error) error = sync_move_source(a, &source, &sync_ns);
                if (error) sync_ok = 0;
                log_sync_failure_once(&source_sync_failed, "rename source fsync", error);
                if (saving && error) {
                    void_set_last_error(void_errno_to_win32(error));
                    goto done;
                }
            }
        }
        /* Never replace a concurrently imported package after an absent-path
         * check. renameat2's no-replace flag makes publication atomic. Older
         * kernels safely refuse this operation if they lack the syscall. */
        int renamed;
        if (downloads_package(b)) {
            renamed = syscall(__NR_renameat2, AT_FDCWD, a, AT_FDCWD, b, 1u);
            if (renamed && (errno == ENOSYS || errno == EINVAL || errno == EOPNOTSUPP)) {
                /* Old kernels may lack renameat2. A hard-link publication is
                 * also exclusive. If unlink fails, keep both names rather
                 * than risking removal of a concurrently replaced target. */
                if (!link(a, b)) renamed = unlink(a);
                else if (!count) renamed = package_move_created_copy(a, b, &sync_ns);
            }
        } else renamed = rename(a, b);
        if (renamed && errno == EEXIST && downloads_package(b)) package_deny(b);
        else if (renamed) void_set_last_error(void_errno_to_win32(errno));
        else {
            ok = 1;
            package_note_moved(a, b);
            package_forget(a); package_forget(b);
            if (sync_move) {
                static int directory_sync_failed;
                int error = sync_move_directory(b, &sync_ns);
                if (error) sync_ok = 0;
                log_sync_failure_once(&directory_sync_failed, "rename destination directory fsync", error);
            }
            if (exists) {
                for (file_t **link = &live_files; *link;) {
                    file_t *f = *link;
                    if (strcmp(f->host_path, b)) { link = &f->file_next; continue; }
                    *link = f->file_next;
                    if (f->writable) dircache_writer(b, -1);
                    free(f->host_path);
                    f->host_path = NULL;
                    f->path_key = 0;
                    f->cached_reads = f->writable = f->delete_on_close = f->neighborhood_pending = 0;
                }
            }
            dircache_renamed(a, b);
            /* DBPF compaction keeps both old and new package handles alive across renames. */
            for (size_t i = 0; i < count; ++i) {
                file_t *f = moved[i].file;
                free(f->host_path);
                f->host_path = moved[i].path;
                moved[i].path = NULL;
                f->path_key = f->direct_size >= 0 ? 0 : file_path_key(f->host_path);
                struct stat moved_stat;
                f->mod_readonly = downloads_package(f->host_path) &&
                    (stat(f->host_path, &moved_stat) || !package_created_inode(f->host_path, &moved_stat));
                if (f->writable) dircache_writer(f->host_path, 1);
            }
            void_readcache_clear();
            neighborhood_publish(a, b, sync_move && sync_ok);
        }
        if (sync_move) VLOG("[files] rename fsync %.3f ms (rename %s)", sync_ns / 1000000.0, ok ? "ok" : "failed");
    } else void_set_last_error(ERROR_PATH_NOT_FOUND_);
done:
    IOTRACE("N %d %d %s -> %s\n", replace, ok, from ? from : "", to ? to : "");
    if (moved) for (size_t i = 0; i < count; ++i) free(moved[i].path);
    free(moved);
    free(a); free(b);
    VSTAT_END(start, VS_DIROP, 0);
    return ok;
}

WINAPI_EXPORT(K32, MoveFileA, 2)
{
    char *a = void_astr_utf8(ARG(0)), *b = void_astr_utf8(ARG(1));
    uint32_t r = move_file(a, b, 0);
    free(a); free(b);
    return r;
}

WINAPI_EXPORT(K32, MoveFileW, 2)
{
    char *a = void_wstr_utf8(ARG(0)), *b = void_wstr_utf8(ARG(1));
    uint32_t r = move_file(a, b, 0);
    free(a); free(b);
    return r;
}

WINAPI_EXPORT(K32, CreateDirectoryW, 2)
{
    VSTAT_BEGIN(start);
    char *path = void_wstr_utf8(ARG(0));
    char *host = to_host(path, NULL, NULL);
    uint32_t ok = 0;
    if (host) {
        if (original_game_path(host) && access(host, F_OK)) log_game_path_once(host, 0);
        if (!neighborhood_mutation(host, NULL)) { free(host); free(path); return 0; }
        if (!mkdir(host, 0775)) { ok = 1; dircache_created(host, 1); gallery_mark_directory(host); }
        else void_set_last_error(errno == EEXIST ? ERROR_ALREADY_EXISTS_ : void_errno_to_win32(errno));
    } else {
        void_set_last_error(ERROR_PATH_NOT_FOUND_);
    }
    VLOG("[void] CreateDirectoryW(%s) = %u", path, ok);
    free(host); free(path);
    VSTAT_END(start, VS_DIROP, 0);
    return ok;
}

WINAPI_EXPORT(K32, CreateDirectoryA, 2)
{
    char *path = void_astr_utf8(ARG(0));
    char *host = to_host(path, NULL, NULL);
    uint32_t ok = 0;
    if (host) {
        if (original_game_path(host) && access(host, F_OK)) log_game_path_once(host, 0);
        if (!neighborhood_mutation(host, NULL)) { free(host); free(path); return 0; }
        if (!mkdir(host, 0775)) { ok = 1; dircache_created(host, 1); gallery_mark_directory(host); }
        else void_set_last_error(errno == EEXIST ? ERROR_ALREADY_EXISTS_ : void_errno_to_win32(errno));
    }
    free(host); free(path);
    return ok;
}

/* GetFullPathName: the normalized absolute Windows path. */
static uint32_t full_path(const char *in, uint32_t buffer, uint32_t capacity, uint32_t file_part, int wide)
{
    char norm[1024];
    if (!in || !normalize(in, norm, sizeof norm)) { void_set_last_error(ERROR_INVALID_PARAMETER_); return 0; }
    /* Keep a trailing separator the caller supplied. */
    size_t in_len = strlen(in);
    if (in_len && (in[in_len - 1] == '\\' || in[in_len - 1] == '/') && strlen(norm) > 3) strcat(norm, "\\");
    uint32_t written = wide ? void_utf8_to_gw(norm, buffer, capacity) : void_utf8_to_ga(norm, buffer, capacity);
    uint32_t units = 0;
    if (wide) { if (written + 1 > capacity) return written; units = written; }
    else { if (written + 1 > capacity) return written; units = written; }
    if (file_part) {
        uint32_t last = 0;
        for (uint32_t i = 0; i < units; ++i) {
            uint32_t c = wide ? MEM16(buffer + 2 * i) : MEM8(buffer + i);
            if (c == '\\') last = i + 1;
        }
        MEM32(file_part) = last < units ? buffer + (wide ? 2 * last : last) : 0;
    }
    return units;
}

WINAPI_EXPORT(K32, GetFullPathNameA, 4)
{
    char *p = void_astr_utf8(ARG(0));
    uint32_t r = full_path(p, ARG(2), ARG(1), ARG(3), 0);
    free(p);
    return r;
}

WINAPI_EXPORT(K32, GetFullPathNameW, 4)
{
    char *p = void_wstr_utf8(ARG(0));
    uint32_t r = full_path(p, ARG(2), ARG(1), ARG(3), 1);
    free(p);
    return r;
}

static const char temp_dir[] = "C:\\Users\\Player\\AppData\\Local\\Temp\\";

WINAPI_EXPORT(K32, GetTempPathA, 2)
{
    uint32_t n = void_utf8_to_ga(temp_dir, ARG(1), ARG(0));
    return n;
}

WINAPI_EXPORT(K32, GetTempPathW, 2)
{
    uint32_t n = void_utf8_to_gw(temp_dir, ARG(1), ARG(0));
    return n;
}

static uint32_t temp_file_name(const char *dir, const char *prefix, uint32_t unique, char *out, size_t cap)
{
    static uint32_t counter;
    uint32_t number = unique ? unique : (uint32_t)(void_tick_ms() + ++counter) & 0xFFFFu;
    for (int attempt = 0; attempt < 65536; ++attempt) {
        if (!number) number = 1;
        snprintf(out, cap, "%s%s%.3s%X.tmp", dir, (dir[0] && dir[strlen(dir) - 1] == '\\') ? "" : "\\", prefix ? prefix : "", number);
        if (unique) return number;
        char *host = to_host(out, NULL, NULL);
        int fd = host ? open(host, O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC, 0664) : -1;
        if (fd >= 0) package_note_created(host, fd);
        if (fd >= 0) { dircache_created(host, 0); void_readcache_changed(host); }
        free(host);
        if (fd >= 0) { close(fd); return number; }
        number = (number + 1) & 0xFFFFu;
    }
    return 0;
}

WINAPI_EXPORT(K32, GetTempFileNameA, 4)
{
    char *dir = void_astr_utf8(ARG(0)), *prefix = void_astr_utf8(ARG(1));
    char name[1024];
    uint32_t r = temp_file_name(dir ? dir : "", prefix, ARG(2), name, sizeof name);
    if (r) void_utf8_to_ga(name, ARG(3), WIN_MAX_PATH);
    free(dir); free(prefix);
    return r;
}

WINAPI_EXPORT(K32, GetTempFileNameW, 4)
{
    char *dir = void_wstr_utf8(ARG(0)), *prefix = void_wstr_utf8(ARG(1));
    char name[1024];
    uint32_t r = temp_file_name(dir ? dir : "", prefix, ARG(2), name, sizeof name);
    if (r) void_utf8_to_gw(name, ARG(3), WIN_MAX_PATH);
    free(dir); free(prefix);
    return r;
}

/* ------------------------------------------------------------ find files */
typedef struct {
    char **names;
    int count, next;
    int wide;                  /* WIN32_FIND_DATAW (592 bytes) or A (320) */
    int extender_downloads;
    int package_scan;
    char dir[2048];
} find_t;

/* FindFirstFile's name filter over a listing: the pattern case-insensitively,
 * and a trailing dot also matching names without an extension. */
typedef struct { find_t *f; const char *pattern; int all; } find_match;

static void find_gather(void *arg, const char *name, unsigned char type)
{
    if (s2_gallery_marker_name(name)) return;
    (void)type;
    find_match *m = (find_match *)arg;
    if (!strcmp(name, ".") || !strcmp(name, "..")) return;
    char child[4096];
    snprintf(child, sizeof child, "%s/%s", m->f->dir, name);
    size_t root_len = strlen(game_root);
    if (!strncmp(child, game_root, root_len) && child[root_len] == '/' &&
        !pack_path_enabled(child + root_len + 1)) return;
    size_t n = strlen(m->pattern);
    if (m->all || !fnmatch(m->pattern, name, FNM_CASEFOLD) || (n && m->pattern[n - 1] == '.' && !strchr(name, '.'))) {
        find_t *f = m->f;
        f->names = (char **)realloc(f->names, sizeof(char *) * (size_t)(f->count + 1));
        f->names[f->count++] = strdup(name);
    }
}

static void find_destroy(void_object *o)
{
    find_t *f = (find_t *)o->data;
    for (int i = 0; i < f->count; ++i) free(f->names[i]);
    free(f->names);
}

static uint64_t unix_to_filetime(time_t t, long ns)
{
    return (uint64_t)t * 10000000ull + (uint64_t)ns / 100u + 116444736000000000ull;
}

static int fill_find_data(find_t *f, const char *name, uint32_t out)
{
    char host[4096];
    snprintf(host, sizeof host, "%s/%s", f->dir, name);
    struct stat st;
    memset(GPTR(out), 0, f->wide ? 592 : 320);
    if (dircache_stat(host, &st)) {
        const char *package = f->extender_downloads ? s2_extender_download_path(name) : NULL;
        if (!package || dircache_stat(package, &st)) return 0;
    }
    if (package_prepare(host, -1, &st, NULL) && f->package_scan) {
        package_path *p = package_record(host, 0);
        if (p && p->damaged_candidate && damaged_metadata_old(&p->checked_stat))
            damaged_package_record(host, st.st_size, p->damaged_magic, 4, &p->checked_stat);
        return 0;
    }
    MEM32(out) = S_ISDIR(st.st_mode) ? 0x10u : 0x20u;
    uint64_t ct = unix_to_filetime(st.st_ctim.tv_sec, st.st_ctim.tv_nsec);
    uint64_t at = unix_to_filetime(st.st_atim.tv_sec, st.st_atim.tv_nsec);
    uint64_t mt = unix_to_filetime(st.st_mtim.tv_sec, st.st_mtim.tv_nsec);
    MEM64(out + 4) = ct; MEM64(out + 12) = at; MEM64(out + 20) = mt;
    MEM32(out + 28) = S_ISDIR(st.st_mode) ? 0 : (uint32_t)((uint64_t)st.st_size >> 32);
    MEM32(out + 32) = S_ISDIR(st.st_mode) ? 0 : (uint32_t)st.st_size;
    if (f->wide) void_utf8_to_gw(name, out + 44, 260);
    else void_utf8_to_ga(name, out + 44, 260);
    return 1;
}

static uint32_t find_first_uncounted(char *pattern_path, uint32_t out, int wide);
static uint32_t find_first(char *pattern_path, uint32_t out, int wide)
{
    files_flush_all();
    VSTAT_BEGIN(start);
    uint32_t h = find_first_uncounted(pattern_path, out, wide);
    VSTAT_END(start, VS_FIND, 0);
    return h;
}

static uint32_t find_first_uncounted(char *pattern_path, uint32_t out, int wide)
{
    if (!pattern_path) { void_set_last_error(ERROR_PATH_NOT_FOUND_); return WIN_INVALID_HANDLE; }
    char norm[1024];
    if (!normalize(pattern_path, norm, sizeof norm)) { free(pattern_path); void_set_last_error(ERROR_PATH_NOT_FOUND_); return WIN_INVALID_HANDLE; }
    char *slash = strrchr(norm, '\\');
    char pattern[512];
    snprintf(pattern, sizeof pattern, "%s", slash ? slash + 1 : norm);
    if (slash) *slash = 0;
    if (strlen(norm) == 2) strcat(norm, "\\");
    int extender_downloads = s2_extender_download_name(0) && !strcasecmp(norm, s2_extender_downloads_dir);
    int parent_ok = 0, dir_type = -1;
    char *host_dir = to_host_typed(norm, &parent_ok, NULL, &dir_type);
    if (!host_dir || dir_type == DT_REG || (dir_type == -1 && dircache_active())) {
        VLOG("[void] FindFirstFileW(%s): no directory", pattern_path);
        free(host_dir); free(pattern_path);
        void_set_last_error(ERROR_PATH_NOT_FOUND_);
        return WIN_INVALID_HANDLE;
    }
    void_readcache_flush_dir(host_dir);
    find_t gathered = {0}, *f = &gathered;
    f->wide = wide;
    f->extender_downloads = extender_downloads;
    const char *relative = profile_data_relative(host_dir);
    f->package_scan = strpbrk(pattern, "*?") && relative && !strncasecmp(relative, "Downloads", 9) &&
        (!relative[9] || relative[9] == '/');
    snprintf(f->dir, sizeof f->dir, "%s", host_dir);
    /* "*.*" matches every name, as on Windows. Every directory but a drive
     * root lists "." and ".." there; Android's FUSE /sdcard leaves them out,
     * and the game tests that a directory exists by FindFirstFile(dir\*.*)
     * succeeding (an empty one looked missing, so it never created its
     * Documents tree). */
    find_match match = { f, pattern, !strcmp(pattern, "*") || !strcmp(pattern, "*.*") };
    int root = strlen(norm) <= 3;
    /* Windows lists "." and ".." first; prepend them, and skip readdir's. */
    const char *dot_names[2] = {".", ".."};
    for (int i = 0; i < 2 && !root; ++i) {
        if (match.all || !fnmatch(pattern, dot_names[i], FNM_CASEFOLD)) {
            f->names = (char **)realloc(f->names, sizeof(char *) * (size_t)(f->count + 1));
            f->names[f->count++] = strdup(dot_names[i]);
        }
    }
    /* A cached listing (dircache.c) answers holding the machine; reading a
     * folder from FUSE releases it. */
    int listed = dircache_list(host_dir, find_gather, &match, 1);
    if (!listed) {
        void_blocking_begin();
        listed = dircache_list(host_dir, find_gather, &match, 0);
        if (!listed) {
            DIR *d = opendir(host_dir);
            if (d) {
                struct dirent *e;
                while ((e = readdir(d))) find_gather(&match, e->d_name, e->d_type);
                closedir(d);
                listed = 1;
            }
        }
        void_blocking_end();
    }
    if (extender_downloads) {
        const char *name;
        for (unsigned i = 0; (name = s2_extender_download_name(i)); ++i) {
            if (!s2_extender_download_path(name)) continue;
            int j = 0;
            while (j < f->count && strcasecmp(f->names[j], name)) ++j;
            if (j == f->count) find_gather(&match, name, DT_REG);
            listed = 1;
        }
    }
    free(host_dir);
    if (!listed) {
        VLOG("[void] FindFirstFileW(%s): no directory", pattern_path);
        for (int i = 0; i < f->count; ++i) free(f->names[i]);
        free(f->names);
        free(pattern_path);
        void_set_last_error(ERROR_PATH_NOT_FOUND_);
        return WIN_INVALID_HANDLE;
    }
    void_object *o = void_object_new(VOID_OBJ_FIND, sizeof(find_t));
    *(find_t *)o->data = gathered;
    f = (find_t *)o->data;
    o->destroy = find_destroy;
    VLOG("[void] FindFirstFileW(%s): %d matches", pattern_path, f->count);
    free(pattern_path);
    while (f->next < f->count && !fill_find_data(f, f->names[f->next], out)) ++f->next;
    if (f->next >= f->count) {
        void_object_release(o);
        void_set_last_error(ERROR_FILE_NOT_FOUND_);
        return WIN_INVALID_HANDLE;
    }
    ++f->next;
    return void_handle_new(o);
}

WINAPI_EXPORT(K32, FindFirstFileW, 2) { return find_first(void_wstr_utf8(ARG(0)), ARG(1), 1); }
WINAPI_EXPORT(K32, FindFirstFileA, 2) { return find_first(void_astr_utf8(ARG(0)), ARG(1), 0); }
/* FindExInfoStandard/Basic, FindExSearchNameMatch (or LimitToDirectories as a hint). */
WINAPI_EXPORT(K32, FindFirstFileExW, 6) { return find_first(void_wstr_utf8(ARG(0)), ARG(2), 1); }
WINAPI_EXPORT(K32, FindFirstFileExA, 6) { return find_first(void_astr_utf8(ARG(0)), ARG(2), 0); }

static uint32_t find_next(void)
{
    void_object *o __attribute__((cleanup(release_file_operation))) = void_handle_acquire(ARG(0), VOID_OBJ_FIND);
    if (!o) { void_set_last_error(ERROR_INVALID_HANDLE_); return 0; }
    find_t *f = (find_t *)o->data;
    VSTAT_BEGIN(start);
    while (f->next < f->count) {
        if (fill_find_data(f, f->names[f->next++], ARG(1))) { VSTAT_END(start, VS_FINDNEXT, 0); return 1; }
    }
    VSTAT_END(start, VS_FINDNEXT, 0);
    void_set_last_error(ERROR_NO_MORE_FILES_);
    return 0;
}
WINAPI_EXPORT(K32, FindNextFileW, 2) { return find_next(); }
WINAPI_EXPORT(K32, FindNextFileA, 2) { return find_next(); }

WINAPI_EXPORT(K32, FindClose, 1)
{
    if (!void_handle_get(ARG(0), VOID_OBJ_FIND)) { void_set_last_error(ERROR_INVALID_HANDLE_); return 0; }
    void_handle_close(ARG(0));
    return 1;
}

/* ------------------------------------------------------------- mappings */
typedef struct { int fd; uint64_t size; uint32_t protect; uint64_t written_key; int copy_on_write; int neighborhood; int mod_readonly; int direct_read; const zm_entry *zip_entry; } mapping_t;

static void mapping_destroy(void_object *o)
{
    mapping_t *m = (mapping_t *)o->data;
    if (m->fd >= 0) { close(m->fd); void_fs_fd_closed(); }
    if (m->written_key) void_readcache_changed_key(m->written_key);
}

WINAPI_EXPORT(K32, CreateFileMappingA, 6)
{
    uint32_t file = ARG(0), protect = ARG(2);
    uint64_t size = ((uint64_t)ARG(3) << 32) | ARG(4);
    int fd;
    uint64_t written_key = 0;
    int neighborhood = 0;
    int direct_read = 0;
    const zm_entry *zip_entry = NULL;
    if (file == WIN_INVALID_HANDLE) {
        char path[1100];
        snprintf(path, sizeof path, "%s/Temp/.mapping-XXXXXX", data_root);
        fd = mkstemp(path);
        if (fd >= 0) void_fs_fd_opened();
        if (fd < 0 || !size) {
            if (fd >= 0) { close(fd); void_fs_fd_closed(); }
            void_set_last_error(ERROR_INVALID_PARAMETER_); return 0;
        }
        unlink(path);
        if (ftruncate(fd, (off_t)size)) {
            close(fd); void_fs_fd_closed();
            void_set_last_error(ERROR_NOT_ENOUGH_MEMORY_); return 0;
        }
    } else {
        void_object *object __attribute__((cleanup(release_file_operation))) = void_handle_acquire(file, VOID_OBJ_FILE);
        file_t *f = object ? object->data : NULL;
        if (!f) { void_set_last_error(ERROR_INVALID_HANDLE_); return 0; }
        if (f->mod_readonly && (protect & 0xFFu) != 0x02u && (protect & 0xFFu) != 0x20u) {
            package_deny(f->host_path); return 0;
        }
        if (f->zip_entry && ((protect & 0xFFu) == 0x02u || (protect & 0xFFu) == 0x08u)) {
            zip_entry = f->zip_entry;
            if (!size) size = zip_entry->size;
            if (size > zip_entry->size) { void_set_last_error(ERROR_ACCESS_DENIED_); return 0; }
            fd = -1;
        } else {
            file_flush(f);
            if (f->is_dir || file_open_now(f, file)) { void_set_last_error(f->is_dir ? ERROR_ACCESS_DENIED_ : void_errno_to_win32(errno)); return 0; }
            void_readcache_flush_key(f->path_key);
            if (!original_game_path(f->host_path) && ((protect & 0xFFu) == 0x04u || (protect & 0xFFu) == 0x40u)) {
                if (!neighborhood_mutation(f->host_path, f)) return 0;
                neighborhood = neighborhood_path(f->host_path)
                    || (path_below(f->host_path, data_root) && neighborhood_scratch(f->host_path));
                written_key = f->path_key;
                if (written_key) void_readcache_changed_key(written_key);
            }
            direct_read = f->direct_size >= 0;
            int source = direct_read ? file_direct_reader(f) : f->fd;
            fd = source < 0 ? -1 : dup(source);
            if (fd >= 0) void_fs_fd_opened();
            struct stat st;
            if (fd < 0 || fstat(fd, &st)) {
                int error = errno;
                if (fd >= 0) { close(fd); void_fs_fd_closed(); }
                void_set_last_error(void_errno_to_win32(error));
                return 0;
            }
            file_package_stat(f, &st);
            if (!size) size = (uint64_t)st.st_size;
            else if (size > (uint64_t)st.st_size) {
                uint32_t page = protect & 0xFFu;
                if (size > INT64_MAX || (page != 0x04u && page != 0x40u) || ftruncate(fd, (off_t)size)) {
                    close(fd);
                    void_fs_fd_closed();
                    void_set_last_error(ERROR_ACCESS_DENIED_);
                    return 0;
                }
            }
        }
    }
    void_object *o = void_object_new(VOID_OBJ_MAPPING, sizeof(mapping_t));
    mapping_t *m = (mapping_t *)o->data;
    m->fd = fd;
    m->size = size;
    m->protect = protect;
    m->direct_read = direct_read;
    m->mod_readonly = file != WIN_INVALID_HANDLE && file_get(file) && file_get(file)->mod_readonly;
    m->written_key = written_key;
    m->neighborhood = neighborhood;
    m->copy_on_write = file != WIN_INVALID_HANDLE && file_get(file) && original_game_path(file_get(file)->host_path);
    m->zip_entry = zip_entry;
    o->destroy = mapping_destroy;
    void_set_last_error(0);
    return void_handle_new(o);
}

WINAPI_EXPORT(K32, OpenFileMappingA, 3)
{
    void_set_last_error(ERROR_FILE_NOT_FOUND_);
    return 0;
}

WINAPI_EXPORT(K32, MapViewOfFile, 5)
{
    void_object *o = void_handle_get(ARG(0), VOID_OBJ_MAPPING);
    if (!o) { void_set_last_error(ERROR_INVALID_HANDLE_); return 0; }
    mapping_t *m = (mapping_t *)o->data;
    uint32_t access = ARG(1);
    uint64_t offset = ((uint64_t)ARG(2) << 32) | ARG(3);
    uint64_t size = ARG(4) ? ARG(4) : m->size - offset;
    if (offset > m->size || size > m->size - offset || size > 0x7FFF0000u || !size) { void_set_last_error(ERROR_INVALID_PARAMETER_); return 0; }
    int writable = (access & 2u) != 0 || (access & 1u) != 0;
    int shared = !(access & 1u);           /* FILE_MAP_COPY is private */
    if (m->mod_readonly && ((access & 3u) || access == 0x000F001Fu)) {
        void_set_last_error(ERROR_ACCESS_DENIED_); return 0;
    }
    if (m->direct_read) {
        /* mmap faults still use the stale upper inode size. Materialize read
         * or private-copy views through the verified direct descriptor. */
        if ((offset & (GUEST_GRANULARITY - 1)) || (writable && shared)) {
            void_set_last_error(ERROR_ACCESS_DENIED_); return 0;
        }
        uint32_t va = void_vm_alloc(0, (uint32_t)size, 0x3000u, 0x04u);
        if (!va) return 0;
        void_blocking_begin();
        ssize_t got = package_direct_pread(m->fd, GPTR(va), (size_t)size, (off_t)offset);
        void_blocking_end();
        if (got != (ssize_t)size) { void_vm_unmap_file(va); void_set_last_error(30u); return 0; }
        uint32_t old;
        if (!writable) void_vm_protect(va, (uint32_t)size, 0x02u, &old);
        return va;
    }
    if (m->zip_entry) {
        const zm_entry *entry = m->zip_entry;
        if ((offset & (GUEST_GRANULARITY - 1)) || (writable && !(access & 1u))) {
            void_set_last_error(ERROR_ACCESS_DENIED_); return 0;
        }
        uint32_t va = void_mem_diag_enabled
            ? void_md_vm_alloc(0, (uint32_t)size, 0x3000u, 0x04u, __FILE__, __LINE__, g_cur_func)
            : void_vm_alloc(0, (uint32_t)size, 0x3000u, 0x04u);
        if (!va) return 0;
        void_blocking_begin();
        long long got = s2_zip_read(entry, GPTR(va), (size_t)size, offset);
        void_blocking_end();
        if (got != (long long)size) { void_vm_unmap_file(va); void_set_last_error(ERROR_ACCESS_DENIED_); return 0; }
        uint32_t old;
        if (!writable) void_vm_protect(va, (uint32_t)size, 0x02u, &old);
        return va;
    }
    if (m->copy_on_write && writable) shared = 0; /* original game files never get shared writable mappings */
    neighborhood_view *view = NULL;
    if (m->neighborhood && writable && shared) {
        // A retained mapping handle can be mapped again after a completed save.
        if (neighborhood_clean && !neighborhood_marker("running")) {
            void_set_last_error(ERROR_ACCESS_DENIED_);
            return 0;
        }
        neighborhood_clean = neighborhood_saved = 0;
        neighborhood_last_mutation = neighborhood_millis();
        snprintf(neighborhood_mutation_path, sizeof neighborhood_mutation_path, "%s", "(shared writable view)");
        view = calloc(1, sizeof *view);
        if (!view) { void_set_last_error(ERROR_NOT_ENOUGH_MEMORY_); return 0; }
        view->fd = dup(m->fd);
        if (view->fd < 0) { free(view); void_set_last_error(ERROR_NOT_ENOUGH_MEMORY_); return 0; }
        void_fs_fd_opened();                     /* the view keeps its own descriptor */
    }
    uint32_t va = void_mem_diag_enabled
        ? void_md_vm_map_file(m->fd, offset, (uint32_t)size, writable, shared, __FILE__, __LINE__, g_cur_func)
        : void_vm_map_file(m->fd, offset, (uint32_t)size, writable, shared);
    if (view) {
        if (va) { view->address = va; view->next = neighborhood_views; neighborhood_views = view; }
        else { close(view->fd); void_fs_fd_closed(); free(view); }
    }
    VLOG("[void] MapViewOfFile(%08X, off %llX, %llX) = %08X", ARG(0), (unsigned long long)offset,
        (unsigned long long)size, va);
    return va;
}

WINAPI_EXPORT(K32, UnmapViewOfFile, 1)
{
    uint32_t address = ARG(0);
    uint32_t ok = (uint32_t)void_vm_unmap_file(address);
    if (ok) for (neighborhood_view **link = &neighborhood_views; *link; link = &(*link)->next) {
        neighborhood_view *view = *link;
        if (view->address != address) continue;
        *link = view->next;
        struct stat st;
        if (fstat(view->fd, &st) || st.st_nlink) {
            // Stores after publication bypass WriteFile. A linked writable view
            // cannot turn a blocked candidate into a clean save just by unmapping.
            neighborhood_saved = 0;
            neighborhood_last_mutation = neighborhood_millis();
            snprintf(neighborhood_mutation_path, sizeof neighborhood_mutation_path,
                "%s", "(unmapped shared writable view)");
        }
        close(view->fd);
        void_fs_fd_closed();
        free(view);
        break;
    }
    return ok;
}

/* ---------------------------------------------- more file APIs (Sims 2) */
static int stat_path(const char *path, struct stat *st, int *parent_ok)
{
    files_flush_all();
    int parent = 0;
    char *host = path ? to_host(path, &parent, NULL) : NULL;
    if (host) void_readcache_flush_path(host);
    int ok = host && !dircache_stat(host, st);
    if (ok) package_prepare(host, -1, st, NULL);
    free(host);
    if (parent_ok) *parent_ok = parent;
    return ok;
}

/* WIN32_FILE_ATTRIBUTE_DATA: attributes, three FILETIMEs, size high/low. */
static uint32_t file_attributes_ex(const char *path, uint32_t out)
{
    struct stat st;
    int parent_ok = 0;
    if (!stat_path(path, &st, &parent_ok)) {
        void_set_last_error(parent_ok ? ERROR_FILE_NOT_FOUND_ : ERROR_PATH_NOT_FOUND_);
        return 0;
    }
    MEM32(out) = S_ISDIR(st.st_mode) ? 0x10u : 0x20u;
    MEM64(out + 4) = unix_to_filetime(st.st_ctim.tv_sec, st.st_ctim.tv_nsec);
    MEM64(out + 12) = unix_to_filetime(st.st_atim.tv_sec, st.st_atim.tv_nsec);
    MEM64(out + 20) = unix_to_filetime(st.st_mtim.tv_sec, st.st_mtim.tv_nsec);
    MEM32(out + 28) = S_ISDIR(st.st_mode) ? 0 : (uint32_t)((uint64_t)st.st_size >> 32);
    MEM32(out + 32) = S_ISDIR(st.st_mode) ? 0 : (uint32_t)st.st_size;
    return 1;
}
WINAPI_EXPORT(K32, GetFileAttributesExA, 3)
{
    char *p = void_astr_utf8(ARG(0));
    uint32_t r = file_attributes_ex(p, ARG(2));
    free(p);
    return r;
}
WINAPI_EXPORT(K32, GetFileAttributesExW, 3)
{
    char *p = void_wstr_utf8(ARG(0));
    uint32_t r = file_attributes_ex(p, ARG(2));
    free(p);
    return r;
}

static int fstat_handle(uint32_t h, struct stat *st)
{
    file_t *f = file_get(h);
    if (!f) { void_set_last_error(ERROR_INVALID_HANDLE_); return 0; }
    if (f->zip_entry) return !s2_zip_stat(f->host_path, st);
    file_flush(f);
    void_readcache_flush_key(f->path_key);
    if (f->lazy) {
        if (!dircache_stat(f->host_path, st)) { file_package_stat(f, st); return 1; }
        void_set_last_error(void_errno_to_win32(errno));
        return 0;
    }
    if (f->fd >= 0 && !fstat(f->fd, st)) { file_package_stat(f, st); return 1; }
    if (f->host_path && !stat(f->host_path, st)) { file_package_stat(f, st); return 1; }
    void_set_last_error(ERROR_INVALID_HANDLE_);
    return 0;
}

WINAPI_EXPORT(K32, GetFileTime, 4)
{
    struct stat st;
    if (!fstat_handle(ARG(0), &st)) return 0;
    if (ARG(1)) MEM64(ARG(1)) = unix_to_filetime(st.st_ctim.tv_sec, st.st_ctim.tv_nsec);
    if (ARG(2)) MEM64(ARG(2)) = unix_to_filetime(st.st_atim.tv_sec, st.st_atim.tv_nsec);
    if (ARG(3)) MEM64(ARG(3)) = unix_to_filetime(st.st_mtim.tv_sec, st.st_mtim.tv_nsec);
    return 1;
}

WINAPI_EXPORT(K32, SetFileTime, 4)
{
    file_t *f = file_get(ARG(0));
    if (!f) { void_set_last_error(ERROR_INVALID_HANDLE_); return 0; }
    if (f->mod_readonly) { package_deny(f->host_path); return 0; }
    file_flush(f);
    void_readcache_flush_key(f->path_key);
    if ((f->fd >= 0 || f->lazy) && (ARG(2) || ARG(3))) {
        if (original_game_path(f->host_path)) { refuse_game_path(f->host_path); return 0; }
        if (ARG(3) && !neighborhood_mutation(f->host_path, NULL)) return 0;
        struct timespec ts[2];
        for (int i = 0; i < 2; ++i) {
            uint32_t ft = i == 0 ? ARG(2) : ARG(3);
            if (!ft) { ts[i].tv_sec = 0; ts[i].tv_nsec = UTIME_OMIT; continue; }
            uint64_t v = MEM64(ft) - 116444736000000000ull;
            ts[i].tv_sec = (time_t)(v / 10000000ull);
            ts[i].tv_nsec = (long)(v % 10000000ull) * 100;
        }
        if (f->lazy) utimensat(AT_FDCWD, f->host_path, ts, 0);
        else futimens(f->fd, ts);
        dircache_changed(f->host_path);
    }
    return 1;
}

/* BY_HANDLE_FILE_INFORMATION (52 bytes). */
WINAPI_EXPORT(K32, GetFileInformationByHandle, 2)
{
    struct stat st;
    if (!fstat_handle(ARG(0), &st)) return 0;
    uint32_t out = ARG(1);
    memset(GPTR(out), 0, 52);
    MEM32(out) = S_ISDIR(st.st_mode) ? 0x10u : 0x20u;
    MEM64(out + 4) = unix_to_filetime(st.st_ctim.tv_sec, st.st_ctim.tv_nsec);
    MEM64(out + 12) = unix_to_filetime(st.st_atim.tv_sec, st.st_atim.tv_nsec);
    MEM64(out + 20) = unix_to_filetime(st.st_mtim.tv_sec, st.st_mtim.tv_nsec);
    MEM32(out + 28) = (uint32_t)st.st_dev;                    /* dwVolumeSerialNumber */
    MEM32(out + 32) = (uint32_t)((uint64_t)st.st_size >> 32);
    MEM32(out + 36) = (uint32_t)st.st_size;
    MEM32(out + 40) = (uint32_t)st.st_nlink;
    MEM32(out + 44) = (uint32_t)((uint64_t)st.st_ino >> 32);
    MEM32(out + 48) = (uint32_t)st.st_ino;
    return 1;
}

/* Loose templates need the same publication boundary as s2_zip_copy.
 * Never truncate a live package before the replacement is complete. */
static int neighborhood_copy(int in, int direct, const char *dest, int exclusive)
{
    char temp[2048];
    int lock = -1, out, error = 0;
    if (exclusive) {
        /* Reserve the profile's scratch slot, never the final name. The guest
         * machine is held here. flock also serializes other engine processes
         * and the kernel releases it on death. Reclaim a killed writer's
         * stage before allocating any space, even after a successful link. */
        lock = open(data_root, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
        if (lock < 0) return errno;
        if (flock(lock, LOCK_EX | LOCK_NB)) { error = errno; goto done; }
        snprintf(temp, sizeof temp, "%s/.s2-neighborhood-copy.part", data_root);
        if (unlink(temp) && errno != ENOENT) { error = errno; goto done; }
        out = open(temp, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
    } else {
        if (snprintf(temp, sizeof temp, "%s.copy-XXXXXX", dest) >= (int)sizeof temp) return ENAMETOOLONG;
        out = mkstemp(temp);
    }
    if (out < 0) { error = errno; goto done; }
    error = copy_fd_contents(in, out, direct);
    if (!error) error = sync_file_data(out, NULL);
    if (close(out) && !error) error = errno;
    if (!error && exclusive) {
        if (!syscall(__NR_renameat2, AT_FDCWD, temp, AT_FDCWD, dest, 1u)) goto done;
        error = errno;
        if (error == ENOSYS || error == EINVAL || error == EOPNOTSUPP || error == EPERM) {
            if (!link(temp, dest)) { unlink(temp); error = 0; goto done; }
            error = errno;
            if (error == EPERM || error == EOPNOTSUPP || error == ENOSYS || error == EINVAL) {
                /* Old emulated storage: recheck the real entry under the
                 * reservation. Never trust a cached miss or follow a symlink.
                 * Only cooperating publishers can be serialized here. */
                struct stat st;
                error = !lstat(dest, &st) ? EEXIST : errno == ENOENT ? 0 : errno;
            }
        }
    }
    if (!error && rename(temp, dest)) error = errno;
    if (error) unlink(temp);
done:
    if (lock >= 0) close(lock);
    return error;
}

static uint32_t copy_file_uncounted(const char *from, const char *to, int fail_if_exists);
static uint32_t copy_file(const char *from, const char *to, int fail_if_exists)
{
    files_flush_all();
    VSTAT_BEGIN(start);
    uint32_t r = copy_file_uncounted(from, to, fail_if_exists);
    VSTAT_END(start, VS_COPY, 0);
    return r;
}

static uint32_t copy_file_uncounted(const char *from, const char *to, int fail_if_exists)
{
    char *a = from ? to_host(from, NULL, NULL) : NULL, *b = to ? to_host(to, NULL, NULL) : NULL;
    uint32_t r = 0;
    if (!a || !b) { void_set_last_error(ERROR_PATH_NOT_FOUND_); goto done; }
    if (refuse_download(b)) goto done;
    if (original_game_object(b)) { if (refuse_game_path(b)) goto done; }
    else if (original_game_path(b)) log_game_path_once(b, 0);
    struct stat existing;
    if (fail_if_exists && !dircache_stat(b, &existing)) { void_set_last_error(ERROR_FILE_EXISTS_); goto done; }
    if (!neighborhood_mutation(b, NULL)) goto done;
    void_readcache_flush_path(a);
    void_readcache_flush_path(b);
    const zm_entry *archived = s2_zip_find(a);
    if (archived && downloads_package(b) && stat(a, &existing)) {
        int out = package_open_destination(b, O_WRONLY | O_CREAT | (fail_if_exists ? O_EXCL : O_TRUNC));
        if (out < 0) { void_set_last_error(void_errno_to_win32(errno)); goto done; }
        unsigned char bytes[65536];
        uint64_t offset = 0;
        int error = 0;
        void_blocking_begin();
        while (offset < archived->size) {
            size_t count = archived->size - offset < sizeof bytes ? (size_t)(archived->size - offset) : sizeof bytes;
            long long got = s2_zip_read(archived, bytes, count, offset);
            if (got != (long long)count) { error = EIO; break; }
            size_t written = 0;
            while (written < count) {
                ssize_t n = write(out, bytes + written, count - written);
                if (n < 0 && errno == EINTR) continue;
                if (n <= 0) { error = n < 0 ? errno : EIO; break; }
                written += (size_t)n;
            }
            if (error) break;
            offset += count;
        }
        close(out);
        void_blocking_end();
        dircache_created(b, 0); void_readcache_changed(b);
        r = !error;
        if (error) void_set_last_error(void_errno_to_win32(error));
        goto done;
    }
    if (archived && !downloads_package(b) && stat(a, &existing)) {
        int saving = neighborhood_path(b) || (path_below(b, data_root) && neighborhood_scratch(b));
        if (saving) ++neighborhood_inflight;
        void_blocking_begin();
        int copied = s2_zip_copy(archived, b);
        int error = errno;
        void_blocking_end();
        if (saving) { --neighborhood_inflight; neighborhood_saved = 0; }
        r = copied == 0;
        if (r) { package_forget(b); dircache_created(b, 0); void_readcache_changed(b); }
        else void_set_last_error(void_errno_to_win32(error));
        goto done;
    }
    int in = open(a, O_RDONLY);
    if (in < 0) { void_set_last_error(void_errno_to_win32(errno)); goto done; }
    off_t direct_size;
    package_prepare(a, in, NULL, &direct_size);
    int direct = direct_size >= 0;
    if (direct) {
        char descriptor[64];
        snprintf(descriptor, sizeof descriptor, "/proc/self/fd/%d", in);
        int bypass = open(descriptor, O_RDONLY | O_CLOEXEC | O_DIRECT);
        int error = errno;
        close(in);
        if (bypass < 0) { void_set_last_error(void_errno_to_win32(error)); goto done; }
        in = bypass;
    }
    if (neighborhood_path(b)) {
        int error = neighborhood_source_error(a);
        if (!error) error = neighborhood_copy(in, direct, b, fail_if_exists);
        close(in);
        if (error) void_set_last_error(void_errno_to_win32(error));
        else {
            for (file_t *f = live_files; f; f = f->file_next)
                if (!strcmp(f->host_path, b)) f->delete_on_close = 0;
            package_forget(b);
            dircache_created(b, 0);
            void_readcache_changed(b);
            r = 1;
        }
        goto done;
    }
    int out = package_open_destination(b, O_WRONLY | O_CREAT | (fail_if_exists ? O_EXCL : O_TRUNC));
    if (out < 0) { close(in); void_set_last_error(void_errno_to_win32(errno)); goto done; }
    file_package_truncated(b, out);
    int error = copy_fd_contents(in, out, direct);
    close(in);
    close(out);
    r = !error;
    if (error) void_set_last_error(void_errno_to_win32(error));
    dircache_created(b, 0);
    void_readcache_changed(b);
    VLOG("[void] CopyFile(%s -> %s) = %u", from, to, r);
done:
    free(a);
    free(b);
    return r;
}
WINAPI_EXPORT(K32, CopyFileA, 3)
{
    char *a = void_astr_utf8(ARG(0)), *b = void_astr_utf8(ARG(1));
    uint32_t r = copy_file(a, b, ARG(2) != 0);
    free(a); free(b);
    return r;
}
WINAPI_EXPORT(K32, CopyFileW, 3)
{
    char *a = void_wstr_utf8(ARG(0)), *b = void_wstr_utf8(ARG(1));
    uint32_t r = copy_file(a, b, ARG(2) != 0);
    free(a); free(b);
    return r;
}

static uint32_t remove_directory(const char *path)
{
    char *host = path ? to_host(path, NULL, NULL) : NULL;
    if (host && original_game_object(host) && refuse_game_path(host)) { free(host); return 0; }
    if (!neighborhood_mutation(host, NULL)) { free(host); return 0; }
    /* Java may recreate its marker between unlink and rmdir; retry only once. */
    uint32_t r = 0;
    int removal_error = ENOENT;
    for (unsigned attempt = 0; host && attempt < 2; ++attempt) {
        char resolved[4096], root[4096];
        if (host && gallery_image_folder(host) && realpath(host, resolved) &&
                realpath(data_root, root) && path_below(resolved, root)) {
            int directory_fd = open(host, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
            DIR *directory = directory_fd >= 0 ? fdopendir(directory_fd) : NULL;
            if (!directory && directory_fd >= 0) close(directory_fd);
            int only_marker = directory != NULL, seen = 0;
            struct dirent *entry;
            errno = 0;
            while (directory && (entry = readdir(directory))) {
                if (!strcmp(entry->d_name, ".") || !strcmp(entry->d_name, "..")) continue;
                if (s2_gallery_marker_name(entry->d_name)) seen = 1;
                else { only_marker = 0; break; }
            }
            if (errno) only_marker = 0;
            if (only_marker && seen && !unlinkat(dirfd(directory), ".nomedia", 0)) {
                char marker[4096];
                if (snprintf(marker, sizeof marker, "%s/.nomedia", host) < (int)sizeof marker)
                    dircache_removed(marker);
            }
            if (directory) closedir(directory);
        }
        if (!rmdir(host)) { r = 1; break; }
        removal_error = errno;
        if (removal_error != ENOTEMPTY) break;
    }
    errno = removal_error;
    if (r) dircache_removed(host);
    if (!r) void_set_last_error(host ? void_errno_to_win32(errno) : ERROR_PATH_NOT_FOUND_);
    free(host);
    return r;
}
WINAPI_EXPORT(K32, RemoveDirectoryA, 1) { char *p = void_astr_utf8(ARG(0)); uint32_t r = remove_directory(p); free(p); return r; }
WINAPI_EXPORT(K32, RemoveDirectoryW, 1) { char *p = void_wstr_utf8(ARG(0)); uint32_t r = remove_directory(p); free(p); return r; }

static uint32_t set_attributes(const char *path)
{
    struct stat st;
    uint32_t r = (uint32_t)stat_path(path, &st, NULL);
    if (!r) void_set_last_error(ERROR_FILE_NOT_FOUND_);
    return r;
}
WINAPI_EXPORT(K32, SetFileAttributesA, 2) { char *p = void_astr_utf8(ARG(0)); uint32_t r = set_attributes(p); free(p); return r; }
WINAPI_EXPORT(K32, SetFileAttributesW, 2) { char *p = void_wstr_utf8(ARG(0)); uint32_t r = set_attributes(p); free(p); return r; }

static uint32_t move_file_ex(const char *from, const char *to, uint32_t flags)
{
    if (!to) { void_set_last_error(ERROR_INVALID_PARAMETER_); return 0; }
    char *a = to_host(from, NULL, NULL), *b = to_host(to, NULL, NULL);
    int blocked = (a && original_game_object(a) && refuse_game_path(a)) ||
                  (b && original_game_object(b) && refuse_game_path(b));
    free(a); free(b);
    if (blocked) return 0;
    return move_file(from, to, (flags & 1u) != 0);   /* MOVEFILE_REPLACE_EXISTING */
}
WINAPI_EXPORT(K32, ReplaceFileA, 6)
{
    char *replaced = void_astr_utf8(ARG(0)), *replacement = void_astr_utf8(ARG(1));
    char *a = to_host(replaced, NULL, NULL), *b = to_host(replacement, NULL, NULL);
    int blocked = (a && original_game_object(a) && refuse_game_path(a)) ||
                  (b && original_game_object(b) && refuse_game_path(b));
    free(a); free(b);
    uint32_t r = !blocked && move_file(replacement, replaced, 1);
    free(replaced); free(replacement);
    return r;
}
WINAPI_EXPORT(K32, ReplaceFileW, 6)
{
    char *replaced = void_wstr_utf8(ARG(0)), *replacement = void_wstr_utf8(ARG(1));
    char *a = to_host(replaced, NULL, NULL), *b = to_host(replacement, NULL, NULL);
    int blocked = (a && original_game_object(a) && refuse_game_path(a)) ||
                  (b && original_game_object(b) && refuse_game_path(b));
    free(a); free(b);
    uint32_t r = !blocked && move_file(replacement, replaced, 1);
    free(replaced); free(replacement);
    return r;
}

WINAPI_EXPORT(K32, MoveFileExW, 3)
{
    char *a = void_wstr_utf8(ARG(0)), *b = void_wstr_utf8(ARG(1));
    uint32_t r = move_file_ex(a, b, ARG(2));
    free(a); free(b);
    return r;
}
WINAPI_EXPORT(K32, MoveFileExA, 3)
{
    char *a = void_astr_utf8(ARG(0)), *b = void_astr_utf8(ARG(1));
    uint32_t r = move_file_ex(a, b, ARG(2));
    free(a); free(b);
    return r;
}

/* The data root's file system answers for drive C:. */
static void disk_space(uint64_t *free_bytes, uint64_t *total_bytes)
{
    struct statvfs vfs;
    if (!statvfs(data_root, &vfs)) {
        *free_bytes = (uint64_t)vfs.f_bavail * vfs.f_frsize;
        *total_bytes = (uint64_t)vfs.f_blocks * vfs.f_frsize;
    } else {
        *free_bytes = 8ull << 30;
        *total_bytes = 64ull << 30;
    }
}
static uint32_t disk_free_ex(void)
{
    uint64_t f, t;
    disk_space(&f, &t);
    if (ARG(1)) MEM64(ARG(1)) = f;
    if (ARG(2)) MEM64(ARG(2)) = t;
    if (ARG(3)) MEM64(ARG(3)) = f;
    return 1;
}
WINAPI_EXPORT(K32, GetDiskFreeSpaceExA, 4) { return disk_free_ex(); }
WINAPI_EXPORT(K32, GetDiskFreeSpaceExW, 4) { return disk_free_ex(); }
WINAPI_EXPORT(K32, GetDiskFreeSpaceA, 5)
{
    uint64_t f, t;
    disk_space(&f, &t);
    /* 4 KiB clusters of 8 sectors; the counts saturate like the real ones. */
    uint64_t free_clusters = f / 4096u, total_clusters = t / 4096u;
    if (ARG(1)) MEM32(ARG(1)) = 8;
    if (ARG(2)) MEM32(ARG(2)) = 512;
    if (ARG(3)) MEM32(ARG(3)) = free_clusters > 0xFFFFFFFFull ? 0xFFFFFFFFu : (uint32_t)free_clusters;
    if (ARG(4)) MEM32(ARG(4)) = total_clusters > 0xFFFFFFFFull ? 0xFFFFFFFFu : (uint32_t)total_clusters;
    return 1;
}
static uint32_t volume_information(int wide)
{
    if (ARG(1) && ARG(2)) { if (wide) void_utf8_to_gw("ANDROID", ARG(1), ARG(2)); else void_utf8_to_ga("ANDROID", ARG(1), ARG(2)); }
    if (ARG(3)) MEM32(ARG(3)) = 0x53494D32u;         /* volume serial "SIM2" */
    if (ARG(4)) MEM32(ARG(4)) = 255;
    if (ARG(5)) MEM32(ARG(5)) = 0x0000002Fu;
    if (ARG(6) && ARG(7)) { if (wide) void_utf8_to_gw("NTFS", ARG(6), ARG(7)); else void_utf8_to_ga("NTFS", ARG(6), ARG(7)); }
    return 1;
}
WINAPI_EXPORT(K32, GetVolumeInformationA, 8) { return volume_information(0); }
WINAPI_EXPORT(K32, GetVolumeInformationW, 8) { return volume_information(1); }
static uint32_t drive_type(const char *root)
{
    /* DRIVE_FIXED for C: (and the current drive), DRIVE_NO_ROOT_DIR otherwise. */
    if (!root || ((root[0] | 0x20) == 'c' && root[1] == ':')) return 3;
    if (root[0] == '\\' || root[0] == '/') return 3;
    return 1;
}
WINAPI_EXPORT(K32, GetDriveTypeA, 1) { char *p = ARG(0) ? void_astr_utf8(ARG(0)) : NULL; uint32_t r = drive_type(p); free(p); return r; }
WINAPI_EXPORT(K32, GetDriveTypeW, 1) { char *p = ARG(0) ? void_wstr_utf8(ARG(0)) : NULL; uint32_t r = drive_type(p); free(p); return r; }
WINAPI_EXPORT(K32, GetLogicalDriveStringsA, 2)
{
    if (ARG(0) < 5) return 5;
    MEM8(ARG(1)) = 'C'; MEM8(ARG(1) + 1) = ':'; MEM8(ARG(1) + 2) = '\\'; MEM8(ARG(1) + 3) = 0; MEM8(ARG(1) + 4) = 0;
    return 4;
}
WINAPI_EXPORT(K32, GetLogicalDrives, 0) { return 1u << 2; }

static uint32_t current_directory(int wide)
{
    char dir[1024];
    void_cwd_get(dir, sizeof dir);
    uint32_t need = wide ? void_utf8_to_gw(dir, 0, 0) : void_utf8_to_ga(dir, 0, 0);
    if (ARG(0) < need) return need;
    return wide ? void_utf8_to_gw(dir, ARG(1), ARG(0)) : void_utf8_to_ga(dir, ARG(1), ARG(0));
}
WINAPI_EXPORT(K32, GetCurrentDirectoryA, 2) { return current_directory(0); }
WINAPI_EXPORT(K32, GetCurrentDirectoryW, 2) { return current_directory(1); }
static uint32_t set_current_directory(char *p)
{
    int r = p && void_cwd_set(p);
    free(p);
    if (!r) void_set_last_error(ERROR_PATH_NOT_FOUND_);
    return (uint32_t)r;
}
WINAPI_EXPORT(K32, SetCurrentDirectoryA, 1) { return set_current_directory(void_astr_utf8(ARG(0))); }
WINAPI_EXPORT(K32, SetCurrentDirectoryW, 1) { return set_current_directory(void_wstr_utf8(ARG(0))); }

/* Directory change notifications: a handle that is never signalled (the
 * game polls them with a zero timeout to notice new downloads). */
static uint32_t change_notification(void)
{
    void_object *o = void_object_new(VOID_OBJ_EVENT, 0);
    o->manual_reset = 1;
    return void_handle_new(o);
}
WINAPI_EXPORT(K32, FindFirstChangeNotificationA, 3) { return change_notification(); }
WINAPI_EXPORT(K32, FindFirstChangeNotificationW, 3) { return change_notification(); }
WINAPI_EXPORT(K32, FindNextChangeNotification, 1) { return 1; }
WINAPI_EXPORT(K32, FindCloseChangeNotification, 1) { return (uint32_t)void_handle_close(ARG(0)); }
WINAPI_EXPORT(K32, UnlockFileEx, 5) { return 1; }
