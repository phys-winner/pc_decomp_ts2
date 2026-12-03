/* advapi32 (registry), shell32/shlwapi (folders, path helpers), winmm (time
 * and multimedia timers), ole32/oleaut32 (COM runtime basics), dbghelp
 * (crash reporting, unavailable) and the small gdi32 surface. */
#define _GNU_SOURCE
#include "host.h"
#include "dircache.h"
#include <ctype.h>
#include <errno.h>
#include <strings.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

/* The registry lives in registry.c. */
#define ADV "advapi32.dll"
WINAPI_EXPORT(ADV, InitializeSecurityDescriptor, 2)
{
    memset(GPTR(ARG(0)), 0, 20);
    MEM8(ARG(0)) = 1;                    /* SECURITY_DESCRIPTOR_REVISION */
    return 1;
}
WINAPI_EXPORT(ADV, SetSecurityDescriptorDacl, 4)
{
    MEM16(ARG(0) + 2) |= 4;              /* SE_DACL_PRESENT */
    MEM32(ARG(0) + 16) = ARG(2);
    return 1;
}

/* ================================================================ shell32 */
#define SH "shell32.dll"
static const char *folder_path(uint32_t csidl)
{
    switch (csidl & 0xFFu) {
    case 0x05: return "C:\\Users\\Player\\Documents";          /* CSIDL_PERSONAL */
    case 0x1A: return "C:\\Users\\Player\\AppData\\Roaming";   /* CSIDL_APPDATA */
    case 0x1C: return "C:\\Users\\Player\\AppData\\Local";     /* CSIDL_LOCAL_APPDATA */
    case 0x23: return "C:\\ProgramData";                       /* CSIDL_COMMON_APPDATA */
    case 0x2E: return "C:\\Users\\Public\\Documents";          /* CSIDL_COMMON_DOCUMENTS */
    case 0x28: return "C:\\Users\\Player";                     /* CSIDL_PROFILE */
    case 0x24: return "C:\\Windows";                           /* CSIDL_WINDOWS */
    case 0x25: return "C:\\Windows\\system32";                 /* CSIDL_SYSTEM */
    case 0x26: return "C:\\Program Files";                     /* CSIDL_PROGRAM_FILES */
    default: return NULL;
    }
}

/* shell32 PIDLs (sims2_shims.c): the folder a CSIDL names; 0 when known. */
uint32_t void_shell_folder_path(uint32_t csidl, char *out, size_t cap)
{
    const char *path = folder_path(csidl);
    if (!path) return 1;
    char *host = void_path_to_host(path);
    if (host) { if (!mkdir(host, 0775)) dircache_created(host, 1); free(host); }
    snprintf(out, cap, "%s", path);
    return 0;
}

WINAPI_EXPORT(SH, SHGetFolderPathW, 5)
{
    const char *path = folder_path(ARG(1));
    VLOG("[void] SHGetFolderPathW(%X) = %s", ARG(1), path ? path : "(unsupported)");
    if (!path) return E_INVALIDARG_;
    char *host = void_path_to_host(path);
    if (host) { if (!mkdir(host, 0775)) dircache_created(host, 1); free(host); }
    void_utf8_to_gw(path, ARG(4), 260);
    return S_OK_;
}

WINAPI_EXPORT(SH, SHGetFolderPathA, 5)
{
    const char *path = folder_path(ARG(1));
    if (!path) return E_INVALIDARG_;
    char *host = void_path_to_host(path);
    if (host) { if (!mkdir(host, 0775)) dircache_created(host, 1); free(host); }
    void_utf8_to_ga(path, ARG(4), 260);
    return S_OK_;
}

