"""Check the actual VM on simulated 4/16 KiB hosts; build a real Android probe.

The probe is built only. Running it on a device belongs to the caller.
"""
import argparse
import ctypes
import json
from pathlib import Path
import subprocess
import sys

import build_android as B

OUT = B.ROOT / 'build/test/vm-host-pages'
SOURCE = (B.ROOT / 'android/host/memory.c').read_text()
VM = SOURCE[SOURCE.index('#define PAGES'):SOURCE.index('/* ---------------------------------------------------------------- heaps */')]
COMMON = r'''
#define VOID_GUEST_BASE 0x100000000ull
#define VOID_GUEST_SPAN 0x100000000ull
#define GUEST_PAGE 4096u
#define GUEST_GRANULARITY 65536u
#define GUEST_THUNK_BASE 0x7FF00000u
#define GUEST_THUNK_LIMIT 0x7FFD0000u
#define GUEST_USER_TOP 0xFFFE0000u
#define ERROR_INVALID_PARAMETER_ 87
#define ERROR_INVALID_ADDRESS_ 487
#define ERROR_NOT_ENOUGH_MEMORY_ 8
#define ERROR_ACCESS_DENIED_ 5
// VM-only fixtures do not initialize heap tracking (host and Android probe).
static void ht_init(void) {}
static uint32_t error;
static void void_set_last_error(uint32_t e) { error=e; }
#define MEM32(a) (*(uint32_t *)GPTR(a))
#define MEM8(a) (*(uint8_t *)GPTR(a))
#define REQUIRE(c) do { if(!(c)) return __LINE__; } while(0)
'''
FIXTURE = r'''
typedef unsigned char uint8_t;
typedef unsigned short uint16_t;
typedef unsigned int uint32_t;
typedef unsigned long long uint64_t,uintptr_t,size_t;
typedef long long off_t;
#define UINT8_MAX 255
#define NULL ((void *)0)
typedef uint32_t pthread_mutex_t;
#define PTHREAD_MUTEX_INITIALIZER 0
#define PROT_NONE 0
#define PROT_READ 1
#define PROT_WRITE 2
#define MAP_PRIVATE 2
#define MAP_SHARED 1
#define MAP_ANONYMOUS 32
#define MAP_NORESERVE 16384
#define MAP_FIXED 16
#define MAP_FAILED ((void *)-1)
#define MADV_DONTNEED 4
#define _SC_PAGESIZE 2
static int errno;
static uint32_t fixture_page=4096, fail_protect, fail_advise, fail_map, protect_calls, advise_calls, invalid_calls;
static uint32_t map_calls, unmap_calls, oracle_error;
static uint64_t data_zero_bytes;
static uint8_t bytes[0x40000], file_bytes[0x40000];
static uint32_t physical_prot[0x40000/4096];
#define GPTR(a) (bytes+(uint32_t)(a))
static long sysconf(int n) { return fixture_page; }
static void void_log(const char *s,...) { }
static const char *strerror(int e) { return "fixture"; }
static void pthread_mutex_lock(uint32_t *p) { }
static void pthread_mutex_unlock(uint32_t *p) { }
static void *memset(void *p,int c,size_t n) {
    if(!c && (uintptr_t)p>=(uintptr_t)bytes && (uintptr_t)p+n<=(uintptr_t)bytes+sizeof bytes)data_zero_bytes+=n;
    uint8_t *b=p;while(n--)*b++=(uint8_t)c;return p;
}
static int memcmp(const void *p,const void *q,size_t n) { const uint8_t *a=p,*b=q;while(n--){if(*a!=*b)return *a-*b;++a;++b;}return 0; }
static int mprotect(void *p,size_t n,int prot) {
    ++protect_calls;
    uint64_t at=(uintptr_t)p-(uintptr_t)bytes;
    if((at&(fixture_page-1)) || at+n>sizeof bytes) { ++invalid_calls;errno=22;return -1; }
    if(fail_protect && !--fail_protect) { errno=12;return -1; }
    for(uint32_t q=(uint32_t)at/fixture_page;q<(at+n+fixture_page-1)/fixture_page;++q)physical_prot[q]=prot;
    return 0;
}
static int madvise(void *p,size_t n,int advice) {
    ++advise_calls;uint64_t at=(uintptr_t)p-(uintptr_t)bytes;
    if((at&(fixture_page-1)) || (n&(fixture_page-1)) || at+n>sizeof bytes) { ++invalid_calls;return -1; }
    if(fail_advise && !--fail_advise) { errno=12;return -1; }
    memset(p,0,n);return 0;
}
static void *mmap(void *p,size_t n,int prot,int flags,int fd,off_t off) {
    ++map_calls;
    if(n==0x100000000ull)return p;
    if(fd>=0 && fail_map && !--fail_map) { errno=12;return MAP_FAILED; }
    uint64_t at=(uintptr_t)p-(uintptr_t)bytes,rounded=(n+fixture_page-1)&~(uint64_t)(fixture_page-1);
    if((at&(fixture_page-1)) || (off&(fixture_page-1)) || at+rounded>sizeof bytes) { ++invalid_calls;return MAP_FAILED; }
    memset(p,0,rounded);
    if(fd==7)for(size_t i=0;i<n;++i)((uint8_t *)p)[i]=file_bytes[off+i];
    for(uint32_t q=(uint32_t)at/fixture_page;q<(at+rounded)/fixture_page;++q)physical_prot[q]=prot;
    return p;
}
static int munmap(void *p,size_t n) { ++unmap_calls;return 0; }
'''
CASES = r'''
static uint32_t scenarios(void) {
    uint32_t old=0;
    REQUIRE(void_guest_reserve());
    REQUIRE(void_vm_alloc(0x10000,0x10000,0x2000,4)==0x10000);
    REQUIRE(void_vm_alloc(0x11000,4096,0x1000,4)==0x11000);
    REQUIRE(MEM8(0x11000)==0);MEM8(0x11000)=0x77;
    REQUIRE(void_vm_alloc(0x12000,4096,0x1000,2)==0x12000);
#ifdef VM_FIXTURE
    REQUIRE(data_zero_bytes==0);
#endif
    REQUIRE(MEM8(0x12000)==0 && MEM8(0x11000)==0x77);
    REQUIRE(void_vm_readable(0x11000,4096) && void_vm_writable(0x11000,4096));
    REQUIRE(void_vm_readable(0x12000,4096) && !void_vm_writable(0x12000,4096));
    REQUIRE(!void_vm_readable(0x10000,4096));
    REQUIRE(void_vm_protect(0x12000,4096,4,&old) && old==2);MEM8(0x12000)=0x88;
    REQUIRE(void_vm_protect(0x12000,4096,2,&old) && old==4);
    REQUIRE(void_vm_protect(0x11000,4096,2,&old) && old==4);
    REQUIRE(void_vm_protect(0x11000,4096,0x104,&old) && old==2);
    REQUIRE(!void_vm_readable(0x11000,1) && MEM8(0x12000)==0x88);
    REQUIRE(void_vm_protect(0x11000,4096,4,&old) && old==0x104);
    REQUIRE(MEM8(0x11000)==0x77);
    REQUIRE(void_vm_free(0x11000,4096,0x4000));
    REQUIRE(!void_vm_readable(0x11000,1) && MEM8(0x12000)==0x88);
    REQUIRE(void_vm_alloc(0x11000,4096,0x1000,4)==0x11000);
#ifdef VM_FIXTURE
    REQUIRE(data_zero_bytes==4096);
#endif
    REQUIRE(MEM8(0x11000)==0 && MEM8(0x12000)==0x88);
    REQUIRE(void_vm_protect(0x12000,4096,0x104,&old));
    REQUIRE(void_vm_free(0x11000,4096,0x4000));
    REQUIRE(void_vm_alloc(0x11000,4096,0x1000,4)==0x11000);
    REQUIRE(void_vm_protect(0x12000,4096,2,&old));
    REQUIRE(MEM8(0x12000)==0x88);
    REQUIRE(void_vm_query(0x11000,0x11010)==28);
    REQUIRE(MEM32(0x11010)==0x11000 && MEM32(0x11020)==0x1000 && MEM32(0x11024)==4);
    REQUIRE(void_vm_free(0x10000,0,0x8000));
    REQUIRE(void_vm_alloc(0x10000,0x4000,0x3000,4)==0x10000);
    REQUIRE(void_vm_free(0x10000,0x4000,0x4000));
    REQUIRE(void_vm_alloc(0x11000,4096,0x1000,2)==0x11000 && MEM8(0x11000)==0);
    REQUIRE(void_vm_free(0x10000,0,0x8000));
    return 0;
}
'''
EXTRA = r'''
static uint32_t mapped_scenarios(void) {
    /* Same calls as the Windows oracle, plus data, metadata and host-call invariants. */
    uint32_t old;
    memset(file_bytes,0x71,sizeof file_bytes);
    for(int access=0;access<3;++access) {
        int writable=access!=2, shared=access!=1;
        uint32_t view=void_vm_map_file(7,0,0x18000,writable,shared);
        REQUIRE(view==0x10000 && MEM8(view)==0x71 && MEM8(view+0x10000)==0x71);
        REQUIRE(alloc_file_backed[view>>16]);
        REQUIRE(void_vm_protect(view+4096,4096,0x104,&old));
        uint64_t generation=void_vm_generation();
        uint32_t maps=map_calls, unmaps=unmap_calls, protects=protect_calls, advises=advise_calls;
        for(int op=0;op<6;++op) {
            uint32_t at=view+(op==1?4096:op==4?0x10000:0);
            uint32_t size=op==2 || op==3 ? 0 : op==5 ? 0x18000 : 4096;
            error=0;
            REQUIRE(!void_vm_free(at,size,op==3?0x8000:0x4000));
            REQUIRE(error==oracle_error);
            REQUIRE(void_vm_generation()==generation);
            REQUIRE(maps==map_calls && unmaps==unmap_calls && protects==protect_calls && advises==advise_calls);
            REQUIRE(MEM8(view)==0x71 && MEM8(view+0x10000)==0x71 && file_bytes[0]==0x71);
            for(uint32_t p=view>>12;p<(view+0x18000)>>12;++p)REQUIRE(page_state[p]==ST_COMMIT);
            REQUIRE(page_protect[(view>>12)+1]==0x104);
        }
        REQUIRE(!void_vm_readable(view+4096,1));
        REQUIRE(void_vm_unmap_file(view));
        REQUIRE(!alloc_file_backed[view>>16] && !void_vm_readable(view,1));
    }
    /* Reject the whole request before touching its anonymous prefix or mapped tail. */
    REQUIRE(void_vm_alloc(0x10000,0x10000,0x3000,4)==0x10000);
    MEM8(0x10000)=0x42;
    REQUIRE(void_vm_map_file(7,0,0x18000,1,1)==0x20000);
    uint64_t generation=void_vm_generation();
    REQUIRE(!void_vm_free(0x10000,0x11000,0x4000) && error==oracle_error);
    REQUIRE(void_vm_generation()==generation && MEM8(0x10000)==0x42 && MEM8(0x20000)==0x71);
    REQUIRE(page_state[0x10]==ST_COMMIT && page_state[0x20]==ST_COMMIT);
    REQUIRE(void_vm_free(0x10000,0,0x8000));
    REQUIRE(void_vm_unmap_file(0x20000));
    fail_map=1;
    REQUIRE(!void_vm_map_file(7,0,0x18000,1,1));
    REQUIRE(!alloc_file_backed[1] && page_state[0x10]==ST_FREE && !granule_used[1]);
    REQUIRE(void_vm_map_file(7,0,0x18000,1,0)==0x10000);
    REQUIRE(void_vm_unmap_file(0x10000));
    /* Materialized ZIP/direct-read views use anonymous VM and keep their cleanup route. */
    REQUIRE(void_vm_alloc(0x10000,4096,0x3000,4)==0x10000);
    REQUIRE(void_vm_unmap_file(0x10000));
    return 0;
}
__declspec(dllexport) uint32_t check(uint32_t page,uint32_t expected_error) {
    fixture_page=page;oracle_error=expected_error;
    fail_protect=protect_calls=advise_calls=invalid_calls=map_calls=unmap_calls=fail_map=0;
    memset(bytes,0,sizeof bytes);memset(physical_prot,0,sizeof physical_prot);
    memset(page_state,0,sizeof page_state);memset(page_protect,0,sizeof page_protect);
    memset(page_alloc,0,sizeof page_alloc);memset(alloc_protect,0,sizeof alloc_protect);
    memset(granule_used,0,sizeof granule_used);memset(alloc_file_backed,0,sizeof alloc_file_backed);
    data_zero_bytes=0;fail_advise=0;
    uint32_t result=scenarios();if(result)return result;
    REQUIRE(!invalid_calls);
    result=mapped_scenarios();if(result)return result;
    REQUIRE(void_vm_alloc(0x20000,0x10000,0x2000,4)==0x20000);
    fail_protect=1;
    REQUIRE(!void_vm_alloc(0x21000,4096,0x1000,4));
    REQUIRE(page_state[0x21]==ST_RESERVE && !void_vm_readable(0x21000,1));
    REQUIRE(physical_prot[0x21000/page]==0);
    REQUIRE(void_vm_alloc(0x20000,0x10000,0x1000,4)==0x20000);
    if(page==16384) {
        uint32_t old;
        fail_protect=2;
        REQUIRE(!void_vm_protect(0x20000,0x7000,2,&old));
        for(uint32_t p=0x20;p<0x30;++p) REQUIRE(page_protect[p]==4);
        for(uint32_t p=0x20000/page;p<0x30000/page;++p) REQUIRE(physical_prot[p]==3);
        MEM8(0x21000)=0xAB;fail_advise=1;
        REQUIRE(void_vm_free(0x20000,0x4000,0x4000));
        REQUIRE(page_protect[0x21]==RESERVED_DIRTY);
        /* A failed final read-only protect leaves the zeroed page reserved
         * and restores the old physical permission for its whole group. */
        fail_protect=2;
        REQUIRE(!void_vm_alloc(0x21000,4096,0x1000,2));
        REQUIRE(page_state[0x21]==ST_RESERVE && page_protect[0x21]==RESERVED_DIRTY);
        REQUIRE(physical_prot[0x20000/page]==0);
        REQUIRE(void_vm_alloc(0x21000,4096,0x1000,2)==0x21000 && MEM8(0x21000)==0);
        REQUIRE(void_vm_protect(0x24000,4096,4,&old));
        REQUIRE(void_vm_query(0x22000,0x24000)==28);
        REQUIRE(MEM32(0x24000+12)==0x2000 && MEM32(0x24000+20)==0);
        REQUIRE(void_vm_alloc(0x30000,0x10000,0x2000,4)==0x30000);
        REQUIRE(void_vm_alloc(0x30000,4096,0x1000,4)==0x30000);
        REQUIRE(void_vm_alloc(0x33000,4096,0x1000,4)==0x33000);
        REQUIRE(void_vm_free(0x30000,4096,0x4000));
        /* Fresh reserved neighbors have no dirty bit but merge in Query. */
        REQUIRE(page_protect[0x30]==RESERVED_DIRTY && page_protect[0x31]==0);
        REQUIRE(void_vm_query(0x30000,0x24000)==28);
        REQUIRE(MEM32(0x24000+12)==0x3000 && MEM32(0x24000+20)==0);
        REQUIRE(void_vm_free(0x30000,0,0x8000));
        REQUIRE(void_vm_free(0x20000,0,0x8000));
        REQUIRE(void_vm_map_file(7,4096,4096,1,1)==0 && error==87);
        REQUIRE(void_vm_map_file(7,65536,4096,1,1)==0x10000);
        MEM8(0x10000)=0x99;
        REQUIRE(!void_vm_free(0x10000,4096,0x4000) && error==87 && MEM8(0x10000)==0x99);
        REQUIRE(void_vm_unmap_file(0x10000));
    }
    REQUIRE(!invalid_calls);
    return 0;
}
'''
NATIVE = r'''
#define _GNU_SOURCE
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include <pthread.h>
#include <unistd.h>
#include <sys/mman.h>
#include <errno.h>
#define GPTR(a) ((uint8_t *)(uintptr_t)(VOID_GUEST_BASE+(uint32_t)(a)))
static void void_log(const char *fmt,...) { va_list ap;va_start(ap,fmt);vprintf(fmt,ap);puts("");va_end(ap); }
'''


