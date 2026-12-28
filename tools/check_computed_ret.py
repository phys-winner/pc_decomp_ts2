"""Differential tests of computed RET and IAT call-as-JMP on x86 and ARM64.

Run with Python, Unicorn, pyelftools and the Android NDK (ANDROID_NDK, as in
build_android.py). Only temporary fixture sources/ELFs are built; no device.
"""
import io
import json
from pathlib import Path
import struct
import subprocess
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM64, UC_ARCH_X86, UC_MODE_ARM, UC_MODE_32
from unicorn import arm64_const as A, x86_const as X

import build_android as build
import lift_sims2 as lift
import liftlib as lib
from tools.pe.pe_analyze import Section

BASE, ENTRY, TARGET, CONT = 0x400000, 0x401000, 0x401040, 0x401080
STOP, STACK, SP = 0xDEAD0000, 0x20000, 0x20800
ARG = 0x11223344
SPECS = lift.CONFIG['modules']
CASTAWAY = lift.module_spec('SimsCS')


def push(value):
    return b'\x68' + struct.pack('<I', value)


# Caller makes a frame and sets flags, then jumps by replacing the guest stack
# top. Callee sees both, changes flags and EBP, and cleans ARG off the stack.
# The continuation observes new flags/EBP/ESP, restores EBP, and pops DEAD + 8.
ENTRY_BYTES = bytes.fromhex('55 89e5 39c8') + push(ARG) + push(CONT) + push(TARGET) + b'\xc3'
TARGET_BYTES = bytes.fromhex('0f92c2 0f94c6 8b442404 334508 8d6d04 39c8 c20400')
CONT_BYTES = bytes.fromhex('0f92c3 0f94c7 8b7504 89e7 5d c20800')
CODE = ENTRY_BYTES.ljust(0x40, b'\x90') + TARGET_BYTES.ljust(0x40, b'\x90') + CONT_BYTES

IAT, HLE = 0x402000, 0x70000000
IAT_JMP = b'\xff\x25' + struct.pack('<I', IAT)
IMPORTS = {IAT: ('test.dll', '_FakeStdcall@4')}
IMPORT_PROLOGUE = bytes.fromhex('55 89e5 56 8b7508')
IMPORT_ARG = bytes.fromhex('39c8 56')  # cmp eax, ecx; push esi
IMPORT_ENTRY = IMPORT_PROLOGUE + IMPORT_ARG + push(CONT) + IAT_JMP
IMPORT_CONT = bytes.fromhex('0f92c3 0f94c7 89f1 5e 5d c20400')
IMPORT_CODE = IMPORT_ENTRY.ljust(CONT - ENTRY, b'\xcc') + IMPORT_CONT
# The third input stack word selects how to enter exactly the same thin thunk:
# zero uses push CONT; push TARGET; ret, nonzero uses a normal CALL.
THUNK_REAL = IMPORT_ARG + push(CONT) + push(TARGET) + b'\xc3'
THUNK_CALL = IMPORT_ARG + b'\xe8'
THUNK_BRANCH = IMPORT_PROLOGUE + bytes.fromhex('837d0c00 75') + bytes([len(THUNK_REAL)])
THUNK_CALL_RETURN = ENTRY + len(THUNK_BRANCH + THUNK_REAL + THUNK_CALL) + 4
THUNK_ENTRY = (THUNK_BRANCH + THUNK_REAL + THUNK_CALL + struct.pack('<i', TARGET - THUNK_CALL_RETURN)
               + IMPORT_CONT)
THUNK_CODE = THUNK_ENTRY.ljust(TARGET - ENTRY, b'\xcc') + IAT_JMP.ljust(CONT - TARGET, b'\xcc') + IMPORT_CONT
# Capture entry CF/ZF in DL/DH, compute a result, then set distinct return
# flags and consume the return word and argument with RET 4. The annotated
# case XORs the return word with the arg; the thin thunk uses the arg alone
# because native x86 CALL and the synthetic C call use different return words.
HLE_BYTES = bytes.fromhex('0f92c2 0f94c6 8b0424 33442404 39c8 c20400')
THUNK_HLE_BYTES = bytes.fromhex('0f92c2 0f94c6 8b442404 39c8 c20400')
IMPORT_TRANSFER = ('{ uint32_t _rt = MEM32(esp);\n'
                   '      RECOMP_ITAIL(MEM32(0x00402000u));\n'
                   '      RECOMP_FLAGS_IN(); RECOMP_FLAGS_OUT();\n'
                   '      if (_rt != RECOMP_RETADDR) RECOMP_RET_JUMP(_rt);\n'
                   '      ')


