"""Compile the actual loose-userdata repair against temporary host fixtures.

On Windows, WSL supplies the POSIX compiler and filesystem used by the engine.
No installed game or device data is accessed.
"""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]

HARNESS = r'''
#define S2_USERDATA_FIXTURE 1
#include <sys/stat.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <stdarg.h>
#include <errno.h>
#include <unistd.h>
#include <fcntl.h>
static int direct_fd[1024];
static int stale_fd(int fd) {
    const char *stale=getenv("S2_FIXTURE_STALE_PATH");
    char link_path[64], path[4096];
    if (!stale) return 0;
    snprintf(link_path,sizeof link_path,"/proc/self/fd/%d",fd);
    ssize_t n=readlink(link_path,path,sizeof path-1);
    if(n<0) return 0;
    path[n]=0;
    return !strcmp(path,stale);
}
static int fixture_open(const char *p,int flags,...) {
    mode_t mode=0;
    if(flags&O_CREAT) { va_list ap;va_start(ap,flags);mode=(mode_t)va_arg(ap,int);va_end(ap); }
    int fd=open(p,flags&~O_DIRECT,mode);
    if(fd>=0 && fd<1024) direct_fd[fd]=!!(flags&O_DIRECT);
    return fd;
}
static int fixture_close(int fd) {
    if(fd>=0 && fd<1024) direct_fd[fd]=0;
    return close(fd);
}
static int fixture_fstat(int fd,struct stat *st) {
    int result=fstat(fd,st);
    if(!result && stale_fd(fd)) st->st_size=0;
    return result;
}
static ssize_t fixture_pread(int fd,void *b,size_t n,off_t at) {
    if(stale_fd(fd) && !(fd>=0 && fd<1024 && direct_fd[fd])) return 0;
    return pread(fd,b,n,at);
}
static int fixture_lstat(const char *p, struct stat *st) {
    int result = lstat(p, st);
    const char *stale = getenv("S2_FIXTURE_STALE_PATH");
    if (!result && stale && !strcmp(stale, p)) st->st_size = 0;
    return result;
}
static long fixture_syscall(long number, ...) {
    va_list ap; va_start(ap, number);
    int from_dir = va_arg(ap, int);
    const char *from = va_arg(ap, const char *);
    int to_dir = va_arg(ap, int);
    const char *to = va_arg(ap, const char *);
    int flags = va_arg(ap, int);
    va_end(ap);
    if (getenv("S2_FIXTURE_RENAME_EINVAL")) {
        const char *race = getenv("S2_FIXTURE_RACE_PATH");
        if (race && !strcmp(to, race)) {
            FILE *file = fopen(to, "wx");
            if (file) { fputs("concurrent player content", file); fclose(file); }
        }
        errno = EINVAL; return -1;
    }
    return syscall(number, from_dir, from, to_dir, to, flags);
}
#define lstat fixture_lstat
#define syscall fixture_syscall
#define link(from, to) (errno = EPERM, -1)
#define open fixture_open
#define close fixture_close
#define fstat fixture_fstat
#define pread fixture_pread
#include "android/host/sims2_userdata.c"
#undef lstat
#undef syscall
#undef link
#undef open
#undef close
#undef fstat
#undef pread
#include <stdarg.h>
void void_log(const char *fmt, ...) {
    va_list ap; va_start(ap, fmt); vfprintf(stderr, fmt, ap);
    fputc('\n', stderr); va_end(ap);
}
void dircache_created(const char *p, int d) { (void)p; (void)d; }
void dircache_changed(const char *p) { (void)p; }
static int archive_path(const char *p, const char *suffix) {
    const char *root = getenv("S2_FIXTURE_ARCHIVE_GAME");
    char expected[4096];
    if (!root) return 0;
    snprintf(expected, sizeof expected, "%s/EP9/TSData/Res/UserData/Cameras%s", root, suffix);
    return !strcmp(p, expected);
}
int s2_zip_list(const char *p, void (*f)(void *, const char *, unsigned char), void *a) {
    if (!archive_path(p, "")) return 0;
    f(a, "cameras.txt", DT_REG); return 1;
}
const zm_entry *s2_zip_find(const char *p) {
    static const zm_entry entry = {.size = 8};
    return archive_path(p, "/cameras.txt") ? &entry : NULL;
}
long long s2_zip_read(const zm_entry *e, void *b, size_t n, uint64_t o) {
    (void)e;
    if (o || n != 8) return -1;
    memcpy(b, "archived", 8); return 8;
}
int main(int argc, char **argv) {
    if (argc != 4) return 2;
    setenv("PORT_DISTRIBUTION", argv[3], 1);
    printf("%d\n", s2_userdata_restore(argv[1], argv[2]));
    return 0;
}
'''

