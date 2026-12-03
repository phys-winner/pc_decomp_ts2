"""Independently compare each edition: original PE x86, lift and shared native in Unicorn."""
import hashlib
import io
from collections import Counter
from pathlib import Path
import random
import struct
import subprocess
import sys
import tempfile

import pefile
from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM64, UC_ARCH_X86, UC_MODE_ARM, UC_MODE_32, UC_HOOK_CODE
from unicorn import arm64_const as A, x86_const as X

import argparse
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--game', choices=('base', 'castaway', 'both'), default='both')
parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
for option in ('counts', 'trace', 'off'):
    parser.add_argument('--' + option, action='store_true')
parser.add_argument('--cs-aliases', action='store_true', help='Exercise the original Castaway environment aliases')
args = parser.parse_args()
ROOT = args.root.resolve()
sys.path.insert(0, str(ROOT / 'tools'))
import build_android as B
INPUT_ROOT = next((p for p in (ROOT, *ROOT.parents)
                   if (p / 'generated/input/Sims2EP9.exe').is_file()), ROOT)
IS_BASE = args.game == 'base'
GAME = 'Base' if IS_BASE else 'CS'
ENTRY, RELEASE, GET = (0xA0931546, 0xA0933FEA, 0xA0149CF0) if IS_BASE else (0x006CB7EF, 0x006CA59D, 0x00F5AA70)
THUNK, ADJUST = (0xA0628EBC, 0xA0935C82) if IS_BASE else (0x00525E4E, 0x006D1C6E)
READERS = 8 if IS_BASE else 4
PIN = 0xA0933C35
DTOR, FREE = (0xA01B2CB6, 0xA0824624) if IS_BASE else (0x004921E1, 0x00BDB01F)
EDITION = 'base' if IS_BASE else 'cs'

def c_bindings(text):
    """Instantiate fixture callbacks, resolver and entrypoints for this PE."""
    if not IS_BASE:
        return text
    for old, new in zip(('006CB7EF','006CA59D','00F5AA70','00525E4E','006D1C6E','004921E1','00BDB01F'),
                        (ENTRY, RELEASE, GET, THUNK, ADJUST, DTOR, FREE)):
        text = text.replace(old, f'{new:08X}')
    # Base exercises the actual list destructor, list-node cleanup and sized
    # deallocator wrapper. Only its final CRT free leaf is doubled.
    if 'void sub_A01B2CB6(void) {' in text:
        text = text[:text.index('void sub_A01B2CB6(void) {')] + '''
void sub_A01B2CB6(void), sub_A01AF7EF(void), sub_A0824624(void);
void sub_A082540F(void) { g_esp += 4; }
''' + ''.join(lifted(va) for va in (0xA01AF7EF, FREE, DTOR))
    text = text.replace('static void continuation', 'static void rebound_pin(void) { sub_A0933C35(); }\nstatic void continuation')
    text = text.replace('case 0x18000:', 'case 0xA0933C35: return rebound == 5 ? rebound_pin : sub_A0933C35;\n    case 0x18000:')
    return text
FOREIGN, DROP = 0x18000, 0x18100
STOP, CONT = 0xDEAD0000, 0xDEAD0010
BASE, GUEST = 0x10000000, 0x2000000000
ARENA, SP = 0x20000, 0x38000
REGS = [getattr(X, 'UC_X86_REG_' + r) for r in
        ('EAX', 'ECX', 'EDX', 'ESP', 'EBX', 'ESI', 'EDI', 'EBP')]
RNG = random.Random(ENTRY)
CASES = 1102
LOT_CASE = CASES - 1
# Explicit edge budgets and aliases supplement the independently seeded trees.
SPECIAL = dict(enumerate((
    'empty_zero', 'first_hit_zero', 'miss_zero', 'miss_exact', 'miss_before',
    'shared_list', 'stack_list', 'owner_counter', 'unaligned_list',
    'rebound_getter', 'rebound_thunk', 'rebound_adjust', 'rebound_search', 'rebound_pin',
    'pin_stack', 'empty_overbudget',
), 1010))


def word(n):
    return struct.pack('<I', n)


def lifted(va):
    module = 'sims2' if IS_BASE else 'castaway'
    path = INPUT_ROOT / f'generated/{module}-x86/{module}_{va & ~0x7fff:08X}.c'
    source = path.read_text(encoding='utf-8')
    start = source.index(f'void sub_{va:08X}(void) {{')
    return source[start:source.index('\n}\n', start) + 3]


