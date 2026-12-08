"""Check source-defined constant call-gate returns, including padded/reordered stubs.

No device or game execution. The optional host differential uses the existing
production-router fixture and stops before ordinary native game bodies.
"""
import argparse
import ctypes as ct
import _ctypes
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile

from capstone import Cs, CS_ARCH_X86, CS_MODE_32
from capstone.x86_const import X86_OP_IMM, X86_OP_MEM, X86_OP_REG
import pefile
from unicorn import Uc, UC_ARCH_X86, UC_MODE_32
from unicorn import x86_const as X

import lift_castaway_resolver as resolver

ROOT = resolver.ROOT
EXPECTED = {0x01D901A7, 0x01D94832, 0x01D9A4C1, 0x01DA63E8}
MISSING_BEFORE = {0x01D94832, 0x01D9A4C1, 0x01DA63E8}


def inert(i):
    ops = i.operands
    if i.mnemonic == 'nop':
        return True
    if i.mnemonic in ('mov', 'xchg') and len(ops) == 2:
        return all(o.type == X86_OP_REG and o.size == 4 for o in ops) and ops[0].reg == ops[1].reg
    if i.mnemonic == 'lea' and len(ops) == 2:
        a, b = ops
        return (a.type == X86_OP_REG and a.size == 4 and b.type == X86_OP_MEM and
                b.mem.base == a.reg and not (b.mem.index or b.mem.disp or b.mem.segment))
    return (i.mnemonic in ('sar', 'shr', 'shl', 'rol', 'ror') and len(ops) == 2 and
            ops[0].type == X86_OP_REG and ops[0].size == 4 and
            ops[1].type == X86_OP_IMM and ops[1].imm == 0)


def match(md, image, base, stub):
    """Prove the return word independently of initial registers and flags.

    Only exact no-ops, MOV/XOR EAX immediates, one stack adjustment and PUSH
    EAX are accepted. Unknown memory inputs, counters and branches fail closed.
    The computed helper and its RET remain dynamic in production.
    """
    target = None
    xored = pushed = False
    delta = None
    path = []
    for i in md.disasm(image[stub-base:stub-base+96], stub):
        path.append(i)
        b = bytes(i.bytes)
        if inert(i):
            continue
        if len(b) == 5 and b[0] == 0xB8 and target is None:
            target = int.from_bytes(b[1:], 'little')
        elif len(b) == 5 and b[0] == 0x35 and target is not None and not xored and not pushed:
            target ^= int.from_bytes(b[1:], 'little')
            xored = True
        elif b == b'\x50' and xored and not pushed:
            pushed = True
        elif ((len(b) == 7 and b[:3] == b'\x81\x04\x24' and not pushed) or
              (len(b) == 8 and b[:4] == b'\x81\x44\x24\x04' and pushed)) and delta is None:
            delta = int.from_bytes(b[-4:], 'little')
        elif b == b'\xc3' and pushed and delta is not None:
            continuation = (stub + delta) & 0xFFFFFFFF
            if continuation == i.address + i.size:
                return dict(stub=stub, helper=target, continuation=continuation, path=path)
            return None
        else:
            return None
    return None


def scan(pe, image):
    """Scan every file-backed executable section, not just admitted graph sites."""
    md = Cs(CS_ARCH_X86, CS_MODE_32)
    md.detail = True
    base = pe.OPTIONAL_HEADER.ImageBase
    rows = {}
    for section in pe.sections:
        if not section.Characteristics & 0x20000000:
            continue
        lo = section.VirtualAddress
        payload = image[lo:lo+min(section.Misc_VirtualSize, section.SizeOfRawData)]
        # Source self-address via PUSH/PUSH/RET or PUSH/JMP. Padding between
        # the transfer and stub is allowed; it is never decoded as code.
        for prefix in re.finditer(rb'\x68(.{4})', payload, re.S):
            entry = base + lo + prefix.start()
            stub = int.from_bytes(prefix[1], 'little')
            if not entry + 7 <= stub <= entry + 64:
                continue
            j = next(md.disasm(image[entry-base+5:entry-base+16], entry+5, count=1), None)
            if j is None:
                continue
            end = j.address + j.size
            if j.mnemonic == 'push' and bytes(j.bytes) == prefix[0]:
                if image[end-base:end-base+1] != b'\xc3':
                    continue
            elif not (j.mnemonic == 'jmp' and j.operands[0].type == X86_OP_IMM and
                      j.operands[0].imm == stub):
                continue
            row = match(md, image, base, stub)
            if row:
                row['entry'] = entry
                rows[row['continuation']] = row
    return rows


