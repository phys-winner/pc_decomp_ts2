"""Fixture-only regression: static router, production dispatch, and original x86.

Run on Windows with Zig, pefile, Capstone, Unicorn and the optional SimsCS PE.
Does not build the Android port or execute the native game body.
"""
import _ctypes
import argparse
import ctypes as ct
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import zig_build
import sys
import tempfile

import pefile
from unicorn import Uc, UC_ARCH_X86, UC_MODE_32, UC_HOOK_CODE, UC_HOOK_INSN
from unicorn import x86_const as X

import lift_castaway_resolver as resolver

ROOT = resolver.ROOT
RET, RET4, THUNK, SLOT = 0x01D9DC14, 0x01DAF0F3, 0x0040120A, 0x01D8E4C4
NATIVE, UNKNOWN_TEXT, UNKNOWN_PROTECTION = 0x00401000, 0x00401001, 0x01D4E001
SUPPORT = 0x10001000
LOOP, LOOP_CONT, LOOP_SLOT, LOOP_EXIT = 0x01DAFC3A, 0x01DAFC54, 0x01D88B1C, 0x01DAFC60
BASE, STACK, SP = 0x00400000, 0x002E0000, 0x002FFDD0
DEAD, CTOR_THUNK, CTOR_BODY = 0xDEAD0000, 0x0040EC0D, 0x004586AD
REGS = (X.UC_X86_REG_EAX, X.UC_X86_REG_ECX, X.UC_X86_REG_EDX, X.UC_X86_REG_EBX,
        X.UC_X86_REG_ESP, X.UC_X86_REG_EBP, X.UC_X86_REG_ESI, X.UC_X86_REG_EDI)
VALUES = (0x01188790, 0x01433A58, 4, 0, SP, 0x002FFEF8, 0x0137A008, 0x0137B090)
CTOR_STACK = (DEAD, DEAD, 0x7FF00930, 0, DEAD, 1, 0x94, 6)
FLAG_TEST = 0x240FD7  # flags modeled by recomp_types.h
CORE = (ROOT / 'android/host/core.c').read_text(encoding='utf-8')
CPUID = CORE[CORE.index('static const uint32_t cpuid_table'):CORE.index('/* A float result in ST0')]


def constructor_oracle(image, flags):
    cpu = Uc(UC_ARCH_X86, UC_MODE_32)
    cpu.mem_map(BASE, (len(image) + 4095) & ~4095)
    cpu.mem_write(BASE, image)
    cpu.mem_map(STACK, 0x300000 - STACK)
    cpu.mem_write(SP, struct.pack('<8I', *CTOR_STACK))
    for reg, val in zip(REGS, VALUES):
        cpu.reg_write(reg, val)
    cpu.reg_write(X.UC_X86_REG_EFLAGS, flags)
    cpuid = {}
    for raw in re.findall(r'\{([^{}]+)\}', CPUID.split('void void_cpuid')[0]):
        row = [int(v, 16) for v in re.findall(r'0x([0-9A-Fa-f]+)u', raw)]
        if len(row) == 5:
            cpuid[row[0]] = row[1:]

    def hook_cpuid(uc, _):
        vals = cpuid.get(uc.reg_read(X.UC_X86_REG_EAX), [0] * 4)
        for reg, value in zip((X.UC_X86_REG_EAX, X.UC_X86_REG_EBX, X.UC_X86_REG_ECX, X.UC_X86_REG_EDX), vals):
            uc.reg_write(reg, value)
        return True

    trace = []

    def hook_code(uc, pc, size, _):
        trace.append(pc)
        assert pc == CTOR_THUNK or 0x01487000 <= pc < BASE + len(image)
        assert bytes(uc.mem_read(pc, size)) == image[pc - BASE:pc - BASE + size]

    cpu.hook_add(UC_HOOK_CODE, hook_code)
    cpu.hook_add(UC_HOOK_INSN, hook_cpuid, None, 1, 0, X.UC_X86_INS_CPUID)
    cpu.emu_start(CTOR_THUNK, CTOR_BODY, count=12000)
    assert cpu.reg_read(X.UC_X86_REG_EIP) == CTOR_BODY
    return cpu, len(trace)


