"""Exercise the production heap hooks, caller capture, and ranker on a mock mspace."""
import re

import build_android
from check_mem_diag import ROOT, compile_probe, mock_heap


def check_staging():
    # Verify BB comments against each original PE, including overlapping lifts.
    import struct
    import pefile
    wrappers = {int(s, 16) for s in build_android._HEAP_WRAPPERS.split(b'|')}
    for module, binary in [('sims2', 'Sims2EP9.exe'), ('castaway', 'SimsCS.exe'), ('ijl15', 'ijl15.dll')]:
        pe = pefile.PE(str(ROOT / 'original' / binary))
        imports = {i.address for dll in pe.DIRECTORY_ENTRY_IMPORT for i in dll.imports
                   if i.name in (b'HeapAlloc', b'GlobalAlloc', b'LocalAlloc', b'CoTaskMemAlloc',
                                 b'FormatMessageA', b'FormatMessageW')}
        seen = set()
        text = next(s for s in pe.sections if s.Name.rstrip(b'\0') == b'.text')
        expected = set()
        for addr in imports:
            opcode = b'\xff\x15' + struct.pack('<I', addr)
            expected.update(pe.OPTIONAL_HEADER.ImageBase + text.VirtualAddress + m.start()
                            for m in re.finditer(re.escape(opcode), text.get_data()))
        seen_absolute = set()
        direct = 0
        for path in (ROOT / 'generated' / (module + '-x86')).glob('*.c'):
            staged = build_android.heaptrack_calls(path.read_bytes())
            for match in re.finditer(rb'HT_(IMPORT|DIRECT)\([^;]+, 0x(\w{8})u\); /\* 0x(\w{8}):', staged):
                ret, call = (int(match[i], 16) for i in (2, 3))
                data = pe.get_data(call - pe.OPTIONAL_HEADER.ImageBase, ret-call)
                if match[1] == b'IMPORT':
                    if call in (0x00E6B76C, 0x00E6B79E):
                        assert data == b'\xff\xd7' and pe.get_data(0xE6B766-pe.OPTIONAL_HEADER.ImageBase, 6) == bytes.fromhex('8b3d28511901')
                        seen.add(0x1195128)
                        continue
                    assert len(data) == 6 and data[:2] == b'\xff\x15'
                    target, = struct.unpack('<I', data[2:])
                    assert target in imports
                    seen.add(target)
                    seen_absolute.add(call)
                else:
                    assert len(data) == 5 and data[0] == 0xe8
                    assert ret + int.from_bytes(data[1:], 'little', signed=True) in wrappers
                    direct += 1
        assert seen_absolute == expected, (module, expected ^ seen_absolute)
        assert seen == imports and direct, (module, seen, imports, direct)
        print(f'PASS {module} allocation IATs {len(seen)}, verified lifted direct edges {direct}')


setup = r"""
#include <stdlib.h>
#include <stdarg.h>
#include <errno.h>
#include <time.h>
#undef void_log
#define HT_BLOCKS 36u
#define HT_BUCKETS 2u
#define HT_SITES 34u
#define RECOMP_RETADDR 0xDEAD0000u
static uint32_t g_esp, g_ebp, g_fs_base;
static const char *test_env;
static int starts, detaches, logs;
static char lines[100][220];
static void void_log(const char *fmt, ...) {
    va_list ap; va_start(ap,fmt);
    assert(logs < 100);
    vsnprintf(lines[logs++], sizeof lines[0],fmt,ap);
    va_end(ap);
}
static const char *ht_env(const char *name) {assert(!strcmp(name,"PORT_HEAP_TRACK")); return test_env;}
#define getenv ht_env
typedef int ht_thread;
#define pthread_t ht_thread
#define pthread_create(t,a,f,b) (++starts, *(t)=1, (void)(f), 0)
#define pthread_detach(t) (++detaches, (void)(t))
#define CLOCK_MONOTONIC 1
#define TIMER_ABSTIME 1
static int sleeps;
static int mock_clock(int id, struct timespec *t) {
    assert(id==CLOCK_MONOTONIC); *t=(struct timespec){7,456}; return 0;
}
static int mock_sleep(int id, int flags, const struct timespec *t, struct timespec *rem) {
    assert(id==CLOCK_MONOTONIC && flags==TIMER_ABSTIME && !rem);
    assert(t->tv_nsec==456 && t->tv_sec==(sleeps<2?307:607));
    ++sleeps;
    return sleeps==1 ? EINTR : sleeps==2 ? 0 : EINVAL;
}
#define clock_gettime mock_clock
#define clock_nanosleep mock_sleep
"""