/* ================================================================ shlwapi */
#define SHL "shlwapi.dll"
/* Path helpers on guest strings; `w` selects UTF-16 (2) or ANSI (1) units. */
static uint32_t unit_at(uint32_t s, uint32_t i, int w) { return w == 2 ? MEM16(s + 2 * i) : MEM8(s + i); }
static void unit_put(uint32_t s, uint32_t i, uint32_t c, int w) { if (w == 2) MEM16(s + 2 * i) = (uint16_t)c; else MEM8(s + i) = (uint8_t)c; }
static uint32_t units_len(uint32_t s, int w) { uint32_t n = 0; while (unit_at(s, n, w)) ++n; return n; }

static char *read_units(uint32_t s, int w) { return w == 2 ? void_wstr_utf8(s) : void_astr_utf8(s); }
static uint32_t write_units(const char *text, uint32_t dst, uint32_t cap, int w)
{
    return w == 2 ? void_utf8_to_gw(text, dst, cap) : void_utf8_to_ga(text, dst, cap);
}

/* PathCanonicalize-style "." / ".." removal, keeping the drive or root. */
static void canonicalize_path(char *path)
{
    char out[1024];
    size_t n = 0;
    char *parts[128];
    int count = 0;
    int rooted = 0;
    char prefix[8] = "";
    char *p = path;
    if (((p[0] | 0x20) >= 'a' && (p[0] | 0x20) <= 'z') && p[1] == ':') {
        prefix[0] = p[0]; prefix[1] = ':'; prefix[2] = 0;
        p += 2;
    }
    if (*p == '\\') { rooted = 1; ++p; }
    char *save = NULL;
    for (char *tok = strtok_r(p, "\\", &save); tok; tok = strtok_r(NULL, "\\", &save)) {
        if (!strcmp(tok, ".")) continue;
        if (!strcmp(tok, "..")) { if (count) --count; continue; }
        if (count < 128) parts[count++] = tok;
    }
    n += (size_t)snprintf(out + n, sizeof out - n, "%s%s", prefix, rooted ? "\\" : "");
    for (int i = 0; i < count; ++i) n += (size_t)snprintf(out + n, sizeof out - n, "%s%s", i ? "\\" : "", parts[i]);
    strcpy(path, out);
}

static uint32_t path_combine(int w)
{
    uint32_t dst = ARG(0);
    char *dir = read_units(ARG(1), w), *file = read_units(ARG(2), w);
    char combined[1024];
    if (!dir && !file) { free(dir); free(file); return 0; }
    if (!file || !*file) snprintf(combined, sizeof combined, "%s", dir ? dir : "");
    else if (!dir || !*dir || file[0] == '\\' || (file[0] && file[1] == ':'))
        snprintf(combined, sizeof combined, "%s", file);
    else
        snprintf(combined, sizeof combined, "%s%s%s", dir, dir[strlen(dir) - 1] == '\\' ? "" : "\\", file);
    for (char *c = combined; *c; ++c) if (*c == '/') *c = '\\';
    canonicalize_path(combined);
    free(dir); free(file);
    if (strlen(combined) >= 260) { unit_put(dst, 0, 0, w); return 0; }
    write_units(combined, dst, 260, w);
    return dst;
}

WINAPI_EXPORT(SHL, PathCombineW, 3) { return path_combine(2); }
WINAPI_EXPORT(SHL, PathCombineA, 3) { return path_combine(1); }

static uint32_t find_extension(uint32_t s, int w)
{
    uint32_t n = units_len(s, w), dot = n;
    for (uint32_t i = 0; i < n; ++i) {
        uint32_t c = unit_at(s, i, w);
        if (c == '.') dot = i;
        else if (c == '\\' || c == ' ') dot = n;
    }
    return s + dot * (uint32_t)w;
}

static uint32_t find_file_name(uint32_t s, int w)
{
    uint32_t n = units_len(s, w), start = 0;
    for (uint32_t i = 0; i < n; ++i) {
        uint32_t c = unit_at(s, i, w);
        if ((c == '\\' || c == ':' || c == '/') && i + 1 < n) start = i + 1;
    }
    return s + start * (uint32_t)w;
}

