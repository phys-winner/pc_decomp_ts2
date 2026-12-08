"""Compare isolated resolver LOOP blocks to Unicorn (Windows, Zig, pinned SimsCS PE).

Run with: python -B tools/check_castaway_branches.py
No production graph or generated includes are read or written.
"""
import _ctypes
import ctypes as ct
from dataclasses import replace
import hashlib
from itertools import product
import json
from pathlib import Path
import subprocess
import zig_build
import tempfile

from unicorn import Uc, UC_ARCH_X86, UC_MODE_32
from unicorn import x86_const as X

import lift_castaway_resolver as resolver

REGS = (X.UC_X86_REG_EAX, X.UC_X86_REG_ECX, X.UC_X86_REG_EDX, X.UC_X86_REG_EBX,
        X.UC_X86_REG_ESP, X.UC_X86_REG_EBP, X.UC_X86_REG_ESI, X.UC_X86_REG_EDI)
COUNTS = (0, 1, 2, 0xFFFFFFFF, 0x80000000)
OPCODES = (0xE0, 0xE1, 0xE2)
STATE = ct.c_uint32 * 9


def decode(md, code, pc, count=0):
    return [resolver.Instruction(i.address, i.size, i.mnemonic, i.op_str, bytes(i.bytes), list(i.operands))
            for i in md.disasm(code, pc, count=count)]


def blocks_for(cases):
    return resolver.make_blocks({i.address: i for case in cases for i in case},
                                [case[0].address for case in cases], [])


def check_encodings(md):
    for op in OPCODES:
        for prefix in (0x67, 0x66, 0xF3):
            case = decode(md, bytes((prefix, op, 0xF8)), 0x100100)
            assert len(case) == 1 and case[0].size == 3
            try:
                resolver.emit_blocks(blocks_for([case]))
            except ValueError as error:
                assert 'Unsupported LOOP encoding' in str(error), error
            else:
                raise AssertionError(f'Accepted prefixed LOOP {case[0].bytes.hex()}')
    for op, alias in ((0xE0, 'loopnz'), (0xE1, 'loopz')):
        case = decode(md, bytes((op, 0xF8)), 0x100100)
        alias_case = [replace(case[0], mnemonic=alias)]
        assert resolver.emit_blocks(blocks_for([case])) == resolver.emit_blocks(blocks_for([alias_case]))


def original_cases(md):
    module = json.loads(resolver.CONFIG.read_text(encoding='utf-8'))
    raw = (resolver.ROOT / module['file']).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == module['sha256'], 'Expected pinned SimsCS PE'
    pe = resolver.pefile.PE(data=raw, fast_load=True)
    cases = []
    for pc, target in ((0x01F6607A, 0x01F66062), (0x0239B977, 0x0239B963)):
        case = decode(md, pe.get_data(pc - pe.OPTIONAL_HEADER.ImageBase, 15), pc, count=1)
        insn, = case
        assert insn.mnemonic == 'loop' and insn.get_branch_target() == target, insn
        cases.append(case)
    return cases


def check_case(run, index, case):
    pc = case[0].address
    page = pc & ~0xFFF
    code = b''.join(i.bytes for i in case)
    cpu = Uc(UC_ARCH_X86, UC_MODE_32)
    cpu.mem_map(page, 0x1000)
    cpu.mem_write(pc, code)

    cmp_first = len(case) == 2
    # Independently toggle CF/ZF/SF/OF, with both settings of PF/AF/DF/AC/ID.
    flags = ((0x202, 0xED7) if cmp_first else
             [base | sum(bits) for base in (0x202, 0x240616)
              for bits in product((0, 1), (0, 0x40), (0, 0x80), (0, 0x800))])
    seen = set()
    for count, flag_word in product(COUNTS, flags):
        reduced = (count - 1) & 0xFFFFFFFF
        # CMP ECX, EBX must see equal-before/unequal-after and vice versa.
        for ebx in ((count, reduced) if cmp_first else (0xFEDCBA98,)):
            values = (0x12345678, count, 0x87654321, ebx, 0x200500,
                      0x200800, 0x11223344, 0x99AABBCC)
            state = STATE(*values, flag_word)
            actual_pc = run(index, state)

            for reg, value in zip(REGS, values):
                cpu.reg_write(reg, value)
            cpu.reg_write(X.UC_X86_REG_EFLAGS, flag_word)
            cpu.emu_start(pc, 0, count=len(case))
            expected_pc = cpu.reg_read(X.UC_X86_REG_EIP)
            expected_regs = [cpu.reg_read(reg) for reg in REGS]
            expected_flags = cpu.reg_read(X.UC_X86_REG_EFLAGS)
            label = f'{case}, ECX={count:#x}, EBX={ebx:#x}, EFLAGS={flag_word:#x}'
            assert actual_pc == expected_pc, (label, hex(actual_pc), hex(expected_pc))
            assert list(state[:8]) == expected_regs == [values[0], reduced, *values[2:]], label
            assert state[8] == expected_flags, (label, hex(state[8]), hex(expected_flags))
            if not cmp_first:
                assert state[8] == flag_word, label
            seen.add(actual_pc)
    assert seen == {case[-1].get_branch_target(), case[-1].end_address}, case


def main():
    md = resolver.Cs(resolver.CS_ARCH_X86, resolver.CS_MODE_32)
    md.detail = True
    check_encodings(md)
    cases = [decode(md, prefix + bytes((op, rel)), 0x100100 + group * 0x100 + n * 0x10)
             for group, (prefix, rel) in enumerate(((b'', 0xF8), (b'\x39\xD9', 8)))
             for n, op in enumerate(OPCODES)] + original_cases(md)
    body = resolver.emit_blocks(blocks_for(cases))
    entries = ', '.join(f'block_{case[0].address:08X}' for case in cases)
    with tempfile.TemporaryDirectory() as temp:
        out = Path(temp)
        (out / 'blocks.inc').write_text(body + f'\nstatic uint32_t (*const blocks[])(int *) = {{{entries}}};\n',
                                        encoding='ascii')
        dll = out / 'castaway-branches.dll'
        zig_build.run(['zig', 'cc', '-target', 'x86_64-windows-gnu', '-shared', '-O2',
                        '-I', str(out), '-Iandroid/runtime', 'tools/fixtures/castaway_branches.c', '-o', str(dll)],
                       cwd=resolver.ROOT, check=True)
        lib = ct.CDLL(str(dll))
        try:
            run = lib.run
            run.argtypes = (ct.c_uint, ct.POINTER(ct.c_uint32))
            run.restype = ct.c_uint32
            for index, case in enumerate(cases):
                check_case(run, index, case)
        finally:
            _ctypes.FreeLibrary(lib._handle)
    print('PASS: LOOP/LOOPE/LOOPNE vs Unicorn, lazy CMP, prefix rejection, and both original PE sites')


if __name__ == '__main__':
    main()
