/* Root contract for void_files_init (android/host/files.c): a missing or invalid
 * game root must fail before the file layer creates anything, a read-only root
 * loads, a launcher-mounted archive still provides the root, and the writable
 * userdata layout stays the same for every edition.
 *
 * Built and run on Linux (tools/check_files_root_init.py); usage: fixture CASE
 * with CASE in missing, file, readonly, archive, base, castaway, petstories,
 * lifestories. Prints PASS lines; any failure aborts or prints FAIL. */
#include <sys/stat.h>
#include <fcntl.h>
#include <unistd.h>
#include <string.h>
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <dirent.h>
#include <sys/mman.h>
#include "../android/host/files.c"

static const char *s_case = "missing";

static void must_exist(const char *path)
{
    struct stat st;
    if (stat(path, &st) || !S_ISDIR(st.st_mode)) { printf("FAIL missing directory %s\n", path); exit(20); }
}

static void must_not_exist(const char *path)
{
    struct stat st;
    if (!stat(path, &st)) { printf("FAIL unexpectedly exists: %s\n", path); exit(20); }
}

static int entries_of(const char *path)
{
    DIR *d = opendir(path);
    assert(d);
    int count = 0;
    while (readdir(d)) ++count;
    closedir(d);
    return count;
}

/* ---- descriptor accounting (files.c void_fs_fd_opened/closed) ---- */
#define GENERIC_WRITE_ 0x40000000u
#define GENERIC_READ_ 0x80000000u
#define CREATE_ALWAYS_ 2u
#define OPEN_EXISTING_ 3u
#define WIN_INVALID_HANDLE 0xFFFFFFFFu
static void args(uint32_t a, uint32_t b, uint32_t c, uint32_t d, uint32_t e, uint32_t f)
{
    g_esp = void_galloc(4096) + 2048;
    ARG(0) = a; ARG(1) = b; ARG(2) = c; ARG(3) = d; ARG(4) = e; ARG(5) = f;
}
static uint32_t astr(const char *s)
{
    uint32_t p = void_galloc((uint32_t)strlen(s) + 1);
    strcpy(GPTR(p), s); return p;
}
static uint32_t open_win(const char *win, uint32_t access, uint32_t disposition)
{
    args(astr(win), access, 0, 0, disposition, 0);
    return CreateFileA_impl();
}
static void fds_expect(uint32_t base, int delta, const char *what)
{
    uint32_t live, peak;
    void_fs_handle_stats(&live, &peak);
    if (live != base + delta) { printf("FAIL fds after %s: live %u want %u\n", what, live, base + delta); exit(20); }
}
static void fds_case(const char *parent)
{
    char game[2048], data[2048];
    snprintf(game, sizeof game, "%s/game", parent);
    snprintf(data, sizeof data, "%s/data", parent);
    assert(!mkdir(game, 0755));
    assert(void_files_init(game, data) == 1);
    uint32_t base, peak;
    void_fs_handle_stats(&base, &peak);
    assert(base == 0);                          /* init holds no descriptor */

    /* direct open/close */
    uint32_t h = open_win("C:\\Users\\Player\\Documents\\fds-probe.txt", GENERIC_WRITE_, CREATE_ALWAYS_);
    assert(h != WIN_INVALID_HANDLE);
    fds_expect(base, 1, "create");
    assert(void_handle_close(h));
    fds_expect(base, 0, "close");

    /* failure path: nothing counted */
    assert(open_win("C:\\Users\\Player\\Documents\\missing.bin", GENERIC_READ_, OPEN_EXISTING_) == WIN_INVALID_HANDLE);
    fds_expect(base, 0, "failed open");

    /* lazy open: materialized on first write, released on close */
    h = open_win("C:\\Users\\Player\\Documents\\fds-probe.txt", GENERIC_WRITE_, OPEN_EXISTING_);
    assert(h != WIN_INVALID_HANDLE);
    fds_expect(base, 0, "lazy handle");
    uint32_t buffer = astr("probe");
    args(h, buffer, 5, 0, 0, 0);
    assert(WriteFile_impl() == 1);
    fds_expect(base, 2, "lazy open materialized (handle + write-back duplicate)");
    assert(void_handle_close(h));
    files_flush_all();                          /* releases the write-back duplicate */
    fds_expect(base, 0, "lazy close + flush");

    /* mapping: the file descriptor is materialized and duplicated, both released */
    h = open_win("C:\\Users\\Player\\Documents\\fds-probe.txt", GENERIC_READ_, OPEN_EXISTING_);
    assert(h != WIN_INVALID_HANDLE);
    args(h, 0, 2 /* PAGE_READONLY */, 0, 0, 0);
    uint32_t m = CreateFileMappingA_impl();
    assert(m && m != WIN_INVALID_HANDLE);
    fds_expect(base, 2, "mapping (open + dup)");
    assert(void_handle_close(m));
    fds_expect(base, 1, "mapping close");
    assert(void_handle_close(h));
    files_flush_all();
    uint32_t live = 0;
    void_fs_handle_stats(&live, &peak);
    assert(live == 0 && peak >= 2);
    printf("PASS descriptor accounting: create/lazy/duplicate/failure balance, peak %u\n", peak);
}

