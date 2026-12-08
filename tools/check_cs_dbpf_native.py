"""Run the Castaway DBPF lookup on indexes reconstructed from installed package entries."""
import io
import random
import struct
import subprocess
from collections import defaultdict
from pathlib import Path

import pefile
from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM64, UC_ARCH_X86, UC_MODE_ARM, UC_MODE_32
from unicorn import arm64_const as A, x86_const as X

import build_android as B
from dbpf import Package

out = B.ROOT / 'build/test/cs-dbpf'
out.mkdir(parents=True, exist_ok=True)
source = out / 'probe.c'
source.write_text('''#include "host.h"
#define VOID_HAS_CASTAWAY 1
#include "sims2_fast.c"
recomp_machine_t g_m;
void (*recomp_yield_hook)(void);
void void_log(const char *fmt, ...) {}
int void_vm_readable(uint32_t a, uint32_t n) { return 1; }
int void_vm_writable(uint32_t a, uint32_t n) { return 1; }
void sub_00779080_lifted(void) { __builtin_trap(); }
uint32_t check(void) {
    sub_00779080();
    return recomp_eflags(g_flag_k,g_flag_a,g_flag_b,g_flag_cf,1);
}
''')
binary = out / 'probe.elf'
subprocess.run([str(B.CLANG), '--target=aarch64-linux-android30', '-O2', '-mno-outline-atomics',
                '-ffunction-sections', '-fdata-sections', '-fno-stack-protector', '-nostdlib',
                '-Iandroid/runtime', '-Iandroid/host', '-Wl,--gc-sections,-e,check', str(source), '-o', str(binary)], check=True)