def compile_fixture(out, fixture=None, opt=2):
    core = CORE
    dispatch = core[core.index('/* ------------------------------------------------------------- dispatch */'):
                    core.index('/* ---------------------------------------------------------------- traps */')]
    (out / 'core_dispatch.inc').write_text(dispatch, encoding='ascii')
    (out / 'cpuid.inc').write_text(CPUID, encoding='ascii')
    eh = (ROOT / 'android/host/eh.c').read_text(encoding='utf-8')
    (out / 'eh_state.inc').write_text(eh[eh.index('VOID_HIDDEN recomp_ehframe_t *g_eh_frames;'):
                                         eh.index('/* The FuncInfo')], encoding='ascii')
    dll = out / 'castaway-resolver.dll'
    zig_build.run(['zig', 'cc', '-target', 'x86_64-windows-gnu', '-shared', f'-O{opt}', '-fwrapv',
                    '-I', str(out), '-Iandroid/runtime', '-Iandroid/host',
                    str(fixture or ROOT/'tools/fixtures/castaway_resolver.c'), '-o', str(dll)],
                   cwd=ROOT, check=True)
    lib = ct.CDLL(str(dll))
    lib.init.restype = ct.c_uint32
    lib.setup.argtypes = (ct.c_void_p, ct.POINTER(ct.c_uint32), ct.c_uint32)
    lib.setup.restype = None
    lib.snapshot.argtypes = (ct.POINTER(ct.c_uint32),)
    lib.snapshot.restype = None
    lib.run.argtypes = (ct.c_uint32, ct.c_int, ct.POINTER(ct.c_int))
    lib.run.restype = ct.c_uint32
    lib.loop_stats.argtypes = (ct.POINTER(ct.c_uint32),)
    lib.loop_stats.restype = ct.c_uint
    lib.budget_stats.argtypes = (ct.POINTER(ct.c_uint32),)
    lib.budget_stats.restype = ct.c_uint
    return lib