def decoder_for(raw, enabled):
    section = Section('.text', ENTRY - BASE, len(raw), 0, len(raw), 0x60000020)
    return lib.BoundedDisassembler(raw, BASE, [section], function_boundaries=[(TARGET, CONT)],
                                  computed_ret=enabled)


def check_fixture_generation(out):
    assert [m['name'] for m in SPECS if m.get('computed_ret')] == ['SimsCS']
    decoder = decoder_for(CODE, True)
    entry = decoder.disassemble_function(ENTRY)
    assert entry.end == ENTRY + len(ENTRY_BYTES)
    assert lib.function_dispatch_targets(entry) == {TARGET, CONT}
    # Another call encoding stores its continuation, then tail-jumps to the
    # callee. Decode must stop at JMP instead of entering the following junk.
    jump_at = ENTRY + len(ENTRY_BYTES) - 6
    jump_entry = ENTRY_BYTES[:-6] + b'\xe9' + struct.pack('<i', TARGET - jump_at - 5)
    jump_code = jump_entry.ljust(0x40, b'\xcc') + CODE[0x40:]
    jump = decoder_for(jump_code, True).disassemble_function(ENTRY)
    assert jump.end == ENTRY + len(jump_entry)
    assert lib.function_dispatch_targets(jump) == {TARGET, CONT}
    # RET 4 after two pushes still targets the top word, but skips the lower one.
    cleanup_code = ENTRY_BYTES[:-1] + b'\xc2\x04\x00' + CODE[len(ENTRY_BYTES) + 2:]
    cleanup = decoder_for(cleanup_code, True).disassemble_function(ENTRY)
    assert lib.function_dispatch_targets(cleanup) == {TARGET}
    # An ordinary pushed constant is not a CFG edge; don't trust a lower code
    # address if the top of stack doesn't name code in this image.
    data_code = ENTRY_BYTES[:-6] + push(ARG) + CODE[len(ENTRY_BYTES) - 1:]
    assert not lib.function_dispatch_targets(decoder_for(data_code, True).disassemble_function(ENTRY))

    boundaries = [(TARGET, CONT)]
    emit_fixture(out, CODE, {}, lift.module_spec('Sims2EP9'), {ENTRY}, boundaries=boundaries)
    chunk, dispatch = emit_fixture(out, CODE, {}, CASTAWAY, {ENTRY, CONT, TARGET}, boundaries=boundaries)

    # Since 0.6-dev every module checks the popped return word (Legacy too): the
    # marker returns to C exactly like the vendor's plain return, anything else is
    # dispatched after the RET N cleanup. DOS lifting keeps the vendor emission.
    legacy, computed, vendor = lib.CheckedLifter(), lib.CheckedLifter(computed_ret=True), lib.Lifter()
    for address in (ENTRY, TARGET, CONT):
        ret = decoder_for(CODE, False).disassemble_function(address).blocks[address].instructions[-1]
        size = 4 + (ret.operands[0].imm if ret.operands else 0)
        [line] = legacy.lift_instruction(ret)
        assert line.startswith(f'{{ uint32_t _rt = MEM32(esp); esp += {size}; RECOMP_FLAGS_OUT(); '
                               'if (_rt != RECOMP_RETADDR) RECOMP_RET_JUMP(_rt); return; } ')
        assert [line] == computed.lift_instruction(ret)
        [plain] = vendor.lift_instruction(ret)
        assert plain.startswith(f'RECOMP_FLAGS_OUT(); esp += {size}; return;'), plain
        assert lib.CheckedLifter(dos=True).lift_instruction(ret) == lib.Lifter(dos=True).lift_instruction(ret)

    return chunk, dispatch