WINAPI_EXPORT(SHL, PathFindExtensionW, 1) { return find_extension(ARG(0), 2); }
WINAPI_EXPORT(SHL, PathFindExtensionA, 1) { return find_extension(ARG(0), 1); }
WINAPI_EXPORT(SHL, PathFindFileNameW, 1) { return find_file_name(ARG(0), 2); }
WINAPI_EXPORT(SHL, PathFindFileNameA, 1) { return find_file_name(ARG(0), 1); }

WINAPI_EXPORT(SHL, PathRemoveExtensionW, 1)
{
    uint32_t ext = find_extension(ARG(0), 2);
    if (MEM16(ext)) MEM16(ext) = 0;
    return 0;
}

WINAPI_EXPORT(SHL, PathRenameExtensionW, 2)
{
    uint32_t s = ARG(0), ext = find_extension(s, 2);
    uint32_t base_units = (ext - s) / 2, add = units_len(ARG(1), 2);
    if (base_units + add >= 260) return 0;
    for (uint32_t i = 0; i <= add; ++i) MEM16(ext + 2 * i) = MEM16(ARG(1) + 2 * i);
    return 1;
}

static uint32_t remove_file_spec(uint32_t s, int w)
{
    uint32_t n = units_len(s, w);
    int32_t last = -1;
    for (uint32_t i = 0; i < n; ++i) if (unit_at(s, i, w) == '\\') last = (int32_t)i;
    if (last < 0) {
        if (n) { unit_put(s, 0, 0, w); return 1; }
        return 0;
    }
    /* Keep the root separator: "C:\file" -> "C:\". */
    if (last == 2 && unit_at(s, 1, w) == ':') { if (n > 3) { unit_put(s, 3, 0, w); return 1; } return 0; }
    if (last == 0) { if (n > 1) { unit_put(s, 1, 0, w); return 1; } return 0; }
    unit_put(s, (uint32_t)last, 0, w);
    return 1;
}

WINAPI_EXPORT(SHL, PathRemoveFileSpecA, 1) { return remove_file_spec(ARG(0), 1); }
WINAPI_EXPORT(SHL, PathRemoveFileSpecW, 1) { return remove_file_spec(ARG(0), 2); }

/* PathRelativePathTo(out, from, fromAttr, to, toAttr). */
WINAPI_EXPORT(SHL, PathRelativePathToW, 5)
{
    char *from = void_wstr_utf8(ARG(1)), *to = void_wstr_utf8(ARG(3));
    uint32_t from_dir = ARG(2) & 0x10u;
    if (!from || !to) { free(from); free(to); return 0; }
    for (char *c = from; *c; ++c) if (*c == '/') *c = '\\';
    for (char *c = to; *c; ++c) if (*c == '/') *c = '\\';
    if (!from_dir) { char *s = strrchr(from, '\\'); if (s) *s = 0; }
    /* Common prefix by components, case-insensitively. */
    char a[1024], b[1024];
    snprintf(a, sizeof a, "%s\\", from);
    snprintf(b, sizeof b, "%s", to);
    size_t common = 0, i = 0;
    while (a[i] && b[i] && tolower((unsigned char)a[i]) == tolower((unsigned char)b[i])) {
        if (a[i] == '\\') common = i + 1;
        ++i;
    }
    if (!a[i] && (b[i] == '\\' || !b[i])) common = i;
    if (!common) { free(from); free(to); return 0; }
    char out[1024] = "";
    size_t n = 0;
    int ups = 0;
    for (size_t k = common; a[k]; ++k) if (a[k] == '\\') ++ups;
    if (!ups) n += (size_t)snprintf(out + n, sizeof out - n, ".");
    for (int k = 0; k < ups; ++k) n += (size_t)snprintf(out + n, sizeof out - n, "%s..", k ? "\\" : "");
    const char *rest = b + common;
    while (*rest == '\\') ++rest;
    if (*rest) n += (size_t)snprintf(out + n, sizeof out - n, "\\%s", rest);
    void_utf8_to_gw(out, ARG(0), 260);
    free(from); free(to);
    return 1;
}