def build_harness(tmp):
    source = tmp / 'reference.c'
    body = lifted(ENTRY).replace(f'sub_{ENTRY:08X}(void)', f'sub_{ENTRY:08X}_lifted(void)', 1)
    source.write_text(c_bindings(r'''
#define RECOMP_GENERATED_CODE
#define RECOMP_LOCAL_REGS
#include "recomp_types.h"
#include <stdarg.h>
recomp_machine_t g_m;
uint32_t g_enter_trace[1024], g_enter_idx;
uint32_t g_icall_trace_idx, g_icall_trace[ICALL_TRACE_SIZE], g_icall_from[ICALL_TRACE_SIZE];
void (*recomp_yield_hook)(void);
void sub_A0933C35(void);
void sub_006CB7EF(void), sub_006CA59D(void), sub_006CB7EF_lifted(void);
unsigned reference_mode, slow_returns, guest_end, rebound;
unsigned count_run, row_logs, row[9], defer_present, fast_row[10], fast_off, cs_aliases;
int void_vm_readable(uint32_t a, uint32_t size) {
    return a >= 0x10000 && a <= guest_end && size <= guest_end - a;
}
int void_vm_writable(uint32_t a, uint32_t size) { return void_vm_readable(a, size); }
char *getenv(const char *key) {
    if (cs_aliases) {
        if (key[5] == 'W') return NULL;
        if (key[8] == 'F') return fast_off ? "off" : NULL;
        return count_run ? "counts" : NULL;
    }
    if (key[5] == 'W' && key[12] == 'F') return fast_off ? "off" : NULL;
    if (key[5] == 'W') return count_run ? "counts" : NULL;
    return NULL;
}
int strcmp(const char *a, const char *b) {
    while (*a && *a == *b) { ++a; ++b; }
    return (unsigned char)*a - (unsigned char)*b;
}
/* Single guest thread in this freestanding fixture. */
void *__emutls_get_address(void *key) { static unsigned tls[16]; return tls; }
#include "sims2_window_search.h"
void fixture_present(unsigned next_frame) {
    s2_window_present(&s2_FIXTURE_window_binding, &s2_FIXTURE_window_state, next_frame);
}
void void_log(const char *fmt, ...) {
    if (fmt[12] != 'f' && fmt[12] != 'w') return;
    va_list ap; va_start(ap, fmt); (void)va_arg(ap, const char *);
    unsigned n = fmt[12] == 'f' ? 10 : 9;
    unsigned *out = fmt[12] == 'f' ? fast_row : row;
    for (unsigned i = 0; i < n; ++i) out[i] = va_arg(ap, unsigned);
    va_end(ap);
    if (n == 9) ++row_logs;
}
void sub_004921E1(void) { ++MEM32(g_ecx + 12); g_esp += 4; }
void sub_00BDB01F(void) {
    MEM32(g_esp - 4) = g_eax;
    ++MEM32(MEM32(g_esp + 4) + 16);
    g_esp += 4;
}
''') + body + ''.join(lifted(va) for va in ((PIN,) if IS_BASE else ()) + (RELEASE, GET, THUNK, ADJUST)) + c_bindings(r'''
static void foreign(void) {
    g_edx = MEM32(g_ecx + 0x28);
    g_eax = MEM32(g_ecx + 0x2c);
    MEM32(g_edx + 0x54) = g_eax;
    ++MEM32(g_ecx + 0x24);
    g_ecx = MEM32(g_ecx + 0x30);
    if (reference_mode) sub_006CB7EF_lifted(); else sub_006CB7EF();
}
static void drop(void) { ++MEM32(g_ecx + 0x34); g_esp += 4; }
static void continuation(void) { ++slow_returns; }
static void rebound_getter(void) { sub_00F5AA70(); }
static void rebound_thunk(void) { sub_00525E4E(); }
static void rebound_adjust(void) { sub_006D1C6E(); }
static void rebound_search(void) { if (reference_mode) sub_006CB7EF_lifted(); else sub_006CB7EF(); }
recomp_func_t void_resolve(uint32_t va) {
    switch (va) {
    case 0x006CB7EF: return rebound == 4 ? rebound_search : reference_mode ? sub_006CB7EF_lifted : sub_006CB7EF;
    case 0x00525E4E: return rebound == 2 ? rebound_thunk : sub_00525E4E;
    case 0x006D1C6E: return rebound == 3 ? rebound_adjust : sub_006D1C6E;
    case 0x00F5AA70: return rebound == 1 ? rebound_getter : sub_00F5AA70;
    case 0x18000: return foreign;
    case 0x18100: return drop;
    case 0xDEAD0010: return continuation;
    default: __builtin_trap();
    }
}
static void yield(void) { ++MEM32(0x1f000); MEM32(0x1f004) ^= g_edi ^ g_esi ^ g_ebp; }
uint32_t check(unsigned reference) {
    reference_mode = reference;
    ++g_dispatch_gen;
    recomp_yield_hook = yield;
    if (reference) sub_006CB7EF_lifted(); else {
        sub_006CB7EF();
        if (!defer_present) fixture_present(row_logs + 1);
    }
    return recomp_eflags(g_flag_k, g_flag_a, g_flag_b, g_flag_cf, 1);
}
''').replace('FIXTURE', EDITION), encoding='utf-8')
    probe_source = tmp / 'probe.c'
    source.write_text(source.read_text(encoding='utf-8').replace('FIXTURE', EDITION), encoding='utf-8')
    probe_source.write_text('#include "sims2_window_search.c"\n'
                            'unsigned check_probe(void) { unsigned nodes; return try_fast(&s2_' + EDITION + '_window_binding, &nodes); }\n',
                            encoding='utf-8')
    binary = tmp / 'check.elf'
    subprocess.run([str(B.CLANG), '--target=aarch64-linux-android29', '-O2', '-nostdlib',
                    '-mno-outline-atomics', '-femulated-tls', '-ffunction-sections', '-fdata-sections',
                    '-fno-stack-protector', '-fno-strict-aliasing', '-DRECOMP_PLAIN_MEMORY',
                    *(['-DRECOMP_TRACE'] if '--trace' in sys.argv else []),
                    '-DVOID_HAS_CASTAWAY', '-Iandroid/runtime', '-Iandroid/host',
                    '-Wl,--gc-sections,-e,check,-u,check_probe,-u,fixture_present', str(source), str(probe_source), str(ROOT / f'android/host/sims2_{EDITION}_window.c'),
                    '-o', str(binary)], cwd=ROOT, check=True)
    return ELFFile(io.BytesIO(binary.read_bytes()))