def windows_mapped_oracle():
    """Use this host's Windows kernel, never an emulator's guessed error codes.

    https://learn.microsoft.com/en-us/windows/win32/api/memoryapi/nf-memoryapi-mapviewoffile
    """
    from ctypes import wintypes as W
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateFileMappingW.argtypes = [W.HANDLE, ctypes.c_void_p, W.DWORD, W.DWORD, W.DWORD, W.LPCWSTR]
    kernel.CreateFileMappingW.restype = W.HANDLE
    kernel.MapViewOfFile.argtypes = [W.HANDLE, W.DWORD, W.DWORD, W.DWORD, ctypes.c_size_t]
    kernel.MapViewOfFile.restype = ctypes.c_void_p
    kernel.VirtualFree.argtypes = [ctypes.c_void_p, ctypes.c_size_t, W.DWORD]
    kernel.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
    kernel.CloseHandle.argtypes = [W.HANDLE]
    rows = []
    for access in (2, 1, 4):
        mapping = kernel.CreateFileMappingW(W.HANDLE(-1), None, 4, 0, 0x18000, None)
        assert mapping
        try:
            for offset, size, kind in ((0, 4096, 0x4000), (4096, 4096, 0x4000),
                                       (0, 0, 0x4000), (0, 0, 0x8000),
                                       (0x10000, 4096, 0x4000), (0, 0x18000, 0x4000)):
                view = kernel.MapViewOfFile(mapping, access, 0, 0, 0x18000)
                assert view
                try:
                    ctypes.set_last_error(0)
                    ok = bool(kernel.VirtualFree(view + offset, size, kind))
                    error = ctypes.get_last_error()
                    assert not ok and error == 87, (access, offset, size, kind, ok, error)
                    assert ctypes.c_ubyte.from_address(view).value == 0
                    rows.append(dict(access=access, offset=offset, size=size, type=kind, error=error))
                finally:
                    assert kernel.UnmapViewOfFile(view)
        finally:
            assert kernel.CloseHandle(mapping)
    return rows


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.out.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    oracle = windows_mapped_oracle()
    cfile, obj, dll = (OUT / ('fixture' + suffix) for suffix in ('.c', '.obj', '.dll'))
    cfile.write_text('#define VM_FIXTURE 1\n' + FIXTURE + COMMON + VM + CASES + EXTRA)
    subprocess.run([str(B.CLANG), '--target=x86_64-pc-windows-msvc', '-O2', '-fno-builtin',
                    '-fno-stack-protector', '-c', str(cfile), '-o', str(obj)], check=True)
    subprocess.run([str(B.CLANG.with_name('ld.lld.exe')), '-flavor', 'link', '/dll', '/noentry',
                    '/out:' + str(dll), str(obj)], check=True)
    lib = ctypes.CDLL(str(dll))
    lib.check.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
    lib.check.restype = ctypes.c_uint32
    try:
        for page in (4096, 16384):
            result = lib.check(page, oracle[0]['error'])
            assert result == 0, (page, 'fixture C line', result)
    finally:
        ctypes.windll.kernel32.FreeLibrary.argtypes = [ctypes.c_void_p]
        ctypes.windll.kernel32.FreeLibrary(lib._handle)
    probe = OUT / 'probe.c'
    probe.write_text(NATIVE + COMMON + VM + CASES + r'''
int main(void) {
    uint32_t result=scenarios();
    printf("VM host-page probe: host=%ld guest=4096 result=%u\n",sysconf(_SC_PAGESIZE),result);
    return result ? 1 : 0;
}
''')
    subprocess.run([str(B.CLANG), *B.HOST_FLAGS, '-Wl,-z,max-page-size=16384',
                    '-Wl,-z,common-page-size=16384', str(probe), '-o', str(OUT / 'probe')], check=True)
    subprocess.run([sys.executable, '-X', 'utf8', '-B', str(B.ROOT / 'tools/check_arm32_image_window.py'),
                    '--out', str(OUT / 'arm32')], check=True)
    (OUT / 'results.json').write_text(json.dumps({'simulated_host_pages': [4096, 16384], 'pass': True,
        'checks': 'actual VM C: unaligned commit/protect/decommit, exact 4K metadata, sibling and guard data, '
                  'zero recommit, physical union, multi-run failure rollback, mapped-view preservation',
        'windows_mapped_oracle': oracle, 'arm32_image_window_pass': True,
        'native_probe': str(OUT / 'probe'), 'native_probe_executed': False}, indent=2) + '\n')
    print('PASS actual C on simulated 4/16 KiB hosts, Windows mapped-view differential and ARM32 image windows; Android probe built:', OUT / 'probe')


if __name__ == '__main__':
    main()