/* ================================================================== winmm */
#define WINMM "winmm.dll"
WINAPI_EXPORT(WINMM, timeGetTime, 0) { return void_tick_ms(); }
WINAPI_EXPORT(WINMM, timeBeginPeriod, 1) { return 0; }
WINAPI_EXPORT(WINMM, timeEndPeriod, 1) { return 0; }

typedef struct {
    uint32_t id, delay, callback, user, flags;
    volatile int active;
    pthread_t thread;
} mmtimer_t;
static mmtimer_t mm_timers[16];
static pthread_mutex_t mm_lock = PTHREAD_MUTEX_INITIALIZER;

static void *mm_timer_thread(void *arg)
{
    mmtimer_t *t = (mmtimer_t *)arg;
    struct timespec next;
    clock_gettime(CLOCK_MONOTONIC, &next);
    for (;;) {
        next.tv_nsec += (long)t->delay * 1000000L;
        while (next.tv_nsec >= 1000000000L) { next.tv_nsec -= 1000000000L; next.tv_sec++; }
        while (clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &next, NULL) == EINTR) {}
        if (!t->active) break;
        if (t->flags & 0x30u) {                 /* TIME_CALLBACK_EVENT_SET / PULSE */
            void_object *o = void_handle_get(t->callback, VOID_OBJ_EVENT);
            if (o) void_object_signal(o);
        } else {
            void_machine_enter();
            uint32_t args[5] = { t->id, 0, t->user, 0, 0 };
            void_call_guest(t->callback, 5, args, 1);
            void_machine_leave();
        }
        if (!(t->flags & 1u)) { t->active = 0; break; }   /* TIME_ONESHOT */
    }
    return NULL;
}

WINAPI_EXPORT(WINMM, timeSetEvent, 5)
{
    pthread_mutex_lock(&mm_lock);
    for (uint32_t i = 0; i < 16; ++i) {
        mmtimer_t *t = &mm_timers[i];
        if (t->active) continue;
        t->id = i + 1; t->delay = ARG(0) ? ARG(0) : 1; t->callback = ARG(2); t->user = ARG(3); t->flags = ARG(4);
        t->active = 1;
        pthread_attr_t attr;
        pthread_attr_init(&attr);
        pthread_attr_setstacksize(&attr, 8u << 20);
        pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED);
        pthread_create(&t->thread, &attr, mm_timer_thread, t);
        pthread_attr_destroy(&attr);
        pthread_mutex_unlock(&mm_lock);
        VLOG("[void] timeSetEvent(%u ms, %08X, flags %X) = %u", t->delay, t->callback, t->flags, t->id);
        return t->id;
    }
    pthread_mutex_unlock(&mm_lock);
    return 0;
}

WINAPI_EXPORT(WINMM, timeKillEvent, 1)
{
    uint32_t id = ARG(0);
    if (!id || id > 16 || !mm_timers[id - 1].active) return 97;   /* MMSYSERR_INVALPARAM */
    mm_timers[id - 1].active = 0;
    return 0;
}

/* ============================================================== ole32 */
#define OLE "ole32.dll"
WINAPI_EXPORT(OLE, CoInitialize, 1) { return S_OK_; }
WINAPI_EXPORT(OLE, CoInitializeEx, 2) { return S_OK_; }
WINAPI_EXPORT(OLE, CoUninitialize, 0) { return 0; }
WINAPI_EXPORT(OLE, CoFreeUnusedLibraries, 0) { return 0; }
WINAPI_EXPORT(OLE, CoTaskMemAlloc, 1) { return void_heap_alloc(void_process_heap(), ARG(0) ? ARG(0) : 1, 0); }
WINAPI_EXPORT(OLE, CoTaskMemFree, 1) { if (ARG(0)) void_heap_free(void_process_heap(), ARG(0)); return 0; }

