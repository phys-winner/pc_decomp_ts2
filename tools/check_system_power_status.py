"""Check the real export wrapper against the documented 12-byte Win32 ABI."""
import zig_build
import ctypes as ct
from _ctypes import FreeLibrary
from pathlib import Path
import re,struct,subprocess,tempfile
import build_android as build

ROOT=build.ROOT


def main():
    kernel=(ROOT/'android/host/kernel32.c').read_text()
    body=re.search(r'WINAPI_EXPORT\(K32, GetSystemPowerStatus, 1\)\n\{.*?\n\}',kernel,re.S)[0]
    host=(ROOT/'android/host/host.h').read_text()
    at=host.index('#define WINAPI_EXPORT(dll, name, nargs)')
    lines=host[at:].splitlines(); definition=[]
    for line in lines:
        definition.append(line)
        if not line.endswith('\\'):break
    macro='\n'.join(definition)
    source=r'''
#include <stdint.h>
#include <string.h>
static uintptr_t arena;
#define VOID_GUEST_BASE arena
#define RECOMP_GENERATED_CODE
#if defined(_WIN32)
#define __aarch64__ 1
#define API __declspec(dllexport)
#else
#define API
#endif
#include "recomp_types.h"
VOID_HIDDEN recomp_machine_t g_m;
static uint32_t last_error;
void void_set_last_error(uint32_t e) { last_error=e; }
typedef struct { const char *dll, *name; uint32_t ordinal; void (*fn)(void); } void_shim;
#define VOID_SHIM_SECTION __attribute__((used))
#define ARG(i) MEM32(g_esp+4u+4u*(uint32_t)(i))
#define K32 "kernel32.dll"
/* MACRO */
/* BODY */
API uint32_t invoke(void *mem, uint32_t *state)
{
    arena=(uintptr_t)mem;
    memset(&g_m,0,sizeof g_m);g_esp=0x100;g_ecx=0x12345678;
    last_error=0xC0FFEE;
    GetSystemPowerStatus_shim.fn();
    state[0]=g_eax;state[1]=g_esp;state[2]=last_error;state[3]=g_ecx;
    return !strcmp(GetSystemPowerStatus_shim.name,"GetSystemPowerStatus") &&
           !strcmp(GetSystemPowerStatus_shim.dll,"kernel32.dll");
}
'''.replace('/* MACRO */',macro).replace('/* BODY */',body)
    with tempfile.TemporaryDirectory(prefix='cs-power-status-') as tmp:
        folder=Path(tmp);path=folder/'check.c';path.write_text(source);dll=folder/'check.dll'
        zig_build.run(['zig','cc','-target','x86_64-windows-gnu','-shared','-O2','-Iandroid/runtime',str(path),'-o',str(dll)],cwd=ROOT,check=True,capture_output=True)
        lib=ct.CDLL(str(dll));lib.invoke.argtypes=(ct.c_void_p,ct.POINTER(ct.c_uint32))
        try:
            for out in (0,0x200,0x201):
                mem=ct.create_string_buffer(b'\xA5'*4096);ct.memmove(ct.addressof(mem)+0x100,struct.pack('<2I',0xDEAD0000,out),8)
                before=mem.raw;state=(ct.c_uint32*4)();assert lib.invoke(mem,state)==1
                expected=bytearray(before)
                if out:expected[out:out+12]=bytes.fromhex('ffffff00ffffffffffffffff')
                assert mem.raw==bytes(expected) # all sentinels, stack words and bytes outside the ABI preserved
                assert tuple(state)==(1 if out else 0,0x108,0xC0FFEE if out else 87,0x12345678)
            for target in ('aarch64-linux-android29','armv7a-linux-androideabi29'):
                subprocess.run([str(build.CLANG),'--target='+target,'-fsyntax-only','-Iandroid/runtime',str(path)],cwd=ROOT,check=True,capture_output=True)
        finally:FreeLibrary(lib._handle)
    print('PASS: actual GetSystemPowerStatus export/registration, 12-byte unknown status, null error, aligned/unaligned buffers, stdcall stack cleanup, bounds and both ABI syntax')


if __name__=='__main__':
    try:main()
    except subprocess.CalledProcessError as e:
        print((e.stderr or e.stdout or b'').decode('utf-8','replace'));raise