def check(lib, image_path):
    image = pefile.PE(str(image_path), fast_load=True).get_memory_mapped_image()
    cpu = ct.c_uint32 * 9
    mem = ct.create_string_buffer(BASE + len(image))
    addr, sp = ct.addressof(mem), SP
    hle = lib.init()

    def put(va, *values):
        struct.pack_into('<' + 'I' * len(values), mem, va, *values)

    def setup(flags, *stack):
        put(sp, *stack)
        lib.setup(mem, cpu(*VALUES), flags)

    def run(va, castaway=True):
        result = ct.c_int(-1)
        stop = lib.run(va, castaway, ct.byref(result))
        return result.value, stop

    def snapshot():
        regs = cpu()
        lib.snapshot(regs)
        return regs

    dead = DEAD
    setup(0x246, dead, dead)
    assert run(RET, castaway=False) == (1, RET), 'legacy must not see fallback entries'
    lib.shadow_protection()
    setup(0x246, dead, dead)
    assert run(RET) == (0, 0) and snapshot()[4] == sp + 4
    setup(0x246, dead, dead)
    assert lib.entry_cache_test(), 'wrapper pointers must remain bound to their own VAs'

    # Only mutate the fixture arena. A router miss in protection code must not
    # use a speculative dispatch entry; no registration exists for UNKNOWN_TEXT.
    setup(0x246, dead)
    for pc in (UNKNOWN_TEXT, UNKNOWN_PROTECTION, 0x0BAD0000):
        put(SLOT, pc)
        assert run(THUNK) == (1, pc)
    setup(0x246, dead)
    assert run(UNKNOWN_PROTECTION) == (1, UNKNOWN_PROTECTION), 'global dispatch must reject speculative protection lifts'
    # Production warns once per PC and continues; the fixture's stop mode ends
    # this endless self-loop at the warning (bounded observation, result 2).
    put(SLOT, THUNK)
    warn_pc = ct.c_uint32()
    warned = lib.budget_stats(ct.byref(warn_pc))
    assert run(THUNK) == (2, THUNK), 'self-loop must exhaust the budget and warn'
    assert lib.budget_stats(ct.byref(warn_pc)) == warned + 1 and warn_pc.value == THUNK
    assert snapshot()[4] == sp

    # The retained IDIV in this block reads a zero divisor in the test arena.
    assert run(0x01DB7AB6) == (1, 0x01DB7AC4)

    flags = 0xAD7
    stack = (RET4, 17, dead, 18)
    put(SLOT, NATIVE + 0x50)
    setup(flags, *stack)
    assert run(THUNK) == (1, 0x0BAD0000), 'fixture trap skips a live pending context'
    for target in (NATIVE, NATIVE + 0x20, NATIVE):
        # Reset inside a nested real-continuation handoff, then run another
        # clean call. Both continuations after reset must run via fallback.
        setup(flags, *stack)
        put(SLOT, target)
        put(0x01D88A18, NATIVE + 0x30)  # nested thunk's slot
        original = ct.string_at(addr + sp, 16)
        assert run(THUNK) == (0, 0)
        regs = snapshot()
        expected = list(VALUES)
        expected[4] += 16  # both the native and router RET 4 clean up
        if target == NATIVE:
            expected[1] = RET4
        assert list(regs[:8]) == expected
        assert not ((regs[8] ^ flags) & FLAG_TEST)
        assert ct.string_at(addr + sp, 16) == original  # no return-word substitution

    put(SLOT, NATIVE + 0x40)
    setup(flags, *stack)
    assert run(THUNK) == (0, 0) and snapshot()[4] == sp + 12, 'native took a different return route'

    # SND overrides lie INSIDE .text but return directly to C. Treating their
    # address range as a computed RET would silently skip the continuation.
    audio_targets = (0x01070E5C, 0x01071024, 0x01070C5C, 0x01070CC2, 0x01071217, 0x010714E7)
    for target in (hle, SUPPORT, *audio_targets):
        put(SLOT, target)
        setup(flags, *stack)
        assert run(THUNK) == (0, 0)
        regs = snapshot()
        assert regs[0] == 17 and regs[4] == sp + 16
        assert not ((regs[8] ^ flags) & FLAG_TEST)
        assert struct.unpack_from('<4I', mem, sp) == stack
        setup(flags, UNKNOWN_PROTECTION, 17)
        assert run(THUNK) == (1, UNKNOWN_PROTECTION), 'report the unknown continuation, not the implemented import'
        setup(flags, NATIVE + 0x60, 17, dead, 18)
        assert run(THUNK) == (0, 0), 'a compiled CS continuation need not also be a router block'
        regs = snapshot()
        assert regs[0] == 17 and regs[1] == dead and regs[4] == sp + 16
        assert not ((regs[8] ^ flags) & FLAG_TEST)
        setup(flags, RET4, 0)
        assert run(THUNK) == (1, target), 'C-return must pop the guest return word'
        setup(flags, dead, 0x12345678)
        assert run(THUNK) == (0, 0)
        assert snapshot()[0] == 0x12345678 and snapshot()[4] == sp + 8
    setup(flags, dead, 17)
    assert run(SUPPORT, castaway=False) == (0, 0) and snapshot()[4] == sp + 8
    print('PASS: cached entries, Legacy, nested callback, RET 4, reset and reuse, native/HLE/support handoffs and traps')

    # Original router loop: push an argument and the real continuation, then
    # transfer through an image slot to the fixture native helper, then run
    # the original POP EDI / MOV EAX,ESI / POP ESI / RET epilogue.
    put(LOOP_SLOT, NATIVE + 0x10)
    count = 50000
    setup(flags, 0x12345678, 0x23456789, dead, 3, VALUES[7] + count * 0x24)
    assert run(LOOP) == (0, 0)
    span = ct.c_uint32()
    assert lib.loop_stats(ct.byref(span)) == count and span.value <= 4096
    regs = snapshot()
    assert regs[4] == sp + 12 and regs[0] == VALUES[6] + count * 0x24
    assert regs[6] == 0x23456789 and regs[7] == 0x12345678
    assert struct.unpack_from('<2I', mem, sp - 8) == (LOOP_CONT, VALUES[7] + (count - 1) * 0x24)
    print(f'PASS: {count} native RET 4 iterations in one router invocation; host stack span {span.value} bytes')
    put(LOOP_SLOT, NATIVE + 0x70)
    setup(flags, 0x12345678, 0x23456789, dead, 3, VALUES[7] + count * 0x24)
    assert run(LOOP) == (0, 0)
    assert lib.loop_stats(ct.byref(span)) == count and span.value <= 4096
    regs = snapshot()
    assert regs[4] == sp + 12 and regs[0] == VALUES[6] + count * 0x24
    assert regs[6] == 0x23456789 and regs[7] == 0x12345678
    print(f'PASS: {count} native calls through interior CPS RET4; EH epilogues complete; host stack span {span.value} bytes')
    # LOOP, LOOP_CONT and 01DAFC5A are source-verified budget-free native-loop
    # blocks in the production router (native_routes.inc), and production only
    # warns and continues on budget exhaustion. A legal loop longer than the
    # fixture budget must therefore complete without any budget warning (the
    # fixture's stop mode would end the run with result 2 on a warning).
    warned = lib.budget_stats(ct.byref(warn_pc))
    setup(flags, 0x12345678, 0x23456789, dead, 3, VALUES[7] + (count + 10) * 0x24)
    assert run(LOOP) == (0, 0), 'a legal budget-free native loop must run past the block budget'
    new_warnings = lib.budget_stats(ct.byref(warn_pc)) - warned
    assert new_warnings == 0, f'budget-free native loop warned {new_warnings}x (last at {warn_pc.value:08X})'
    assert lib.loop_stats(ct.byref(span)) == count + 10 and span.value <= 4096
    regs = snapshot()
    assert regs[4] == sp + 12 and regs[0] == VALUES[6] + (count + 10) * 0x24
    print(f'PASS: {count + 10} native calls of a budget-free loop run past the block budget without a warning')

    # An actual thunk routes all the way to the native constructor. This is a
    # differential of the router only: the native stub stops before that body.
    for flags in (0x246, 0xAD7, 0x240AD7):
        x86, steps = constructor_oracle(image, flags)
        ct.memset(addr + STACK, 0, 0x300000 - STACK)
        ct.memmove(addr + BASE, image, len(image))
        setup(flags, *CTOR_STACK)
        assert run(CTOR_THUNK) == (0, CTOR_BODY)
        regs = snapshot()
        assert tuple(regs[:8]) == tuple(x86.reg_read(r) for r in REGS)
        assert not ((regs[8] ^ x86.reg_read(X.UC_X86_REG_EFLAGS)) & FLAG_TEST)
        for lo, size in ((STACK, 0x300000 - STACK), (BASE, len(image))):
            assert ct.string_at(addr + lo, size) == bytes(x86.mem_read(lo, size)), f'memory differs at {lo:#x}'
        print(f'PASS: original constructor route {CTOR_THUNK:08X} -> {CTOR_BODY:08X}, '
              f'{steps} x86 instructions, flags={flags:04X}; GPRs, flags, stack and image match')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--no-generate', action='store_true', help='use existing generated router includes')
    parser.add_argument('--fixture-opt', type=int, choices=(0, 1, 2), default=2,
                        help='host fixture optimization (default: 2)')
    args = parser.parse_args()
    module = json.loads(resolver.CONFIG.read_text())
    image_path = ROOT / module['file']
    if not image_path.is_file():
        print('SKIP: optional original/SimsCS.exe not present')
        return
    if os.name != 'nt':
        print('SKIP: host fixture uses x86_64-windows-gnu')
        return
    if not args.no_generate:
        subprocess.run([sys.executable, '-B', str(ROOT / 'tools/lift_castaway_resolver.py')], cwd=ROOT, check=True)

    with tempfile.TemporaryDirectory(prefix='castaway-resolver-') as tmp:
        out = Path(tmp)
        graph = json.loads((ROOT / module['resolver_graph']).read_text())
        # Both keyboard traps returned through the CLC/SBB thunk at 004132B2.
        pe = resolver.pefile.PE(str(image_path), fast_load=True)
        def image_word(va):
            return pe.get_dword_at_rva(va - pe.OPTIONAL_HEADER.ImageBase)
        continuation = (image_word(0x01D8B3AC) - image_word(0x0044C191)) & 0xFFFFFFFF
        assert continuation == 0x005324FB and continuation in graph['device_missing_continuations']
        assert graph['sites'][str(continuation)] == '85c0'  # TEST EAX,EAX
        with open(ROOT / 'config/SimsCS.seeds.json', encoding='utf-8') as f:
            assert set(graph['observed_native_exits']) <= {int(x, 0) for x in json.load(f)}
        pc = str(CTOR_THUNK)
        graph['sites'][pc] = '90' + graph['sites'][pc][2:]
        bad_graph = out / 'bad_graph.json'
        bad_graph.write_text(json.dumps(graph), encoding='ascii')
        try:
            resolver.read_graph(dict(module, resolver_graph=bad_graph), image_path)
        except ValueError as error:
            assert 'Original PE bytes differ' in str(error)
        else:
            raise AssertionError('generator accepted a modified graph instruction')
        lib = compile_fixture(out, opt=args.fixture_opt)
        try:
            check(lib, image_path)
        finally:
            _ctypes.FreeLibrary(lib._handle)


if __name__ == '__main__':
    main()