EH_HARNESS = r'''
#include <stdint.h>
static uintptr_t fixture_guest_base;
#define VOID_GUEST_BASE fixture_guest_base
#include "android/host/sims2_userdata.c"
#include <assert.h>
#include <sys/mman.h>
recomp_machine_t g_m;
static recomp_ehframe_t *owner_top;
static int mode, calls, resumed;
static char retry_game[4096], retry_profile[4096];
const char *void_root_dir(void) { return retry_game; }
const char *void_data_dir(void) { return retry_profile; }
int void_vm_readable(uint32_t p, uint32_t n) { return p>=0x1000 && p<=0x5000 && n<=0x5000-p; }
void dircache_created(const char *p,int d) { (void)p; (void)d; }
void dircache_changed(const char *p) { (void)p; }
int s2_zip_list(const char *p,void (*f)(void *,const char *,unsigned char),void *a) {
    (void)p; (void)f; (void)a; return 0;
}
const zm_entry *s2_zip_find(const char *p) { (void)p; return NULL; }
long long s2_zip_read(const zm_entry *e,void *b,size_t n,uint64_t o) {
    (void)e; (void)b; (void)n; (void)o; return -1;
}
/* Register API contract stubs; the production wrapper must save/reload its
 * inputs before calling the loader again. No original PE loader is executed. */
void void_regs_save(void_regs *r) {
    r->eax=g_eax; r->ecx=g_ecx; r->edx=g_edx; r->esp=g_esp;
    r->ebx=g_ebx; r->ebp=g_ebp; r->esi=g_esi; r->edi=g_edi;
}
void void_regs_load(const void_regs *r) {
    g_eax=r->eax; g_ecx=r->ecx; g_edx=r->edx; g_esp=r->esp;
    g_ebx=r->ebx; g_ebp=r->ebp; g_esi=r->esi; g_edi=r->edi;
}
void recomp_eh_push(recomp_ehframe_t *f) { f->prev=owner_top; owner_top=f; }
void recomp_eh_pop(recomp_ehframe_t *f) { assert(owner_top==f); owner_top=f->prev; }
void void_log(const char *fmt, ...) { (void)fmt; }
void void_lift_trap(uint32_t at, const char *why) { (void)at; (void)why; abort(); }
static void caught(void) {
    assert(owner_top && owner_top->entry_esp==0x1000);
    owner_top->resume=0xA0B0DE01u;
    _longjmp(owner_top->jb,1);
}
void sub_A0B0DD40_lifted(void) { ++calls; if(mode) caught(); g_esp+=4; }
void sub_A0B0DE01(void) {
    ++resumed;
    if(mode==2 && resumed==1) caught();
    g_esp=0x1004;
}
static int loader_mode, loader_calls;
static void original_loader_contract(void) {
    assert(g_ecx==0x2000 && g_esp==0x1000 && g_eax==123);
    assert(MEM32(g_esp)==0x12345678 && MEM32(g_esp+4)==0x34567890);
    ++loader_calls;
    if(loader_mode==2 && loader_calls==1)
        strcpy(camera_bad_optional,"C:\\Profile\\Cameras\\userCameras.txt");
    if(loader_calls==2) assert(camera_decline_optional==(loader_mode==2));
    MEM32(0x2010)=0x3000;
    MEM32(0x2014)=loader_mode==0 || loader_calls==2 ? 0x3004 : 0x3000;
    MEM32(g_esp)=0; MEM32(g_esp+4)=0; /* The original call consumed these slots. */
    g_esp+=8; g_ecx=0; g_eax=456;
}
int main(int argc,char **argv) {
    assert(argc==2);
    snprintf(retry_game,sizeof retry_game,"%s/retry-game",argv[1]);
    snprintf(retry_profile,sizeof retry_profile,"%s/retry-profile",argv[1]);
    void *guest=mmap(NULL,0x4000,PROT_READ|PROT_WRITE,
                    MAP_PRIVATE|MAP_ANONYMOUS,-1,0);
    assert(guest!=MAP_FAILED);
    fixture_guest_base=(uintptr_t)guest-0x1000;
    recomp_ehframe_t outer={.entry_esp=0x8000};
    for(mode=0;mode<3;++mode) {
        owner_top=&outer; g_esp=0x1000; calls=resumed=0;
        sub_A0B0DD40();
        assert(calls==1 && resumed==mode && owner_top==&outer && g_esp==0x1004);
    }
    camera_depth=1; camera_read_count=1; camera_reads[0].size=78;
    strcpy(camera_reads[0].path,"C:\\Profile\\Cameras\\userCameras.txt");
    mode=1; calls=resumed=0; g_esp=0x1000;
    sub_A0B0DD40();
    assert(camera_paths_equal(camera_bad_optional,"c:/profile/cameras/USERCAMERAS.TXT"));
    assert(!camera_paths_equal(camera_bad_optional,"c:/other/cameras/userCameras.txt"));
    camera_bad_optional[0]=0;
    strcpy(camera_reads[0].path,"C:\\Profile\\Cameras\\NeighborhoodCamera.txt");
    calls=resumed=0; g_esp=0x1000;
    sub_A0B0DD40();
    assert(!*camera_bad_optional);
    puts("PASS actual parser wrapper: normal return, catch continuation, repeated catches, caller frame/stack preserved");
    for(loader_mode=0;loader_mode<4;++loader_mode) {
        camera_depth=0; loader_calls=0;
        g_ecx=0x2000; g_esp=0x1000; g_eax=123;
        MEM32(g_esp)=0x12345678; MEM32(g_esp+4)=0x34567890;
        camera_load(original_loader_contract);
        assert(loader_calls==(loader_mode==1 || loader_mode==2 ? 2 : 1));
        assert(camera_empty(0x2000)==(loader_mode==3));
        assert(g_esp==0x1008 && g_eax==456 && !camera_decline_optional && !camera_depth);
        char master[8192];
        snprintf(master,sizeof master,"%s/Documents/EA Games/The Sims 2 Legacy/Cameras/cameras.txt",retry_profile);
        FILE *f=fopen(master,"rb");
        if(loader_mode==0) assert(!f); /* Healthy load does not seed unrelated files. */
        else { char text[6]={0}; assert(f && fread(text,1,5,f)==5 && !strcmp(text,"stock")); fclose(f); }
    }
    assert(!munmap(guest,0x4000));
    puts("PASS actual loader wrapper: repair/rejected-optional retry, reconstructed arguments, no fabricated controller");
    return 0;
}
'''


