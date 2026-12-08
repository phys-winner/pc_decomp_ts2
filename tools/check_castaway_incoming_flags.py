"""Actual native QueryInterface tail chain against the pinned original x86."""
import ctypes as ct
from _ctypes import FreeLibrary
import hashlib
from pathlib import Path
import re
import struct
import subprocess
import zig_build
import tempfile

import pefile
from unicorn import Uc, UC_ARCH_X86, UC_MODE_32
import unicorn.x86_const as X
import build_android as build

ROOT = build.ROOT
ENTRY, BOUNDARY = 0x00784040, 0x00784049
SP, OBJ, VT, OUT, COUNT, ADDREF = 0x002FF000, 0x01000000, 0x01000100, 0x01000200, 0x01001000, 0x00401000
DEAD = 0xDEAD0000
REGS = [X.UC_X86_REG_EAX, X.UC_X86_REG_ECX, X.UC_X86_REG_EDX, X.UC_X86_REG_EBX,
        X.UC_X86_REG_ESP, X.UC_X86_REG_EBP, X.UC_X86_REG_ESI, X.UC_X86_REG_EDI]
VALUES = [0x13579BDF, OBJ, 0x11223344, 0x55667788, SP, SP-0x100, 0x12345678, 0x87654321]
FLAGS_MASK = 0x8C5  # CF/PF/ZF/SF/OF; AF is undefined after the failure XOR AL,AL.


def body(path, pc):
    text = (ROOT/path).read_bytes()
    return re.search(rb'\nvoid sub_%08X\(void\) \{.*?\n\}' % pc, text, re.S)[0]


HARNESS = r'''
#include <stdint.h>
#include <stdlib.h>
static uintptr_t arena;
#define VOID_GUEST_BASE arena
#define VOID_HAS_CASTAWAY
#define RECOMP_GENERATED_CODE
#define RECOMP_LOCAL_REGS
#if defined(_WIN32)
#define __aarch64__ 1
#define API __declspec(dllexport)
#else
#define API
#endif
#include "recomp_types.h"
#if defined(_WIN32)
#undef __aarch64__
#endif
VOID_HIDDEN x87_window_t g_x87;
VOID_HIDDEN int g_fp_bias;
VOID_HIDDEN recomp_machine_t g_m;
VOID_HIDDEN void (*recomp_yield_hook)(void);
uint32_t g_icall_trace[ICALL_TRACE_SIZE], g_icall_from[ICALL_TRACE_SIZE];
static void addref(void)
{
    uint32_t old = MEM32(0x01001000u);
    g_eax = old + 1; MEM32(0x01001000u) = g_eax;
    g_flag_k = FK_INC; g_flag_a = old; g_flag_b = 1;
    g_esp += 4;
}
void sub_00784040(void); void sub_00784049(void); void sub_0048B13E(void);
recomp_func_t void_resolve(uint32_t va)
{
    switch (va) {
    case 0x00784040: return sub_00784040;
    case 0x00784049: return sub_00784049;
    case 0x0048B13E: return sub_0048B13E;
    case 0x00401000: return addref;
    default: abort();
    }
}
/* NATIVE */
API void run(void *mem, uint32_t flags, uint32_t *out)
{
    arena = (uintptr_t)mem;
    memset(&g_m, 0, sizeof g_m);
    g_m.m_stp = g_x87.v + X87_CENTRE; g_dispatch_gen = 1;
    g_eax=0x13579BDF; g_ecx=0x01000000; g_edx=0x11223344; g_ebx=0x55667788;
    g_esp=0x002FF000; g_ebp=0x002FEF00; g_esi=0x12345678; g_edi=0x87654321;
    g_flag_k=FK_EFLAGS; g_flag_a=flags; g_flag_cf=flags&1;
    g_flag_ac_id=flags&0x240000;
    sub_00784040();
    out[0]=g_eax;out[1]=g_ecx;out[2]=g_edx;out[3]=g_ebx;
    out[4]=g_esp;out[5]=g_ebp;out[6]=g_esi;out[7]=g_edi;
    out[8]=recomp_eflags(g_flag_k,g_flag_a,g_flag_b,g_flag_cf,1);
}
'''


def fixture(folder, native, name):
    aliases = ''.join(f'#define {r} l_{r}\n' for r in ('eax','ecx','edx','ebx','esp','ebp','esi','edi'))
    undefs = ''.join(f'#undef {r}\n' for r in ('eax','ecx','edx','ebx','esp','ebp','esi','edi'))
    source = folder/(name+'.c')
    source.write_text(HARNESS.replace('/* NATIVE */', aliases+native.decode()+'\n'+undefs))
    dll = folder/(name+'.dll')
    zig_build.run(['zig','cc','-target','x86_64-windows-gnu','-shared','-O2','-fwrapv',
        '-Iandroid/runtime',str(source),'-o',str(dll)],cwd=ROOT,check=True,capture_output=True)
    lib=ct.CDLL(str(dll));lib.run.argtypes=(ct.c_void_p,ct.c_uint32,ct.POINTER(ct.c_uint32))
    return lib,source


def initialize(write, iid):
    write(SP,struct.pack('<4I',DEAD,iid,OUT,0xCAFEBABE))
    write(OBJ,struct.pack('<2I',VT,VT+0x40))
    write(VT+4,struct.pack('<I',ADDREF));write(VT+0x44,struct.pack('<I',ADDREF))
    write(OUT,b'\0'*4);write(COUNT,struct.pack('<I',7))


