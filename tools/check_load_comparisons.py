"""Production loading comparisons vs original x86, in ARM64/ARMv7 Unicorn.

Checks all GPRs, defined arithmetic flags, input/stack bytes and exact loop
backedge counts. No device, generated-source edits or replacement test code.
"""
import argparse
import io
import json
import random
import struct
import subprocess
from pathlib import Path

import pefile
from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM, UC_ARCH_ARM64, UC_ARCH_X86, UC_MODE_ARM, UC_MODE_32
from unicorn import arm_const as R, arm64_const as A, x86_const as X
import build_android as B

FUNCTIONS = {0xA0896960: 'base-prefix', 0xA0845760: 'base-ascii',
             0x00E50BFE: 'cs-prefix', 0x00D148B0: 'cs-ascii'}
STOP = 0xDEAD0000
REGS = [getattr(X, 'UC_X86_REG_'+r) for r in ('EAX','ECX','EDX','ESP','EBX','ESI','EDI','EBP')]
SP, BUF = 0x02808000, 0x02000000


class Probe:
    def __init__(self, abi, out):
        self.abi = abi
        self.offset = 0x2000000000 if abi == 'arm64' else 0
        self.base = 0x10000000
        self.entry_reg = A.UC_ARM64_REG_LR if abi == 'arm64' else R.UC_ARM_REG_LR
        self.sp_reg = A.UC_ARM64_REG_SP if abi == 'arm64' else R.UC_ARM_REG_SP
        self.pc_reg = A.UC_ARM64_REG_PC if abi == 'arm64' else R.UC_ARM_REG_PC
        self.result_reg = A.UC_ARM64_REG_X0 if abi == 'arm64' else R.UC_ARM_REG_R0
        self.uc = Uc(UC_ARCH_ARM64 if abi == 'arm64' else UC_ARCH_ARM, UC_MODE_ARM)
        source = out / ('probe-'+abi+'.c')
        source.write_text('''#include "host.h"
#define VOID_HAS_CASTAWAY 1
#include "sims2_load.c"
recomp_machine_t g_m;
uint32_t s2_arm32_image_delta;
void (*recomp_yield_hook)(void);
unsigned fallback;
void void_log(const char *fmt, ...) {}
int __system_property_get(const char *n, char *v) { *v = 0; return 0; }
void __aeabi_memcpy(void *d, const void *s, size_t n) { volatile char *x = d; const char *y = s; while (n--) *x++ = *y++; }
void *memcpy(void *d, const void *s, size_t n) { volatile char *x = d; const char *y = s; while (n--) *x++ = *y++; return d; }
int strcmp(const char *a, const char *b) { while (*a && *a == *b) ++a, ++b; return *a - *b; }
int memcmp(const void *a, const void *b, size_t n) { const uint8_t *x = a, *y = b; while (n && *x == *y) ++x, ++y, --n; return n ? *x - *y : 0; }
int void_vm_readable(uint32_t a, uint32_t n) {
    return !n || ((a >= 0x02000000u && (uint64_t)a+n <= 0x02020000u) ||
                  (a >= 0x02800000u && (uint64_t)a+n <= 0x02810000u));
}
void sub_A0896960_lifted(void) { fallback=1; }
void sub_A0845760_lifted(void) { fallback=2; }
void sub_00E50BFE_lifted(void) { fallback=3; }
void sub_00D148B0_lifted(void) { fallback=4; }
void yield_stub(void) {}
uint32_t check(uint32_t va) {
    switch(va) {
    case 0xA0896960u: sub_A0896960(); break;
    case 0xA0845760u: sub_A0845760(); break;
    case 0x00E50BFEu: sub_00E50BFE(); break;
    case 0x00D148B0u: sub_00D148B0(); break;
    }
    return recomp_eflags(g_flag_k,g_flag_a,g_flag_b,g_flag_cf,1);
}
''', encoding='utf-8')
        binary = source.with_suffix('.elf')
        target = 'aarch64-linux-android30' if abi == 'arm64' else 'armv7a-linux-androideabi30'
        flags = ['-mno-outline-atomics'] if abi == 'arm64' else ['-mthumb']
        subprocess.run([str(B.CLANG), '--target='+target, '-O2', *flags,
                        '-ffunction-sections','-fdata-sections','-fno-stack-protector',
                        '-nostdlib','-Iandroid/runtime','-Iandroid/host',
                        '-Wl,--gc-sections,-e,check,--undefined=yield_stub',str(source),'-o',str(binary)],check=True)
        elf = ELFFile(io.BytesIO(binary.read_bytes()))
        self.syms = {s.name:s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
        self.uc.mem_map(self.base,0x200000)
        self.uc.mem_map(STOP,4096)
        for segment in elf.iter_segments():
            if segment['p_type']=='PT_LOAD': self.uc.mem_write(self.base+segment['p_vaddr'],segment.data())
        rel = elf.get_section_by_name('.rela.dyn' if abi=='arm64' else '.rel.dyn')
        if rel:
            for r in rel.iter_relocations():
                assert r['r_info_type']==(1027 if abi=='arm64' else 23)
                at=self.base+r['r_offset']
                addend=r['r_addend'] if abi=='arm64' else struct.unpack('<I',self.uc.mem_read(at,4))[0]
                self.uc.mem_write(at,struct.pack('<Q' if abi=='arm64' else '<I',self.base+addend))
        for at,n in ((BUF,0x20000),(0x02800000,0x10000)):
            self.uc.mem_map(self.offset+at,n)
        self.calls=0

    def write(self, at, data): self.uc.mem_write(self.offset+at,data)

    def run(self, va, initial, backedges=0, hook=False):
        self.uc.mem_write(self.base+self.syms['g_m'],struct.pack('<8I',*initial)+bytes(32))
        self.uc.mem_write(self.base+self.syms['g_m']+52,struct.pack('<I',backedges))
        self.uc.mem_write(self.base+self.syms['fallback'],bytes(4))
        self.uc.mem_write(self.base+self.syms['recomp_yield_hook'],
                         struct.pack('<Q' if self.abi=='arm64' else '<I',
                                     self.base+self.syms['yield_stub'] if hook else 0))
        self.uc.reg_write(self.entry_reg,STOP)
        self.uc.reg_write(self.sp_reg,self.base+0x1f0000)
        self.uc.reg_write(self.result_reg,va)
        self.uc.emu_start(self.base+self.syms['check'],STOP,count=1000000)
        assert self.uc.reg_read(self.pc_reg)==STOP
        self.calls+=1
        regs=struct.unpack('<8I',self.uc.mem_read(self.base+self.syms['g_m'],32))
        edges=struct.unpack('<I',self.uc.mem_read(self.base+self.syms['g_m']+52,4))[0]
        fallback=struct.unpack('<I',self.uc.mem_read(self.base+self.syms['fallback'],4))[0]
        return regs,self.uc.reg_read(self.result_reg),edges,fallback


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=B.ROOT/'build/test/load-comparisons')
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    images={}
    x86=Uc(UC_ARCH_X86,UC_MODE_32)
    x86.mem_map(STOP,4096)
    x86.mem_map(BUF,0x20000);x86.mem_map(0x02800000,0x10000)
    for edition,image in [('base','Sims2EP9'),('cs','SimsCS')]:
        pe=pefile.PE(str(B.ROOT/'generated/input'/f'{image}.exe'),fast_load=True)
        for va,name in FUNCTIONS.items():
            if name.startswith(edition):
                page=va&~4095
                x86.mem_map(page,4096)
                x86.mem_write(page,pe.get_data(page-pe.OPTIONAL_HEADER.ImageBase,4096))
    rng=random.Random(0x15c510ad)
    outputs={}
    for abi in ('arm64','arm32'):
        p=Probe(abi,args.output)
        count=0

        def case(va, a, b, n=0, aa=BUF+0x123, bb=BUF+0x8127, hook=False, backedges=0):
            nonlocal count
            data=bytearray(rng.randbytes(0x20000))
            data[aa-BUF:aa-BUF+len(a)]=a
            data[bb-BUF:bb-BUF+len(b)]=b
            frame=rng.randbytes(128)
            frame=frame[:64]+struct.pack('<4I',STOP,aa,bb,n)+frame[80:]
            initial=[rng.getrandbits(32) for _ in REGS];initial[3]=SP
            x86.mem_write(BUF,bytes(data));x86.mem_write(SP-64,frame)
            p.write(BUF,bytes(data));p.write(SP-64,frame)
            for reg,value in zip(REGS,initial):x86.reg_write(reg,value)
            x86.reg_write(X.UC_X86_REG_EFLAGS,0x202)
            x86.emu_start(va,STOP,count=1000000)
            assert x86.reg_read(X.UC_X86_REG_EIP)==STOP
            result,flags,edges,fallback=p.run(va,initial,backedges,hook)
            expected=tuple(x86.reg_read(reg) for reg in REGS)
            assert not fallback,(abi,hex(va),'unexpected fallback')
            assert result==expected,(abi,hex(va),a[:80],b[:80],result,expected)
            assert not (flags^x86.reg_read(X.UC_X86_REG_EFLAGS))&0x8d5,(abi,hex(va),hex(flags),hex(x86.reg_read(X.UC_X86_REG_EFLAGS)))
            assert p.uc.mem_read(p.offset+SP-64,128)==x86.mem_read(SP-64,128),(abi,hex(va),'stack')
            assert p.uc.mem_read(p.offset+BUF,len(data))==x86.mem_read(BUF,len(data)),(abi,hex(va),'input')
            if 'prefix' in FUNCTIONS[va]:expected_edges=result[0]
            elif va==0xA0845760:
                i=0
                while True:
                    x,y=data[aa-BUF+i],data[bb-BUF+i]
                    x=x+32 if 65<=x<=90 else x;y=y+32 if 65<=y<=90 else y
                    if x!=y or not x:break
                    i+=1
                expected_edges=i+(x==y)
            else:
                expected_edges=0;i=0
                while True:
                    x,y=data[aa-BUF+i],data[bb-BUF+i];expected_edges+=1+(x!=y)
                    x=x+32 if 65<=x<=90 else x;y=y+32 if 65<=y<=90 else y
                    if x!=y or not x:break
                    i+=1
            assert edges==(backedges+expected_edges)&0xffffffff,(abi,hex(va),'edges',edges,expected_edges)
            count+=1

        for va,name in FUNCTIONS.items():
            if 'prefix' in name:
                for n in (0,1,2,7,8,9,15,16,17,31,32,63,64,127,255,1028,4096):
                    for mismatch in sorted({0,n//2,max(0,n-1),n}):
                        a=rng.randbytes(n);b=bytearray(a)
                        if mismatch<n:b[mismatch]^=255
                        case(va,a,bytes(b),n,hook=True,backedges=123)
                for shift in (0,1,3,7,8,15,31):
                    case(va,bytes(2048),bytes(2048),1028,bb=BUF+0x123+shift)
                # Every byte lane/alignment and randomized mismatch position.
                for shift in range(16):
                    for n in (1,7,8,9,31,64,255,1028):
                        a=rng.randbytes(n);b=bytearray(a)
                        b[rng.randrange(n)]^=255
                        case(va,a,bytes(b),n,aa=BUF+0x110+shift,bb=BUF+0x8100+15-shift)
                # Inputs ending exactly on an emulated allocation boundary.
                for n in (1,7,8,9,63):
                    case(va,b'x'*n,b'x'*n,n,aa=BUF+0x20000-n)
            else:
                for i in range(256):
                    for j in range(256):
                        case(va,bytes([i,0]),bytes([j,0]),hook=True,backedges=123)
                for n in (1,7,15,63,511,1028,2047):
                    case(va,b'A'*n+b'\0',b'a'*n+b'\0')
                    case(va,b'A'*n+b'Z\0',b'a'*n+b'y\0')
                # Identical word prefixes, every terminal lane, high bytes,
                # and a fold only after that prefix (ECX low-byte contract).
                for shift in range(8):
                    for n in range(32):
                        for tail in (b'\0',b'Z\0',b'\xff\0'):
                            prefix=bytes([0x81,1,0x80,0xfe])*8
                            a=prefix[:n]+tail
                            b=prefix[:n]+(b'z\0' if tail==b'Z\0' else tail)
                            case(va,a,b,aa=BUF+0x110+shift,bb=BUF+0x8110+7-shift,
                                 hook=True,backedges=123)
                for _ in range(250):
                    n=rng.randrange(1,150)
                    a=rng.randbytes(n).replace(b'\0',b'x')
                    b=bytes(c+32 if 65<=c<=90 and rng.randrange(2) else c for c in a)
                    if rng.randrange(2):b=b[:-1]+bytes([rng.randrange(1,256)])
                    case(va,a+b'\0',b+b'\0')

        fallback_count=0
        for va,name in FUNCTIONS.items():
            initial=[0x12345678,0x87654321,0xAABBCCDD,SP,4,5,6,7]
            # At the yield threshold, or overlapping pushed registers: invoke
            # the original without any speculative guest write or edge count.
            for aa,bb,n,edges,hook,ret in [
                (BUF,BUF+0x8000,32,65535,True,STOP),
                (SP-4,BUF,32,0,False,STOP),
                (BUF,SP+4,32,0,False,STOP),
                (BUF+0x30000,BUF,32,0,False,STOP),
                (BUF,BUF+0x8000,32,0,False,0x00401000),
            ]:
                frame=rng.randbytes(64)+struct.pack('<4I',ret,aa,bb,n)+rng.randbytes(48)
                p.write(SP-64,frame)
                result,flags,actual_edges,fallback=p.run(va,initial,edges,hook)
                assert fallback and result==tuple(initial) and actual_edges==edges
                assert p.uc.mem_read(p.offset+SP-64,128)==frame
                fallback_count+=1
            if 'ascii' in name:
                p.write(BUF+4094,b'XX');p.write(BUF+0x8000,b'XX')
                p.write(SP,struct.pack('<4I',STOP,BUF+4094,BUF+0x8000,0))
                result,flags,edges,fallback=p.run(va,initial)
                assert fallback and result==tuple(initial)
                fallback_count+=1
        outputs[abi]={'x86_oracle_cases':count,'unchanged_fallback_cases':fallback_count}
        print('PASS',abi,outputs[abi],flush=True)
    (args.output/'result.json').write_text(json.dumps(outputs,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':main()