static void format_guid(uint32_t g, char *out)
{
    sprintf(out, "{%08X-%04X-%04X-%02X%02X-%02X%02X%02X%02X%02X%02X}", MEM32(g), MEM16(g + 4), MEM16(g + 6),
        MEM8(g + 8), MEM8(g + 9), MEM8(g + 10), MEM8(g + 11), MEM8(g + 12), MEM8(g + 13), MEM8(g + 14), MEM8(g + 15));
}

WINAPI_EXPORT(OLE, CoCreateInstance, 5)
{
    char clsid[48], iid[48];
    format_guid(ARG(0), clsid);
    format_guid(ARG(3), iid);
    void_log("[void] CoCreateInstance(%s, iid %s) from %08X: class not registered", clsid, iid, g_cur_func);
    if (ARG(4)) MEM32(ARG(4)) = 0;
    return REGDB_E_CLASSNOTREG_;
}

WINAPI_EXPORT(OLE, CoCreateGuid, 1)
{
    uint32_t g = ARG(0);
    for (int i = 0; i < 16; ++i) MEM8(g + (uint32_t)i) = (uint8_t)(rand() & 0xFF);
    MEM8(g + 7) = (uint8_t)((MEM8(g + 7) & 0x0F) | 0x40);
    MEM8(g + 8) = (uint8_t)((MEM8(g + 8) & 0x3F) | 0x80);
    return S_OK_;
}

#define OLEAUT "oleaut32.dll"
WINAPI_EXPORT_AS(OLEAUT, VariantInit, "VariantInit", 8, 1) { memset(GPTR(ARG(0)), 0, 16); return 0; }
WINAPI_EXPORT_AS(OLEAUT, VariantClear, "VariantClear", 9, 1) { memset(GPTR(ARG(0)), 0, 16); return S_OK_; }

/* ================================================================ dbghelp */
#define DBG "dbghelp.dll"
WINAPI_EXPORT(DBG, SymInitialize, 3) { return 0; }
WINAPI_EXPORT(DBG, SymCleanup, 1) { return 1; }
WINAPI_EXPORT(DBG, SymGetOptions, 0) { return 0; }
WINAPI_EXPORT(DBG, SymSetOptions, 1) { return ARG(0); }
WINAPI_EXPORT(DBG, SymFromAddr, 4) { return 0; }
WINAPI_EXPORT(DBG, SymGetLineFromAddr64, 5) { return 0; }
WINAPI_EXPORT(DBG, SymGetModuleBase64, 3) { g_edx = 0; return 0; }
WINAPI_EXPORT(DBG, SymGetModuleInfo64, 4) { return 0; }
WINAPI_EXPORT(DBG, SymFunctionTableAccess64, 3) { return 0; }
WINAPI_EXPORT(DBG, SymEnumSymbols, 6) { return 0; }
WINAPI_EXPORT(DBG, SymEnumerateModules64, 3) { return 0; }
WINAPI_EXPORT(DBG, SymGetTypeInfo, 6) { return 0; }
WINAPI_EXPORT(DBG, SymSetContext, 3) { return 0; }
WINAPI_EXPORT(DBG, StackWalk64, 9) { return 0; }
WINAPI_EXPORT(DBG, MiniDumpWriteDump, 7)
{
    void_log("[void] MiniDumpWriteDump requested by %08X (unavailable)", g_cur_func);
    void_dump_state("guest crash handler requested a minidump");
    return 0;
}

