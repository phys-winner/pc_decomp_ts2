"""Offline x86/ARM differential proof of the staged common RET lowering.

Invoked by difftest_batch --offline-return-contract. No adb/device required.
Uses actual CheckedLifter output, compiled for both Android ABIs, and Unicorn.
"""
from pathlib import Path
import difflib
import io
import json
import random
import struct
import sys
import types
import ctypes
import capstone
from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_X86, UC_ARCH_ARM, UC_ARCH_ARM64, UC_MODE_32, UC_MODE_THUMB, UC_MODE_ARM
from unicorn import x86_const as X, arm_const as A, arm64_const as Q
import share_lifted as s
ROOT=s.ROOT
OUT=ROOT/'build/gen114/size/return-contract'
SENTINEL=0xDEAD0000

def hardware_cleanup(cleanup):
    # RET imm16 uses an unsigned immediate. Unicorn 2.x sign-extends values
    # >= 0x8000, so independently confirm these edges on the native x64 CPU.
    # The leaf restores RSP before returning to ctypes; no external process.
    k=ctypes.WinDLL('kernel32',use_last_error=True)
    k.VirtualAlloc.restype=ctypes.c_void_p
    k.VirtualAlloc.argtypes=[ctypes.c_void_p,ctypes.c_size_t,ctypes.c_ulong,ctypes.c_ulong]
    k.VirtualProtect.argtypes=[ctypes.c_void_p,ctypes.c_size_t,ctypes.c_ulong,ctypes.POINTER(ctypes.c_ulong)]
    k.VirtualFree.argtypes=[ctypes.c_void_p,ctypes.c_size_t,ctypes.c_ulong]
    code=bytes.fromhex('4989e3488d050400000050c2')+struct.pack('<H',cleanup)+bytes.fromhex('4889e04c29d84c89dcc3')
    address=k.VirtualAlloc(None,4096,0x3000,4)
    if not address:raise ctypes.WinError(ctypes.get_last_error())
    try:
        ctypes.memmove(address,code,len(code));old=ctypes.c_ulong()
        if not k.VirtualProtect(address,4096,0x20,ctypes.byref(old)):raise ctypes.WinError(ctypes.get_last_error())
        value=ctypes.CFUNCTYPE(ctypes.c_uint64)(address)()
        if value!=cleanup:raise AssertionError(('hardware RET immediate',cleanup,value))
        return value
    finally:k.VirtualFree(address,0,0x8000)

def stage():
    path=ROOT/'tools/liftlib.py';raw=path.read_text(encoding='utf-8')
    old='if self.computed_ret and not self.dos and mnemonic in ("ret", "retn"):'
    new='if not self.dos and mnemonic in ("ret", "retn"):'
    if raw.count(old)==1:replacement=raw.replace(old,new)
    elif raw.count(new)==1:replacement=raw
    else:raise ValueError('RET lowering anchor changed')
    s.write(OUT/'liftlib-ret.patch',''.join(difflib.unified_diff(raw.splitlines(True),replacement.splitlines(True),fromfile='a/tools/liftlib.py',tofile='b/tools/liftlib.py')))
    s.write(OUT/'staged-liftlib.py',replacement)
    module=types.ModuleType('staged_liftlib');module.__file__=str(path)
    sys.modules[module.__name__]=module
    exec(compile(replacement,str(path),'exec'),module.__dict__)
    return module

def image(path):
    elf=ELFFile(io.BytesIO(path.read_bytes()))
    symbols={sym.name:int(sym['st_value']) for sym in elf.get_section_by_name('.symtab').iter_symbols() if sym['st_shndx']!='SHN_UNDEF'}
    segments=[(int(seg['p_vaddr']),int(seg['p_memsz']),seg.data()) for seg in elf.iter_segments() if seg['p_type']=='PT_LOAD']
    return symbols,segments