def emit_fixture(out, code, imports, module, addresses, *, boundaries=(), initial_targets=None):
    enabled = module.get('computed_ret', False)
    raw = out / 'fixture.bin'
    raw.write_bytes(code)
    info = SimpleNamespace(image_base=BASE, entry_point_rva=ENTRY - BASE,
                           sections=decoder_for(code, enabled).sections)
    tables = ({}, {}, [], boundaries)
    with patch.object(lib, 'analyze_pe', return_value=info), patch.object(lib, 'build_iat_map', return_value=imports):
        # Reject speculative immediates: only control-flow edges can discover
        # the continuation, in both serial and worker closure.
        _, imports, decoder, functions, rejected = lib.collect_functions(
            raw, [], trusted=set(), computed_ret=enabled, label=module['name'])
        assert set(functions) == addresses and not rejected
        lift._closure_init(raw, tables, module, [], [])
        with patch.dict(lift._CLOSURE, trusted=SimpleNamespace(accepts_immediate=lambda *_: False)):
            expected = addresses - {ENTRY} if initial_targets is None else initial_targets
            assert lift._closure_batch([ENTRY]) == [(ENTRY, True, sorted(expected))]

        serial, worker = (out / (module['prefix'] + suffix) for suffix in ('-serial', '-worker'))
        worker.mkdir(parents=True)
        report = lib.emit_functions(serial, imports, decoder, functions, label=module['name'])
        lift._worker_init(raw, tables, addresses, 'recomp', worker, enabled)
        name, *_ = lift._worker_bucket((ENTRY >> lib.CHUNK_BITS, sorted(addresses)))
        assert report['sources'] == [name]
        chunk = serial / name
        assert chunk.read_bytes() == (worker / name).read_bytes()
        returns = any(i.mnemonic in ('ret', 'retn') for f in functions.values()
                      for b in f.blocks.values() for i in b.instructions)
        assert returns or not enabled
        assert (b'RECOMP_RET_JUMP' in chunk.read_bytes()) == returns
    dispatch = serial / 'dispatch.c'
    lib.emit_dispatch(dispatch, addresses, ['recomp_funcs.h'])
    return chunk, dispatch


def check_import_generation(out):
    out.mkdir()
    chunk, dispatch = emit_fixture(out, IMPORT_CODE, IMPORTS, CASTAWAY, {ENTRY, CONT})
    text = chunk.read_text()
    assert f'PUSH32(esp, 0x{CONT:08X}u);' in text and IMPORT_TRANSFER in text
    legacy, _ = emit_fixture(out, IMPORT_CODE, IMPORTS, lift.module_spec('Sims2EP9'), {ENTRY})
    assert IMPORT_TRANSFER not in legacy.read_text()
    assert '_itail_tgt = (uint32_t)(MEM32(0x402000)); goto _ljump;' in legacy.read_text()

    decoder = decoder_for(IMPORT_CODE, True)
    entry = decoder.disassemble_function(ENTRY, IMPORTS)
    jmp = entry.blocks[ENTRY].instructions[-1]
    assert jmp.pushed_continuation == CONT
    assert lib.function_dispatch_targets(entry) == {CONT}

    def lift_jmp(instruction, **kwargs):
        return lib.CheckedLifter(**kwargs).lift_instruction(instruction)

    # An entry into the same JMP that skips the PUSH must also use the actual
    # stack return word, even though it has no adjacent-push annotation.
    bare = decoder.disassemble_function(jmp.address, IMPORTS).blocks[jmp.address].instructions[0]
    assert not hasattr(bare, 'pushed_continuation')
    # A direct predecessor that skips the PUSH makes JMP a block leader.
    split = (b'\x74\x05' + push(CONT) + IAT_JMP).ljust(CONT - ENTRY, b'\xcc') + IMPORT_CONT
    split_entry = decoder_for(split, True).disassemble_function(ENTRY, IMPORTS)
    joined = split_entry.blocks[ENTRY + 7].instructions[0]
    assert not hasattr(joined, 'pushed_continuation')
    assert lib.function_dispatch_targets(split_entry) == set()
    for instruction in (bare, joined):
        assert lift_jmp(instruction, iat_map=IMPORTS, computed_ret=True)[:-1] == lift_jmp(
            jmp, iat_map=IMPORTS, computed_ret=True)[:-1]
    for instruction in (bare, jmp):
        assert lift_jmp(instruction, iat_map={}, computed_ret=True) == lib.Lifter().lift_instruction(instruction)
        assert lift_jmp(instruction, iat_map=IMPORTS) == lib.Lifter().lift_instruction(instruction)
        assert lift_jmp(instruction, iat_map=IMPORTS, computed_ret=True, dos=True) == lib.Lifter(
            iat_map=IMPORTS, dos=True).lift_instruction(instruction)
    # The same displacement with an FS override or base/index register is
    # not an absolute IAT reference, even when preceded by PUSH imm32.
    for branch in (b'\x64' + IAT_JMP, b'\xff\xa0' + IAT_JMP[2:], b'\xff\x24\x85' + IAT_JMP[2:]):
        code = (IMPORT_ENTRY[:-len(IAT_JMP)] + branch).ljust(CONT - ENTRY, b'\xcc') + IMPORT_CONT
        instruction = decoder_for(code, True).disassemble_function(ENTRY, IMPORTS).blocks[ENTRY].instructions[-1]
        assert instruction.pushed_continuation == CONT
        assert lift_jmp(instruction, iat_map=IMPORTS, computed_ret=True) == lib.Lifter().lift_instruction(instruction)

    # Synthetic EH metadata exercises the vendor's exit cleanup insertion.
    # Keep the owner live across both transfers, then clean up on C return.
    for function in (entry, decoder.disassemble_function(jmp.address, IMPORTS)):
        function.eh_resume, function.eh_frame_bias = {function.address}, 0
        lifter = lib.CheckedLifter(iat_map=IMPORTS, computed_ret=True)
        eh_body, _ = lib.lift_body(lifter, decoder, IMPORTS, function, f'sub_{function.address:08X}')
        assert IMPORT_TRANSFER + '{ RECOMP_EH_LEAVE(); RECOMP_REGS_OUT(); return; }' in eh_body, eh_body
    print('PASS: IAT tail annotation, serial/worker emission, Legacy/DOS and non-IAT guards, EH exit order')
    return chunk, dispatch


