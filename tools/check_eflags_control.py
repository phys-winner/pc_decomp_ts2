"""Compare lifted AC/ID behavior to Unicorn (Windows x64, Zig).

Run: python -B tools/check_eflags_control.py
Only bounded synthetic blocks are emitted, to a temporary directory.
"""
import _ctypes
import ctypes as ct
from itertools import product
from pathlib import Path
import struct
import subprocess
import zig_build
import tempfile

from unicorn import Uc, UC_ARCH_X86, UC_MODE_32
from unicorn import x86_const as X

from lift_castaway_resolver import Cs, CS_ARCH_X86, CS_MODE_32, Instruction, ROOT, emit_blocks

AC, ID = 0x40000, 0x200000
MODELED = AC | ID | 0x8D5 | 0x602  # arithmetic flags, DF, fixed IF and bit 1
REGS = (X.UC_X86_REG_EAX, X.UC_X86_REG_ECX, X.UC_X86_REG_EDX, X.UC_X86_REG_EBX,
        X.UC_X86_REG_ESP, X.UC_X86_REG_EBP, X.UC_X86_REG_ESI, X.UC_X86_REG_EDI,
        X.UC_X86_REG_EFLAGS)


def u32(word):
    return struct.pack('<I', word & 0xFFFFFFFF)


def vectors():
    def init(word):
        return b'\x68' + u32(word) + b'\x9d'  # push imm32; popfd
    code = bytes.fromhex
    read = code('9c5b')  # pushfd; pop ebx
    add = code('b80f00000083c001')
    for bits, df in product((0, AC, ID, AC | ID), (0, 0x400)):
        prefix = init(0x202 | bits | df)
        tag = f'/{bits:06x}/{df:03x}'
        for name, ins in (
            ('immediate', ''), ('add', add.hex()),
            ('adc', 'b8fffffffff983d000'),  # STC; ADC 0 with EAX=0xffffffff
            ('sbb', 'b800000000f983d800'),  # STC; SBB 0 with EAX=0
            ('sahf', 'b8ff4500009e'), ('fcom', 'd9e8d9eed8d1'),
            ('fcom-sahf', 'd9e8d9eed8d1dfe09eb800000000'),
            ('clc/stc/cmc', add.hex() + 'f8f9f5'),
            ('std/cld', 'fd9c5afc' + add.hex()),  # EDX captures the STD word
        ):
            # FNSTSW's pre-existing x87 TOP difference feeds SAHF's AF; AX is reset.
            mask = MODELED & ~0x10 if name == 'fcom-sahf' else MODELED
            yield name + tag, prefix + code(ins) + read, mask
        for n, (name, ins) in product((0, 1, 32, 33), (('shr', 'd3e8'), ('rol', 'd3c0'), ('rcr', 'd3d8'))):
            # EAX=3 and the chosen carries keep OF=0 at effective count 1.
            carry = 'f8' if name == 'rcr' else 'f9'
            mask = MODELED & ~0x10 if name == 'shr' and n & 31 else MODELED
            yield f'{name}/{n}' + tag, prefix + code(f'b803000000b9{n:02x}000000' + carry + ins) + read, mask
    yield 'clear', init(0x202 | AC | ID) + add + init(0x203) + add + read, MODELED
    yield 'if-fixed', init(1) + add + read, MODELED & ~0x200  # Unicorn here allows IF to change
    yield 'saved-word', init(0xA13 | AC) + read + init(0x202 | ID) + add + code('539d') + read, MODELED
    yield 'saved-word/clear', init(0x202) + read + init(0x202 | AC | ID) + add + code('539d') + read, MODELED
    # Building blocks for the boundary cases, not independent comparisons.
    yield 'A', init(0x202 | AC) + add, None
    yield 'B', init(0x202 | ID) + code('b80300000083e801'), None
    yield 'observe', read, None
    yield 'callback', init(0x202 | ID) + add + code('c3'), None


def host_functions(path, *names):
    # Unmodified function definitions; don't compile unrelated platform/dispatch code.
    text = (ROOT / 'android/host' / path).read_text(encoding='utf-8')
    return ''.join(text[text.rindex('\n', 0, start)+1:text.index('\n}\n', start)+3]
                   for start in (text.index(f' {name}(') for name in names))


def compile_fixture(out, cases):
    md = Cs(CS_ARCH_X86, CS_MODE_32)
    md.detail = True
    blocks = {}
    for _, pc, raw, _ in cases.values():
        blocks[pc] = [Instruction(i.address, i.size, i.mnemonic, i.op_str, bytes(i.bytes), list(i.operands))
                      for i in md.disasm(raw, pc)]
        assert sum(i.size for i in blocks[pc]) == len(raw), hex(pc)
    callback = cases['callback'][1]
    entries = ', '.join(f'block_{pc:08X}' for pc in blocks)
    (out / 'blocks.inc').write_text(emit_blocks(blocks) +
        f'\n#define CALLBACK_PC 0x{callback:08X}u\n#define CALLBACK_BLOCK block_{callback:08X}\n'
        f'static uint32_t (*const blocks[])(int *) = {{{entries}}};\n', encoding='ascii')
    (out / 'host_boundary.inc').write_text(host_functions('core.c', 'void_regs_save', 'void_regs_load') +
        host_functions('threads.c', 'void_call_guest') + '\n#include "guest_jmp.c"\n', encoding='ascii')
    dll = out / 'eflags_control.dll'
    zig_build.run(['zig', 'cc', '-target', 'x86_64-windows-gnu', '-shared', '-O2', '-fno-strict-aliasing',
                    '-I', str(out), '-Iandroid/runtime', '-Iandroid/host', 'tools/fixtures/eflags_control.c',
                    '-o', str(dll)], cwd=ROOT, check=True)

    # Same POPFD/ADD/PUSHFD lowering with the unchanged non-ARM header.
    pc = cases['add/240000/000'][1]
    fallback = out / 'fallback.c'
    fallback.write_text('#define RECOMP_GENERATED_CODE\n#define RECOMP_LOCAL_REGS\n#include <recomp_types.h>\n' +
        emit_blocks({pc: blocks[pc]}) + f'\nuint32_t entry(int *df) {{ return block_{pc:08X}(df); }}\n', encoding='ascii')
    zig_build.run(['zig', 'cc', '-target', 'x86-windows-gnu', '-c',
                    '-I', str(ROOT / 'reference/pcrecomp/runtime/recomp32'), fallback.name,
                    '-o', 'fallback.obj'], cwd=out, check=True)
    return dll