def run(elf):
    symbols = {s.name: BASE + s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
    trace_slots = elf.get_section_by_name('.symtab').get_symbol_by_name('g_icall_trace')[0]['st_size'] // 4
    arm = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    arm.mem_map(BASE, 0x200000)
    arm.mem_map(0x50000000, 0x10000)
    arm.mem_map(GUEST + 0x10000, 0x30000)
    arm.mem_map(STOP, 0x1000)
    for seg in elf.iter_segments():
        if seg['p_type'] == 'PT_LOAD':
            arm.mem_write(BASE + seg['p_vaddr'], seg.data())
    reloc = elf.get_section_by_name('.rela.dyn')
    for r in reloc.iter_relocations() if reloc else ():
        assert r['r_info_type'] == 1027
        arm.mem_write(BASE + r['r_offset'], struct.pack('<Q', BASE + r['r_addend']))

    exe = INPUT_ROOT / ('generated/input/Sims2EP9.exe' if IS_BASE else 'generated/input/SimsCS.exe')
    assert hashlib.sha256(exe.read_bytes()).hexdigest() == ('7b65c2e8cb3100368d3e10db422768d99ef07169a7cee3aa30e6908aefd0ea88' if IS_BASE else 'cf3a34df999fc50e73ca9b67ae1269702b903ab0cff3b5a9b64486c9adc10081')
    pe = pefile.PE(str(exe), fast_load=True)
    x86 = Uc(UC_ARCH_X86, UC_MODE_32)
    image = pe.get_memory_mapped_image()
    imagebase = pe.OPTIONAL_HEADER.ImageBase
    rdata = next(s for s in pe.sections if s.Name.rstrip(b'\0') == b'.rdata')
    slots = [val for val, in struct.iter_unpack('<I', rdata.get_data())]
    # Identify the family by independently mapped adjacent sibling methods.
    before, after = (0xA09314F0, 0xA0931405) if IS_BASE else (0x006CB79F, 0x006CB969)
    family = [i for i in range(len(slots) - 0x13c // 4)
              if slots[i + 0x98 // 4] == before and slots[i + 0xa0 // 4] == after]
    assert Counter((slots[i + 0x9c // 4], slots[i + 0x138 // 4]) for i in family) == {
        (ENTRY, GET): 83, (ENTRY, THUNK): 3}
    if not IS_BASE:
        assert struct.unpack_from('<I', image, 0x011a9e18 + 0x3c - imagebase)[0] == 0x00e5d705
    x86.mem_map(imagebase, (len(image) + 4095) & ~4095)
    x86.mem_write(imagebase, image)
    x86.mem_map(0x10000, 0x30000)
    x86.mem_map(STOP, 0x1000)
    # Foreign child replaces the parent list then tail-calls the real lookup on
    # another window. Only allocator/destructor leaves are doubled on both CPUs.
    thunk = bytes.fromhex('8b5128 8b412c 894254 ff4124 8b4930 e9')
    x86.mem_write(FOREIGN, thunk + word(ENTRY - (FOREIGN + len(thunk) + 4)))
    x86.mem_write(DROP, bytes.fromhex('ff4134 c3'))
    if IS_BASE:
        x86.mem_write(0xA082540F, b'\xc3')
    else:
        x86.mem_write(DTOR, bytes.fromhex('ff410c c3'))
        x86.mem_write(FREE, bytes.fromhex('50 8b442408 ff4010 58 c3'))
    returns = ({0xA0931554, 0xA093156F, 0xA0931587, 0xA0931596, 0xA093400A, 0xA0934017, 0xA093401F,
                0xA01B2CC1, 0xA01B2CCA, 0xA01AF80A, 0xA082462F}
               if IS_BASE else {0x006CB818, 0x006CB82E, 0x006CB841, 0x006CA5BC, 0x006CA5C9, 0x006CA5CF})
    expected_calls, actual_calls = [], []

    def observe_x86(uc, pc, size, name):
        expected_calls.append((name, tuple(uc.reg_read(reg) for reg in REGS)))

    def observe_arm(uc, pc, size, name):
        actual_calls.append((name, struct.unpack('<8I', uc.mem_read(symbols['g_m'], 32))))

    for pc, name in ((FOREIGN, 'foreign'), (DROP, 'drop')):
        x86.hook_add(UC_HOOK_CODE, observe_x86, name, begin=pc, end=pc)
        arm.hook_add(UC_HOOK_CODE, observe_arm, name, begin=symbols[name], end=symbols[name])
    instructions = [0, 0]
    lot_instructions = [0, 0]
    callback_counts = dict(foreign=0, drop=0)
    entries = []
    x86.hook_add(UC_HOOK_CODE, lambda uc, pc, size, data: entries.append(pc),
                 begin=ENTRY, end=ENTRY)
    counts = '--counts' in sys.argv
    arm.mem_write(symbols['count_run'], word(counts))
    arm.mem_write(symbols['cs_aliases'], word(args.cs_aliases and not IS_BASE))
    fast_off = '--off' in sys.argv
    arm.mem_write(symbols['fast_off'], word(fast_off))
    reasons = Counter()
    backing = bytes(x86.mem_read(0x10000, 0x30000))
    arm.mem_write(symbols['guest_end'], word(0x40000))
    for case in range(CASES):
        special = SPECIAL.get(case)
        n = (1, 8, 8, 8, 8, 8)[case] if case < 6 else RNG.randint(1, 45)
        if 997 <= case <= 999:
            n = (75, 96, 60)[case - 997]
        if IS_BASE and case == 7: n = 3
        if special:
            n = 1 if special.startswith(('empty', 'rebound')) or special in ('owner_counter', 'unaligned_list') else 3 if special == 'shared_list' else 2
            if special == 'pin_stack': n = 1
            if special == 'rebound_search': n = 2
        lot = case == LOT_CASE
        bad_tail = case == LOT_CASE - 1
        if lot:
            x86.mem_map(0x40000, 0xc0000)
            arm.mem_map(GUEST + 0x40000, 0xc0000)
            arm.mem_write(symbols['guest_end'], word(0x100000))
            n = 2794
        if bad_tail:
            n = 3
        arena = bytearray(0xd0000 if lot else 0x10000)

        def put(addr, val):
            struct.pack_into('<I', arena, addr - ARENA, val)

        vtable = ARENA
        objects = [(0x40000 if lot else ARENA + 0x1000) + i * 0x100 for i in range(n + 1)]
        children = [[] for _ in objects]
        for i in range(1, n):
            parent = i - 1 if case in (997, 999) else 0 if case < 6 or case == 998 else RNG.randrange(i)
            if lot:
                parent = (i - 1) // 8
            if bad_tail or (IS_BASE and case == 7) or special:
                parent = 0
            children[parent].append(i)
        ids = [RNG.randrange(32) for _ in objects]
        if IS_BASE and case == 7: ids = [10, 20, 30, 40]
        key = RNG.choice(ids) if case % 3 else 0xffffffff
        if special:
            ids = [10 + i for i in range(n + 1)]
            key = ids[1] if special == 'first_hit_zero' else 99
        if case < 6:
            ids = list(range(n + 1))
            key = (99, 1, n - 1, 0, 99, 1)[case]
            if case == 5:
                ids[-2] = key
        if 997 <= case <= 999:
            key = 0xffffffff
        foreign_index = RNG.randrange(1, n) if n > 1 and case >= 6 and case % 4 == 0 else -1
        if special: foreign_index = -1
        if lot:
            key = 0xb1e1e100
            ids[children[0][-1]] = key
            foreign_index = -1
        if bad_tail:
            ids = list(range(n + 1))
            key = ids[1]
            foreign_index = -1
        for i, obj in enumerate(objects):
            foreign = i == foreign_index
            vt = vtable + (0x400 if foreign else 0x200 if i % 6 == 2 else 0)
            put(obj, vt); put(obj + 0x10, ids[i])
            put(vt + 0x9c, FOREIGN if foreign else ENTRY)
            put(vt + 0x138, THUNK if vt == vtable + 0x200 else GET)
            put(vt + 8, DROP)
            lst, head = obj + 0x60, obj + 0x80
            put(obj + 0x54, lst); put(lst, head)
            put(lst + READERS, 0 if case % 8 == 0 else RNG.choice((0, 1, 2, 0xffffffff)))
            nodes = [objects[j] + 0xa0 for j in children[i]]
            ring = [head, *nodes]
            for k, node in enumerate(ring):
                put(node, ring[(k + 1) % len(ring)])
                put(node + 4, ring[k - 1])
            for node, j in zip(nodes, children[i]):
                put(node + 8, objects[j])
            if foreign:
                put(obj + 0x28, objects[0])
                put(obj + 0x2c, objects[-1] + 0x60)
                put(obj + 0x30, objects[-1])

        # Corrupt only backlinks ignored by the original forward iterator.
        corrupt = case % 53 == 11 and not special and (not IS_BASE or foreign_index < 0)
        if corrupt:
            put(objects[0] + 0x84, 0)
        # A legal overlapping ancestor counter / leaf ID. The pin changes the ID.
        if case == 7:
            child = objects[children[0][0]]
            put(objects[0] + 0x54, child + 0x10 - READERS)
            put(child + 0x10 - READERS, objects[0] + 0x80)
            key = (ids[children[0][0]] + 1) & 0xffffffff
        if bad_tail:
            put(objects[1] + 0xa0, 0x50000000)
        if special == 'shared_list':
            put(objects[2] + 0x54, objects[1] + 0x60)
        if special in ('owner_counter', 'unaligned_list'):
            lst = objects[0] + (0x54 - READERS if special == 'owner_counter' else 0x61)
            put(objects[0] + 0x54, lst)
            put(lst, objects[0] + 0x80)
            if special != 'owner_counter': put(lst + READERS, 0)
        initial = [RNG.getrandbits(32), objects[0], RNG.getrandbits(32), SP,
                   *(RNG.getrandbits(32) for _ in range(4))]
        if special == 'pin_stack' and IS_BASE:
            # Base's pin counter aliases its saved EBX and the list header
            # aliases saved ESI. CALL scratch must precede helper reads.
            put(objects[0] + 0x54, SP - 16)
            initial[4], initial[5] = 0xffffffff, objects[0] + 0x80
        ret = CONT if case % 17 == 16 and not special else STOP
        stack = RNG.randbytes(2048) + word(ret) + word(key)
        x86.mem_write(0x10000, backing)
        x86.mem_write(ARENA, bytes(arena))
        guest_size = 0xf0000 if lot else len(backing)
        x86.mem_write(SP - 2048, stack)
        if special == 'stack_list':
            x86.mem_write(objects[0] + 0x54, word(SP - 512))
            x86.mem_write(SP - 512, word(objects[0] + 0x80))
            x86.mem_write(SP - 512 + READERS, word(0))
            stack = bytes(x86.mem_read(SP - 2048, len(stack)))
        for reg, val in zip(REGS, initial):
            x86.reg_write(reg, val)
        x86.reg_write(X.UC_X86_REG_EFLAGS, 0x202)
        initial_memory = bytes(x86.mem_read(0x10000, guest_size))
        scratch_lo = 0x30000
        initial_stack = bytes(x86.mem_read(scratch_lo, SP + 8 - scratch_lo))
        expected_calls.clear()
        entries.clear()
        try:
            x86.emu_start(ENTRY, ret, count=500000)
        except Exception as error:
            raise AssertionError((GAME, case, special, hex(x86.reg_read(X.UC_X86_REG_EIP)),
                                  [hex(x86.reg_read(r)) for r in REGS])) from error
        for name, regs in expected_calls:
            callback_counts[name] += 1
        assert x86.reg_read(X.UC_X86_REG_EIP) == ret
        expected = tuple(x86.reg_read(reg) for reg in REGS)
        if case < 6:
            assert expected[0] == (0, objects[1] if n > 1 else 0, objects[n-1], objects[0],
                                   0, objects[1] if n > 1 else 0)[case]
        expected_stack = x86.mem_read(scratch_lo, SP + 8 - scratch_lo)
        for off in range(0, SP - scratch_lo, 4):
            if struct.unpack_from('<I', expected_stack, off)[0] in returns:
                struct.pack_into('<I', expected_stack, off, STOP)
        expected_arena = x86.mem_read(ARENA, 0x10000)
        final_memory = bytes(x86.mem_read(0x10000, guest_size))
        seed = RNG.randbytes(96)
        for reference in (1, 0):
            machine = bytearray(seed)
            struct.pack_into('<8I', machine, 0, *initial)
            struct.pack_into('<4I', machine, 32, 0, 0, 0, 0)
            edges = 1 if IS_BASE else 3  # a two-node full miss
            edge_seed = (65531 if case == 4 else 65535 if case % 13 == 6 else 0)
            if special:
                edge_seed = 65536 if special == 'empty_overbudget' else 65535 if special.endswith('zero') else 65536 - edges if special == 'miss_exact' else 65535 - edges if special == 'miss_before' else 0
            struct.pack_into('<II', machine, 52, edge_seed, 2*case + reference)
            arm.mem_write(symbols['g_m'], bytes(machine))
            arm.mem_write(symbols['slow_returns'], word(0))
            arm.mem_write(symbols['fast_row'], bytes(40))
            arm.mem_write(symbols['rebound'], word({'rebound_getter': 1, 'rebound_thunk': 2, 'rebound_adjust': 3, 'rebound_search': 4, 'rebound_pin': 5}.get(special, 0)))
            arm.mem_write(GUEST + 0x10000, initial_memory)
            arm.mem_write(GUEST + SP - 2048, stack)
            arm.mem_write(GUEST + 0x1f000, bytes(8))
            arm.reg_write(A.UC_ARM64_REG_SP, 0x5000f000)
            arm.reg_write(A.UC_ARM64_REG_LR, STOP)
            arm.reg_write(A.UC_ARM64_REG_X0, reference)
            actual_calls.clear()
            measure = case > 6 and case % 12 == 3 and ret == STOP
            if measure or lot:
                def count_instruction(uc, pc, size, mode):
                    (lot_instructions if lot else instructions)[mode] += 1
                hook = arm.hook_add(UC_HOOK_CODE, count_instruction, reference)
                arm.ctl_remove_cache(BASE, BASE + 0x200000)
            arm.emu_start(symbols['check'], STOP, count=2500000)
            if measure or lot:
                arm.hook_del(hook)
            assert arm.reg_read(A.UC_ARM64_REG_PC) == STOP, case
            assert actual_calls == expected_calls, (case, reference, 'callback order/registers')
            state = arm.mem_read(symbols['g_m'], 96)
            assert struct.unpack_from('<8I', state) == expected, (case, reference, 'GPRs')
            assert not (arm.reg_read(A.UC_ARM64_REG_X0) ^ x86.reg_read(X.UC_X86_REG_EFLAGS)) & 0x8d5
            assert arm.mem_read(GUEST + ARENA, 0x10000) == expected_arena, (case, 'object memory')
            actual_stack = arm.mem_read(GUEST + scratch_lo, len(expected_stack))
            if reference or fast_off or ret != STOP or expected_calls or actual_stack != initial_stack:
                assert actual_stack == expected_stack, (case, reference, 'scratch')
            assert arm.mem_read(symbols['slow_returns'], 4) == word(ret == CONT and not IS_BASE)
            # Compare the complete writable guest mapping except x86 frame scratch
            # and the fixture's yield observer (compared separately below).
            for lo, hi in ((0x10000, 0x1f000), (0x1f008, 0x30000), (SP + 8, 0x10000 + guest_size)):
                assert arm.mem_read(GUEST + lo, hi-lo) == final_memory[lo-0x10000:hi-0x10000], case
            schedule = state[52:56] + arm.mem_read(GUEST + 0x1f000, 8)
            last = (int.from_bytes(arm.mem_read(symbols['g_icall_trace_idx'], 4), 'little') - 1) % trace_slots
            last_call = tuple(arm.mem_read(symbols[name] + 4*last, 4)
                              for name in ('g_icall_from', 'g_icall_trace'))
            if reference:
                reference_last = last_call
                reference_schedule = schedule
                reference_flags = state[32:48]
            else:
                assert schedule == reference_schedule, (case, 'yield')
                assert state[32:48] == reference_flags, (case, 'lazy flags')
                assert arm.mem_read(symbols['row_logs'], 4) == word(case + 1 if counts else 0)
                if counts:
                    _, ok, aborted, *why = struct.unpack('<10I', arm.mem_read(symbols['fast_row'], 40))
                    assert sum(why) == aborted and ok + aborted == int(ret == STOP and not fast_off)
                    reasons.update(dict(zip(('success', 'method', 'memory', 'ring', 'alias', 'depth', 'limit', 'yield'), [ok, *why])))
                    if ok:
                        assert last_call == reference_last, case
                        assert arm.mem_read(GUEST + 0x10000, guest_size) == initial_memory, case
                    if ret == STOP and not fast_off:
                        if special:
                            reason = ('yield' if special in ('miss_zero', 'miss_exact') or (not IS_BASE and special in ('empty_zero', 'first_hit_zero', 'empty_overbudget')) else
                                      'memory' if special in ('stack_list', 'unaligned_list') or (IS_BASE and special == 'pin_stack') else
                                      'alias' if special == 'owner_counter' else
                                      'method' if special.startswith('rebound') and (IS_BASE or special != 'rebound_pin') else 'success')
                            assert [ok, *why][('success','method','memory','ring','alias','depth','limit','yield').index(reason)] == 1, (special, ok, why)
                        elif (case == 4 or case % 13 == 6) and (not IS_BASE or reference_schedule[4:8] != bytes(4)) and not (IS_BASE and expected_calls):
                            assert why[-1] == 1
                        elif bad_tail:
                            assert why[1] == 1
                        elif case == 997:
                            assert why[4] == 1
                        elif case == 7:
                            assert why[3] == 1, (case, why, ids, key)
                        elif expected_calls or corrupt:
                            assert aborted
                        else:
                            assert ok
                    frame, root, ident, searches, nodes, hits, misses, opaque, foreign = (
                        struct.unpack('<9I', arm.mem_read(symbols['row'], 36)))
                    assert (frame, root, ident, searches, nodes) == (
                        case, objects[0], key, 1, len(entries)), case
                    assert (hits, misses, opaque) == (
                        ret == STOP and bool(expected[0]), ret == STOP and not expected[0],
                        ret != STOP), case
                    if ret == STOP:
                        assert foreign == sum(name == 'foreign' for name, _ in expected_calls) + (special == 'rebound_search')
    arm.mem_write(symbols['rebound'], word(0))
    check_probe_limit(arm, symbols)
    if counts:
        print('Fast walk outcomes:', reasons)
        check_mutations(x86, arm, symbols)
    print(f'PASS {CASES} {GAME} window trees: original x86 / lifted AArch64 / native AArch64')
    print('Observed foreign searches and detached-list child releases:', callback_counts)
    print(f'2794-node last-subtree hit, AArch64 instructions: lifted {lot_instructions[1]}, native {lot_instructions[0]}')
    print(f'Synthetic miss workload, AArch64 instructions: lifted {instructions[1]}, native {instructions[0]}')


def check_probe_limit(arm, symbols):
    # Two distinct ring nodes point at the same next-level object. The
    # virtual DFS exceeds 200k entries with just 19 allocated windows.
    obj = ARENA + 0x1000
    data = bytearray(0x3000)

    def put(addr, val):
        struct.pack_into('<I', data, addr - ARENA, val)

    put(ARENA + 0x9c, ENTRY)
    put(ARENA + 0x138, GET)
    for i in range(19):
        at = obj + 0x100*i
        head = at + 0x80
        ring = [head] if i == 18 else [head, at + 0xa0, at + 0xb0]
        put(at, ARENA)
        put(at + 0x54, at + 0x60)
        put(at + 0x60, head)
        for j, node in enumerate(ring):
            put(node, ring[(j + 1) % len(ring)])
            put(node + 4, ring[j - 1])
            put(node + 8, at + 0x100)
    arm.mem_write(GUEST + ARENA, bytes(data))
    arm.mem_write(GUEST + SP, word(STOP) + word(1))
    arm.mem_write(symbols['g_m'], struct.pack('<8I', 0, obj, 0, SP, 0, 0, 0, 0))
    arm.mem_write(symbols['recomp_yield_hook'], bytes(8))
    # Force native resolution after the reference harness has also run.
    arm.mem_write(symbols['reference_mode'], word(0))
    memory = arm.mem_read(GUEST + 0x10000, 0xf0000)
    regs = arm.mem_read(symbols['g_m'], 96)
    arm.reg_write(A.UC_ARM64_REG_LR, STOP)
    arm.emu_start(symbols['check_probe'], STOP, count=100000000)
    assert arm.reg_read(A.UC_ARM64_REG_PC) == STOP
    assert arm.reg_read(A.UC_ARM64_REG_X0) == 6  # FAST_LIMIT
    assert arm.mem_read(GUEST + 0x10000, 0xf0000) == memory
    assert arm.mem_read(symbols['g_m'], 96) == regs
    print('PASS 200000-entry bound, all guest bytes and registers unchanged')


def check_mutations(x86, arm, symbols):
    """Keep (root, ID) constant across real setter, insert, splice and erase stores."""
    root, first, second = [ARENA + 0x1000 + i * 0x100 for i in range(3)]
    key = 0xb1e1e100
    head = root + 0x80
    a, b = first + 0xa0, second + 0xa0
    scratch = 0x1f020

    def put(addr, val):
        x86.mem_write(addr, word(val))

    def guest(pc, args=(), ecx=0, eax=0):
        x86.reg_write(X.UC_X86_REG_ECX, ecx)
        x86.reg_write(X.UC_X86_REG_EAX, eax)
        x86.reg_write(X.UC_X86_REG_ESP, SP)
        x86.mem_write(SP, b''.join(map(word, [STOP, *args])))
        x86.emu_start(pc, STOP, count=10000)
        assert x86.reg_read(X.UC_X86_REG_EIP) == STOP
        return x86.reg_read(X.UC_X86_REG_EAX)

    def base_insert(node):
        # Equivalent circular-list insert block from the Base allocator's
        # list operations. Execute the PE instructions, stopping before its
        # unrelated owner-field update; no invented guest writer code.
        assert bytes(x86.mem_read(0xA01BE302, 13)) == bytes.fromhex('8b4104 890e 894604 8930 897104')
        x86.reg_write(X.UC_X86_REG_ECX, head)
        x86.reg_write(X.UC_X86_REG_ESI, node)
        x86.emu_start(0xA01BE302, 0xA01BE30F, count=10)
        assert x86.reg_read(X.UC_X86_REG_EIP) == 0xA01BE30F

    def base_unlink(node):
        assert bytes(x86.mem_read(0xA01BE2E0, 10)) == bytes.fromhex('8b4e04 8b06 8901 894804')
        x86.reg_write(X.UC_X86_REG_ESI, node)
        x86.emu_start(0xA01BE2E0, 0xA01BE2EA, count=10)
        assert x86.reg_read(X.UC_X86_REG_EIP) == 0xA01BE2EA

    for obj in (root, first, second):
        put(obj, ARENA)
        put(obj + 0x10, 0)
        put(obj + 0x54, obj + 0x60)
        put(obj + 0x60, obj + 0x80)
        put(obj + 0x60 + READERS, 0)
        put(obj + 0x80, obj + 0x80)
        put(obj + 0x84, obj + 0x80)
    put(ARENA + 0x9c, ENTRY)
    put(ARENA + 0x138, GET)
    put(a + 8, first)
    put(b + 8, second)
    # Leaf allocator is the only double for erase. Use the actual protected
    # link continuation with preallocated nodes, as reached via 004921BC.
    if not IS_BASE:
        x86.mem_write(0x0040e75b, b'\xc3')
    arm.mem_write(symbols['defer_present'], word(1))

    def search(answer):
        assert guest(ENTRY, [key], root) == answer
        arm.mem_write(GUEST + ARENA, bytes(x86.mem_read(ARENA, 0x2000)))
        arm.mem_write(GUEST + SP, word(STOP) + word(key))
        arm.mem_write(symbols['g_m'], struct.pack('<8I', 0, root, 0, SP, 0, 0, 0, 0))
        arm.reg_write(A.UC_ARM64_REG_LR, STOP)
        arm.reg_write(A.UC_ARM64_REG_X0, 0)
        arm.emu_start(symbols['check'], STOP, count=100000)
        assert arm.reg_read(A.UC_ARM64_REG_PC) == STOP
        assert arm.mem_read(symbols['g_m'], 4) == word(answer)

    setter = 0xA01EEB80 if IS_BASE else 0x006F8191
    guest(setter, [key], first)
    guest(setter if IS_BASE else THUNK + 8, [key], second)
    search(0)
    if IS_BASE: base_insert(a)
    else: guest(0x021ef02b, [scratch, head, scratch], eax=a)
    search(first)
    if IS_BASE: base_insert(b)
    else: guest(0x021ef02b, [scratch, head, scratch], eax=b)
    search(first)
    if IS_BASE:
        base_unlink(a)
        base_insert(a)
    else: guest(0x00ceca20, [a, b, head])
    search(second)
    if IS_BASE: base_unlink(b)
    else: guest(0x01088c01, [scratch, b])
    search(first)
    guest(setter, [0], first)
    search(0)
    arm.reg_write(A.UC_ARM64_REG_LR, STOP)
    arm.reg_write(A.UC_ARM64_REG_X0, CASES + 1)
    arm.emu_start(symbols['fixture_present'], STOP, count=10000)
    assert struct.unpack('<9I', arm.mem_read(symbols['row'], 36)) == (
        CASES, root, key, 6, 11, 4, 2, 0, 0)
    print('PASS six same-frame lookups across original x86 writer PCs')
    for key in range(1, 66):
        search(0)
    assert arm.mem_read(symbols['row_logs'], 4) == word(CASES + 65)
    arm.reg_write(A.UC_ARM64_REG_LR, STOP)
    arm.reg_write(A.UC_ARM64_REG_X0, CASES + 2)
    arm.emu_start(symbols['fixture_present'], STOP, count=10000)
    assert arm.mem_read(symbols['row_logs'], 4) == word(CASES + 66)
    assert struct.unpack('<9I', arm.mem_read(symbols['row'], 36)) == (
        CASES + 1, root, 65, 1, 2, 0, 1, 0, 0)


if __name__ == '__main__':
    if args.game == 'both':
        for game in ('base', 'castaway'):
            subprocess.run([sys.executable, '-B', str(Path(__file__).resolve()), '--game', game,
                            '--root', str(ROOT), *(['--counts'] if args.counts else []),
                            *(['--trace'] if args.trace else []), *(['--off'] if args.off else []),
                            *(['--cs-aliases'] if args.cs_aliases else [])], check=True)
        sys.exit(0)
    with tempfile.TemporaryDirectory() as tmp:
        run(build_harness(Path(tmp)))