def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def digest_tree(path):
    return {str(p.relative_to(path)): (hashlib.sha256(p.read_bytes()).hexdigest(),
                                     p.stat().st_mtime_ns)
            for p in path.rglob('*') if p.is_file()}


def main():
    if os.name == 'nt':
        linux = '/mnt/' + ROOT.drive[0].lower() + ROOT.as_posix()[2:]
        subprocess.run(['wsl', '-e', 'python3', linux + '/tools/check_userdata_restore.py'],
                       check=True)
        return
    cc = shutil.which('cc')
    assert cc, 'A POSIX C compiler is required'
    with tempfile.TemporaryDirectory(prefix='sims2-userdata-') as tmp:
        root = Path(tmp)
        harness = root / 'fixture.c'
        harness.write_text(HARNESS, encoding='utf-8')
        exe = root / 'fixture'
        subprocess.run([cc, '-std=c11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror',
                        '-I', str(ROOT), '-I', str(ROOT / 'android/host'),
                        str(harness), '-o', str(exe)], check=True)

        def run(game, profile, edition='legacy'):
            profile.mkdir(parents=True, exist_ok=True)
            result = subprocess.run([str(exe), str(game), str(profile), edition],
                                    capture_output=True, text=True, check=True)
            return int(result.stdout.strip()), result.stderr

        game, profile = root / 'game', root / 'profile'
        dest = profile / 'Documents/EA Games/The Sims 2 Legacy'
        for pack, text in [('Base', b'base'), ('EP8', b'ep8'), ('EP9', b'ep9')]:
            put(game / pack / 'TSData/Res/UserData/Cameras/cameras.txt', text)
            put(game / pack / 'TSData/Res/UserData/Cameras/NeighborhoodCamera.txt', text)
        put(game / 'EP9/TSData/Res/UserData/Config/Broadcast.ini', b'broadcast')
        put(game / 'EP9/TSData/Res/UserData/LotCatalog/cx_00000001.package', b'lot')
        put(game / 'EP9/TSData/Res/UserData/Neighborhoods/N001/N001_Neighborhood.package', b'town')
        put(game / 'EP9/TSData/Res/UserData/Cameras/empty.txt', b'')
        count, logs = run(game, profile)
        assert count == 3, (count, logs)
        assert (dest / 'Cameras/cameras.txt').read_bytes() == b'ep9'
        assert not (dest / 'LotCatalog').exists(), 'Do not repopulate deleted lots'
        assert not (dest / 'Neighborhoods').exists(), 'Do not recreate deleted towns'
        assert not (dest / 'Cameras/empty.txt').exists()
        assert 'cameras.txt' in logs and 'EP9' in logs
        before = digest_tree(profile)
        assert run(game, profile)[0] == 0
        assert digest_tree(profile) == before, 'Healthy profile bytes and mtimes changed'
        put(dest / 'Cameras/cameras.txt', b'player custom camera')
        put(dest / 'Cameras/NeighborhoodCamera.txt', b'')
        assert run(game, profile)[0] == 1
        assert (dest / 'Cameras/cameras.txt').read_bytes() == b'player custom camera'
        assert (dest / 'Cameras/NeighborhoodCamera.txt').read_bytes() == b'ep9'
        put(dest / 'Cameras/cameras.txt', b'')
        assert run(game, profile)[0] == 1
        assert (dest / 'Cameras/cameras.txt').read_bytes() == b'ep9'
        shutil.rmtree(dest / 'Cameras')
        assert run(game, profile)[0] == 2
        shutil.rmtree(dest / 'Cameras')
        (dest / 'Cameras').mkdir()
        assert run(game, profile)[0] == 2
        (dest / 'Cameras/cameras.txt').unlink()
        assert run(game, profile)[0] == 1
        shutil.rmtree(dest / 'Config')
        assert run(game, profile)[0] == 1
        # Windows paths ignore case, even when a profile arrived through MTP.
        (dest / 'Cameras').rename(dest / 'cAmErAs')
        (dest / 'cAmErAs/cameras.txt').rename(dest / 'cAmErAs/CAMERAS.TXT')
        before = digest_tree(profile)
        assert run(game, profile)[0] == 0
        assert digest_tree(profile) == before
        # Do not follow a profile symlink outside the profile.
        outside = root / 'outside'
        outside.mkdir()
        shutil.rmtree(dest / 'cAmErAs')
        (dest / 'Cameras').symlink_to(outside, target_is_directory=True)
        assert run(game, profile)[0] == 0
        assert not list(outside.iterdir())
        stale_profile = root / 'stale-metadata'
        assert run(game, stale_profile)[0] == 3
        relative = 'Documents/EA Games/The Sims 2 Legacy/Cameras/cameras.txt'
        stale_camera = stale_profile / relative
        put(stale_camera, b'player camera delivered through MTP')
        before = digest_tree(stale_profile)
        os.environ['S2_FIXTURE_STALE_PATH'] = str(stale_camera)
        count, logs = run(game, stale_profile)
        assert count == 0
        assert 'preserved nonempty input with stale zero metadata' in logs
        assert digest_tree(stale_profile) == before, 'Stale zero-size metadata destroyed a nonempty file'
        del os.environ['S2_FIXTURE_STALE_PATH']
        # Redmi's emulated filesystem rejects no-replace rename flags and links.
        os.environ['S2_FIXTURE_RENAME_EINVAL'] = '1'
        fuse_profile = root / 'fuse'
        assert run(game, fuse_profile)[0] == 3
        before = digest_tree(fuse_profile)
        assert run(game, fuse_profile)[0] == 0
        assert digest_tree(fuse_profile) == before
        race_profile = root / 'concurrent-file'
        os.environ['S2_FIXTURE_RACE_PATH'] = str(race_profile / relative)
        assert run(game, race_profile)[0] == 2
        assert (race_profile / relative).read_bytes() == b'concurrent player content'
        del os.environ['S2_FIXTURE_RACE_PATH']
        del os.environ['S2_FIXTURE_RENAME_EINVAL']
        # A bad newest template must not mask a good older installed copy.
        put(game / 'EP9/TSData/Res/UserData/Cameras/cameras.txt', b'')
        fallback = root / 'fallback'
        assert run(game, fallback)[0] == 3
        assert (fallback / relative).read_bytes() == b'ep8'
        os.environ['PORT_OPTION_PACK_EP8'] = '0'
        disabled = root / 'disabled'
        assert run(game, disabled)[0] == 3
        assert (disabled / relative).read_bytes() == b'base'
        del os.environ['PORT_OPTION_PACK_EP8']
        # Exercise the production helper's archive listing/read interface too.
        archive_game, archive_profile = root / 'archive-game', root / 'archive-profile'
        os.environ['S2_FIXTURE_ARCHIVE_GAME'] = str(archive_game)
        assert run(archive_game, archive_profile)[0] == 1
        assert (archive_profile / relative).read_bytes() == b'archived'
        assert run(archive_game, archive_profile)[0] == 0
        put(archive_game / 'EP9/TSData/Res/UserData/Cameras/SidecarCamera.txt', b'sidecar')
        hybrid_profile = root / 'archive-with-sidecar'
        assert run(archive_game, hybrid_profile)[0] == 2
        assert (hybrid_profile / relative).read_bytes() == b'archived'
        assert (hybrid_profile / relative).with_name('SidecarCamera.txt').read_bytes() == b'sidecar'
        del os.environ['S2_FIXTURE_ARCHIVE_GAME']
        cs_game, cs_profile = root / 'castaway', root / 'cs-profile'
        put(cs_game / 'TSData/Res/UserData/Cameras/cameras.txt', b'castaway')
        assert run(cs_game, cs_profile, 'castaway')[0] == 1
        assert (cs_profile / 'Documents/Electronic Arts/The Sims Castaway Stories/Cameras/cameras.txt').read_bytes() == b'castaway'
        assert run(root / 'missing-game', root / 'no-source')[0] == 0
        print('PASS: actual C repair; pack precedence/disabled packs, missing/empty inputs, player preservation/stale sizes, case, symlinks, Config, archive interface, both games')
        # Exercise the actual wrapper with the runtime's supported desktop register
        # model. The dispatcher/continuation are contract stubs, not the original PE.
        eh_source, eh_exe = root / 'eh.c', root / 'eh'
        eh_source.write_text(EH_HARNESS, encoding='utf-8')
        # The guest SSE header uses STDC FENV_ACCESS, unsupported by GCC.
        subprocess.run([shutil.which('clang') or cc, '-std=gnu11', '-O2', '-D_GNU_SOURCE', '-DVOID_DESKTOP_TEST',
                        '-ffunction-sections', '-fdata-sections', '-Wall', '-Wextra', '-Werror',
                        '-Wno-unused-parameter', '-Wno-unused-function', '-Wno-unused-variable',
                        '-I', str(ROOT), '-I', str(ROOT / 'android/host'),
                        '-I', str(ROOT / 'android/runtime'), str(eh_source),
                        '-Wl,--gc-sections', '-lm', '-o', str(eh_exe)], check=True)
        put(root / 'retry-game/EP9/TSData/Res/UserData/Cameras/cameras.txt', b'stock')
        (root / 'retry-profile').mkdir()
        subprocess.run([str(eh_exe), str(root)], check=True)


if __name__ == '__main__':
    main()