def check(lib, cases):
    lib.step.argtypes = (ct.c_uint, ct.POINTER(ct.c_uint32))
    lib.step.restype = ct.c_uint32
    lib.reset.restype = lib.nonlocal_jump.restype = lib.seed_arithmetic_word.restype = None
    lib.call_guest.argtypes, lib.call_guest.restype = (ct.c_uint,), None
    lib.snapshot.argtypes, lib.snapshot.restype = (ct.c_uint, ct.c_uint), None

    cpu = Uc(UC_ARCH_X86, UC_MODE_32)
    cpu.mem_map(0x10000, 0x8000)
    cpu.mem_map(0x20000, 0x1000)
    for _, pc, raw, _ in cases.values():
        cpu.mem_write(pc, raw)
    blank = cpu.context_save()
    comparisons = 0

    def reset():
        lib.reset()
        cpu.context_restore(blank)
        cpu.reg_write(X.UC_X86_REG_ESP, 0x20800)
        cpu.reg_write(X.UC_X86_REG_EFLAGS, 0x202)

    def step(name, oracle=True):
        index, pc, raw, _ = cases[name]
        if oracle:
            cpu.emu_start(pc, pc + len(raw), count=64)
        state = (ct.c_uint32 * 9)()
        target = lib.step(index, state)
        assert target == pc + len(raw), (name, hex(target))
        return state

    def compare(label, state, mask=MODELED, flag_regs=(3, 8)):
        nonlocal comparisons
        for i, (actual, reg) in enumerate(zip(state, REGS)):
            expected = cpu.reg_read(reg)
            assert not (actual ^ expected) & (mask if i in flag_regs else 0xFFFFFFFF), (
                label, i, hex(actual), hex(expected))
        comparisons += 1

    for name, (_, _, _, mask) in cases.items():
        if mask is None:
            continue
        reset()
        state = step(name)
        compare(name, state, mask, (2, 3, 8) if name.startswith('std/cld/') else (3, 8))
        if name == 'if-fixed':
            assert state[3] & state[8] & 0x200

    # Unsaved CALL or PUSHAD/PUSHFD + CALL + POPFD/POPAD as the scoped-save oracle.
    pc = 0x17F00
    callback = cases['callback'][1]
    for save in (0, 1):
        reset()
        step('A')
        prep, post = (b'\x60\x9c', b'\x9d\x61') if save else (b'', b'')
        code = prep + b'\xe8' + u32(callback - pc - len(prep) - 5) + post
        cpu.mem_write(pc, code)
        cpu.emu_start(pc, pc + len(code), count=64)
        lib.call_guest(save)
        compare(f'callback/save={save}', step('observe'))

    # The CRT buffer has no EFLAGS: compare the bridge to a flag-neutral transfer.
    reset()
    step('A')
    pc = 0x17F40
    _, observed_pc, raw, _ = cases['observe']
    code = b'\xe8' + u32(callback - pc - 5) + b'\xba' + u32(0x20100)
    code += b'\xe9' + u32(observed_pc - pc - len(code) - 5)
    cpu.mem_write(pc, code)
    cpu.emu_start(pc, observed_pc + len(raw), count=64)
    lib.nonlocal_jump()
    compare('guest_jmp', step('observe', oracle=False))

    reset()
    contexts = []
    for slot, name in enumerate(('A', 'B')):
        step(name)
        contexts.append(cpu.context_save())
        lib.snapshot(slot, 1)
    for slot in (0, 1, 0, 1):
        cpu.context_restore(contexts[slot])
        lib.snapshot(slot, 0)
        compare(f'snapshot/{slot}', step('observe'))

    reset()
    lib.seed_arithmetic_word()
    state = step('observe')
    assert state[3] == state[8] == 0x202, list(state)
    assert comparisons == 179, comparisons


def main():
    cases = {name: (i, 0x10000 + i * 0x80, raw, mask) for i, (name, raw, mask) in enumerate(vectors())}
    with tempfile.TemporaryDirectory() as temp:
        lib = ct.CDLL(str(compile_fixture(Path(temp), cases)))
        try:
            check(lib, cases)
        finally:
            _ctypes.FreeLibrary(lib._handle)
    print('PASS: 179 x86 comparisons (including callback, snapshot and guest_jmp), arithmetic-word isolation, non-ARM compile')


if __name__ == '__main__':
    main()