/* ================================================================== gdi32 */
#define GDI "gdi32.dll"
WINAPI_EXPORT(GDI, GetStockObject, 1) { return 0x00050000u + (ARG(0) & 0xFFu); }
WINAPI_EXPORT(GDI, SetBkColor, 2) { return 0xFFFFFFu; }
WINAPI_EXPORT(GDI, SetTextColor, 2) { return 0; }
WINAPI_EXPORT(GDI, SetBkMode, 2) { return 1; }
WINAPI_EXPORT(GDI, CreateFontA, 14)
{
    char *face = void_astr_utf8(ARG(13));
    VLOG("[void] CreateFontA(h=%d w=%d weight=%u face=%s)", (int)ARG(0), (int)ARG(1), ARG(4), face ? face : "");
    free(face);
    return 0x00060001u;
}
WINAPI_EXPORT(GDI, ExtTextOutA, 8) { return 1; }
WINAPI_EXPORT(GDI, GetTextExtentPoint32W, 4)
{
    uint32_t n = ARG(2);
    MEM32(ARG(3)) = n * 8u;
    MEM32(ARG(3) + 4) = 16u;
    return 1;
}
WINAPI_EXPORT(GDI, GetTextExtentExPointW, 7)
{
    uint32_t n = ARG(2), max_extent = ARG(3), fit = ARG(4), dx = ARG(5), size = ARG(6);
    uint32_t count = 0;
    for (uint32_t i = 0; i < n; ++i) {
        if (dx) MEM32(dx + 4 * i) = (i + 1) * 8u;
        if ((i + 1) * 8u <= max_extent) count = i + 1;
    }
    if (fit) MEM32(fit) = count;
    MEM32(size) = n * 8u;
    MEM32(size + 4) = 16u;
    return 1;
}

/* ------------------------------------------------- gdi32 for Sims 2 */
/* Memory DCs track their selected bitmap; the screen is the main window's surface.
 * Bitmaps (CreateDIBSection / CreateCompatibleBitmap) are host records with
 * guest-visible bits, enough for GetObject / GetDIBits / SetDIBits round
 * trips (cursor images, thumbnails). */
typedef struct { int w, h, bpp; uint32_t bits, stride, dc; int alive; } gdi_bitmap;
static gdi_bitmap gdi_bitmaps[256];
#define GDI_BITMAP_BASE 0x000B0000u
#define GDI_DC_BASE 0x000C0000u
/* Immortal default bitmap, distinct from all stock font/brush/palette handles. */
#define GDI_DEFAULT_BITMAP 0x000D0000u
typedef struct { uint32_t bitmap; int alive, memory; } gdi_dc;
static gdi_dc gdi_dcs[256];

static gdi_dc *gdi_dc_get(uint32_t h)
{
    if (h < GDI_DC_BASE || h >= GDI_DC_BASE + 256u) return NULL;
    gdi_dc *dc = &gdi_dcs[h - GDI_DC_BASE];
    return dc->alive ? dc : NULL;
}

static uint32_t gdi_dc_new(int memory)
{
    for (uint32_t i = 0; i < 256; ++i) {
        if (gdi_dcs[i].alive) continue;
        gdi_dcs[i] = (gdi_dc){GDI_DEFAULT_BITMAP, 1, memory};
        return GDI_DC_BASE + i;
    }
    return 0;
}

static gdi_bitmap *gdi_bitmap_get(uint32_t h)
{
    if (h < GDI_BITMAP_BASE || h >= GDI_BITMAP_BASE + 256u) return NULL;
    gdi_bitmap *b = &gdi_bitmaps[h - GDI_BITMAP_BASE];
    return b->alive ? b : NULL;
}

static uint32_t gdi_bitmap_new(int w, int h, int bpp)
{
    for (uint32_t i = 0; i < 256; ++i) {
        gdi_bitmap *b = &gdi_bitmaps[i];
        if (b->alive) continue;
        if (w < 1) w = 1;
        if (h < 0) h = -h;
        if (h < 1) h = 1;
        if (bpp != 1 && bpp != 8 && bpp != 16 && bpp != 24 && bpp != 32) bpp = 32;
        b->w = w; b->h = h; b->bpp = bpp;
        b->stride = (uint32_t)(((w * bpp + 31) / 32) * 4);
        b->bits = void_galloc(b->stride * (uint32_t)h);
        if (!b->bits) return 0;
        memset(GPTR(b->bits), 0, b->stride * (uint32_t)h);
        b->alive = 1;
        return GDI_BITMAP_BASE + i;
    }
    return 0;
}