def differential(image):
    # Reuse the unchanged production dispatch/router fixture. Its unregistered
    # native destinations trap before execution, providing an exact stop point.
    import check_castaway_resolver as fixture
    with tempfile.TemporaryDirectory(prefix='castaway-stack-returns-') as tmp:
        lib = fixture.compile_fixture(Path(tmp))
        try:
            lib.init()
            cpu_array = ct.c_uint32 * 9
            arena = ct.create_string_buffer(fixture.BASE + len(image))
            count = 0
            for pc in sorted(MISSING_BEFORE):
                for flags in (0x246, 0xAD7, 0x240AD7):
                    sp = fixture.SP
                    regs = list(fixture.VALUES)
                    regs[0] = 0x0E7951F5
                    regs[5] = sp + 128
                    # The gate's output, saved flags and scratch values. All
                    # memory dereferenced by these continuation prefixes is valid.
                    words = [0xF186AE0E, flags, 0x12345678, 0x13572468,
                             flags, flags, flags, flags, flags, flags, flags, flags]
                    ct.memset(ct.addressof(arena), 0, len(arena))
                    ct.memmove(ct.addressof(arena)+fixture.BASE, image, len(image))
                    struct.pack_into('<12I', arena, sp, *words)
                    lib.setup(arena, cpu_array(*regs), flags)
                    result = ct.c_int()
                    stop = lib.run(pc, 1, ct.byref(result))
                    assert result.value == 1 and fixture.BASE <= stop < 0x01195000, (hex(pc), hex(stop))
                    got = cpu_array()
                    lib.snapshot(got)

                    uc = Uc(UC_ARCH_X86, UC_MODE_32)
                    uc.mem_map(fixture.BASE, (len(image)+4095) & ~4095)
                    uc.mem_write(fixture.BASE, image)
                    uc.mem_map(fixture.STACK, 0x300000-fixture.STACK)
                    uc.mem_write(sp, struct.pack('<12I', *words))
                    for register, value in zip(fixture.REGS, regs):
                        uc.reg_write(register, value)
                    uc.reg_write(X.UC_X86_REG_EFLAGS, flags)
                    uc.emu_start(pc, stop, count=500)
                    assert uc.reg_read(X.UC_X86_REG_EIP) == stop
                    assert tuple(got[:8]) == tuple(uc.reg_read(r) for r in fixture.REGS), hex(pc)
                    assert not ((got[8] ^ uc.reg_read(X.UC_X86_REG_EFLAGS)) & fixture.FLAG_TEST), hex(pc)
                    for lo, size in ((fixture.STACK, 0x300000-fixture.STACK),
                                     (fixture.BASE, len(image))):
                        assert ct.string_at(ct.addressof(arena)+lo, size) == bytes(uc.mem_read(lo, size)), hex(pc)
                    if pc == 0x01D9A4C1:
                        assert struct.unpack_from('<I', arena, regs[5]-0x10)[0] == 3
                    count += 1
            print(f'PASS: {count} original-x86/production-router continuations; registers, flags and full memory match')
        finally:
            _ctypes.FreeLibrary(lib._handle)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--static-only', action='store_true')
    args = parser.parse_args()
    module = json.loads(resolver.CONFIG.read_bytes())
    image_path = ROOT / module['file']
    graph, sites, _, _ = resolver.read_graph(module, image_path)
    blocks = resolver.make_blocks(sites, resolver.graph_entries(graph), graph['edges'])
    pe = pefile.PE(str(image_path), fast_load=True)
    image = pe.get_memory_mapped_image()
    rows = scan(pe, image)
    assert set(rows) == EXPECTED, [f'{pc:08X}' for pc in rows]
    for pc, row in rows.items():
        assert pc in blocks, f'missing return continuation {pc:08X}'
        assert row['helper'] in blocks, f'missing helper {row["helper"]:08X}'
        for i in row['path']:
            assert sites[i.address].bytes == bytes(i.bytes)
    # Mutation checks guard class selection: a bad arithmetic delta or changed
    # target register must be rejected.
    row = rows[0x01D9A4C1]
    for pc, value in ((0x01D9A4B8, 0x1F), (0x01D9A4BC, 0x51)):
        bad = bytearray(image)
        bad[pc-pe.OPTIONAL_HEADER.ImageBase] = value
        md = Cs(CS_ARCH_X86, CS_MODE_32)
        md.detail = True
        assert match(md, bad, pe.OPTIONAL_HEADER.ImageBase, row['stub']) is None
    assert all(pc in graph['static_return_continuations'] for pc in MISSING_BEFORE)
    print('PASS: all executable sections scanned; 4 constant call-gate returns, including 3 formerly missing entries')
    print(' '.join(f'{pc:08X}' for pc in sorted(rows)))
    if not args.static_only:
        subprocess.run([sys.executable, '-B', str(ROOT/'tools/lift_castaway_resolver.py')],
                       cwd=ROOT, check=True)
        differential(image)


if __name__ == '__main__':
    main()