static void mount_index(const char *parent)
{
    /* A minimal ZMI1 index (zero entries) over a 16-byte archive, the same
     * layout zipmount.c parses; the launcher normally writes both. */
    char archive[2048], index[2048];
    snprintf(archive, sizeof archive, "%s/archive.bin", parent);
    snprintf(index, sizeof index, "%s/archive.zmi", parent);
    int fd = open(archive, O_RDWR | O_CREAT | O_TRUNC, 0600);
    assert(fd >= 0);
    assert(write(fd, "PORTMOUNTARCHIVE", 16) == 16);
    unsigned char header[48];
    memset(header, 0, sizeof header);
    memcpy(header, "ZMI1", 4);
    unsigned count = 0;
    unsigned long long size = 16;
    memcpy(header + 4, &count, 4);
    memcpy(header + 8, &size, 8);
    int index_fd = open(index, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    assert(index_fd >= 0 && write(index_fd, header, sizeof header) == (ssize_t)sizeof header);
    close(index_fd);
    setenv("PORT_MOUNT_GAME", index, 1);
    char fd_text[16];
    snprintf(fd_text, sizeof fd_text, "%d", fd);
    setenv("PORT_MOUNT_FD_GAME", fd_text, 1);
    setenv("PORT_PART_GAME", "", 1);
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    s_case = argv[1];
    assert(void_guest_reserve());               /* the guest window backs galloc/ARG */
    char parent[2048];
    snprintf(parent, sizeof parent, "/tmp/s2-root-check-XXXXXX");
    assert(mkdtemp(parent));

    char game[2048], data[2048];
    snprintf(game, sizeof game, "%s/game", parent);
    snprintf(data, sizeof data, "%s/data", parent);
    assert(!mkdir(data, 0755));                 /* the engine's main() does this first */

    if (!strcmp(s_case, "missing")) {
        strcat(game, "/absent");
        assert(void_files_init(game, data) == 0);
        must_not_exist(game);                   /* the root was not materialized */
        strcat(data, "/Temp");
        must_not_exist(data);                   /* no userdata directory below it either */
        printf("PASS missing root fails before any creation\n");
    } else if (!strcmp(s_case, "file")) {
        strcat(game, "/plain");
        char folder[2048];
        snprintf(folder, sizeof folder, "%s", game);
        char *slash = strrchr(folder, '/');
        assert(slash);
        *slash = 0;
        assert(!mkdir(folder, 0755));
        int fd = open(game, O_WRONLY | O_CREAT, 0600);
        assert(fd >= 0 && write(fd, "x", 1) == 1 && !close(fd));
        assert(void_files_init(game, data) == 0);
        strcat(data, "/Temp");
        must_not_exist(data);                   /* no userdata layout below the data root */
        printf("PASS file-as-root fails before any creation\n");
    } else if (!strcmp(s_case, "readonly")) {
        struct stat root_st;
        assert(!mkdir(game, 0755));
        char package[2048];
        snprintf(package, sizeof package, "%s/Base.package", game);
        int fd = open(package, O_WRONLY | O_CREAT, 0600);
        assert(fd >= 0 && write(fd, "DBPF", 4) == 4 && !close(fd));
        assert(!chmod(game, 0555));
        assert(void_files_init(game, data) == 1);
        must_exist(data);                       /* writable userdata is still laid out */
        snprintf(package, sizeof package, "%s/Temp", data);
        must_exist(package);
        snprintf(package, sizeof package, "%s/drive_c", data);
        must_exist(package);
        assert(!stat(game, &root_st) && (root_st.st_mode & 0777) == 0555);
        assert(entries_of(game) == 3);          /* ., .., Base.package: nothing added */
        assert(!chmod(game, 0755));
        printf("PASS valid read-only root loads, userdata created, root untouched\n");
    } else if (!strcmp(s_case, "archive")) {
        strcat(game, "/absent");
        mount_index(parent);
        assert(void_files_init(game, data) == 1);
        assert(s2_zip_mounted());               /* set by the init's own zip mount */
        must_exist(game);                       /* the mount layout materializes as before */
        must_exist(data);
        strcat(data, "/Temp");
        must_exist(data);
        printf("PASS mounted archive provides a missing root, mounts created\n");
    } else if (!strcmp(s_case, "base") || !strcmp(s_case, "castaway") ||
               !strcmp(s_case, "petstories") || !strcmp(s_case, "lifestories")) {
        assert(!mkdir(game, 0755));
        if (strcmp(s_case, "base")) setenv("PORT_DISTRIBUTION", s_case, 1);
        else unsetenv("PORT_DISTRIBUTION");
        assert(void_files_init(game, data) == 1);
        must_exist(data);
        char stories[2048];
        snprintf(stories, sizeof stories, "%s/drive_c/Games/The Sims 2", data);
        if (!strcmp(s_case, "base")) must_not_exist(stories);
        else must_exist(stories);
        printf("PASS edition %s: userdata layout and Stories drive layout correct\n", s_case);
    } else if (!strcmp(s_case, "fds")) {
        fds_case(parent);
    } else {
        printf("FAIL unknown case %s\n", s_case);
        return 20;
    }
    return 0;
}

#ifdef __linux__
/* Single-thread guest context for the native Linux contract check (the same
 * substitution test_downloads_guard.c uses): file operations, path resolution,
 * directory/block caches and strings are the production implementations. */
#undef void_galloc
#undef void_vm_alloc
#undef void_vm_map_file
recomp_machine_t g_m;
ptrdiff_t g_mem_base = VOID_GUEST_BASE;
int void_mem_diag_enabled, void_verbose;
static uint32_t host_heap = 0x800000, host_error;
static void_object *host_handles[4096];
uint32_t __wrap_void_module_exe_base(void) { return 0; }
int void_guest_reserve(void) { return mmap((void *)VOID_GUEST_BASE, 64u<<20, PROT_READ|PROT_WRITE,
    MAP_PRIVATE|MAP_ANONYMOUS|MAP_FIXED, -1, 0) == (void *)VOID_GUEST_BASE; }
uint32_t void_vm_alloc(uint32_t address,uint32_t size,uint32_t type,uint32_t protect)
{ (void)type;(void)protect;if(address)return address;return void_galloc(size); }
uint32_t void_galloc(uint32_t size) { uint32_t p=host_heap;host_heap+=(size+15)&~15u;assert(host_heap<(64u<<20));return p; }
uint32_t void_md_galloc(uint32_t n,const char *f,unsigned l) { (void)f;(void)l;return void_galloc(n); }
uint32_t void_md_vm_alloc(uint32_t a,uint32_t n,uint32_t t,uint32_t p,const char *f,unsigned l,uint32_t c)
{ (void)f;(void)l;(void)c;return void_vm_alloc(a,n,t,p); }
int void_vm_readable(uint32_t p,uint32_t n) { return p && (uint64_t)p+n<(64u<<20); }
int void_vm_writable(uint32_t p,uint32_t n) { return void_vm_readable(p,n); }
uint32_t void_vm_map_file(int fd,uint64_t at,uint32_t n,int w,int shared)
{ (void)fd;(void)at;(void)n;(void)w;(void)shared;assert(!"unexpected mapping beyond guard");return 0; }
uint32_t void_md_vm_map_file(int fd,uint64_t at,uint32_t n,int w,int s,const char *f,unsigned l,uint32_t c)
{ (void)f;(void)l;(void)c;return void_vm_map_file(fd,at,n,w,s); }
int void_vm_unmap_file(uint32_t p) { (void)p;return 1; }
int void_vm_protect(uint32_t a,uint32_t n,uint32_t p,uint32_t *old)
{ (void)a;(void)n;(void)p;*old=4;return 1; }
void void_threads_init(void) {}
void void_machine_enter(void) {}
void void_blocking_begin(void) {}
void void_blocking_end(void) {}
int void_is_main_guest_thread(void) { return 1; }
uint32_t void_tick_ms(void) { return (uint32_t)(void_stat_now()/1000000); }
uint32_t void_get_last_error(void) { return host_error; }
void void_set_last_error(uint32_t e) { host_error=e; }
void_object *void_object_new(int kind,size_t extra) {
    void_object *o=calloc(1,sizeof *o+extra);assert(o);o->kind=kind;o->refs=1;if(extra)o->data=o+1;return o;
}
void void_object_release(void_object *o) { if(o&&!--o->refs){if(o->destroy)o->destroy(o);free(o);} }
uint32_t void_handle_new(void_object *o) { for(unsigned i=1;i<4096;++i)if(!host_handles[i]){host_handles[i]=o;return 0x1000+4*i;}abort(); }
void_object *void_handle_get(uint32_t h,int kind) {
    unsigned i=(h-0x1000)/4;void_object *o=(h>=0x1000&&!(h&3)&&i<4096)?host_handles[i]:NULL;
    return o&&(!kind||o->kind==kind)?o:NULL;
}
void_object *void_handle_acquire(uint32_t h,int kind) { void_object *o=void_handle_get(h,kind);if(o)++o->refs;return o; }
int void_handle_close(uint32_t h) { void_object *o=void_handle_get(h,0);if(!o)return 0;host_handles[(h-0x1000)/4]=NULL;void_object_release(o);return 1; }
void void_log(const char *fmt,...) { va_list v;va_start(v,fmt);vfprintf(stderr,fmt,v);va_end(v);fputc('\n',stderr); }
_Noreturn void void_fatal(const char *fmt,...) { va_list v;va_start(v,fmt);vfprintf(stderr,fmt,v);va_end(v);abort(); }
unsigned s2_extender_flags;
const char s2_extender_downloads_dir[]="";
const char *s2_extender_download_name(unsigned i) { (void)i;return NULL; }
const char *s2_extender_download_path(const char *p) { (void)p;return NULL; }
void s2_extender_note_package_open(const char *p) { (void)p; }
/* The neighborhood save-signal plumbing is out of this fixture's scope: its
 * whole-Save recognizer is covered by check_neighborhood_save_result. The
 * stubs keep the file layer's ordinary create/write/mapping paths linked. */
uint32_t s2_save_signal_server_global(void) { return 0; }
int s2_save_signal_result(uint32_t caller,uint32_t service,uint32_t frame,uint32_t message)
{ (void)caller;(void)service;(void)frame;(void)message;return -1; }
void_fn void_dispatch_find(uint32_t va) { (void)va;return NULL; }
void void_dispatch_add(uint32_t va,void_fn fn) { (void)va;(void)fn; }
void void_regs_save(void_regs *r) { (void)r; }
void void_regs_load(const void_regs *r) { (void)r; }
#endif
