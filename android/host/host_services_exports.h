/* Root-owned callbacks used by libsimshost. No guest entry or shim aliases. */
#ifndef S2_HOST_SERVICES_EXPORTS_H
#define S2_HOST_SERVICES_EXPORTS_H
#ifdef S2_SHARED_SUPPORT
#define S2_ROOT_CALLBACK __attribute__((visibility("protected")))
S2_ROOT_CALLBACK void void_log(const char *fmt, ...);
S2_ROOT_CALLBACK _Noreturn void void_fatal(const char *fmt, ...);
S2_ROOT_CALLBACK const char *void_data_dir(void);
S2_ROOT_CALLBACK int s2_gallery_marker_name(const char *name);
S2_ROOT_CALLBACK void void_blocking_begin(void);
S2_ROOT_CALLBACK void void_blocking_end(void);
/* One root per process/local dependency group, as for void_data_dir and
 * iostat. Count readcache's retained dup in that root's file-layer totals.
 * Editions share library bytes on disk, never another process's counters. */
S2_ROOT_CALLBACK void void_fs_fd_opened(void);
S2_ROOT_CALLBACK void void_fs_fd_closed(void);
/* Compiler builtin types avoid including system headers before a TU defines
 * _GNU_SOURCE. This header may be passed with -include to these five C TUs. */
S2_ROOT_CALLBACK __UINT64_TYPE__ void_stat_now(void);
S2_ROOT_CALLBACK void void_stat_add(int kind, __UINT64_TYPE__ ns, __UINT64_TYPE__ bytes);
S2_ROOT_CALLBACK unsigned s2_host_edition_v1(void);
#undef S2_ROOT_CALLBACK
#endif
#endif