elf = ELFFile(io.BytesIO(binary.read_bytes()))
symbols = {s.name: s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
base, guest, stop = 0x10000000, 0x2000000000, 0xDEAD0000
arm = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
arm.mem_map(base, 0x200000)
arm.mem_map(stop, 4096)
for segment in elf.iter_segments():
    if segment['p_type'] == 'PT_LOAD':
        arm.mem_write(base + segment['p_vaddr'], segment.data())
rel = elf.get_section_by_name('.rela.dyn')
if rel:
    for r in rel.iter_relocations():
        assert r['r_info_type'] == 1027
        arm.mem_write(base+r['r_offset'],struct.pack('<Q',base+r['r_addend']))
pe = pefile.PE(str(B.ROOT/'generated/input/SimsCS.exe'), fast_load=True)
x86 = Uc(UC_ARCH_X86, UC_MODE_32)
x86.mem_map(0x770000, 0x10000)
x86.mem_write(0x770000, pe.get_data(0x770000-pe.OPTIONAL_HEADER.ImageBase,0x10000))
x86.mem_map(stop,4096)
for uc, offset in ((x86,0),(arm,guest)):
    uc.mem_map(offset+0x10000,0x2F0000)
def write(at, data):
    x86.mem_write(at,data)
    arm.mem_write(guest+at,data)

obj,key,sp,nodes,rows,ext = 0x10000,0x11000,0x18000,0x20000,0x80000,0x200000
rng = random.Random(0x779080)
regs = [getattr(X, 'UC_X86_REG_'+r) for r in ('EAX','ECX','EDX','ESP','EBX','ESI','EDI','EBP')]
cases = hits = misses = extended = 0
def check(query, f1, f2, buckets=1):
    global cases, hits, misses
    initial = [rng.getrandbits(32) for _ in regs]
    initial[1],initial[3] = obj,sp
    state=bytearray(rng.randbytes(64))
    for k,v in ((4,rows),(16,ext),(28,nodes),(40,buckets)):
        struct.pack_into('<I',state,k,v)
    write(obj,bytes(state))
    write(key,struct.pack('<4I',*query))
    write(sp-64,rng.randbytes(64)+struct.pack('<4I',stop,key,f1,f2))
    for reg,v in zip(regs,initial): x86.reg_write(reg,v)
    x86.reg_write(X.UC_X86_REG_EFLAGS,0x202)
    arm.mem_write(base+symbols['g_m'],struct.pack('<8I',*initial)+bytes(32))
    arm.reg_write(A.UC_ARM64_REG_LR,stop)
    arm.reg_write(A.UC_ARM64_REG_SP,base+0x1f0000)
    x86.emu_start(0x779080,stop,count=100000)
    arm.emu_start(base+symbols['check'],stop,count=100000)
    assert x86.reg_read(X.UC_X86_REG_EIP)==arm.reg_read(A.UC_ARM64_REG_PC)==stop
    result=struct.unpack('<8I',arm.mem_read(base+symbols['g_m'],32))
    expected=tuple(x86.reg_read(reg) for reg in regs)
    assert result==expected,(query,f1,f2,result,expected)
    assert not (arm.reg_read(A.UC_ARM64_REG_X0)^x86.reg_read(X.UC_X86_REG_EFLAGS))&0x8d5
    for at,n in ((sp-64,80),(obj,64),(key,16)):
        assert x86.mem_read(at,n)==arm.mem_read(guest+at,n),(query,f1,f2,hex(at))
    cases+=1
    hits+=bool(result[0])
    misses+=not result[0]

lots=Path('C:/Games/The Sims 2/Castaway Stories/TSData/Res/UserData/Neighborhoods/N001/Lots')
for filename in ('N001_Lot1.package','N001_Lot10.package'):
    pkg=Package(lots/filename)
    by_group=defaultdict(list)
    for e in pkg.entries:
        by_group[e['type'],e['group']].append(e)
    rowdata,extdata,nodedata=bytearray(),bytearray(),bytearray()
    for slot,((t,g),entries) in enumerate(by_group.items()):
        nodedata+=struct.pack('<4I',t,g,len(rowdata)//16,slot+1 if slot+1<len(by_group) else 0xffffffff)
        for e in sorted(entries,key=lambda e:(e['resource'],e['instance'])):
            size=e['size']
            usize=pkg.compressed.get(pkg.key(e),size)
            if size>=65535 or usize>=65536:
                length,expanded=65535,len(extdata)//8
                extdata+=struct.pack('<2I',size,usize)
                extended+=1
            else:
                length,expanded=size,usize
            rowdata+=struct.pack('<3I2H',e['instance'],e['resource'],e['offset'],length,expanded)
    nodedata+=struct.pack('<4I',0,0,len(rowdata)//16,0xffffffff)
    write(nodes,bytes(nodedata))
    write(rows,bytes(rowdata))
    write(ext,bytes(extdata))
    for e in pkg.entries:
        t,g,low,high=pkg.key(e)
        for h,a,b in ((high,0,0),(0,1,0),(high or 1,0,1),(high^1,0,0)):
            check((t,g,low,h),a,b)
    check((0,0,0,0),0,0)
    check((0,0,0,0),0,0,0)
# Two actual bucket slots, a wrapping type+group sum, repeated low words,
# and duplicate exact keys distinguish exact-first from first wildcard.
write(nodes, struct.pack('<12I', 0xffffffff,1,0,0xffffffff, 3,2,4,0xffffffff, 0,0,6,0xffffffff))
write(rows, b''.join(struct.pack('<IIIHH',low,high,100+i,12,16) for i,(low,high) in
                     enumerate(((9,0),(7,1),(7,1),(7,2),(7,0),(7,4)))))
for t,g in ((0xffffffff,1),(3,2),(1,3),(3,4)):
    for lo in (7,9,10):
        for hi in (0,1,2,3,4,0xdeadbeef):
            for f1 in (0,0x100,0x201):
                for f2 in (0,0x100,0x201):
                    check((t,g,lo,hi),f1,f2,2)
assert hits and misses and extended
print(f'PASS DBPF {cases} whole-call x86/ARM64 queries, {hits} hits, {misses} misses, {extended} extended rows; all GPRs, flags, stack and object bytes')
