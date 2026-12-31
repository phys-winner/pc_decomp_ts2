/* Exercise production Win32 file exports, not a second implementation. */
#include <sys/stat.h>
#include <fcntl.h>
#include <unistd.h>
#include <string.h>
#include <assert.h>
static char race_path[2048], race_replacement[2048];
static dev_t stale_dev;
static ino_t stale_ino;
static int replace_on_probe, replace_on_stat, replace_on_direct_stat, stale_reads;
static ssize_t guard_pread(int fd, void *bytes, size_t size, off_t at);
static int guard_fstat(int fd, struct stat *st);
static int guard_stat(const char *path, struct stat *st);
#define pread(...) guard_pread(__VA_ARGS__)
#define fstat(...) guard_fstat(__VA_ARGS__)
#define stat(...) guard_stat(__VA_ARGS__)
#ifdef DOWNLOADS_GUARD_SOURCE
#include DOWNLOADS_GUARD_SOURCE
#else
#include "../android/host/files.c"
#endif
#include <assert.h>
#undef pread
#undef fstat
#undef stat
static ssize_t guard_pread(int fd, void *bytes, size_t size, off_t at)
{
    struct stat st;
    if (stale_reads && !fstat(fd, &st) && st.st_dev == stale_dev && st.st_ino == stale_ino &&
            !(fcntl(fd, F_GETFL) & O_DIRECT)) {
        if (replace_on_probe) { replace_on_probe = 0; assert(!rename(race_replacement, race_path)); }
        return 0;
    }
    return pread(fd, bytes, size, at);
}
static int guard_fstat(int fd, struct stat *st)
{
    int rc = fstat(fd, st);
    if (!rc && stale_reads && st->st_dev == stale_dev && st->st_ino == stale_ino) {
        st->st_size = 0;
        if (replace_on_direct_stat && (fcntl(fd, F_GETFL) & O_DIRECT) && !--replace_on_direct_stat)
            assert(!rename(race_replacement, race_path));
    }
    return rc;
}
static int guard_stat(const char *path, struct stat *st)
{
    int rc = stat(path, st);
    if (!rc && replace_on_stat && !strcmp(path, race_path)) {
        replace_on_stat = 0; assert(!rename(race_replacement, race_path));
    }
    return rc;
}