def main():
    image_path=ROOT/'original/SimsCS.exe';raw=image_path.read_bytes()
    assert hashlib.sha256(raw).hexdigest()=='cf3a34df999fc50e73ca9b67ae1269702b903ab0cff3b5a9b64486c9adc10081'
    pe=pefile.PE(data=raw);image=pe.get_memory_mapped_image()
    assert pe.get_data(BOUNDARY-0x400000,2)==bytes.fromhex('740c')
    assert pe.get_data(0x1D8D030-0x400000,4)==struct.pack('<I',0x856C8CF7)
    filename='castaway_00780000.c'; bucket=ROOT/'generated/castaway-x86'/filename
    original=bucket.read_bytes();fixed=build.castaway_incoming_flag_sites(original,filename)
    old=body('generated/castaway-x86/'+filename,ENTRY)+body('generated/castaway-x86/'+filename,BOUNDARY)
    new=re.search(rb'\nvoid sub_00784040\(void\) \{.*?\n\}',fixed,re.S)[0]
    new+=re.search(rb'\nvoid sub_00784049\(void\) \{.*?\n\}',fixed,re.S)[0]
    stub=body('generated/castaway-x86/castaway_00488000.c',0x0048B13E)
    old_line=b'    if (TEST_Z(_flag_a, _flag_b)) goto L_00784057; /* 0x00784049: je 0x784057 */'
    assert original.count(old_line)==1
    assert fixed==original.replace(old_line,old_line.replace(b'TEST_Z(_flag_a, _flag_b)',
        b'recomp_cond_cf(_flag_k, _flag_a, _flag_b, CC_E, _cf)'),1)
    assert build.castaway_incoming_flag_sites(original,'other.c') is original
    for bad in (b'',original.replace(b'L_00784049:',b'L_00784048:'),original.replace(b'/* 0x00784049: je 0x784057 */',b'/* changed */'), original+body('generated/castaway-x86/'+filename,BOUNDARY)):
        try:build.castaway_incoming_flag_sites(bad,filename)
        except ValueError:pass
        else:raise AssertionError('changed/duplicate/missing boundary accepted')
    addref=b'\xA1'+struct.pack('<I',COUNT)+b'\x40\xA3'+struct.pack('<I',COUNT)+b'\xC3'
    failures=[]; cases=0
    with tempfile.TemporaryDirectory(prefix='cs-incoming-flags-') as tmp:
        folder=Path(tmp)
        saved_out=build.OUT
        try:
            build.OUT=folder/'transformed'
            staged,_=build.override_source(bucket,local_xmm=False)
            assert staged.is_relative_to(build.OUT)
            staged_bytes=staged.read_bytes()
            assert old_line not in staged_bytes
            assert staged_bytes.count(old_line.replace(b'TEST_Z(_flag_a, _flag_b)',
                b'recomp_cond_cf(_flag_k, _flag_a, _flag_b, CC_E, _cf)'))==1
        finally:
            build.OUT=saved_out
        print('PASS: complete production override_source applies the guarded boundary once')
        broken, _=fixture(folder,old+stub,'broken')
        repaired, source=fixture(folder,new+stub,'repaired')
        try:
            for target in ('aarch64-linux-android29','armv7a-linux-androideabi29'):
                subprocess.run([str(build.CLANG),'--target='+target,'-fsyntax-only','-Iandroid/runtime',str(source)],cwd=ROOT,check=True,capture_output=True)
            for iid in (0x856C8CF7,0x656B8F0C,1,0,0xFFFFFFFF,0x856C8CF6,0x856C8CF8):
                for flags in (0x202,0xAD7,0x240AD7):
                    cpu=Uc(UC_ARCH_X86,UC_MODE_32);cpu.mem_map(0,0x04000000)
                    cpu.mem_write(0x400000,image);cpu.mem_write(ADDREF,addref)
                    initialize(cpu.mem_write,iid)
                    for reg,value in zip(REGS,VALUES):cpu.reg_write(reg,value)
                    cpu.reg_write(X.UC_X86_REG_EFLAGS,flags);cpu.emu_start(ENTRY,DEAD,count=100)
                    assert cpu.reg_read(X.UC_X86_REG_EIP)==DEAD
                    expected=tuple(cpu.reg_read(r) for r in REGS)
                    for is_fixed,lib in ((False,broken),(True,repaired)):
                        mem=ct.create_string_buffer(0x04000000);addr=ct.addressof(mem)
                        ct.memmove(addr+0x400000,image,len(image))
                        initialize(lambda va,data:ct.memmove(addr+va,data,len(data)),iid)
                        state=(ct.c_uint32*9)();lib.run(mem,flags,state)
                        same=tuple(state[:8])==expected and not ((state[8]^cpu.reg_read(X.UC_X86_REG_EFLAGS))&FLAGS_MASK)
                        for va,n in ((OUT,4),(COUNT,4),(SP,16),(OBJ,8)):
                            same=same and ct.string_at(addr+va,n)==bytes(cpu.mem_read(va,n))
                        if is_fixed:assert same,(hex(iid),hex(flags),tuple(state),expected)
                        elif not same:failures.append(iid)
                    cases+=1
            assert 0x856C8CF7 in failures and 0 in failures
            print(f'PASS: original native helper/QI chain, {cases} x86 differential cases; pointer/AddRef/GPR/flags/live stack/memory; both ABI syntax')
            print('PASS: unpatched native body reproduces wrong IID856C8CF7 rejection and IID0 acceptance; changed/missing/duplicate source guards')
        finally:
            FreeLibrary(broken._handle);FreeLibrary(repaired._handle)


if __name__=='__main__':
    try:main()
    except subprocess.CalledProcessError as error:
        print((error.stderr or error.stdout or b'').decode('utf-8','replace'));raise
