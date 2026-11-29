/* The game's two-stage DBPF compaction keeps handles open across renames. */
#include "../android/host/files.c"
#include <assert.h>

static uint32_t stack, buffer, output, image;
uint32_t __wrap_void_module_exe_base(void) { return image; }
static void args(uint32_t h, uint32_t a, uint32_t b, uint32_t c, uint32_t d)
{
    g_esp = stack; ARG(0) = h; ARG(1) = a; ARG(2) = b; ARG(3) = c; ARG(4) = d;
}
static void expect(uint32_t h, char value)
{
    args(h, 0, 0, 0, 0);
    assert(SetFilePointer_impl() == 0);
    args(h, buffer, 32, output, 0);
    assert(ReadFile_impl() && MEM32(output) == 32);
    for (unsigned i = 0; i < 32; ++i) assert(MEM8(buffer + i) == (uint8_t)value);
}
static void put(uint32_t h, char value)
{
    args(h, 0, 0, 0, 0);
    assert(SetFilePointer_impl() == 0);
    memset(GPTR(buffer), value, 32);
    args(h, buffer, 32, output, 0);
    assert(WriteFile_impl() && MEM32(output) == 32);
}
int main(void)
{
    setbuf(stdout, NULL);
    char root[] = "/data/local/tmp/sims2/rename-game-XXXXXX";
    assert(mkdtemp(root));
    char game[1024], profile[1024];
    snprintf(game, sizeof game, "%s/game", root);
    snprintf(profile, sizeof profile, "%s/profile", root);
    assert(void_guest_reserve());
    image = void_vm_alloc(0x400000, 0x2000, 0x3000u, 4u); assert(image == 0x400000);
    MEM32(image + 0x3C) = 0x80; MEM32(image + 0x80 + 0x28) = 0x1000; MEM32(image + 0x80 + 0x50) = 0x2000;
    void_threads_init(); void_dispatch_init(); void_machine_enter();
    assert(void_files_init(game, profile));
    stack = void_galloc(16384) + 8192; buffer = void_galloc(65536); output = void_galloc(32);
    const char *name = "C:\\Users\\Player\\Documents\\N002.package";
    const char *old = "C:\\Users\\Player\\Documents\\TempDBSegmentPackedFile_old.tmp";
    const char *compact = "C:\\Users\\Player\\Documents\\TempDBSegmentPackedFile_new.tmp";
    /* A header/resource writer and a retained index writer must agree on EOF. */
    uint32_t dbpf[38] = { [0] = 0x46504244u, [1] = 1, [2] = 1, [8] = 7,
        [9] = 1, [10] = 128, [11] = 24, [15] = 2, [32] = 0x54534554u,
        [33] = 1, [34] = 1, [36] = 96, [37] = 32 };
    memset((char *)dbpf + 96, 'V', 32);
    const char *dbpf_name = "C:\\Users\\Player\\Documents\\visibility.package";
    uint32_t data_writer = create_file(dbpf_name, GENERIC_READ_ | GENERIC_WRITE_, CREATE_ALWAYS_, 0);
    uint32_t index_writer = create_file(dbpf_name, GENERIC_READ_ | GENERIC_WRITE_, OPEN_EXISTING_, 0);
    assert(data_writer != WIN_INVALID_HANDLE && index_writer != WIN_INVALID_HANDLE);
    printf("DBPF fixture: %s\n", file_get(data_writer)->host_path);
    memcpy(GPTR(buffer), dbpf, sizeof dbpf);
    args(data_writer, buffer, 128, output, 0);
    assert(WriteFile_impl() && MEM32(output) == 128);
    args(index_writer, 0, 0, 2, 0);
    printf("DBPF index append position: %u (expected 128)\n", SetFilePointer_impl());
    args(index_writer, buffer + 128, 24, output, 0);
    assert(WriteFile_impl() && MEM32(output) == 24);
    void_handle_close(data_writer); void_handle_close(index_writer);
    uint32_t verify = create_file(dbpf_name, GENERIC_READ_, OPEN_EXISTING_, 0);
    assert(verify != WIN_INVALID_HANDLE);
    args(verify, buffer, sizeof dbpf, output, 0);
    assert(ReadFile_impl());
    printf("DBPF saved bytes: %u (expected %zu), magic: %08X\n", MEM32(output), sizeof dbpf, MEM32(buffer));
    assert(MEM32(output) == sizeof dbpf && !memcmp(GPTR(buffer), dbpf, sizeof dbpf));
    void_handle_close(verify);
    const char *visibility[] = { name, compact };
    for (unsigned i = 0; i < sizeof visibility / sizeof *visibility; ++i) {
        uint32_t writer = create_file(visibility[i], GENERIC_READ_ | GENERIC_WRITE_, CREATE_ALWAYS_, 0);
        uint32_t observer = create_file(visibility[i], GENERIC_READ_ | GENERIC_WRITE_, OPEN_EXISTING_, 0);
        assert(writer != WIN_INVALID_HANDLE && observer != WIN_INVALID_HANDLE);
        put(writer, 'V');
        args(observer, 0, 0, 0, 0);
        uint32_t size = GetFileSize_impl();
        printf("DBPF small-write visibility %u: %u bytes (expected 32)\n", i, size);
        assert(size == 32);
        args(observer, 0, 0, 2, 0);
        assert(SetFilePointer_impl() == 32);
        MEM8(buffer) = '!';
        args(observer, buffer, 1, output, 0);
        assert(WriteFile_impl() && MEM32(output) == 1);
        expect(writer, 'V');
        args(writer, 0, 0, 0, 0);
        assert(GetFileSize_impl() == 33);
        void_handle_close(observer); void_handle_close(writer);
    }
    uint32_t a = create_file(name, GENERIC_READ_ | GENERIC_WRITE_, CREATE_ALWAYS_, 0);
    assert(a != WIN_INVALID_HANDLE); put(a, 'A'); expect(a, 'A');
    uint32_t lazy = create_file(name, GENERIC_READ_, OPEN_EXISTING_, 0);
    assert(lazy != WIN_INVALID_HANDLE && file_get(lazy)->lazy == files_lazy_open());
    uint32_t b = create_file(compact, GENERIC_READ_ | GENERIC_WRITE_, CREATE_ALWAYS_, 0);
    assert(b != WIN_INVALID_HANDLE); put(b, 'B');
    assert(move_file_ex(name, old, 2));
    assert(move_file_ex(compact, name, 2));
    uint32_t reader = create_file(name, GENERIC_READ_, OPEN_EXISTING_, 0);
    assert(reader != WIN_INVALID_HANDLE);
    expect(reader, 'B');
    expect(a, 'A');
    expect(lazy, 'A');
    put(b, 'C');
    expect(reader, 'C');
    expect(a, 'A');
    assert(!file_get(a)->path_key && !file_get(b)->path_key && !file_get(reader)->path_key);
    char installed_package[1100];
    snprintf(installed_package, sizeof installed_package, "%s/Objects.package", game);
    assert(file_path_key(installed_package) == void_readcache_key(installed_package));
    uint64_t key = file_get(b)->path_key;
    assert(!move_file(name, old, 0));
    assert(file_get(b)->path_key == key);
    expect(b, 'C'); expect(reader, 'C'); expect(a, 'A');
    assert(!move_file_ex(compact, name, 1));
    expect(reader, 'C');
    uint32_t late = create_file(name, GENERIC_READ_, OPEN_EXISTING_, 0);
    assert(late != WIN_INVALID_HANDLE && file_get(late)->lazy == files_lazy_open() && file_seek(file_get(late), 13, SEEK_SET) == 13);
    assert(move_file_ex(old, name, 1));
    assert(file_seek(file_get(late), 0, SEEK_CUR) == 13);
    uint32_t newest = create_file(name, GENERIC_READ_, OPEN_EXISTING_, 0);
    assert(newest != WIN_INVALID_HANDLE);
    expect(newest, 'A'); expect(a, 'A'); expect(reader, 'C'); expect(late, 'C');
    put(b, 'D'); expect(reader, 'D'); expect(newest, 'A');
    void_handle_close(late); void_handle_close(newest);
    void_handle_close(a); void_handle_close(b); void_handle_close(lazy); void_handle_close(reader);
    puts("PASS: DBPF compaction keeps old and new handles isolated; lazy handles and dirty writes follow renamed paths");
}
