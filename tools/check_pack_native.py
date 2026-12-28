"""The package (QFS) compressor with its native body against the original x86, in ARM64/ARMv7 Unicorn.

Runs the whole compressor: the original machine code on one side, its lifted body with the production kernel of
android/host/sims2_load.c on the other. Compares the result, the complete destination buffer and the source, and
reads every stream back with the original decoder's algorithm (tools/dbpf.py). Then rules of the kernel are broken one by one; every such fault must be detected.
"""
import argparse
import io
import random
import re
import struct
import subprocess
import time
from pathlib import Path

import pefile
from elftools.elf.elffile import ELFFile
from unicorn import Uc, UcError, UC_ARCH_ARM, UC_ARCH_ARM64, UC_ARCH_X86, UC_HOOK_CODE, UC_MODE_32, UC_MODE_ARM
from unicorn import arm_const as R, arm64_const as A, x86_const as X
import build_android as B
from dbpf import Package, _qfs_decode

ROOT = B.ROOT
STOP, SRC, DST, HEAD, PREV, STACK = 0x7EAD0000, 0x02000000, 0x02400000, 0x02A00000, 0x02B00000, 0x02E00000
SP = STACK + 0x8000
SPACE = STACK + 0x10000 - SRC
# entry: image, generated file, edition, prefix kernel, {callee: kind}; "std" callees remove their argument.
CDECL = {'memcpy': 'memcpy', 'malloc': 'malloc', 'free': 'free'}
TARGETS = {
    0x00DE4407: ('SimsPS', 'petstories/petstories-x86/petstories_00DE0000.c', 'ps', 0x00DE43DF,
                 {0x00C9163C: 'malloc', 0x00C91524: 'free', 0x00C8F650: 'memcpy'}),
    0x00E50C26: ('SimsCS', 'castaway-x86/castaway_00E50000.c', 'cs', 0x00E50BFE, None),
    0x00D73BAD: ('SimsLS', None, 'ls', 0x00D73B85, None),
    0xA09CC611: ('Sims2EP9', 'sims2-x86/sims2_A09C8000.c', 'base', 0xA0896960,
                 {0xA0831A6F: 'malloc', 0xA0831A54: 'free', 0xA08264A0: 'memcpy'}),
    0xA09CF4F3: ('Sims2EP9', 'sims2-x86/sims2_A09C8000.c', 'base', 0xA0896960,
                 {0xA0831A6F: 'malloc', 0xA0831A54: 'free', 0xA08264A0: 'memcpy'}),
    0xA089698A: ('Sims2EP9', 'sims2-x86/sims2_A0890000.c', 'base', 0xA0896960,
                 {0xA087DA65: 'malloc_std', 0xA087DA72: 'free_std', 0xA08264A0: 'memcpy', 0xA08281E0: 'memset'}),
}
FAULTS = [
    ('a later candidate of equal saving wins', 'pack_cost(distance, need) <= saving', 'pack_cost(distance, need) < saving'),
    ('distance bound 0x400 off by one', 'distance < 0x400 && length', 'distance <= 0x400 && length'),
    ('distance bound 0x4000 off by one', 'distance < 0x4000 && length', 'distance <= 0x4000 && length'),
    ('length bound 10 off by one', 'length <= 10 ?', 'length <= 11 ?'),
    ('length bound 0x43 off by one', 'length <= 0x43 ?', 'length <= 0x42 ?'),
    ('chain ends one step early', 'while (at >= limit) {', 'while (at > limit) {'),
    ('window one byte short', '? pos - (PACK_WINDOW - 1) : 0;', '? pos - (PACK_WINDOW - 2) : 0;'),
    ('need not renewed with the distance', 'if (at < bound) {', 'if (bound == pos) {'),
    ('search stops after the first match', 'bound = pos;             /* a new need */', 'break;'),
    ('quick mode enters every byte', 'i < (quick ? 1 : length)', 'i < length'),
    ('literal run of 0x70 split', 'run > 0x70 ? 0x70', 'run >= 0x70 ? 0x6C'),
    ('last run lost one literal', 'run += left + (int32_t)f->tail;', 'run += left + (int32_t)f->tail - 1;'),
]


def lifted_file(name, entry):
    if name:
        return ROOT / 'generated' / name
    word = b'void sub_%08X(void) {' % entry
    for path in sorted((ROOT / 'generated/lifestories/lifestories-x86').glob('*.c')):
        if word in path.read_bytes():
            return path
    raise SystemExit('no lifted body for %08X' % entry)


def body(path, entry):
    text = path.read_text(encoding='latin1')
    at = text.index('void sub_%08X(void) {' % entry)
    return text[at:text.index('\n}\n', at) + 3]


