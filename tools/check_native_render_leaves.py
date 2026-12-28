"""Compare the two native render leaves with the lifted originals (ARM64), plus a CPU microbenchmark for a device.

The 8192 comparisons run here in Unicorn, on the same objects that go into the device executable.
--serial also runs that executable on a phone: the same comparisons and the paired timing. The
original x86 oracle remains check_native_lookup.py. This measures two kernels, not game FPS.
"""
import argparse
import io
import json
import re
import struct
import subprocess

from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM
from unicorn import arm64_const as A

import build_android as B

OUT = B.ROOT / 'build/test/native-render-leaves'
NAMES = ('sub_A0ADFAE0', 'sub_A052F900')

HARNESS = r'''
#include "host.h"
#include <assert.h>
#include <sys/mman.h>
#include <time.h>
recomp_machine_t g_m;
/* 0.6-dev runtime state the lifted bodies reference: the indirect-call record and
 * the dispatch resolve (which must never run here — a dispatch outside RECOMP_RETADDR
 * would mean a bare host call of lifted code, so trap). */
uint32_t g_icall_trace[ICALL_TRACE_SIZE],g_icall_from[ICALL_TRACE_SIZE],g_icall_trace_idx,g_icall_count;
recomp_func_t void_resolve(uint32_t va){(void)va;__builtin_trap();}
void sub_A0ADFAE0(void),sub_A052F900(void),native_material(void),native_attribute(void);
static uint32_t seed=0xADFAE052u;
static uint32_t random_word(void){seed^=seed<<13;seed^=seed>>17;seed^=seed<<5;return seed;}
static uint32_t flags(void){return recomp_eflags(g_flag_k,g_flag_a,g_flag_b,g_flag_cf,1)&0x8D5;}
static void setup(unsigned kind,unsigned which){
 memset(&g_m,0,sizeof g_m);
 uint32_t *r=&g_m.m_eax;for(unsigned i=0;i<8;++i)r[i]=random_word();
 g_ecx=0x11000;g_esp=0x80000;MEM32(g_esp)=RECOMP_RETADDR;/* lifted body: host-call entry convention */
 if(!kind){
  MEM8(0x11004)=which%7?1:0;MEM32(0x11028)=0x12000;MEM32(0x1102C)=0x12010;
  MEM32(g_esp+4)=which%9;
  for(unsigned i=0;i<4;++i){MEM32(0x12000+4*i)=i%3?0x14000:0;}
  MEM32(0x14014)=0x18000;MEM32(0x14028)=which%2?15:16;
 }else MEM32(g_esp+4)=which%117;
}
static uint64_t now(void){struct timespec t;assert(!clock_gettime(CLOCK_THREAD_CPUTIME_ID,&t));return (uint64_t)t.tv_sec*1000000000ull+t.tv_nsec;}
typedef void (*function)(void);
static uint64_t measure(function f,unsigned kind,unsigned n){
 setup(kind,1);uint32_t checksum=0;uint64_t start=now();
 for(unsigned i=0;i<n;++i){g_ecx=0x11000;g_esp=0x80000;MEM32(g_esp)=RECOMP_RETADDR;MEM32(0x80004)=i%16;f();checksum+=g_eax;}
 uint64_t elapsed=now()-start;printf("%u ",checksum);return elapsed;
}
/* The first case that differs, or `until`: both the device run and the PC emulation use this loop. */
unsigned compare(unsigned kind,unsigned from,unsigned until){
 function original[2]={sub_A0ADFAE0,sub_A052F900},native[2]={native_material,native_attribute};
 for(unsigned i=from;i<until;++i){
  setup(kind,i);recomp_machine_t before=g_m;
  original[kind]();recomp_machine_t expected=g_m;uint32_t expected_flags=flags();
  g_m=before;native[kind]();
  if(memcmp(&g_m,&expected,32)||flags()!=expected_flags)return i;
 }
 return until;
}
void fill(void){for(unsigned i=0;i<0x10000;i+=4)MEM32(0x10000+i)=random_word();}
#ifndef LEAF_EMULATED
int main(void){
 void *p=mmap((void *)(VOID_GUEST_BASE+0x10000),0xF0000,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS|MAP_FIXED_NOREPLACE,-1,0);
 assert(p==(void *)(VOID_GUEST_BASE+0x10000));
 fill();
 function original[2]={sub_A0ADFAE0,sub_A052F900},native[2]={native_material,native_attribute};
 for(unsigned kind=0;kind<2;++kind)assert(compare(kind,0,4096)==4096);
 puts("PASS 8192 ARM64 original/native cases: all GPRs and arithmetic flags");
 for(unsigned kind=0;kind<2;++kind)for(unsigned pair=0;pair<8;++pair){
  unsigned first=pair&1;
  uint64_t a,b;
  printf("pair %u kind %u order %s checksums ",pair,kind,first?"BA":"AB");
  if(!first){a=measure(original[kind],kind,2000000);b=measure(native[kind],kind,2000000);}
  else{b=measure(native[kind],kind,2000000);a=measure(original[kind],kind,2000000);}
  printf("original_ns %llu native_ns %llu\n",(unsigned long long)a,(unsigned long long)b);
 }
 return 0;
}
#else
void *memset(void *d,int v,size_t n){unsigned char *p=d;while(n--)*p++=(unsigned char)v;return d;}
void *memcpy(void *d,const void *s,size_t n){unsigned char *p=d;const unsigned char *q=s;while(n--)*p++=*q++;return d;}
int memcmp(const void *a,const void *b,size_t n){const unsigned char *p=a,*q=b;for(;n--;++p,++q)if(*p!=*q)return *p-*q;return 0;}
#endif
'''