def run():
    module=stage();md=capstone.Cs(capstone.CS_ARCH_X86,capstone.CS_MODE_32);md.detail=True
    cleanups=[0,1,4,8,12,16,128,255,256,1024,32768,65535]
    generated={};proof=[]
    for cleanup in cleanups:
        code=b'\xc3' if not cleanup else b'\xc2'+struct.pack('<H',cleanup)
        ins=next(md.disasm(code,0x401000));instruction=module.Instruction(ins.address,ins.size,ins.mnemonic,ins.op_str,ins.bytes,list(ins.operands))
        bodies=[]
        for edition,computed in [('B',False),('CS',True),('PS',True),('LS',True)]:
            lifter=module.CheckedLifter(iat_map={},lifted=set(),computed_ret=computed)
            body='\n'.join(lifter.lift_instruction(instruction));bodies.append(body)
            proof.append(dict(edition=edition,cleanup=cleanup,generated_sha256=s.sha(body.encode())))
        if len(set(bodies))!=1:raise AssertionError('RET still differs between editions')
        generated[cleanup]=(code,bodies[0])
    source='''#include <stdint.h>
volatile uint32_t state[4];
#define esp state[0]
#define MEM32(p) (*(uint32_t *)(uintptr_t)(uint32_t)(p))
#define RECOMP_RETADDR 0xDEAD0000u
#define RECOMP_FLAGS_OUT() (++state[2])
#define RECOMP_RET_JUMP(v) (state[1]=(v))
'''
    source+='\n'.join(f'void ret_{n}(void){{{body}}}' for n,(code,body) in generated.items())
    s.write(OUT/'returns.c',source)
    import build_android as build
    counts={};instructions={};rng=random.Random(114);oracle_edges=[]
    hardware={n:hardware_cleanup(n) for n in cleanups}
    for abi in ('arm32','arm64'):
        target=OUT/(abi+'.elf')
        command=[str(build.CLANG),'--target='+('armv7a-linux-androideabi29' if abi=='arm32' else 'aarch64-linux-android29'),'-O2','-nostdlib','-fno-pic','-fno-pie','-fno-stack-protector','-fno-unwind-tables','-fno-asynchronous-unwind-tables','-Wl,-e,ret_0','-Wl,-Ttext=0x10000','-Wl,--build-id=none','-Wl,--no-undefined',str(OUT/'returns.c'),'-o',str(target)]
        command+=['-static','-no-pie']
        if abi=='arm32':command+=['-mthumb']
        row=s.invoke(command);s.dump(OUT/(abi+'-compile.json'),row)
        if row['returncode']:raise RuntimeError(row['stderr'])
        symbols,segments=image(target);count=0
        for cleanup,(code,body) in generated.items():
            for entry_esp in (0x300000,0x300004,0xFFFFFFFC):
                for rt in [SENTINEL,0x401003,0x76543210]:
                    for flags in [0x202,0x246,0xA97]:
                        # The x86 oracle executes the original RET bytes.
                        x=Uc(UC_ARCH_X86,UC_MODE_32);x.mem_map(0x400000,0x1000);x.mem_write(0x400000,code)
                        x.mem_map(entry_esp&~4095,4096);x.mem_write(entry_esp,struct.pack('<I',rt))
                        x.reg_write(X.UC_X86_REG_ESP,entry_esp);x.reg_write(X.UC_X86_REG_EFLAGS,flags)
                        x.emu_start(0x400000,rt,count=1)
                        expected_esp=x.reg_read(X.UC_X86_REG_ESP);expected_flags=x.reg_read(X.UC_X86_REG_EFLAGS)
                        unsigned_esp=(entry_esp+4+hardware[cleanup])&0xffffffff
                        if expected_esp!=unsigned_esp:
                            if cleanup<32768:raise AssertionError('Unexpected Unicorn RET oracle disagreement')
                            oracle_edges.append(dict(abi=abi,cleanup=cleanup,esp=entry_esp,unicorn=expected_esp,hardware_confirmed=unsigned_esp))
                            expected_esp=unsigned_esp
                        arm=Uc(UC_ARCH_ARM,UC_MODE_THUMB) if abi=='arm32' else Uc(UC_ARCH_ARM64,UC_MODE_ARM)
                        mapped=set()
                        for va,size,data in segments:
                            for page in range(va&~4095,(va+size+4095)&~4095,4096):
                                if page not in mapped:arm.mem_map(page,4096);mapped.add(page)
                            arm.mem_write(va,data)
                        for page in (entry_esp&~4095,0x600000,0x700000):
                            if page not in mapped:arm.mem_map(page,4096);mapped.add(page)
                        arm.mem_write(entry_esp,struct.pack('<I',rt));arm.mem_write(symbols['state'],struct.pack('<4I',entry_esp,0,0,expected_flags))
                        arm.reg_write(A.UC_ARM_REG_SP if abi=='arm32' else Q.UC_ARM64_REG_SP,0x600FF0)
                        arm.reg_write(A.UC_ARM_REG_LR if abi=='arm32' else Q.UC_ARM64_REG_LR,0x700001 if abi=='arm32' else 0x700000)
                        arm.emu_start(symbols[f'ret_{cleanup}']|(1 if abi=='arm32' else 0),0x700000,count=1000)
                        got=struct.unpack('<4I',arm.mem_read(symbols['state'],16))
                        expected=(expected_esp,0 if rt==SENTINEL else rt,1,expected_flags)
                        if got!=expected:raise AssertionError((abi,cleanup,hex(entry_esp),hex(rt),got,expected))
                        count+=1
        counts[abi]=count
        row['cases']=count;s.dump(OUT/(abi+'-compile.json'),row)
        print(abi,count,'original-x86 / compiled-ARM RET cases matched; zero skipped',flush=True)
    result=dict(cases=counts,skipped=0,edition_token_proofs=proof,cleanup_values=cleanups,hardware_unsigned_cleanup=hardware,unicorn_signed_immediate_edges=oracle_edges,staged_patch=str(OUT/'liftlib-ret.patch'),live_lifter_modified=False)
    s.dump(OUT/'result.json',result)
    return result

if __name__=='__main__':run()
