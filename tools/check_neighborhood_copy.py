"""Inject storage faults into the production neighborhood copy and source checks."""
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def kill_check():
    """Run with --posix on Linux or WSL, with TMPDIR on a writable test filesystem."""
    source = (ROOT / 'android/host/files.c').read_text(encoding='utf-8')
    start = source.index('static int neighborhood_copy(')
    body = source[start:source.index('\n}', start) + 2]
    fixture = (ROOT / 'tools/fixtures/neighborhood_copy_kill.c').read_text(encoding='utf-8')
    with tempfile.TemporaryDirectory(prefix='copy-kill-') as name:
        work = Path(name)
        (work / 'probe.c').write_text(fixture.replace('/* PRODUCTION */', body), encoding='utf-8')
        subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', 'probe.c', '-o', 'probe'], cwd=work, check=True)
        subprocess.run(['./probe'], cwd=work, timeout=30, check=True)


def lazy_replace(source):
    from audio_probe import CLANG, compile_probe
    start = source.index('        if (exists) {\n            /* Let a deferred reader')
    end = source.index('        uint64_t sync_ns', start)
    close = source.index('    if (f->fd >= 0 && !f->std_stream) {', source.index('int source_close_failed = 0;'))
    counters = source[source.index('static uint32_t fs_live_fds'):source.index('typedef struct game_path_log')]
    harness = r"""
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
typedef struct file_t {
    const char *host_path;
    int lazy, fd, lazy_flags, lazy_pos, zip_entry, writable, std_stream;
    struct file_t *file_next;
} file_t;
static file_t file, *live_files = &file;
static int failure, closes;
#define open(...) (failure==1 ? -1 : 7)
#define lseek(...) (failure==2 ? -1 : 0)
#define close(fd) (assert((fd)==7), ++closes, 0)
#define void_set_last_error(e) ((void)(e))
#define void_errno_to_win32(e) (e)
#define dircache_writer(p,n) assert(0)
#define O_ACCMODE 3
#define O_RDONLY 0
#define VSTAT_BEGIN(x)
#define VSTAT_END(x,y,z)
""" + counters + r"""
static void replace(void) {
    const char *b="dest";
    int exists=1;
""" + source[start:end] + r"""
done: return;
}
static void finish(file_t *f) {
    int source_close_failed=0;
""" + source[close:source.index('    if (gallery_bytes)', close)] + r"""
    assert(!source_close_failed);
}
int main(void) {
    for(failure=1;failure<=3;++failure){
        file=(file_t){"dest",1,-1,0,9,0,0,0,NULL};closes=0;
        replace();
        assert(fs_live_fds==(failure==3)&&file.lazy==(failure!=3));
        if(!file.lazy)replace(); /* retry after a failed rename cannot count twice */
        finish(&file);assert(!fs_live_fds&&closes==(failure!=1));
    }
    assert(fs_peak_fds==1);puts("PASS replacement lazy fd: failed open/seek, adoption, retry and close");return 0;
}
"""
    compile_probe('neighborhood-lazy-fd', harness, {}, compiler_override=CLANG,
                  extra_flags=('/clang:--target=x86_64-pc-windows-msvc',))