WINAPI_EXPORT(GDI, DeleteObject, 1)
{
    uint32_t handle = ARG(0);
    if (handle >= GDI_BITMAP_BASE && handle < GDI_BITMAP_BASE + 256u) {
        gdi_bitmap *b = gdi_bitmap_get(handle);
        /* A selected bitmap remains valid until deselected and deleted again. */
        if (!b || b->dc) return 0;
        if (!void_heap_free(void_process_heap(), b->bits)) return 0;
        memset(b, 0, sizeof *b);
        return 1;
    }
    return handle != 0; /* Other GDI objects remain stock/opaque handles. */
}

WINAPI_EXPORT(GDI, SelectObject, 2)
{
    uint32_t handle = ARG(1);
    if (handle == GDI_DEFAULT_BITMAP ||
        (handle >= GDI_BITMAP_BASE && handle < GDI_BITMAP_BASE + 256u)) {
        gdi_dc *dc = gdi_dc_get(ARG(0));
        gdi_bitmap *b = gdi_bitmap_get(handle);
        if (!dc || !dc->memory || (handle != GDI_DEFAULT_BITMAP && !b)) return 0;
        if (b && b->dc && b->dc != ARG(0)) return 0; /* Only one memory DC. */
        uint32_t previous = dc->bitmap;
        gdi_bitmap *old = gdi_bitmap_get(previous);
        if (old) old->dc = 0;
        dc->bitmap = handle;
        if (b) b->dc = ARG(0);
        return previous;
    }
    return 0x00050010u; /* Fonts/brushes do not replace the bitmap. */
}

