"""Exercise the production TlsGetValue export, error/TIB writes and ABI on both ABIs."""
import ctypes as ct
from _ctypes import FreeLibrary
from pathlib import Path
import re
import subprocess
import tempfile

import build_android as build
import zig_build


def main():
    root = build.ROOT
    threads = (root / 'android/host/threads.c').read_text(encoding='utf-8')
    body = re.search(r'WINAPI_EXPORT\(K32, TlsGetValue, 1\)\n\{.*?\n\}', threads, re.S)[0]
    setter = re.search(r'void void_set_last_error\(uint32_t e\)\n\{.*?\n\}', threads, re.S)[0]
    host = (root / 'android/host/host.h').read_text(encoding='utf-8')
    lines = host[host.index('#define WINAPI_EXPORT(dll, name, nargs)'):].splitlines()
    macro = []
    for line in lines:
        macro.append(line)
        if not line.endswith('\\'):
            break
    source = r'''
#include <stdint.h>
#include <string.h>
#include <assert.h>
#if defined(_WIN32)
#define API __declspec(dllexport)
#else
#define API
#endif
static uint32_t mem[4096], g_eax, g_esp;
#define MEM32(a) mem[(a)/4]
#define ARG(i) MEM32(g_esp+4u+4u*(uint32_t)(i))
#define TLS_SLOTS 1088
#define ERROR_INVALID_PARAMETER_ 87u
#define K32 "kernel32.dll"
#define VOID_SHIM_SECTION __attribute__((used))
typedef struct { const char *dll, *name; uint32_t ordinal; void (*fn)(void); } void_shim;
typedef struct { uint32_t tib, last_error, tls[TLS_SLOTS]; } void_thread;
static void_thread contexts[2];
static unsigned current, calls;
static void_thread *void_thread_self(void) { ++calls; return &contexts[current]; }
/* MACRO */
/* SETTER */
/* BODY */
API void invoke(uint32_t index, uint32_t which, uint32_t seed, uint32_t *out) {
    current=which; calls=0; memset(mem,0xa5,sizeof mem);
    for(unsigned t=0;t<2;++t) {
        contexts[t].tib=0x1000+t*0x100;
        contexts[t].last_error=seed+t;
        for(unsigned i=0;i<TLS_SLOTS;++i) contexts[t].tls[i]=i%3 ? seed^(i*0x9e3779b9u)^t : 0;
    }
    g_esp=0x100; MEM32(g_esp)=0xdead0000; MEM32(g_esp+4)=index;
    TlsGetValue_shim.fn();
    out[0]=g_eax;out[1]=g_esp;
    out[2]=contexts[which].last_error;
    out[3]=MEM32(contexts[which].tib+0x34);
    out[4]=contexts[which^1].last_error;
    out[5]=MEM32(contexts[which^1].tib+0x34);
    out[6]=calls;
    assert(MEM32(0x100)==0xdead0000 && MEM32(0x104)==index);
    for(unsigned i=0;i<4096;++i)
        assert(i==0x100/4 || i==0x104/4 || i==(contexts[which].tib+0x34)/4 || mem[i]==0xa5a5a5a5);
    assert(!strcmp(TlsGetValue_shim.name,"TlsGetValue") && !strcmp(TlsGetValue_shim.dll,K32));
}
'''.replace('/* MACRO */', '\n'.join(macro)).replace('/* SETTER */', setter).replace('/* BODY */', body)
    with tempfile.TemporaryDirectory(prefix='tls-get-value-') as tmp:
        path = Path(tmp) / 'check.c'
        path.write_text(source, encoding='utf-8')
        dll = Path(tmp) / 'check.dll'
        zig_build.run(['zig', 'cc', '-target', 'x86_64-windows-gnu', '-shared', '-O2', str(path), '-o', str(dll)], cwd=root, check=True, capture_output=True)
        lib = ct.CDLL(str(dll))
        lib.invoke.argtypes = (ct.c_uint32, ct.c_uint32, ct.c_uint32, ct.POINTER(ct.c_uint32))
        counts = set()
        try:
            for which in (0, 1):
                for seed in (0x12345678, 0xabcdef01):
                    for index in (*range(1088), 1088, 1089, 0xffffffff):
                        state = (ct.c_uint32 * 7)()
                        lib.invoke(index, which, seed, state)
                        valid = index < 1088
                        expected = ((seed ^ (index * 0x9e3779b9) ^ which) & 0xffffffff) if index % 3 else 0
                        assert tuple(state[:6]) == (expected if valid else 0, 0x108, 0 if valid else 87, 0 if valid else 87, seed+(which^1), 0xa5a5a5a5), (index, which, list(state))
                        counts.add(state[6])
            for target in ('aarch64-linux-android29', 'armv7a-linux-androideabi29'):
                subprocess.run([str(build.CLANG), '--target='+target, '-fsyntax-only', str(path)], cwd=root, check=True, capture_output=True)
        finally:
            FreeLibrary(lib._handle)
    print('PASS 4364 TLS queries: all 1088 slots, null values, two contexts, invalid indexes, last-error/TIB, untouched memory, export ABI and both ABI syntax; self lookups', sorted(counts))


if __name__ == '__main__':
    main()