def callees(entry, text, given):
    """Castaway's and Life Stories' callees stand in the same order as Pet Stories' (identical code)."""
    calls = [int(v, 16) for v in re.findall(r'RECOMP_CALL\(sub_([0-9A-F]{8})\)', text)]
    if given:
        return given
    kinds = [TARGETS[0x00DE4407][4].get(v, 'prefix') for v in callees.reference]
    assert len(kinds) == len(calls)
    result = {}
    for va, kind in zip(calls, kinds):
        assert result.setdefault(va, kind) == kind
    return {va: kind for va, kind in result.items() if kind != 'prefix'}


STUBS = {
    'memcpy': 'uint32_t sp=g_esp,d=MEM32(sp+4),s=MEM32(sp+8),n=MEM32(sp+12);for(uint32_t i=0;i<n;++i)MEM8(d+i)=MEM8(s+i);g_eax=d;g_ecx=g_edx=0xCCCCCCCC;g_esp+=4;',
    'memset': 'uint32_t sp=g_esp,d=MEM32(sp+4),s=MEM32(sp+8),n=MEM32(sp+12);for(uint32_t i=0;i<n;++i)MEM8(d+i)=(uint8_t)s;g_eax=d;g_ecx=g_edx=0xCCCCCCCC;g_esp+=4;',
    'malloc': 'g_eax=MEM32(g_esp+4)==0x40000u?0x%Xu:0x%Xu;g_ecx=g_edx=0xCCCCCCCC;g_esp+=4;' % (HEAD, PREV),
    'free': 'g_eax=g_ecx=g_edx=0xCCCCCCCC;g_esp+=4;',
}
STUBS['malloc_std'] = STUBS['malloc'][:-len('g_esp+=4;')] + 'g_esp+=8;'
STUBS['free_std'] = STUBS['free'][:-len('g_esp+=4;')] + 'g_esp+=8;'