def main():
    from audio_probe import CLANG, compile_probe
    from check_castaway_save import c_function
    source = (ROOT / 'android/host/files.c').read_text(encoding='utf-8')
    lazy_replace(source)
    bodies = '\n'.join(c_function(source, signature) for signature in (
        'static int neighborhood_source_error(const char *path)',
        'static int neighborhood_copy(int in, int direct, const char *dest, int exclusive)',
    ))
    harness = r'''
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
typedef struct file_t {
    const char *host_path;
    int werr, gallery_write_failed;
    struct file_t *file_next;
} file_t;
static file_t *live_files;
static int fault, published, staged, closed, locked, copies;
static const char data_root[]="profile";
struct stat { int dummy; };
enum { O_RDONLY=0, O_DIRECTORY=1, O_CLOEXEC=2, O_WRONLY=4, O_CREAT=8, O_EXCL=16, LOCK_EX=1, LOCK_NB=2 };
static int test_open(const char *p,int flags,...)
{
    if (!strcmp(p, data_root)) { assert(flags==(O_DIRECTORY|O_CLOEXEC)); return 16; }
    assert(locked && !staged && !strcmp(p,"profile/.s2-neighborhood-copy.part"));
    assert(flags==(O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC));
    if (fault == 1) { errno=ENOSPC;return -1; }
    staged=1;return 17;
}
static int flock(int fd,int flags)
{
    assert(fd==16 && flags==(LOCK_EX|LOCK_NB));
    if (fault==11) { errno=EBUSY;return -1; }
    assert(!locked);locked=1;return 0;
}
static int lstat(const char *path,struct stat *st)
{
    assert(locked&&st&&!strcmp(path,"N.package"));
    if(published)return 0;
    errno=fault==10?EIO:ENOENT;return -1;
}
static int hardlink(const char *a,const char *b)
{
    assert(locked && staged && closed && strcmp(a,b));
    if(fault==6){published=1;return 0;}
    errno=EPERM;return -1;
}
static int mkstemp(char *path)
{
    assert(!strcmp(path, "N.package.copy-XXXXXX"));
    if (fault == 1) { errno = ENOSPC; return -1; }
    staged = 1;
    return 17;
}
static int copy_fd_contents(int in, int out, int direct)
{
    assert(in == 8 && out == 17 && direct == 1 && staged && !closed);
    assert(++copies==1);
    return fault == 2 ? ENOSPC : 0;
}
static int sync_file_data(int fd, void *ns)
{
    assert(fd == 17 && !ns && !closed && fault != 2);
    return fault == 3 ? ENOSPC : 0;
}
static int test_close(int fd)
{
    if(fd==16){locked=0;return 0;}
    assert(fd == 17 && !closed);
    closed = 1;
    if (fault == 4) { errno = EIO; return -1; }
    return 0;
}
static int publish(const char *from, const char *to, int exclusive)
{
    assert(staged && closed && strcmp(from,to) && !strcmp(to,"N.package"));
    if (fault>=6 && exclusive) {errno=ENOSYS;return -1;}
    if (fault==9) {errno=ENOSPC;return -1;}
    assert(!published);
    if (fault == 5) { errno = exclusive ? EEXIST : EACCES; return -1; }
    staged = 0;
    published = 1;
    return 0;
}
static int discard(const char *path)
{
    assert(strcmp(path,"N.package"));
    if (!staged) {assert(locked);errno=ENOENT;return -1;}
    staged = 0;
    return 0;
}
#define close test_close
#define rename(a,b) publish(a,b,0)
#define syscall(n,d,a,e,b,f) publish(a,b,1)
#define unlink discard
#define link hardlink
#define lseek(...) (assert(0),-1)
#define open test_open
/* PRODUCTION */
int main(void)
{
    for (int exclusive = 0; exclusive <= 1; ++exclusive) {
        for (fault = 0; fault <= 5; ++fault) {
            copies = published = staged = closed = 0;
            int result = neighborhood_copy(8, 1, "N.package", exclusive);
            assert(result == (fault == 0 ? 0 : fault == 4 ? EIO :
                fault == 5 ? (exclusive ? EEXIST : EACCES) : ENOSPC));
            assert(!staged && published == !fault && closed == (fault != 1));
        }
    }
    for (fault=6;fault<=11;++fault) {
        copies=closed=0;staged=1; /* interrupted attempt occupied the only available slot */
        published=fault==8?2:0;
        int result=neighborhood_copy(8,1,"N.package",1);
        assert(result==(fault==8?EEXIST:fault==9?ENOSPC:fault==10?EIO:fault==11?EBUSY:0));
        assert(!locked && staged==(fault==11) && copies==(fault!=11));
        assert(published==(fault==8?2:fault<8?1:0));
    }
    file_t failed = {"scratch", ENOSPC, 0, NULL}, reader = {"scratch", 0, 0, &failed};
    live_files = &reader;
    assert(neighborhood_source_error("scratch") == ENOSPC && !neighborhood_source_error("other"));
    failed.werr = 0;
    failed.gallery_write_failed = 1;
    assert(neighborhood_source_error("scratch") == EIO);
    failed.gallery_write_failed = 0;
    assert(!neighborhood_source_error("scratch"));
    puts("PASS neighborhood copy publication, collision, storage errors and sticky source errors");
    return 0;
}
'''
    compile_probe('neighborhood-copy', harness.replace('/* PRODUCTION */', bodies), {},
                  compiler_override=CLANG, extra_flags=('/clang:--target=x86_64-pc-windows-msvc',))


if __name__ == '__main__':
    kill_check() if '--posix' in sys.argv else main()