def check_thunk_generation(out):
    out.mkdir()
    decoder = decoder_for(THUNK_CODE, True)
    thunk = decoder.disassemble_function(TARGET, IMPORTS)
    [jmp] = thunk.blocks[TARGET].instructions
    assert not hasattr(jmp, 'pushed_continuation')
    assert lib.function_dispatch_targets(thunk) == set()
    chunk, dispatch = emit_fixture(out, THUNK_CODE, IMPORTS, CASTAWAY, {ENTRY, CONT, TARGET},
                                   boundaries=[(TARGET, CONT)])
    text = chunk.read_text()
    assert 'RECOMP_CALL(sub_00401040)' in text
    assert IMPORT_TRANSFER in text.split('void sub_00401040(void) {', 1)[1].split('\n}', 1)[0]
    print('PASS: shared thin IAT thunk and both callers in serial/worker closure and emission')
    return chunk, dispatch


def check_original_constructor():
    path = lib.ROOT / CASTAWAY['file']
    if not path.is_file():
        print('SKIP original constructor: optional SimsCS.exe not present')
        return
    raw = path.read_bytes()
    assert lift.sha256(raw) == CASTAWAY['sha256']
    catalog_path = lib.ROOT / CASTAWAY['ida_catalog']
    catalog = json.loads(catalog_path.read_text())['functions']
    tables = lift.load_tables(CASTAWAY)
    ctor, first, second, callee = 0x4586AD, 0x4586CF, 0x4586E5, 0x40EB6E
    # Start from the observed live entry; don't modify the original pointer table.
    lift._closure_init(path, tables, CASTAWAY, catalog, [ctor])
    decoder = lift._CLOSURE['decoder']
    for address, ret, continuation in ((ctor, 0x4586C6, first), (first, 0x4586DC, second)):
        function = decoder.disassemble_function(address)
        assert set(function.blocks) == {address}
        assert function.blocks[address].instructions[-1].address == ret and function.end == ret + 1
        assert lib.function_dispatch_targets(function) == {continuation, callee}
        [(entry, ok, found)] = lift._closure_batch([address])
        assert entry == address and ok and {continuation, callee} <= set(found)
        assert not (set(found) & set(range(ret + 1, continuation)))
    print('PASS: original constructor and first continuation, seeded at 004586AD')
    function = decoder.disassemble_function(0x00542E5E)
    assert function.end == 0x00542E77
    assert {0x00542E7F, 0x0040EABC} <= lib.function_dispatch_targets(function)
    [(entry, ok, found)] = lift._closure_batch([0x00542E5E])
    assert entry == 0x00542E5E and ok and 0x00542E7F in found
    print('PASS: original push-continuation/JMP allocator call at 00542E6D')
    imports = lift._CLOSURE['imports']
    assert imports[0x011951E0] == ('KERNEL32.dll', 'EnterCriticalSection')
    entry, continuation = 0x0057A13F, 0x0057A15C
    function = decoder.disassemble_function(entry, imports)
    setup = function.blocks[entry].instructions
    assert b''.join(i.bytes for i in setup) == bytes.fromhex('56 8b742408 56 685ca15700 ff25e0511901')
    assert function.end == 0x0057A150 and setup[-1].pushed_continuation == continuation
    assert lib.function_dispatch_targets(function) == {continuation}
    [(address, ok, found)] = lift._closure_batch([entry])
    assert address == entry and ok and continuation in found
    resume = decoder.disassemble_function(continuation, imports)
    assert [i.mnemonic for i in resume.blocks[continuation].instructions][-2:] == ['pop', 'ret']
    lifter = lib.CheckedLifter(iat_map=imports, computed_ret=True)
    body, _ = lib.lift_body(lifter, decoder, imports, function, f'sub_{entry:08X}')
    assert IMPORT_TRANSFER.replace('00402000', '011951E0') in body
    print('PASS: original 0057A13F IAT call-as-JMP closes and emits its 0057A15C continuation')