class Native:
    def __init__(self, abi, entry, out, kernel_text, search=True):
        image, name, edition, prefix, given = TARGETS[entry]
        self.abi, self.entry = abi, entry
        text = body(lifted_file(name, entry), entry)
        self.calls = callees(entry, text, given)
        kernel = {'ps': 'sub_00E50BFE', 'ls': 'sub_00E50BFE', 'cs': 'sub_00E50BFE', 'base': 'sub_A0896960'}[edition]
        define = {'ps': '#define VOID_PETSTORIES 1\n', 'ls': '#define VOID_LIFESTORIES 1\n', 'cs': '#define VOID_HAS_CASTAWAY 1\n', 'base': ''}[edition]
        tag = '%s-%08X' % (abi, entry)
        (out / ('kernel-%s.c' % tag)).write_text(kernel_text, encoding='utf-8')
        # Production kernel as it is; the edition's own names come from edition_va.h.
        (out / ('host-%s.c' % tag)).write_text(define + '#include "host.h"\n#include "kernel-%s.c"\n' % tag + '''
recomp_machine_t g_m;
uint32_t s2_arm32_image_delta;
unsigned yields, fallbacks;
static void on_yield(void) { ++yields; }
void (*recomp_yield_hook)(void) = on_yield;
void void_log(const char *f, ...) {}
void __aeabi_memcpy(void *d, const void *s, size_t n) { volatile char *x = d; const char *y = s; while (n--) *x++ = *y++; }
int memcmp(const void *a, const void *b, size_t n) { const uint8_t *x = a, *y = b; while (n && *x == *y) ++x, ++y, --n; return n ? *x - *y : 0; }
void *memcpy(void *d, const void *s, size_t n) { volatile char *x = d; const char *y = s; while (n--) *x++ = *y++; return d; }
int strcmp(const char *a, const char *b) { while (*a && *a == *b) ++a, ++b; return *a - *b; }
int __system_property_get(const char *n, char *v) { %s return 1; }
int void_vm_readable(uint32_t a, uint32_t n) { return a >= 0x%Xu && (uint64_t)a + n <= 0x%Xu; }
void sub_A0896960_lifted(void) { __builtin_trap(); }
void sub_A0845760_lifted(void) { __builtin_trap(); }
#undef sub_00E50BFE
#undef sub_00E50BFE_lifted
#undef sub_00D148B0
#undef sub_00D148B0_lifted
void sub_%08X_lifted(void) { ++fallbacks; __builtin_trap(); }
void sub_00D148B0_lifted(void) { __builtin_trap(); }
void sub_00C95806_lifted(void) { __builtin_trap(); }
''' % ('' if search else '__builtin_strcpy(v, "original");', SRC, SRC + SPACE, prefix if edition != 'base' else 0x00E50BFE), encoding='utf-8')
        stubs = ''.join('void sub_%08X(void) { %s }\n' % (va, STUBS[kind]) for va, kind in self.calls.items())
        (out / ('lifted-%s.c' % tag)).write_text(
            '#define RECOMP_GENERATED_CODE\n#define RECOMP_PLAIN_MEMORY 1\n#include "recomp_types.h"\n#undef RECOMP_RET_JUMP\n#define RECOMP_RET_JUMP(x) __builtin_trap()\n'
            'void sub_%08X(void);\n' % prefix + stubs + text +
            '\nvoid check(void) { sub_%08X(); }\n' % entry, encoding='utf-8')
        target = 'aarch64-linux-android30' if abi == 'arm64' else 'armv7a-linux-androideabi30'
        flags = ['-mno-outline-atomics'] if abi == 'arm64' else ['-mthumb', '-mfpu=neon']
        host = (ROOT / 'android/host').as_posix()
        binary = out / ('probe-%s.elf' % tag)
        subprocess.run([str(B.CLANG), '--target=' + target, '-O2', *flags, '-w', '-ffunction-sections', '-fdata-sections',
                        '-fno-stack-protector', '-nostdlib', '-I' + (ROOT / 'android/runtime').as_posix(), '-I' + host,
                        '-I' + str(out), '-Wl,--gc-sections,-e,check,--unresolved-symbols=ignore-all',
                        str(out / ('host-%s.c' % tag)), str(out / ('lifted-%s.c' % tag)), '-o', str(binary)], check=True)
        elf = ELFFile(io.BytesIO(binary.read_bytes()))
        self.symbols = {s.name: s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
        self.offset = 0x2000000000 if abi == 'arm64' else 0
        self.base = 0x10000000
        self.uc = Uc(UC_ARCH_ARM64 if abi == 'arm64' else UC_ARCH_ARM, UC_MODE_ARM)
        self.uc.mem_map(self.base, 0x400000)
        self.uc.mem_map(STOP, 4096)
        self.uc.mem_map(self.offset + SRC, SPACE)
        for segment in elf.iter_segments():
            if segment['p_type'] == 'PT_LOAD':
                self.uc.mem_write(self.base + segment['p_vaddr'], segment.data())
        wide = abi == 'arm64'
        rel = elf.get_section_by_name('.rela.dyn' if wide else '.rel.dyn')
        for r in rel.iter_relocations() if rel else ():
            assert r['r_info_type'] == (1027 if wide else 23), r
            at = self.base + r['r_offset']
            addend = r['r_addend'] if wide else struct.unpack('<I', self.uc.mem_read(at, 4))[0]
            self.uc.mem_write(at, struct.pack('<Q' if wide else '<I', self.base + addend))
        assert not [r for n in ('.rela.plt', '.rel.plt') if elf.get_section_by_name(n) for r in elf.get_section_by_name(n).iter_relocations()], 'unresolved call'

    def word(self, name):
        return struct.unpack('<I', self.uc.mem_read(self.base + self.symbols[name], 4))[0]

    def run(self, data, quick, garbage):
        u, o = self.uc, self.offset
        u.mem_write(o + SRC, garbage[:len(data) + 4096])
        u.mem_write(o + SRC, data)
        u.mem_write(o + DST, b'\xA5' * capacity(data))
        u.mem_write(o + STACK, garbage[:0x10000])
        u.mem_write(o + SP, struct.pack('<6I', 0xDEAD0000 if RETADDR is None else RETADDR, SRC, len(data), DST, 0x20000, quick))
        u.mem_write(self.base + self.symbols['g_m'], struct.pack('<8I', 1, 2, 3, SP, 5, 6, 7, 8) + bytes(64))
        if self.abi == 'arm64':
            u.reg_write(A.UC_ARM64_REG_CPACR_EL1, 3 << 20)
            u.reg_write(A.UC_ARM64_REG_LR, STOP); u.reg_write(A.UC_ARM64_REG_SP, self.base + 0x3F0000)
        else:
            u.reg_write(R.UC_ARM_REG_C1_C0_2, 0xF << 20); u.reg_write(R.UC_ARM_REG_FPEXC, 0x40000000)
            u.reg_write(R.UC_ARM_REG_LR, STOP); u.reg_write(R.UC_ARM_REG_SP, self.base + 0x3F0000)
        at = self.base + self.symbols['check']
        started = time.perf_counter()
        u.emu_start(at, STOP)
        self.seconds = time.perf_counter() - started
        regs = struct.unpack('<8I', u.mem_read(self.base + self.symbols['g_m'], 32))
        return regs, bytes(u.mem_read(o + DST, capacity(data))), bytes(u.mem_read(o + SRC, len(data)))


class Original:
    def __init__(self, entry, calls):
        image = TARGETS[entry][0]
        pe = pefile.PE(str(ROOT / 'original' / (image + '.exe')), fast_load=True)
        base = pe.OPTIONAL_HEADER.ImageBase
        self.uc, self.entry = Uc(UC_ARCH_X86, UC_MODE_32), entry
        prefix = TARGETS[entry][3]
        for page in sorted({(va & ~4095) + 4096 * i for va in (entry, prefix, *calls) for i in range(2)}):
            self.uc.mem_map(page, 4096)
            self.uc.mem_write(page, pe.get_data(page - base, 4096))
        self.uc.mem_map(STOP, 4096)
        self.uc.mem_map(SRC, SPACE)
        for va, kind in calls.items():
            self.uc.hook_add(UC_HOOK_CODE, self.call, kind, va, va)

    def call(self, uc, address, size, kind):
        sp = uc.reg_read(X.UC_X86_REG_ESP)
        ret, a, b, n = struct.unpack('<4I', uc.mem_read(sp, 16))
        result = 0xCCCCCCCC
        if kind == 'memcpy' and n: uc.mem_write(a, bytes(uc.mem_read(b, n)))
        elif kind == 'memset': uc.mem_write(a, bytes([b & 255]) * n)
        if kind.startswith('mem'): result = a
        if kind.startswith('malloc'): result = HEAD if a == 0x40000 else PREV
        uc.reg_write(X.UC_X86_REG_EAX, result)
        uc.reg_write(X.UC_X86_REG_ECX, 0xCCCCCCCC); uc.reg_write(X.UC_X86_REG_EDX, 0xCCCCCCCC)
        uc.reg_write(X.UC_X86_REG_ESP, sp + (8 if kind.endswith('_std') else 4))
        uc.reg_write(X.UC_X86_REG_EIP, ret)

    REGS = [getattr(X, 'UC_X86_REG_' + r) for r in ('EAX', 'ECX', 'EDX', 'ESP', 'EBX', 'ESI', 'EDI', 'EBP')]

    def run(self, data, quick, garbage):
        u = self.uc
        u.mem_write(SRC, garbage[:len(data) + 4096])
        u.mem_write(SRC, data)
        u.mem_write(DST, b'\xA5' * capacity(data))
        u.mem_write(STACK, garbage[:0x10000])
        u.mem_write(SP, struct.pack('<6I', STOP, SRC, len(data), DST, 0x20000, quick))
        for reg, value in zip(self.REGS, (1, 2, 3, SP, 5, 6, 7, 8)):
            u.reg_write(reg, value)
        started = time.perf_counter()
        u.emu_start(self.entry, STOP)
        self.seconds = time.perf_counter() - started
        return tuple(u.reg_read(r) for r in self.REGS), bytes(u.mem_read(DST, capacity(data))), bytes(u.mem_read(SRC, len(data)))


def capacity(data):
    return len(data) * 3 // 2 + 1024 + 64


def cases(rng, packages, limit):
    """(name, data, quick)"""
    yield 'empty', b'', 0
    for n in (1, 2, 3, 4, 5, 6, 7, 8, 11, 12, 67, 68, 69, 112, 113, 1027, 1028, 1029, 1032):
        yield 'zeros %d' % n, bytes(n), n & 1
        yield 'random %d' % n, rng.randbytes(n), 0
    for letters in (2, 3, 5, 17):
        yield 'alphabet %d' % letters, bytes(rng.choices(range(letters), k=20000)), 0
        yield 'alphabet %d quick' % letters, bytes(rng.choices(range(letters), k=20000)), 1
    # Matches of every cost class and of lengths and distances around its bounds.
    for _ in range(12):
        data = bytearray(rng.randbytes(700))
        while len(data) < 60000:
            distance = min(len(data), rng.choice((1, 2, 3, 0x3FF, 0x400, 0x401, 0x402, 0x3FFF, 0x4000, 0x4001, 0x4002, rng.randrange(1, len(data) + 1))))
            length = rng.choice((3, 4, 5, 9, 10, 11, 12, 66, 67, 68, 69, rng.randrange(3, 1100)))
            for _ in range(length): data.append(data[-distance])
            if rng.random() < .6: data += rng.randbytes(rng.choice((1, 2, 3, 4, 5)))
        yield 'bounds', bytes(data), rng.random() < .25
    # A window that slides past 0x1FFFF: matches exactly at its edge.
    for shift in (-2, -1, 0, 1, 2):
        head = rng.randbytes(600)
        yield 'window %d' % shift, rng.randbytes(3000) + head + bytes(rng.choices(range(200, 256), k=0x20000 - 600 + shift)) + head + rng.randbytes(50), 0
    count = 0
    for path in packages:
        package = Package(path)
        entries = list(package.entries)
        rng.shuffle(entries)
        taken = 0
        for entry in entries:
            try:
                data = package.read(entry)
            except Exception:
                continue
            if not 50 <= len(data) <= limit: continue
            yield '%s #%d' % (Path(path).name, count), data, len(data) > 250000
            count += 1; taken += 1
            if taken >= cases.per_package: break
cases.per_package = 6


def compare(entry, abi, native, original, items, rng, stop_early=False):
    bad, done, size, spent = [], 0, 0, [0., 0.]
    for name, data, quick in items:
        garbage = rng.randbytes(1 << 16) * 5
        garbage += garbage * (len(data) // len(garbage) + 1)
        want = original.run(data, int(quick), garbage)
        try:
            got = native.run(data, int(quick), garbage)
        except UcError as error:
            bad.append((name, len(data), str(error)))
            break
        # eax, esp, ebx, esi, edi, ebp; ecx/edx are the callee's to lose.
        keep = lambda r: (r[0], r[3], *r[4:8])
        same = keep(want[0]) == keep(got[0]) and want[1] == got[1] and want[2] == got[2] == data
        n = want[0][0]
        if same and data and not stop_early:
            header = bytes([0, 0, 0, 0, 0x10, 0xFB]) + len(data).to_bytes(3, 'big')
            same = _qfs_decode(header + want[1][:n]) == data
        done += 1; size += len(data); spent[0] += original.seconds; spent[1] += native.seconds
        if not same:
            bad.append((name, len(data), n, got[0][0]))
            if stop_early: break
    return bad, done, size, spent


RETADDR = None


def main():
    global RETADDR
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'build/test/pack-search')
    parser.add_argument('--package', action='append', default=[], help='DBPF file whose resources are compressed again')
    parser.add_argument('--per-package', type=int, default=6)
    parser.add_argument('--limit', type=int, default=400000)
    parser.add_argument('--abi', choices=('arm64', 'arm32'), action='append')
    parser.add_argument('--entry', type=lambda v: int(v, 16), action='append')
    parser.add_argument('--no-faults', action='store_true')
    args = parser.parse_args()
    args.output = args.output.resolve(); args.output.mkdir(parents=True, exist_ok=True)
    cases.per_package = args.per_package
    types = (ROOT / 'android/runtime/recomp_types.h').read_text(encoding='utf-8')
    RETADDR = int(re.search(r'#define\s+RECOMP_RETADDR\s+\(?(0x[0-9A-Fa-f]+)', types)[1], 16)
    reference = body(lifted_file(TARGETS[0x00DE4407][1], 0x00DE4407), 0x00DE4407)
    callees.reference = [int(v, 16) for v in re.findall(r'RECOMP_CALL\(sub_([0-9A-F]{8})\)', reference)]
    kernel = (ROOT / 'android/host/sims2_load.c').read_text(encoding='utf-8')
    failed = False
    for entry in args.entry or TARGETS:
        for abi in args.abi or ('arm64', 'arm32'):
            native = Native(abi, entry, args.output, kernel)
            original = Original(entry, native.calls)
            rng = random.Random(entry)
            bad, done, size, spent = compare(entry, abi, native, original, cases(rng, args.package, args.limit), rng)
            print(f"{'FAIL' if bad else 'PASS'} {entry:08X} {abi}: {done} inputs, {size} bytes, {native.word('yields')} yields; "
                  f"emulated: original {spent[0]:.1f} s, port {spent[1]:.1f} s", *bad[:5], flush=True)
            failed |= bool(bad)
    if not args.no_faults:
        for name, old, new in FAULTS:
            assert kernel.count(old) == 1, old
            native = Native('arm64', 0x00DE4407, args.output, kernel.replace(old, new))
            original = Original(0x00DE4407, native.calls)
            rng = random.Random(0x00DE4407)
            bad, done, *_ = compare(0x00DE4407, 'arm64', native, original, cases(rng, (), args.limit), rng, True)
            print(f"{'detected' if bad else 'NOT DETECTED'} fault: {name} (input {done})", flush=True)
            failed |= not bad
    print('FAIL' if failed else 'PASS package compressor')
    return failed


if __name__ == '__main__':
    raise SystemExit(main())
