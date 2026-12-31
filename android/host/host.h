/* The Sims 2 ARM host (from The Void port): shared declarations for the Win32 HLE runtime.
 *
 * Model: the lifted x86 code runs on global registers (recomp_types.h). One
 * guest thread owns the machine at a time (void_machine_enter/leave), exactly
 * the native32 model the Windows build validated. On ARM64 every guest VA is
 * an offset into the 4 GiB window at VOID_GUEST_BASE. On ARM32 the VA is the
 * host pointer (VOID_GUEST_SEGMENTED). Imports resolve to host functions at
 * synthetic VAs; a host function reads its arguments from the guest stack,
 * leaves the result in g_eax (g_edx) and pops like the original convention.
 */
#ifndef VOID_HOST_H
#define VOID_HOST_H

#include "recomp_types.h"
#include "sims2_edition.h"
#include <stdarg.h>
#include <stdbool.h>
#include <pthread.h>

#ifdef __cplusplus
extern "C" {
#endif

/* ------------------------------------------------------------ diagnostics */
void void_log(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
_Noreturn void void_fatal(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
void void_dump_state(const char *why);
/* The native call stack as offsets into the binary (llvm-symbolizer turns them into sub_<VA>). */
void void_backtrace(const char *why);
void void_lift_trap(uint32_t address, const char *instruction);
extern int void_verbose;
#define VLOG(...) do { if (void_verbose) void_log(__VA_ARGS__); } while (0)

/* ---------------------------------------------------------- guest memory */
#define GUEST_PAGE 0x1000u
#define GUEST_GRANULARITY 0x10000u
/* Sims2EP9.exe is large-address-aware (and lives at 0xA0000000): a 32-bit
 * LAA process on 64-bit Windows gets nearly 4 GiB. */
#define GUEST_USER_TOP 0xFFFE0000u
/* Synthetic import / COM method VAs: never executed, only dispatched. */
#define GUEST_THUNK_BASE 0x7FF00000u
#define GUEST_THUNK_LIMIT 0x7FFD0000u

int void_guest_reserve(void);
/* A host fault address inside the guest map. Writes the guest VA and returns 1. */
int void_fault_guest(uintptr_t fault, uint32_t *guest_va);
/* ARM64 keeps control in FPCR and cumulative flags in FPSR. ARM32 has one
 * FPSCR: these split it the same way so a native helper can put the flags back. */
static inline uint64_t void_host_fpcr(void)
{
#if defined(__aarch64__)
    uint64_t value;
    __asm__ volatile("mrs %0, fpcr" : "=r"(value));
    return value;
#elif defined(__arm__)
    uint32_t value;
    __asm__ volatile("vmrs %0, fpscr" : "=r"(value));
    return (uint64_t)(value & 0x07F80000u);
#else
    return 0;
#endif
}
static inline uint64_t void_host_fpsr(void)
{
#if defined(__aarch64__)
    uint64_t value;
    __asm__ volatile("mrs %0, fpsr" : "=r"(value) :: "memory");
    return value;
#elif defined(__arm__)
    uint32_t value;
    __asm__ volatile("vmrs %0, fpscr" : "=r"(value) :: "memory");
    return value & 0xFFu;
#else
    return 0;
#endif
}
static inline void void_host_fpsr_set(uint64_t value)
{
#if defined(__aarch64__)
    __asm__ volatile("msr fpsr, %0" :: "r"(value) : "memory");
#elif defined(__arm__)
    uint32_t current;
    __asm__ volatile("vmrs %0, fpscr" : "=r"(current));
    current = (current & ~0xFFu) | ((uint32_t)value & 0xFFu);
    __asm__ volatile("vmsr fpscr, %0" :: "r"(current) : "memory");
#else
    (void)value;
#endif
}
/* Win32 VirtualAlloc semantics on the guest window. Returns 0 on failure. */
uint32_t void_vm_alloc(uint32_t address, uint32_t size, uint32_t type, uint32_t protect);
int void_vm_free(uint32_t address, uint32_t size, uint32_t type);
int void_vm_protect(uint32_t address, uint32_t size, uint32_t protect, uint32_t *old);
/* Fills a MEMORY_BASIC_INFORMATION (28 bytes) at guest VA info. */
uint32_t void_vm_query(uint32_t address, uint32_t info);
int void_vm_readable(uint32_t address, uint32_t size);
int void_vm_find(const uint8_t *pattern, uint32_t length, uint32_t *hits, int max);   /* debugging */
/* The [mem] report (iostat.c): guest pages committed/reserved/resident, Win32 heap footprints. */
void void_vm_stats(uint64_t *committed, uint64_t *reserved, uint64_t *resident);
void void_heaptrack_dump(void);
void void_heap_stats(uint64_t *footprint, uint64_t *peak, int *count, uint64_t *released);
void void_heap_live_stats(uint64_t *live_bytes, uint64_t *live_blocks);
/* ... and what the GLES renderer holds (d3d9_resource.c, d3d9_shader.c): live objects with
 * their estimated storage, linked programs and the time spent compiling and linking GLSL. */
typedef struct {
    uint64_t textures, texture_bytes, surfaces, surface_bytes, buffers, buffer_bytes;
    uint64_t programs, links, link_ns, compiles, compile_ns;
    uint64_t sampler_entries, sampler_creates, sampler_deletes, sampler_overflow;
    uint64_t gles_program_entries, gles_stage_entries;
    int native_renderer;
} void_gpu_stats;
void d3d_gpu_stats(void_gpu_stats *out);
void d3d_shader_stats(uint64_t *programs, uint64_t *links, uint64_t *link_ns, uint64_t *compiles, uint64_t *compile_ns);
void d3d_program_cache_stats(uint64_t *hits, uint64_t *misses, uint64_t *bytes);
int void_vm_writable(uint32_t address, uint32_t size);
/* Reserve+commit an exact range (images, fixed regions); 0 on conflict. */
int void_vm_claim(uint32_t address, uint32_t size, uint32_t protect);
uint32_t void_vm_map_file(int fd, uint64_t offset, uint32_t size, int writable, int shared);
int void_vm_unmap_file(uint32_t address);

/* Win32 heaps over dlmalloc mspaces in the guest window. */
uint32_t void_heap_create(uint32_t initial, uint32_t maximum);
int void_heap_destroy(uint32_t heap);
uint32_t void_heap_alloc(uint32_t heap, uint32_t size, int zero);
int void_heap_free(uint32_t heap, uint32_t block);
uint32_t void_heap_realloc(uint32_t heap, uint32_t block, uint32_t size, int zero, int in_place_only);
uint32_t void_heap_size(uint32_t heap, uint32_t block);
uint32_t void_process_heap(void);
/* Host-side convenience: process-heap allocation for runtime structures
 * that the guest must be able to read (strings, structs). */
uint32_t void_galloc(uint32_t size);
void void_gfree(uint32_t va);
uint32_t void_gstrdup(const char *s);

/* Optional occupancy diagnostics, enabled once before guest memory startup.
 * Caller labels are compile-time file/line strings, independent of host ASLR. */
extern int void_mem_diag_enabled;
uint32_t void_md_galloc(uint32_t size, const char *file, unsigned line);
uint32_t void_md_gstrdup(const char *s, const char *file, unsigned line);
int void_md_heap_free(uint32_t heap, uint32_t block);
uint32_t void_md_heap_realloc(uint32_t heap, uint32_t block, uint32_t size, int zero, int in_place);
uint32_t void_md_vm_alloc(uint32_t address, uint32_t size, uint32_t type, uint32_t protect,
    const char *file, unsigned line, uint32_t caller);
uint32_t void_md_vm_map_file(int fd, uint64_t offset, uint32_t size, int writable, int shared,
    const char *file, unsigned line, uint32_t caller);
void d3d_mem_diag_dump(void);
void d3d_rt_mem_diag_dump(void);
void s2r_gles_mem_diag_dump(void);
#ifndef VOID_MEM_DIAG_IMPL
#define void_galloc(n) (void_mem_diag_enabled ? void_md_galloc((n), __FILE__, __LINE__) : void_galloc(n))
#define void_gstrdup(s) (void_mem_diag_enabled ? void_md_gstrdup((s), __FILE__, __LINE__) : void_gstrdup(s))
#define void_heap_free(h,b) (void_mem_diag_enabled ? void_md_heap_free((h),(b)) : void_heap_free((h),(b)))
#define void_heap_realloc(h,b,n,z,i) (void_mem_diag_enabled ? void_md_heap_realloc((h),(b),(n),(z),(i)) : void_heap_realloc((h),(b),(n),(z),(i)))
/* caller_func is a guest function entry, not an exact CALL fall-through. */
#define void_vm_alloc(a,n,t,p) (void_mem_diag_enabled ? void_md_vm_alloc((a),(n),(t),(p),__FILE__,__LINE__,0) : void_vm_alloc((a),(n),(t),(p)))
#define void_vm_map_file(f,o,n,w,s) (void_mem_diag_enabled ? void_md_vm_map_file((f),(o),(n),(w),(s),__FILE__,__LINE__,0) : void_vm_map_file((f),(o),(n),(w),(s)))
#endif

/* --------------------------------------------------------- guest strings */
size_t void_gstrlen(uint32_t va);
size_t void_gwcslen(uint32_t va);
/* UTF-16 guest string -> malloc'ed UTF-8 (NULL for va == 0). */
char *void_wstr_utf8(uint32_t va);
/* ANSI (code page 1252) guest string -> malloc'ed UTF-8. */
char *void_astr_utf8(uint32_t va);
/* UTF-8 -> guest UTF-16, capacity in UTF-16 units including terminator.
 * Returns the number of units written without the terminator, or the
 * required size (with terminator) when cap is too small (and writes nothing). */
uint32_t void_utf8_to_gw(const char *s, uint32_t dst, uint32_t cap);
uint32_t void_utf8_to_ga(const char *s, uint32_t dst, uint32_t cap);
/* Code page helpers (1252 for CP_ACP, as on the validated Windows host). */
uint16_t void_cp1252_to_u16(uint8_t c);
int void_u16_to_cp1252(uint16_t u, uint8_t *out);
size_t void_utf8_encode(uint32_t cp, char *out);

/* ---------------------------------------------------------- the machine */
typedef struct void_regs {
    uint32_t eax, ecx, edx, ebx, esp, ebp, esi, edi;
    uint32_t fs, cur;
    uint32_t flag_k, flag_a, flag_b, flag_cf;
    double st[8];
    int64_t st_i64[8];
    int fp_top, fpu_cmp;
    uint16_t fpu_cw, fpu_sw, fpu_tw;
    unsigned fpu_top_bias;
    uint32_t flag_ac_id;
    uint64_t mm[8];
    xmm_t xmm[8];
    uint32_t mxcsr;
    /* Guest C++ EH state of this thread (eh.c), swapped with the machine. */
    void *eh_frames;
    uint32_t eh_obj, eh_info;
} void_regs;

/* eh.c: the current thread's lifted EH landing pads and active exception. */
extern VOID_HIDDEN recomp_ehframe_t *g_eh_frames;
extern VOID_HIDDEN uint32_t g_eh_obj, g_eh_info;
void void_eh_reset_thread(void);

/* threads.c */
void void_threads_init(void);
/* A module's static TLS template [start, end) + zero_fill bytes; writes its
 * index to index_va and gives every thread (existing and future) a copy. */
void void_tls_static_add(uint32_t start, uint32_t end, uint32_t zero_fill, uint32_t index_va);
void void_wait_broadcast(void);
uint32_t void_wait_extra_cond(int count, const uint32_t *handles, uint32_t timeout,
    int (*extra)(void *), void *arg);

/* core.c */
void void_log_open(const char *path);
void void_log_flush(void);
void void_install_fault_handlers(void);
void void_crash_marker_present(void);   /* the first presented frame, for the launcher's crash journal */
void void_dispatch_image(uint32_t lo, uint32_t hi);

void void_regs_save(void_regs *r);
void void_regs_load(const void_regs *r);

typedef struct void_thread void_thread;
void_thread *void_thread_self(void);
/* Claim/release the guest machine for the calling host thread. Nested claims
 * count; only the outermost loads/saves the register file. */
void void_machine_enter(void);
/* Nanoseconds the calling thread has waited for the machine lock. */
uint64_t void_lock_wait_ns(void);
void void_machine_leave(void);
/* Release the machine around a blocking host operation. */
void void_blocking_begin(void);
void void_blocking_end(void);
/* The calling thread's waits for the machine are urgent (the audio producer):
 * the holder offers it at its next loop back-edge. */
void void_machine_urgent(int urgent);
/* Lend the machine to the urgent producer alone, wherever it waits in the
 * queue, from a host call no other guest thread may enter; 1 after a loan. */
int void_machine_lend_urgent(void);
uint32_t void_thread_id(void);
uint32_t void_get_last_error(void);
void void_set_last_error(uint32_t e);

/* Call a guest function with stdcall/cdecl stack arguments; returns EAX.
 * Preserves the caller's register file except EAX/EDX/ECX as the callee
 * leaves them. `pop_check`: 1 = expect callee to pop (stdcall), 0 = cdecl. */
uint32_t void_call_guest(uint32_t va, int nargs, const uint32_t *args, int stdcall_pops);
/* Same, with ECX = this (thiscall). */
uint32_t void_call_guest_this(uint32_t va, uint32_t this_ptr, int nargs, const uint32_t *args);

/* --------------------------------------------------------------- dispatch */
typedef void (*void_fn)(void);
void void_dispatch_init(void);
void void_dispatch_add(uint32_t va, void_fn fn);
void_fn void_dispatch_find(uint32_t va);
void void_unresolved_target(uint32_t va);
#ifdef VOID_HAS_CASTAWAY
recomp_func_t void_castaway_resolve(uint32_t va);
void void_castaway_enter_static(uint32_t va);
int void_castaway_protected(uint32_t va);
void void_castaway_reset_thread(void);
#else
static inline void void_castaway_reset_thread(void) {}
#endif
/* A synthetic VA bound to a host function (imports, COM methods). */
uint32_t void_thunk(void_fn fn, const char *name);
const char *void_thunk_name(uint32_t va);
void void_thunk_stats(uint32_t frames);   /* VOID_COUNT_THUNKS=1: busiest host calls per frame */

/* ------------------------------------------------------------ shims */
typedef struct void_shim {
    const char *dll;   /* lower-case DLL name, e.g. "kernel32.dll" */
    const char *name;  /* export name, or NULL for ordinal-only */
    uint32_t ordinal;  /* 0 when exported by name only */
    void_fn fn;
} void_shim;

const void_shim *void_shim_find(const char *dll, const char *name, uint32_t ordinal);

#define VOID_SHIM_SECTION __attribute__((used, section("void_shims"), aligned(8)))

/* Arguments as the callee sees them: [esp] is the return address. */
#define ARG(i) MEM32(g_esp + 4u + 4u * (uint32_t)(i))

/* stdcall export returning EAX, popping nargs dwords. */
#define WINAPI_EXPORT(dll, name, nargs) \
    static uint32_t name##_impl(void); \
    static void name##_entry(void) { uint32_t _r = name##_impl(); g_eax = _r; g_esp += 4u + 4u * (nargs); } \
    static const void_shim name##_shim VOID_SHIM_SECTION = { dll, #name, 0, name##_entry }; \
    static uint32_t name##_impl(void)

/* Same but exported only by ordinal (e.g. dsound #11). */
#define WINAPI_ORDINAL(dll, symbol, ordinal_number, nargs) \
    static uint32_t symbol##_impl(void); \
    static void symbol##_entry(void) { uint32_t _r = symbol##_impl(); g_eax = _r; g_esp += 4u + 4u * (nargs); } \
    static const void_shim symbol##_shim VOID_SHIM_SECTION = { dll, #symbol, ordinal_number, symbol##_entry }; \
    static uint32_t symbol##_impl(void)

/* Exported by name and ordinal under its own C identifier (one export name in
 * several DLLs). An ordinal of 0 means by name only. */
#define WINAPI_EXPORT_AS(dll, symbol, export_name, ordinal_number, nargs) \
    static uint32_t symbol##_impl(void); \
    static void symbol##_entry(void) { uint32_t _r = symbol##_impl(); g_eax = _r; g_esp += 4u + 4u * (nargs); } \
    static const void_shim symbol##_shim VOID_SHIM_SECTION = { dll, export_name, ordinal_number, symbol##_entry }; \
    static uint32_t symbol##_impl(void)

/* cdecl export returning EAX: the caller pops its arguments. */
#define CDECL_EXPORT(dll, name) \
    static uint32_t name##_impl(void); \
    static void name##_entry(void) { uint32_t _r = name##_impl(); g_eax = _r; g_esp += 4u; } \
    static const void_shim name##_shim VOID_SHIM_SECTION = { dll, #name, 0, name##_entry }; \
    static uint32_t name##_impl(void)

/* A raw export: the body manages registers and the stack itself. */
#define RAW_EXPORT(dll, name) \
    static void name##_entry(void); \
    static const void_shim name##_shim VOID_SHIM_SECTION = { dll, #name, 0, name##_entry }; \
    static void name##_entry(void)

/* --------------------------------------------------------------- modules */
typedef struct void_module void_module;
int void_modules_init(const char *image_dir);
/* LoadLibrary / GetModuleHandle / GetProcAddress / FreeLibrary semantics. */
uint32_t void_module_load(const char *name);
uint32_t void_module_handle(const char *name);
uint32_t void_module_proc(uint32_t handle, uint32_t name_or_ordinal);
int void_module_free(uint32_t handle);
/* GetModuleFileName in UTF-8 Windows form, NULL if unknown. */
const char *void_module_path(uint32_t handle);
void void_modules_detach_all(uint32_t reserved);
uint32_t void_module_exe_base(void);

/* ------------------------------------------------------------- handles */
enum void_object_kind {
    VOID_OBJ_NONE, VOID_OBJ_FILE, VOID_OBJ_EVENT, VOID_OBJ_MUTEX, VOID_OBJ_SEMAPHORE,
    VOID_OBJ_THREAD, VOID_OBJ_MAPPING, VOID_OBJ_FIND, VOID_OBJ_PROCESS, VOID_OBJ_TIMER,
    VOID_OBJ_PIPE, VOID_OBJ_HEAP, VOID_OBJ_OTHER
};
/* A thread parked on an object (threads.c wait_core), in the object's list. */
typedef struct void_waiter { void *thread; struct void_waiter *next; } void_waiter;

typedef struct void_object {
    int kind;
    int refs;
    void (*destroy)(struct void_object *);
    void_waiter *waiters;          /* threads waiting for it (under the wait lock) */
    /* Waitable objects: signaled state under the object lock. */
    pthread_mutex_t lock;
    pthread_cond_t cond;
    int signaled;
    int manual_reset;
    int count, max_count;          /* semaphore */
    uint32_t owner;                /* mutex owner thread id */
    int recursion;
    void *data;                    /* kind-specific */
} void_object;

uint32_t void_handle_new(void_object *object);
void_object *void_handle_get(uint32_t handle, int kind);
void_object *void_handle_acquire(uint32_t handle, int kind);
int void_handle_close(uint32_t handle);
uint32_t void_handle_dup(uint32_t handle);
void_object *void_object_new(int kind, size_t extra);
void void_object_release(void_object *object);
/* Waits (handles), returning WAIT_OBJECT_0+i / WAIT_TIMEOUT / WAIT_FAILED. */
uint32_t void_wait(int count, const uint32_t *handles, int wait_all, uint32_t timeout_ms);
void void_object_signal(void_object *object);

/* ------------------------------------------------------------- registry */
void void_registry_init(const char *data_dir);
/* Wait until the registry text the writer thread holds is on disk. */
void void_registry_flush(void);
void void_reg_seed_string(const char *path, const char *name, const char *text);
void void_reg_seed_dword(const char *path, const char *name, uint32_t value);
void void_reg_set_string(const char *path, const char *name, const char *text);
void void_reg_set_dword(const char *path, const char *name, uint32_t value);
void void_reg_remove_tree(const char *path);
uint32_t s2_language_init(const char *data_dir);

/* ---------------------------------------------------------------- files */
/* Windows path (UTF-8) -> host path; malloc'ed, NULL if outside the jail. */
char *void_path_to_host(const char *windows_path);
const char *void_root_dir(void);
const char *void_data_dir(void);
int void_files_init(const char *game_root, const char *data_root);
/* Called with the guest machine held, after guest process detach. */
int void_files_flush_on_exit(void);
void void_files_neighborhood_save_result(int success);
int void_files_neighborhood_active(int interaction);
void void_files_flush_for_pause(void);
void void_files_overlay(const char *dir);
const char *void_overlay_path(const char *windows_path);
uint32_t void_cwd_get(char *out, uint32_t cap);
int void_cwd_set(const char *windows_path);
uint32_t void_errno_to_win32(int e);
int void_file_host_fd(uint32_t handle);
/* Runtime-owned descriptor accounting (files.c; the iostat reporter displays it):
 * live/peak counts of the descriptors the host keeps for guest files, mappings,
 * duplicated views, the package probe pool and write-back duplicates. */
void void_fs_fd_opened(void);
void void_fs_fd_closed(void);
void void_fs_handle_stats(uint32_t *live, uint32_t *peak);

/* -------------------------------------------------------------- time */
uint64_t void_now_100ns(void);       /* FILETIME epoch */
uint64_t void_monotonic_ns(void);
void void_clock_pause(int paused);
/* threads.c: the cores a helper thread working beside the game should use. */
int void_helper_cores(void *cpu_set_out);   /* a cpu_set_t */
int void_guest_affinity(int mode);        /* diagnostic: own main TID, 0 big / 1 next / 2 union */
/* perf_hint.c: Android performance hints for the game's and the render thread. */
void void_perf_hint_start(int32_t game_tid, int32_t render_tid, int64_t target_ns);
void void_perf_hint_report(int64_t actual_ns, int64_t target_ns);
uint32_t void_tick_ms(void);
void void_set_time_scale(double scale);

/* ---------------------------------------------------------------- audio */
/* audio.c: the native output the game's own mixer renders into, drained by an
 * AAudio low-latency callback. Called by a guest thread holding the machine;
 * open, close and wait release it while they block. */
void void_audio_log_start(void);
uint32_t void_audio_open(uint32_t min_rate, uint32_t max_rate);   /* the FIFO's frame rate */
void void_audio_close(void);
int void_audio_wait(uint32_t timeout_ms);        /* 1: render void_audio_want() frames now */
uint32_t void_audio_want(void);                  /* frames to the high-water mark, in 16-frame blocks */
uint32_t void_audio_region(uint32_t *guest, uint32_t frames);   /* contiguous room at the write position */
void void_audio_commit(uint32_t frames);         /* publish PCM written to the region */
uint32_t void_audio_pending_ms(void);            /* rendered audio not yet heard */
void void_audio_wake(void);
/* The producer waited `ns` for a lock that guest thread `owner` held (0: free). */
void void_audio_blocked_by(uint32_t owner, uint64_t ns);
/* The producer stops rendering: FIFO underruns until it commits again are not its lateness. */
void void_audio_producer_stopped(void);
/* android_main.c: bit 0 is set while the activity is paused; each change adds 2. */
uint64_t void_audio_pause_state(void);

/* ------------------------------------------------------------ exceptions */
void void_eh_init(void);
void void_raise_cxx(void);

/* ------------------------------------------------------- window system */
uint32_t void_window_main(void);
void void_window_client_size(uint32_t hwnd, int *w, int *h);
uint32_t void_send_message(uint32_t hwnd, uint32_t msg, uint32_t wparam, uint32_t lparam);
unsigned void_begin_modal_messages(void);
void void_end_modal_messages(unsigned previous_depth);
void void_post_message(uint32_t hwnd, uint32_t msg, uint32_t wparam, uint32_t lparam);

/* --------------------------------------------------------- Win32 values */
#define WIN_TRUE 1u
#define WIN_FALSE 0u
#define WIN_INVALID_HANDLE 0xFFFFFFFFu
#define WAIT_OBJECT_0_ 0u
#define WAIT_ABANDONED_0_ 0x80u
#define WAIT_TIMEOUT_ 0x102u
#define WAIT_FAILED_ 0xFFFFFFFFu
#define INFINITE_ 0xFFFFFFFFu

#define ERROR_SUCCESS_ 0u
#define ERROR_INVALID_FUNCTION_ 1u
#define ERROR_FILE_NOT_FOUND_ 2u
#define ERROR_PATH_NOT_FOUND_ 3u
#define ERROR_ACCESS_DENIED_ 5u
#define ERROR_INVALID_HANDLE_ 6u
#define ERROR_NOT_ENOUGH_MEMORY_ 8u
#define ERROR_NO_MORE_FILES_ 18u
#define ERROR_HANDLE_EOF_ 38u
#define ERROR_NOT_SUPPORTED_ 50u
#define ERROR_FILE_EXISTS_ 80u
#define ERROR_INVALID_PARAMETER_ 87u
#define ERROR_INSUFFICIENT_BUFFER_ 122u
#define ERROR_MOD_NOT_FOUND_ 126u
#define ERROR_PROC_NOT_FOUND_ 127u
#define ERROR_ALREADY_EXISTS_ 183u
#define ERROR_ENVVAR_NOT_FOUND_ 203u
#define ERROR_MORE_DATA_ 234u
#define ERROR_NO_MORE_ITEMS_ 259u
#define ERROR_INVALID_ADDRESS_ 487u
#define ERROR_NOT_OWNER_ 288u
#define ERROR_DLL_INIT_FAILED_ 1114u
#define ERROR_CLASS_ALREADY_EXISTS_ 1410u

#define S_OK_ 0u
#define S_FALSE_ 1u
#define E_NOTIMPL_ 0x80004001u
#define E_NOINTERFACE_ 0x80004002u
#define E_POINTER_ 0x80004003u
#define E_FAIL_ 0x80004005u
#define E_OUTOFMEMORY_ 0x8007000Eu
#define E_INVALIDARG_ 0x80070057u
#define REGDB_E_CLASSNOTREG_ 0x80040154u

#ifdef __cplusplus
}
#endif
#endif