# Exercise the exact staged call macros with the import resolver and guest
# register transfers mocked. A real guest can inspect its synthetic return.
def call_macros():
    header = (ROOT / 'android/runtime/recomp_types.h').read_text(encoding='utf-8')
    names = ('HT_DIRECT', 'HT_IMPORT', 'RECOMP_CALL_RUN', 'RECOMP_ICALL_RETURN')
    lines = header.splitlines()
    result = []
    for name in names:
        i = next(i for i, line in enumerate(lines) if line.startswith(f'#define {name}('))
        result.append(lines[i])
        while lines[i].endswith('\\'):
            i += 1
            result.append(lines[i])
    return '\n'.join(result) + '\n'



macro_probe = r"""
typedef void (*recomp_func_t)(void);
#define esp g_esp
#define PUSH32(reg,v) do {(reg)-=4; MEM32(reg)=(v);} while(0)
#define RECOMP_CALLER_VA g_cur_func
#define RECOMP_FLAGS_OUT() ((void)0)
#define RECOMP_REGS_IN() ((void)0)
#define RECOMP_REGS_OUT() ((void)0)
#define RECOMP_ICALL_RECORD(va) ((void)(va))
#define RECOMP_RESOLVE_CACHED(va,fn) ((fn)=read_import_word)
static void read_import_word(void) {
    assert(MEM32(g_esp)==(void_heaptrack_enabled?0xA084622Au:RECOMP_RETADDR));
    g_esp+=4;
}
static void mock_wrapper(void) {
    assert(MEM32(g_esp)==RECOMP_RETADDR);
    assert(ht_return(g_esp)==(void_heaptrack_enabled?0xA082464Cu:0));
    HT_IMPORT(123,0xA084622Au);
    g_esp+=4;
}
static void call_lift(void) {
    g_esp=0x1d000;
    HT_DIRECT(mock_wrapper,0xA082464Cu);
    assert(g_esp==0x1d000 && !ht_frames[0].slot);
}
"""