def emulate(binary):
    """Run fill() and compare() of the freestanding build; 4096 cases of each leaf."""
    elf = ELFFile(io.BytesIO(binary.read_bytes()))
    symbols = {s.name: s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
    base, guest, stack, stop = 0x10000000, 0x2000000000, 0x50000000, 0x60000000
    arm = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for at, length in ((base, 0x200000), (stack, 0x10000), (stop, 0x1000), (guest + 0x10000, 0xF0000)):
        arm.mem_map(at, length)
    for segment in elf.iter_segments():
        if segment['p_type'] == 'PT_LOAD':
            arm.mem_write(base + segment['p_vaddr'], segment.data())
    relocations = elf.get_section_by_name('.rela.dyn')
    for r in relocations.iter_relocations() if relocations else ():
        assert r['r_info_type'] == 1027
        arm.mem_write(base + r['r_offset'], struct.pack('<Q', base + r['r_addend']))
    arm.reg_write(A.UC_ARM64_REG_TPIDR_EL0, stack + 0x100)

    def call(name, *values):
        for register, value in zip((A.UC_ARM64_REG_X0, A.UC_ARM64_REG_X1, A.UC_ARM64_REG_X2), values):
            arm.reg_write(register, value)
        arm.reg_write(A.UC_ARM64_REG_SP, stack + 0xF000)
        arm.reg_write(A.UC_ARM64_REG_LR, stop)
        arm.emu_start(base + symbols[name], stop, count=200000000)
        assert arm.reg_read(A.UC_ARM64_REG_PC) == stop, name + ' did not return'
        return arm.reg_read(A.UC_ARM64_REG_W0)

    call('fill')
    for kind, name in enumerate(NAMES):
        first = call('compare', kind, 0, 4096)
        assert first == 4096, f'{name}: case {first} differs from the lifted original'
    return 4096 * len(NAMES)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--serial')
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    bodies = []
    for name in NAMES:
        filename = 'sims2_' + f'{int(name[4:], 16) & ~0x7FFF:08X}' + '.c'
        source = (B.ROOT / 'generated/sims2-x86' / filename).read_bytes()
        match = re.search(rb'void ' + name.encode() + rb'\(void\) \{.*?\n\}', source, re.S)
        assert match, name
        bodies.append(match.group() + b'\n')
    generated = OUT / 'original.c'
    generated.write_bytes(b'#include "recomp_types.h"\n' + B.localize_registers(b''.join(bodies)))
    harness = OUT / 'probe.c'
    harness.write_text(HARNESS, encoding='utf-8')
    common = ['--target=aarch64-linux-android29', '-O2', '-fno-strict-aliasing', '-fwrapv',
              '-ffp-contract=off', '-fno-math-errno', '-fPIC', '-ffunction-sections', '-fdata-sections',
              '-Iandroid/runtime', '-Iandroid/host']
    profile = B.default_profile() or B.ROOT / 'build/pgo/legacy.profdata'
    profile_flags = ['-fprofile-instr-use=' + profile.as_posix(), '-Wno-profile-instr-unprofiled'] if profile.is_file() else []
    commands = [
        [str(B.CLANG), *common, '-DRECOMP_GENERATED_CODE', '-DRECOMP_LOCAL_REGS', '-DRECOMP_PLAIN_MEMORY',
         *profile_flags, '-w', '-c', str(generated), '-o', str(OUT / 'original.o')],
        [str(B.CLANG), *common, '-DS2_NATIVE_LEAF_BENCHMARK', '-Dsub_A0ADFAE0=native_material', '-Dsub_A052F900=native_attribute',
         '-c', 'android/host/sims2_fast.c', '-o', str(OUT / 'native.o')],
        [str(B.CLANG), *common, str(harness), str(OUT / 'original.o'), str(OUT / 'native.o'),
         '-Wl,--gc-sections', '-o', str(OUT / 'probe')],
        [str(B.CLANG), *common, '-DLEAF_EMULATED', '-fno-builtin', '-fno-stack-protector', '-nostdlib', str(harness),
         str(OUT / 'original.o'), str(OUT / 'native.o'), '-Wl,--gc-sections,-e,compare,-u,fill', '-o', str(OUT / 'emulated.elf')],
    ]
    for command in commands:
        subprocess.run(command, cwd=B.ROOT, check=True)
    cases = emulate(OUT / 'emulated.elf')
    print(f'PASS {cases} original/native cases in ARM64 emulation: all GPRs and arithmetic flags')
    result = {'status': 'PASS', 'emulated_cases': cases, 'device': None, 'api': 29, 'commands': commands,
              'default_native': ['sub_A0ADFAE0', 'sub_A052F900'], 'diagnostic_only': [],
              'binary_sha256': B.sha_file(OUT / 'probe'), 'native_source_sha256': B.sha_file(B.ROOT / 'android/host/sims2_fast.c'),
              'original_source_sha256': B.sha_file(generated), 'pgo_sha256': B.sha_file(profile) if profile_flags else None,
              'limits': 'Two isolated integer kernels; no game FPS, RAM or renderer speedup is established.'}
    if args.serial:
        adb = ['adb', '-s', args.serial]
        remote = '/data/local/tmp/sims2-native-leaves'
        subprocess.run(adb + ['push', str(OUT / 'probe'), remote], check=True)
        subprocess.run(adb + ['shell', 'chmod', '755', remote], check=True)
        run = subprocess.run(adb + ['shell', remote], text=True, capture_output=True, timeout=90)
        (OUT / 'device.log').write_text(run.stdout + run.stderr, encoding='utf-8')
        assert run.returncode == 0, run.stdout + run.stderr
        assert 'PASS 8192 ARM64' in run.stdout
        measurements = [tuple(map(int, row)) for row in re.findall(r'kind (\d).*original_ns (\d+) native_ns (\d+)', run.stdout)]
        assert len(measurements) == 16, run.stdout
        result.update(device='PASS', cases=8192, pairs=measurements)
        print(run.stdout)
    (OUT / 'result.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