WINAPI_EXPORT(GDI, CreateDCA, 4) { return gdi_dc_new(0); }
WINAPI_EXPORT(GDI, CreateCompatibleDC, 1) { return gdi_dc_new(1); }
WINAPI_EXPORT(GDI, DeleteDC, 1)
{
    gdi_dc *dc = gdi_dc_get(ARG(0));
    if (!dc) return 0;
    /* Deleting a DC deselects its bitmap; ownership stays with the caller. */
    gdi_bitmap *b = gdi_bitmap_get(dc->bitmap);
    if (b) b->dc = 0;
    memset(dc, 0, sizeof *dc);
    return 1;
}
WINAPI_EXPORT(GDI, CreateSolidBrush, 1) { return 0x00090000u | (ARG(0) & 0xFFFFu); }
WINAPI_EXPORT(GDI, GetDCOrgEx, 2) { MEM32(ARG(1)) = 0; MEM32(ARG(1) + 4) = 0; return 1; }
WINAPI_EXPORT(GDI, GetClipBox, 2)
{
    int w, h;
    void_window_client_size(0, &w, &h);
    if (w <= 0 || h <= 0) { w = 1280; h = 720; }
    MEM32(ARG(1)) = 0; MEM32(ARG(1) + 4) = 0; MEM32(ARG(1) + 8) = (uint32_t)w; MEM32(ARG(1) + 12) = (uint32_t)h;
    return 2;                                /* SIMPLEREGION */
}
WINAPI_EXPORT(GDI, GetDeviceCaps, 2)
{
    int w, h;
    void_window_client_size(0, &w, &h);
    if (w <= 0 || h <= 0) { w = 1280; h = 720; }
    switch (ARG(1)) {
    case 2: return 0x0800;                   /* DRIVERVERSION */
    case 4: return (uint32_t)w * 254 / 960;  /* HORZSIZE (mm at 96 dpi) */
    case 6: return (uint32_t)h * 254 / 960;  /* VERTSIZE */
    case 8: case 118: return (uint32_t)w;    /* HORZRES, DESKTOPHORZRES */
    case 10: case 117: return (uint32_t)h;   /* VERTRES, DESKTOPVERTRES */
    case 12: return 32;                      /* BITSPIXEL */
    case 14: return 1;                       /* PLANES */
    case 24: return 0xFFFFFFFFu;             /* NUMCOLORS */
    case 38: return 0x7E99;                  /* RASTERCAPS */
    case 88: case 90: return 96;             /* LOGPIXELSX/Y */
    case 116: return 60;                     /* VREFRESH */
    default: return 0;
    }
}
WINAPI_EXPORT(GDI, CreateCompatibleBitmap, 3) { return gdi_bitmap_new((int)ARG(1), (int)ARG(2), 32); }
/* CreateDIBSection(hdc, BITMAPINFO *, usage, void **bits, section, offset). */
WINAPI_EXPORT(GDI, CreateDIBSection, 6)
{
    uint32_t bmi = ARG(1);
    int w = (int32_t)MEM32(bmi + 4), h = (int32_t)MEM32(bmi + 8), bpp = MEM16(bmi + 14);
    uint32_t handle = gdi_bitmap_new(w, h, bpp);
    gdi_bitmap *b = gdi_bitmap_get(handle);
    if (ARG(3)) MEM32(ARG(3)) = b ? b->bits : 0;
    return handle;
}
/* BITMAP: bmType, bmWidth, bmHeight, bmWidthBytes, bmPlanes(16), bmBitsPixel(16), bmBits. */
WINAPI_EXPORT(GDI, GetObjectA, 3)
{
    gdi_bitmap *b = gdi_bitmap_get(ARG(0));
    uint32_t size = ARG(1), out = ARG(2);
    if (!b) return 0;
    if (!out) return 24;
    if (size < 24) return 0;
    MEM32(out) = 0;
    MEM32(out + 4) = (uint32_t)b->w;
    MEM32(out + 8) = (uint32_t)b->h;
    MEM32(out + 12) = b->stride;
    MEM16(out + 16) = 1;
    MEM16(out + 18) = (uint16_t)b->bpp;
    MEM32(out + 20) = b->bits;
    return 24;
}
/* GetDIBits(hdc, bitmap, start, lines, bits, BITMAPINFO *, usage): rows are
 * copied as stored (the guest asks for the format it created). */
WINAPI_EXPORT(GDI, GetDIBits, 7)
{
    gdi_bitmap *b = gdi_bitmap_get(ARG(1));
    uint32_t start = ARG(2), lines = ARG(3), bits = ARG(4), bmi = ARG(5);
    if (!b) return 0;
    if (!bits) {
        MEM32(bmi + 4) = (uint32_t)b->w;
        MEM32(bmi + 8) = (uint32_t)b->h;
        MEM16(bmi + 12) = 1;
        MEM16(bmi + 14) = (uint16_t)b->bpp;
        MEM32(bmi + 16) = 0;
        MEM32(bmi + 20) = b->stride * (uint32_t)b->h;
        return (uint32_t)b->h;
    }
    if (start >= (uint32_t)b->h) return 0;
    if (start + lines > (uint32_t)b->h) lines = (uint32_t)b->h - start;
    memcpy(GPTR(bits), GPTR(b->bits + start * b->stride), lines * b->stride);
    return lines;
}
WINAPI_EXPORT(GDI, SetDIBits, 7)
{
    gdi_bitmap *b = gdi_bitmap_get(ARG(1));
    uint32_t start = ARG(2), lines = ARG(3), bits = ARG(4);
    if (!b || !bits || start >= (uint32_t)b->h) return 0;
    if (start + lines > (uint32_t)b->h) lines = (uint32_t)b->h - start;
    memcpy(GPTR(b->bits + start * b->stride), GPTR(bits), lines * b->stride);
    return lines;
}