def emulate_arm(binary, import_tail):
    elf = ELFFile(io.BytesIO(binary.read_bytes()))
    symbols = {s.name: s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
    cpu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    base, guest, stack = 0x10000000, 0x2000000000, 0x50000000
    for address, size in ((base, 0x100000), (stack, 0x10000), (guest + STACK, 0x1000), (STOP, 0x1000)):
        cpu.mem_map(address, size)
    for segment in elf.iter_segments():
        if segment['p_type'] == 'PT_LOAD' and segment['p_filesz']:
            cpu.mem_write(base + segment['p_vaddr'], segment.data())
    reloc = elf.get_section_by_name('.rela.dyn')
    if reloc is not None:
        for row in reloc.iter_relocations():
            assert row['r_info_type'] == 1027  # R_AARCH64_RELATIVE
            cpu.mem_write(base + row['r_offset'], struct.pack('<Q', base + row['r_addend']))

    if import_tail:
        cpu.mem_map(guest + IAT, 0x1000)

    def run(a, c, bp, memory, binding):
        cpu.mem_write(guest + STACK, memory)
        if import_tail:
            cpu.mem_write(guest + IAT, struct.pack('<I', binding))
        cpu.reg_write(A.UC_ARM64_REG_SP, stack + 0xF000)
        cpu.reg_write(A.UC_ARM64_REG_LR, STOP)
        for reg, value in zip((A.UC_ARM64_REG_X0, A.UC_ARM64_REG_X1, A.UC_ARM64_REG_X2, A.UC_ARM64_REG_X3),
                              (a, c, bp, SP)):
            cpu.reg_write(reg, value)
        cpu.emu_start(base + symbols['run_fixture'], STOP, count=2000)
        assert cpu.reg_read(A.UC_ARM64_REG_PC) == STOP
        regs = struct.unpack('<8I', cpu.mem_read(base + symbols['g_m'], 32))
        return regs, cpu.reg_read(A.UC_ARM64_REG_X0), bytes(cpu.mem_read(guest + STACK, 0x1000))

    return run


def check_runtime(out, source, dispatch, *, import_tail=False, thunk=False):
    c_fixture = lib.ROOT / 'tools/fixtures/computed_ret.c'
    import_tail = import_tail or thunk
    x86 = Uc(UC_ARCH_X86, UC_MODE_32)
    for address in (ENTRY, STACK, STOP):
        x86.mem_map(address, 0x1000)
    x86.mem_write(ENTRY, THUNK_CODE if thunk else IMPORT_CODE if import_tail else CODE)
    if import_tail:
        x86.mem_map(IAT, 0x1000)
        x86.mem_map(HLE, 0x2000)
        for address in (HLE, HLE + 0x1000):
            x86.mem_write(address, THUNK_HLE_BYTES if thunk else HLE_BYTES)
    regs = (X.UC_X86_REG_EAX, X.UC_X86_REG_ECX, X.UC_X86_REG_EDX, X.UC_X86_REG_ESP,
            X.UC_X86_REG_EBX, X.UC_X86_REG_ESI, X.UC_X86_REG_EDI, X.UC_X86_REG_EBP)
    for local in (False, True):
        generated, binary = out / 'generated.c', out / 'fixture.elf'
        text = source.read_bytes()
        generated.write_bytes(b'#define RECOMP_LOCAL_REGS\n' + build.localize_registers(text) if local else text)
        defines = ['-DFIXTURE_IMPORT_TAIL'] if import_tail else []
        if thunk:
            defines.append('-DFIXTURE_IMPORT_THUNK')
        subprocess.run([str(build.CLANG), *build.COMMON, *defines, '-O2', '-fno-builtin', '-fno-stack-protector',
                        '-nostdlib', '-Iandroid/runtime', '-Wl,--gc-sections,-e,run_fixture,--pack-dyn-relocs=none',
                        str(c_fixture), str(generated), str(dispatch), '-o', str(binary)], cwd=lib.ROOT, check=True)
        run_arm = emulate_arm(binary, import_tail)
        for ordinary_call in ((False, True) if thunk else (False,)):
            for i, (a, c, result) in enumerate(((1, 2, 2), (7, 7, 0), (5, 4, 0x80000000), (0, 0xFFFFFFFF, 1))):
                bp, unused = 0x12345678, 0xCAFEFFFF
                binding = HLE + 0x1000 * (i % 2)
                argument = result if thunk else (CONT if import_tail else ARG) ^ result
                if import_tail:
                    x86.mem_write(IAT, struct.pack('<I', binding))
                memory = bytearray(b'\xa5' * 0x1000)
                selector = 0 if thunk and not ordinary_call else 0xFEDCBA98
                struct.pack_into('<3I', memory, SP - STACK, STOP, argument, selector)
                x86.mem_write(STACK, bytes(memory))
                for reg, value in zip(regs, (a, c, unused, SP, unused, unused, unused, bp)):
                    x86.reg_write(reg, value)
                x86.reg_write(X.UC_X86_REG_EFLAGS, 0x202)
                x86.emu_start(ENTRY, STOP, count=100)
                assert x86.reg_read(X.UC_X86_REG_EIP) == STOP
                expected = tuple(x86.reg_read(reg) for reg in regs)
                if import_tail:
                    assert expected[:2] == (result, argument)
                    assert expected[3] == SP + 8 and expected[5:] == (unused, unused, bp)
                    if i < 2:
                        # CF/ZF as seen by the HLE (DX), then as seen after
                        # the HLE (BX) must differ in these cases.
                        assert (expected[2] ^ expected[4]) & 0xffff
                else:
                    assert expected[3] == SP + 12 and expected[6:] == (SP - 4, bp)
                arm_regs, arm_flags, arm_memory = run_arm(a, c, bp, bytes(memory), binding)
                assert arm_regs == expected, (local, ordinary_call, a, c, arm_regs, expected)
                assert arm_flags == x86.reg_read(X.UC_X86_REG_EFLAGS)
                expected_memory = x86.mem_read(STACK, 0x1000)
                if ordinary_call:
                    # The only difference is the consumed CALL return word:
                    # normalize the native fall-through VA to synthetic DEAD.
                    return_slot = SP - 16 - STACK  # saved EBP, saved ESI, arg, return
                    assert struct.unpack_from('<I', expected_memory, return_slot) == (THUNK_CALL_RETURN,)
                    struct.pack_into('<I', expected_memory, return_slot, STOP)
                assert arm_memory == expected_memory
    case = 'thin IAT thunk (real/DEAD)' if thunk else 'IAT JMP/C-return' if import_tail else 'computed RET'
    print(f'PASS: {16 if thunk else 8} {case} x86/ARM64 differential cases (global and localized registers)')


def main():
    with tempfile.TemporaryDirectory(prefix='s2-computed-ret-') as tmp:
        out = Path(tmp)
        source, dispatch = check_fixture_generation(out)
        check_runtime(out, source, dispatch)
        source, dispatch = check_import_generation(out / 'import-tail')
        check_runtime(out / 'import-tail', source, dispatch, import_tail=True)
        source, dispatch = check_thunk_generation(out / 'import-thunk')
        check_runtime(out / 'import-thunk', source, dispatch, thunk=True)
    check_original_constructor()


if __name__ == '__main__':
    main()