static uint32_t stack, buffer, output, image;
uint32_t __wrap_void_module_exe_base(void) { return image; }
static void args(uint32_t a, uint32_t b, uint32_t c, uint32_t d, uint32_t e, uint32_t f)
{
    g_esp = stack;
    ARG(0) = a; ARG(1) = b; ARG(2) = c; ARG(3) = d; ARG(4) = e; ARG(5) = f;
}
static uint32_t astr(const char *s)
{
    uint32_t p = void_galloc((uint32_t)strlen(s) + 1);
    strcpy(GPTR(p), s); return p;
}
static uint32_t wstr(const char *s)
{
    uint32_t p = void_galloc(2 * ((uint32_t)strlen(s) + 1));
    for (unsigned i = 0; i <= strlen(s); ++i) MEM16(p + 2 * i) = (unsigned char)s[i];
    return p;
}
static void denied_open(const char *win, uint32_t access, uint32_t disposition, uint32_t flags)
{
    for (int wide = 0; wide < 2; ++wide) {
        uint32_t path = wide ? wstr(win) : astr(win);
        args(path, access, 1, 0, disposition, flags);
        uint32_t h = wide ? CreateFileW_impl() : CreateFileA_impl();
        if (h != WIN_INVALID_HANDLE) { printf("FAIL writable imported package: %s disposition=%u access=%08X\n",win,disposition,access); exit(20); }
        assert(void_get_last_error() == ERROR_ACCESS_DENIED_);
    }
}
static const char *roots[] = {
    "C:\\Users\\Player\\Documents\\EA Games\\The Sims 2 Legacy",
    "C:\\Users\\Player\\Documents\\EA Games\\The Sims 2",
    "C:\\Users\\Player\\Documents\\Electronic Arts\\The Sims Castaway Stories"
};
static void unchanged(const char *host, const void *bytes, size_t size)
{
    struct stat st; assert(!stat(host, &st) && st.st_size == (off_t)size);
    unsigned char actual[256]; int fd = open(host, O_RDONLY); assert(fd >= 0);
    assert(read(fd, actual, sizeof actual) == (ssize_t)size);
    assert(!memcmp(actual, bytes, size)); close(fd);
}
int main(int argc, char **argv)
{
    setbuf(stdout, NULL);
    int saved_stale = argc > 4 && !strcmp(argv[1], "stale-saved");
    int stale = argc > 4 && (!strcmp(argv[1], "stale") || saved_stale);
#ifdef __ANDROID__
    char root[160] = "/data/local/tmp/sims2/downloads-guard-XXXXXX";
#else
    char root[512];
    const char *tmp = getenv("TMPDIR");
    int n = snprintf(root,sizeof root,"%s/sims2-downloads-guard-XXXXXX",tmp && *tmp ? tmp : "/tmp");
    assert(n > 0 && (size_t)n < sizeof root);
#endif
    if(argc>2 && (!strcmp(argv[1],"bench") || !strcmp(argv[1],"fuse"))) {
        assert(!strcmp(argv[2],"/sdcard/Sims2/qa-fusetest"));
        snprintf(root,sizeof root,"%s/nf-%s-XXXXXX",argv[2],argv[1]);
    }
    if(stale) {
        assert(!strncmp(argv[2],"/sdcard/Sims2/qa-fusetest/nf-",strlen("/sdcard/Sims2/qa-fusetest/nf-")) && !strstr(argv[2],".."));
        snprintf(root,sizeof root,"%s",argv[2]);mkdirs(root);
    } else assert(mkdtemp(root));
    char game[1024], profile[1024];
    snprintf(game, sizeof game, "%s/game", root); mkdirs(game);
    snprintf(profile, sizeof profile, "%s/profile", root);
    assert(void_guest_reserve());
    image = void_vm_alloc(0x400000, 0x2000, 0x3000u, 4u); assert(image == 0x400000);
    MEM32(image + 0x3C) = 0x80; MEM32(image + 0x80 + 0x28) = 0x1000; MEM32(image + 0x80 + 0x50) = 0x2000;
    void_threads_init(); void_machine_enter();
    assert(void_files_init(game, profile));
    /* Test setup uses host mkdir, so publish each new parent to the cache. */
    const char *relative[] = {
        "Documents/EA Games/The Sims 2 Legacy/dOwNlOaDs/nested",
        "Documents/EA Games/The Sims 2/dOwNlOaDs/nested",
        "Documents/Electronic Arts/The Sims Castaway Stories/dOwNlOaDs/nested"
    };
    for(unsigned n=0;n<3;++n) { char dir[2048];snprintf(dir,sizeof dir,"%s/%s",profile,relative[n]);mkdirs(dir); }
    stack = void_galloc(16384) + 8192; buffer = void_galloc(65536); output = void_galloc(1024);
    unsigned char payload[128] = { 'D','B','P','F', [4]=1, [8]=2, [32]=7, [36]=1, [40]=96, [44]=32, [60]=2 };
    if(stale) {
        uint32_t expected=(uint32_t)strtoul(argv[3],NULL,10);char win[1500];
        snprintf(win,sizeof win,"%s\\%s\\stale.package",roots[0],saved_stale?"SavedSims":"Downloads");
        if(!saved_stale)denied_open(win,GENERIC_READ_|GENERIC_WRITE_,OPEN_ALWAYS_,0);
        uint32_t find=find_first(strdup(win),output,0);assert(find!=WIN_INVALID_HANDLE&&MEM32(output+32)==expected);void_handle_close(find);
        uint32_t h=create_file(win,GENERIC_READ_|(saved_stale?GENERIC_WRITE_:0),OPEN_EXISTING_,0);assert(h!=WIN_INVALID_HANDLE);
        args(h,0,0,0,0,0);assert(GetFileSize_impl()==expected);
        args(h,0,0,2,0,0);assert(SetFilePointer_impl()==expected);
        args(h,0,0,0,0,0);assert(SetFilePointer_impl()==0);
        int master=open(argv[4],O_RDONLY);assert(master>=0);unsigned char reference[65536];uint32_t total=0;
        while(total<expected) {
            uint32_t n=expected-total;if(n>sizeof reference)n=sizeof reference;
            assert(read(master,reference,n)==n);
            args(h,buffer,n,output,0,0);assert(ReadFile_impl()&&MEM32(output)==n&&!memcmp(GPTR(buffer),reference,n));total+=n;
        }
        assert(total==expected);close(master);
        args(h,0,2,0,0,0);uint32_t mapping=CreateFileMappingA_impl();assert(mapping);
        uint32_t view_size=expected<65536?expected:65536;
        args(mapping,4,0,0,view_size,0);uint32_t view=MapViewOfFile_impl();assert(view);
        master=open(argv[4],O_RDONLY);assert(master>=0&&read(master,reference,view_size)==view_size&&!memcmp(GPTR(view),reference,view_size));close(master);
        args(view,0,0,0,0,0);assert(UnmapViewOfFile_impl());void_handle_close(mapping);
        if(!saved_stale) {
            char copied[1500];snprintf(copied,sizeof copied,"%s\\Downloads\\copied.package",roots[0]);
            assert(copy_file(win,copied,1));
            uint32_t copy=create_file(copied,GENERIC_READ_,OPEN_EXISTING_,0);assert(copy!=WIN_INVALID_HANDLE);
            args(copy,0,0,0,0,0);assert(GetFileSize_impl()==expected);
            master=open(argv[4],O_RDONLY);assert(master>=0);total=0;
            while(total<expected) {
                uint32_t n=expected-total;if(n>sizeof reference)n=sizeof reference;
                assert(read(master,reference,n)==n);
                args(copy,buffer,n,output,0,0);assert(ReadFile_impl()&&MEM32(output)==n&&!memcmp(GPTR(buffer),reference,n));total+=n;
            }
            close(master);void_handle_close(copy);
            puts("PASS stale CopyFile source: full copied bytes match master");
        }
        if(saved_stale) {
            char temporary[1500];snprintf(temporary,sizeof temporary,"%s\\SavedSims\\old.tmp",roots[0]);
            assert(move_file(win,temporary,0));
            args(h,0,0,0,0,0);assert(GetFileSize_impl()==expected);
            args(h,8193,0,0,0,0);assert(SetFilePointer_impl()==8193);
            master=open(argv[4],O_RDONLY);assert(master>=0&&pread(master,reference,97,8193)==97);close(master);
            args(h,buffer,97,output,0,0);assert(ReadFile_impl()&&MEM32(output)==97&&!memcmp(GPTR(buffer),reference,97));
            uint32_t replacement=create_file(win,GENERIC_READ_|GENERIC_WRITE_,CREATE_NEW_,0);assert(replacement!=WIN_INVALID_HANDLE);
            memset(GPTR(buffer),0xA5,32);args(replacement,buffer,32,output,0,0);assert(WriteFile_impl());void_handle_close(replacement);
            replacement=create_file(win,GENERIC_READ_,OPEN_EXISTING_,0);assert(replacement!=WIN_INVALID_HANDLE);
            args(replacement,0,0,0,0,0);assert(GetFileSize_impl()==32);void_handle_close(replacement);
            args(h,0,0,2,0,0);assert(SetFilePointer_impl()==expected);
            puts("PASS stale SavedSims: RW reads, retained direct inode across rename, replacement size isolated");
        }
        void_handle_close(h);
        printf("PASS stale FUSE: enumeration, GetFileSize, SEEK_END, full %u-byte ReadFile and readonly mapping match master\n",expected);return 0;
    }
    if (argc > 1 && !strcmp(argv[1], "bench")) {
        char win[1500];
        for (int i = 0; i < 1000; ++i) {
            snprintf(win,sizeof win,"%s\\Downloads\\bench%04d.package",roots[0],i);
            char *host=to_host(win,NULL,NULL);char *s=strrchr(host,'/');*s=0;mkdirs(host);*s='/';
            int fd=open(host,O_CREAT|O_EXCL|O_WRONLY,0600);assert(fd>=0&&write(fd,payload,sizeof payload)==sizeof payload);close(fd);dircache_created(host,0);free(host);
        }
        uint64_t start=void_stat_now();
        snprintf(win,sizeof win,"%s\\Downloads\\*.package",roots[0]);
        uint32_t find=find_first(strdup(win),output,0); assert(find!=WIN_INVALID_HANDLE);
        unsigned count=1;args(find,output,0,0,0,0);while(FindNextFileA_impl())++count;void_handle_close(find);assert(count==1000);
        for (int i=0;i<1000;++i) {
            snprintf(win,sizeof win,"%s\\Downloads\\bench%04d.package",roots[0],i);
            uint32_t h=create_file(win,GENERIC_READ_,OPEN_EXISTING_,0);assert(h!=WIN_INVALID_HANDLE);
            args(h,buffer,128,output,0,0);assert(ReadFile_impl()&&MEM32(output)==128&&!memcmp(GPTR(buffer),payload,128));void_handle_close(h);
        }
        printf("BENCH 1000 packages enumeration+header/resource reads %.3f ms\n",(void_stat_now()-start)/1000000.0);return 0;
    }
    for (unsigned r = 0; r < sizeof roots / sizeof *roots; ++r) {
        for (unsigned variant = 0; variant < 5; ++variant) {
            char win[1500];
            snprintf(win, sizeof win, "%s\\dOwNlOaDs\\nested\\input%u.PACKAGE", roots[r], variant);
            char *host = to_host(win, NULL, NULL); assert(host);
            char *slash = strrchr(host, '/'); *slash = 0; mkdirs(host); *slash = '/';
            size_t size = variant == 1 ? 0 : variant == 2 ? 48 : variant == 4 ? 96 : 128;
            payload[4] = variant == 3 ? 2 : 1;
            payload[36] = variant == 4 ? 0 : 1;
            payload[40] = variant == 4 ? 0 : 96;
            payload[44] = variant == 4 ? 0 : 32;
            int fd = open(host, O_CREAT | O_EXCL | O_WRONLY, 0600); assert(fd >= 0);
            assert(write(fd, payload, size) == (ssize_t)size); close(fd); dircache_created(host, 0);
            denied_open(win, GENERIC_READ_ | GENERIC_WRITE_, OPEN_ALWAYS_, 0);
            denied_open(win, GENERIC_WRITE_, OPEN_EXISTING_, 0);
            denied_open(win, GENERIC_READ_, CREATE_ALWAYS_, 0);
            denied_open(win, GENERIC_WRITE_, TRUNCATE_EXISTING_, 0);
            denied_open(win, GENERIC_READ_, OPEN_EXISTING_, FILE_FLAG_DELETE_ON_CLOSE_);
            char alias[1500];strcpy(alias,win);
            for(char *p=alias;*p;++p)if(*p>='a'&&*p<='z')*p-=32;
            denied_open(alias, GENERIC_READ_|GENERIC_WRITE_, OPEN_EXISTING_, 0);
            uint32_t h = create_file(win, GENERIC_READ_, OPEN_EXISTING_, 0); assert(h != WIN_INVALID_HANDLE);
            args(h, buffer, 256, output, 0, 0); assert(ReadFile_impl() && MEM32(output) == size && !memcmp(GPTR(buffer), payload, size));
            args(h,0,0,0,0,0);assert(SetFilePointer_impl()==0);
            args(h,buffer,96,output,0,0);assert(ReadFile_impl()&&MEM32(output)==(size<96?size:96));
            assert(!memcmp(GPTR(buffer),payload,size<96?size:96));
            if(size>=96) {
                memset(GPTR(output+64),0,20);MEM32(output+72)=32;
                args(h,buffer,32,output,output+64,0);assert(ReadFile_impl()&&MEM32(output)==32&&!memcmp(GPTR(buffer),payload+32,32));
                args(h,0,0,1,0,0);assert(SetFilePointer_impl()==96);
            }
            args(h, buffer, 96, output, 0, 0); assert(!WriteFile_impl() && void_get_last_error() == 5);
            args(h, 0, 0, 0, 0, 0); assert(!SetEndOfFile_impl() && void_get_last_error() == 5);
            args(h,0,0,output,0,0); assert(!SetFileTime_impl() && void_get_last_error() == 5);
            for (unsigned protection = 4; protection <= 0x80; protection *= 2) {
                if(protection==0x10||protection==0x20)continue;
                args(h, 0, protection, 0, 4096, 0); assert(!CreateFileMappingA_impl() && void_get_last_error() == 5);
            }
            if(size) {
                args(h, 0, 2, 0, 0, 0); uint32_t m=CreateFileMappingA_impl(); assert(m);
                args(m, 2, 0, 0, 0, 0); assert(!MapViewOfFile_impl()&&void_get_last_error()==5);void_handle_close(m);
            }
            void_handle_close(h);
            char source[1500]; snprintf(source,sizeof source,"%s\\outside.package",roots[r]);
            uint32_t src=create_file(source,GENERIC_READ_|GENERIC_WRITE_,CREATE_ALWAYS_,0);assert(src!=WIN_INVALID_HANDLE);
            args(src,buffer,128,output,0,0);assert(WriteFile_impl());void_handle_close(src);
            assert(!copy_file(source,win,0)&&void_get_last_error()==5);
            assert(!move_file_ex(source,win,1)&&void_get_last_error()==5);
            for (int wide=0;wide<2;++wide) {
                uint32_t src_path=wide?wstr(source):astr(source), dst_path=wide?wstr(win):astr(win);
                args(src_path,dst_path,0,0,0,0);
                assert(!(wide?CopyFileW_impl():CopyFileA_impl())&&void_get_last_error()==5);
                args(src_path,dst_path,1,0,0,0);
                assert(!(wide?MoveFileExW_impl():MoveFileExA_impl())&&void_get_last_error()==5);
                args(wide?wstr(win):astr(win),wide?wstr(source):astr(source),0,0,0,0);
                assert(!(wide?ReplaceFileW_impl():ReplaceFileA_impl())&&void_get_last_error()==5);
            }
            assert(!delete_file(win)&&void_get_last_error()==5);
            assert(!move_file(win,source,1)&&void_get_last_error()==5);
            unchanged(host,payload,size);free(host);
        }
        /* Invalid imports stay readable by explicit name but are excluded
         * from wildcard mod scans, avoiding the guest's recovery scanner. */
        char scan[1500];snprintf(scan,sizeof scan,"%s\\Downloads\\nested\\*.package",roots[r]);
        uint32_t scan_handle=find_first(strdup(scan),output,0);assert(scan_handle!=WIN_INVALID_HANDLE);
        assert(MEM32(output+32)==128);args(scan_handle,output,0,0,0,0);assert(!FindNextFileA_impl());void_handle_close(scan_handle);
        /* A directory whose name ends in .package must remain traversable. */
        snprintf(scan,sizeof scan,"%s\\Downloads\\container.package",roots[r]);
        char *container=to_host(scan,NULL,NULL);mkdirs(container);dircache_created(container,1);free(container);
        snprintf(scan,sizeof scan,"%s\\Downloads\\container.*",roots[r]);
        scan_handle=find_first(strdup(scan),output,0);assert(scan_handle!=WIN_INVALID_HANDLE);
        assert(MEM32(output)&0x10u);void_handle_close(scan_handle);
        char fresh[1500];snprintf(fresh,sizeof fresh,"%s\\Downloads\\new.package",roots[r]);
        char *host=to_host(fresh,NULL,NULL);char *s=strrchr(host,'/');*s=0;mkdirs(host);*s='/';
        uint32_t h=create_file(fresh,GENERIC_READ_|GENERIC_WRITE_,CREATE_NEW_,0);assert(h!=WIN_INVALID_HANDLE);
        args(h,buffer,128,output,0,0);assert(WriteFile_impl());void_handle_close(h);
        char copied[1500];snprintf(copied,sizeof copied,"%s\\Downloads\\copy-created.package",roots[r]);
        assert(copy_file(fresh,copied,1));char *copy_host=to_host(copied,NULL,NULL);unchanged(copy_host,GPTR(buffer),128);free(copy_host);
        h=create_file(copied,GENERIC_READ_|GENERIC_WRITE_,OPEN_EXISTING_,0);assert(h!=WIN_INVALID_HANDLE);void_handle_close(h);
        char pending[1500],published[1500];
        snprintf(pending,sizeof pending,"%s\\Downloads\\pending.tmp",roots[r]);
        snprintf(published,sizeof published,"%s\\Downloads\\published.package",roots[r]);
        h=create_file(pending,GENERIC_READ_|GENERIC_WRITE_,CREATE_NEW_,0);assert(h!=WIN_INVALID_HANDLE);
        args(h,buffer,32,output,0,0);assert(WriteFile_impl());void_handle_close(h);
        assert(move_file(pending,published,0));
        h=create_file(published,GENERIC_READ_|GENERIC_WRITE_,OPEN_EXISTING_,0);assert(h!=WIN_INVALID_HANDLE);void_handle_close(h);
        /* Exporters also publish a GetTempFileName-created file from Temp. */
        assert(temp_file_name(temp_dir,"mod",0,pending,sizeof pending));
        h=create_file(pending,GENERIC_READ_|GENERIC_WRITE_,OPEN_EXISTING_,0);assert(h!=WIN_INVALID_HANDLE);
        args(h,buffer,32,output,0,0);assert(WriteFile_impl());void_handle_close(h);
        snprintf(published,sizeof published,"%s\\Downloads\\exported.package",roots[r]);
        assert(move_file(pending,published,0));
        h=create_file(published,GENERIC_READ_|GENERIC_WRITE_,OPEN_EXISTING_,0);assert(h!=WIN_INVALID_HANDLE);void_handle_close(h);
        h=create_file(fresh,GENERIC_READ_|GENERIC_WRITE_,OPEN_EXISTING_,0);assert(h!=WIN_INVALID_HANDLE);
        args(h,0,0,0,0,0);assert(SetEndOfFile_impl());void_handle_close(h);free(host);
        char moved[1500];snprintf(moved,sizeof moved,"%s\\Downloads\\moved.package",roots[r]);
        assert(move_file_ex(fresh,moved,0));
        h=create_file(moved,GENERIC_READ_|GENERIC_WRITE_,OPEN_EXISTING_,0);assert(h!=WIN_INVALID_HANDLE);
        args(h,buffer,128,output,0,0);assert(WriteFile_impl());void_handle_close(h);
        /* An importer replaces the name after open, while stale metadata refreshes. */
        snprintf(fresh,sizeof fresh,"%s\\Downloads\\refresh-race.package",roots[r]);
        host=to_host(fresh,NULL,NULL);snprintf(race_path,sizeof race_path,"%s",host);
        snprintf(race_replacement,sizeof race_replacement,"%s.import",host);
        int old=open(host,O_CREAT|O_EXCL|O_RDWR,0600);assert(old>=0);
        assert(write(old,payload,sizeof payload)==sizeof payload);
        struct stat original;assert(!fstat(old,&original));stale_dev=original.st_dev;stale_ino=original.st_ino;
        int imported=open(race_replacement,O_CREAT|O_EXCL|O_WRONLY,0600);assert(imported>=0);
        assert(write(imported,payload,sizeof payload)==sizeof payload);
        assert(write(imported,payload,sizeof payload)==sizeof payload);close(imported);
        dircache_created(host,0);
        h=file_handle(old,strdup(host),0);assert(h!=WIN_INVALID_HANDLE);
        stale_reads=replace_on_probe=1;
        package_prepare(host,old,NULL,&file_get(h)->direct_size);
        assert(!replace_on_probe&&file_get(h)->direct_size==sizeof payload);
        args(h,0,0,0,0,0);assert(GetFileSize_impl()==sizeof payload);
        args(h,0,0,2,0,0);assert(SetFilePointer_impl()==sizeof payload);stale_reads=0;
        package_path *record=package_record(host,0);assert(record&&!record->checked&&record->direct_size<0&&record->probe_fd<0);
        struct stat cached;assert(!dircache_stat(host,&cached)&&cached.st_size==2*sizeof payload);
        uint32_t replacement=create_file(fresh,GENERIC_READ_,OPEN_EXISTING_,0);assert(replacement!=WIN_INVALID_HANDLE);
        args(replacement,0,0,0,0,0);assert(GetFileSize_impl()==2*sizeof payload);
        void_handle_close(replacement);void_handle_close(h);free(host);
        /* Path-only refresh must not retain an old probe or refresh a different inode. */
        for (int after_measure=0;after_measure<2;++after_measure) {
            snprintf(fresh,sizeof fresh,"%s\\Downloads\\probe-race%d.package",roots[r],after_measure);
            host=to_host(fresh,NULL,NULL);snprintf(race_path,sizeof race_path,"%s",host);
            snprintf(race_replacement,sizeof race_replacement,"%s.import",host);
            old=open(host,O_CREAT|O_EXCL|O_RDWR,0600);assert(old>=0&&write(old,payload,sizeof payload)==sizeof payload);
            assert(!fstat(old,&original));stale_dev=original.st_dev;stale_ino=original.st_ino;close(old);
            imported=open(race_replacement,O_CREAT|O_EXCL|O_WRONLY,0600);assert(imported>=0);
            assert(write(imported,payload,sizeof payload)==sizeof payload);close(imported);
            stale_reads=1;replace_on_probe=!after_measure;replace_on_direct_stat=after_measure?2:0;off_t direct_size;
            assert(!package_prepare(host,-1,&original,&direct_size));
            assert(!replace_on_probe&&!replace_on_direct_stat&&direct_size<0);stale_reads=0;
            record=package_record(host,0);assert(record&&!record->checked&&record->direct_size<0&&record->probe_fd<0);free(host);
        }
        /* Replace after the initial authorization, before the final unlink check. */
        for (int on_close=0;on_close<2;++on_close) {
            snprintf(fresh,sizeof fresh,"%s\\Downloads\\delete-race%d.package",roots[r],on_close);
            host=to_host(fresh,NULL,NULL);
            h=create_file(fresh,GENERIC_READ_|GENERIC_WRITE_,CREATE_NEW_,on_close?FILE_FLAG_DELETE_ON_CLOSE_:0);
            assert(h!=WIN_INVALID_HANDLE);
            snprintf(race_path,sizeof race_path,"%s",host);snprintf(race_replacement,sizeof race_replacement,"%s.import",host);
            imported=open(race_replacement,O_CREAT|O_EXCL|O_WRONLY,0600);assert(imported>=0);
            assert(write(imported,payload,sizeof payload)==sizeof payload);close(imported);
            replace_on_stat=1;
            if(on_close) void_handle_close(h);
            else { assert(!delete_file(fresh));void_handle_close(h); }
            assert(!replace_on_stat&&void_get_last_error()==ERROR_ACCESS_DENIED_);
            unchanged(host,payload,sizeof payload);free(host);
        }
        /* A cached miss followed by an external create must still be guarded. */
        snprintf(fresh,sizeof fresh,"%s\\Downloads\\late.package",roots[r]);
        host=to_host(fresh,NULL,NULL);int fd=open(host,O_CREAT|O_EXCL|O_WRONLY,0600);assert(fd>=0);
        assert(write(fd,payload,sizeof payload)==sizeof payload);close(fd);
        denied_open(fresh,GENERIC_READ_|GENERIC_WRITE_,CREATE_ALWAYS_,0);
        unchanged(host,payload,sizeof payload);free(host);
    }
    puts("PASS refresh identity races and DeleteFile/delete-on-close replacement survival (all three roots)");
    puts("PASS production Downloads guard: A/W, all three roots, nested/case variants, valid/zero/partial/DBPF2/96-byte inputs, RW/truncation/delete/copy/move/replace/mapping; guest-created and outside writes allowed; bytes unchanged");
    return 0;
}

#ifdef DOWNLOADS_GUARD_HOST
/* Single-thread guest context for the native Linux contract check. File
 * operations, path resolution, directory/block caches and strings are the
 * production implementations. Memory/handle plumbing substitutes for a PE. */
#include <sys/mman.h>
#undef void_galloc
#undef void_vm_alloc
#undef void_vm_map_file
recomp_machine_t g_m;
ptrdiff_t g_mem_base = VOID_GUEST_BASE;
int void_mem_diag_enabled, void_verbose;
/* There is no guest save service or dispatch table in this file fixture. */
uint32_t s2_save_signal_server_global(void) { return 0; }
int s2_save_signal_result(uint32_t caller,uint32_t service,uint32_t frame,uint32_t message)
{ (void)caller;(void)service;(void)frame;(void)message;abort(); }
void_fn void_dispatch_find(uint32_t va) { (void)va;abort(); }
void void_dispatch_add(uint32_t va,void_fn fn) { (void)va;(void)fn;abort(); }
void void_regs_save(void_regs *r) { (void)r;abort(); }
void void_regs_load(const void_regs *r) { (void)r;abort(); }
static uint32_t host_heap = 0x800000, host_error;
static void_object *host_handles[4096];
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
#endif