cases = r"""
static uint32_t a, b;
static const uint32_t sp=0x1d000, bp=0x1d100;
static void allocate_in_wrapper(void) {
    g_esp=sp; g_ebp=bp;
    a=void_heap_alloc(1,2048,0);
}
static void enter_malloc(void) {
    g_esp=bp+4;
    void_heaptrack_call(allocate_in_wrapper, 0xA082464C);
}
static void reset_table(void) {memset(ht,0,sizeof *ht); logs=0;}
static void check_site(uint32_t id, int bytes, int blocks, unsigned allocs, unsigned frees) {
    ht_site *s=&ht->sites[id];
    assert(s->bytes==bytes && s->blocks==blocks && s->allocs==allocs && s->frees==frees);
}
int main(void) {
    heaps[0].space=heaps[1].space=(void *)1;
    g_fs_base=0xffffffff;
    ht_init(); test_env="01"; ht_init(); call_lift();
    assert(!void_heaptrack_enabled && !ht);
    a=void_heap_alloc(1,20,0);
    a=void_heap_realloc(1,a,30,0,0);
    assert(a && void_heap_free(1,a));
    void_heaptrack_dump();
    assert(!starts && !detaches && !logs && !locks && !reads_for_stack);
    test_env="1"; ht_init(); ht_init();
    assert(void_heaptrack_enabled && ht && starts==1 && detaches==1);
    ht_reporter(NULL);
    assert(sleeps==3 && logs==5 && strstr(lines[4],"timer error"));
    logs=1;
    call_lift();
    g_fs_base=0x1c100;
    MEM32(g_fs_base+4)=0x1e000; MEM32(g_fs_base+8)=0x1c200;
    MEM32(sp)=0xA084622A;
    MEM32(bp)=bp+0x100; MEM32(bp+4)=MEM32(bp+0x104)=RECOMP_RETADDR;
    g_esp=bp+0x104;
    void_heaptrack_call(enter_malloc, 0xA0123456);
    assert(a && ht->site_count==1);
    assert(ht->sites[1].key.pc[0]==0xA084622A && ht->sites[1].key.pc[1]==0xA082464C &&
           ht->sites[1].key.pc[2]==0xA0123456);
    check_site(1,2048,1,1,0);
    assert(!ht_caller().pc[1]); /* shadow restored */
    MEM32(sp)=0x0040E799; MEM32(sp+16)=0x010828A3; MEM32(bp+4)=0x00555555;
    b=void_heap_alloc(2,4096,1);
    assert(ht->sites[2].key.pc[1]==0x010828A3 && ht->sites[2].key.pc[2]==0x00555555);
    MEM32(sp)=0x00D0265E; MEM32(bp+4)=0x00D02680; MEM32(bp+12)=0x00D026AB;
    assert(ht_caller().pc[2]==0x00D026AB);
    MEM32(sp)=0x0040E799; MEM32(bp+4)=0x00555555;
    g_ebp=bp|1; assert(!ht_caller().pc[2]);
    g_ebp=0x1e000; assert(!ht_caller().pc[2]);
    g_ebp=bp; MEM32(sp)=0xA084622A; MEM32(bp)=bp;
    assert(!ht_caller().pc[2]);
    MEM32(bp+4)=RECOMP_RETADDR;
    assert(!ht_caller().pc[1]);
    MEM32(sp)=RECOMP_RETADDR;
    assert(!ht_caller().pc[0]);
    void_heaptrack_dump();
    assert(strstr(lines[3],"site=0040E799/010828A3/00555555 live=4.000KB"));
    logs=0;
    fail_alloc=1;
    assert(!void_heap_realloc(1,a,8192,0,0) && !void_heap_realloc(1,a,8192,0,1));
    assert(!void_heap_alloc(1,64,0));
    fail_alloc=0;
    uint32_t moved=void_heap_realloc(1,a,6144,0,0);
    assert(moved && moved!=a && !*ht_link(a));
    assert(void_heap_realloc(1,moved,5120,0,1)==moved);
    assert(void_heap_realloc(2,b,2048,0,1)==b);
    check_site(1,5120,1,1,0);
    assert(!void_heap_free(2,moved)); logs=0;
    void_heaptrack_dump();
    assert(strstr(lines[2],"live=5.000KB blocks=1 d_live=3.000KB d_blocks=0 allocs=1 frees=0"));
    assert(strstr(lines[5],"site=A084622A/") && strstr(lines[6],"d_live=-2.000KB"));
    assert(void_heap_free(1,moved)); assert(void_heap_destroy(2));
    check_site(1,0,0,1,1); check_site(2,0,0,1,1);
    logs=0; void_heaptrack_dump();
    assert(strstr(lines[5],"d_live=-2.000KB d_blocks=-1"));
    reset_table();
    uint32_t blocks[HT_BLOCKS+1];
    MEM32(sp)=0xA0100001;
    for (unsigned i=0;i<=HT_BLOCKS;++i) blocks[i]=void_heap_alloc(1,0,0);
    check_site(1,0,36,36,0); assert(ht->block_drops==1);
    assert(void_heap_free(1,blocks[HT_BLOCKS])); /* dropped allocation */
    moved=void_heap_realloc(1,blocks[0],8,0,0);
    assert(moved && !*ht_link(blocks[0]) && *ht_link(moved));
    blocks[0]=moved; check_site(1,8,36,36,0);
    for (unsigned i=0;i<HT_BLOCKS;++i) assert(void_heap_free(1,blocks[i]));
    a=void_heap_alloc(1,0,0); assert(a && void_heap_free(1,a));
    check_site(1,0,0,37,37);
    reset_table();
    for (unsigned i=0;i<=HT_SITES;++i) {
        MEM32(sp)=0xA0100000+i;
        blocks[i]=void_heap_alloc(1,i+1,0);
    }
    assert(ht->site_count==HT_SITES && ht->site_drops==1);
    void_heaptrack_dump();
    assert(logs==63 && strstr(lines[0],"site_drops=1"));
    for (unsigned i=0;i<30;++i) {
        char expected[32]; snprintf(expected,sizeof expected,"site=%08X",0xA0100021-i);
        assert(strstr(lines[2+i],expected) && strstr(lines[33+i],expected));
    }
    logs=0;
    assert(void_heap_realloc(1,blocks[0],10,0,1)==blocks[0]);
    void_heaptrack_dump();
    assert(strstr(lines[2],"site=A0100021") && strstr(lines[33],"site=A0100000"));
    puts("PASS heaptrack two editions, three frames, shadow restoration, malformed stacks, off mode, realloc, destruction, drops, reuse, top 30 and signed deltas");
}
"""


def main():
    tracker = (ROOT / 'android/host/heaptrack.inc').read_text(encoding='utf-8')
    source = mock_heap(setup + tracker).split('static void expect(')[0] + call_macros() + macro_probe + cases
    compile_probe('heaptrack', source)
    check_staging()


if __name__ == '__main__':
    main()
