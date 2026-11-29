"""Verify the bounded Castaway resolver observation against its PE and emit static C.

No memory dumps, emulation, or prototype files are needed to regenerate it.
"""
import argparse
import hashlib
import json
from pathlib import Path

import pefile
from capstone import Cs, CS_ARCH_X86, CS_MODE_32, CS_GRP_CALL, CS_GRP_JUMP, CS_GRP_RET
from capstone.x86 import X86_OP_MEM

from liftlib import CheckedLifter, Instruction
from tools.lift.lift32 import COND_MAP, _is_far_indirect

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / 'config/Castaway.json'
OUT = ROOT / 'generated/castaway-resolver'
ROUTER_SECTIONS = {b'.text', b'ars', b'est', b'artem', b'celare', b'.securom'}
LOOP_BRANCHES = {
    'loop': (0xE2, None),
    'loope': (0xE1, 'je'), 'loopz': (0xE1, 'je'),
    'loopne': (0xE0, 'jne'), 'loopnz': (0xE0, 'jne'),
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read_graph(module, image_path):
    raw = image_path.read_bytes()
    graph = json.loads((ROOT / module['resolver_graph']).read_text(encoding='utf-8'))
    require(hashlib.sha256(raw).hexdigest() == module['sha256'] == graph['source_sha256'],
            f'{image_path}: resolver source SHA-256 mismatch')
    require(graph['schema'] == 1, 'Unsupported resolver graph schema')
    pe = pefile.PE(data=raw, fast_load=True)
    base = pe.OPTIONAL_HEADER.ImageBase
    require(base == int(module['base'], 0) == graph['image_base'] and
            pe.FILE_HEADER.Machine == 0x14C and pe.OPTIONAL_HEADER.Magic == 0x10B,
            'Expected pinned i386 PE32 at its original base')
    image_size = pe.OPTIONAL_HEADER.SizeOfImage
    mapped_size = image_size
    tail = module.get('mapped_file_tail_bytes', 0)
    require(type(tail) is int and tail >= 0, 'Invalid mapped_file_tail_bytes')
    ranges = {}
    if tail:
        # Match map_image: only the opted-in tail of the SHA-verified source
        # is file-backed code. The rest of the final Windows page is zero-fill.
        mapped_size = (image_size + 0xFFF) & ~0xFFF
        require(base % 0x1000 == 0 and base + mapped_size <= 0xFFFFFFFF and
                tail <= mapped_size - image_size and image_size + tail == len(raw),
                'Invalid pinned mapped file tail bounds')
        headers = pe.OPTIONAL_HEADER.SizeOfHeaders
        count = pe.FILE_HEADER.NumberOfSections
        optional = pe.FILE_HEADER.SizeOfOptionalHeader
        require(0 < count == len(pe.sections) and optional >= 0xE0 and
                pe.DOS_HEADER.e_lfanew + 0x18 + optional + 40 * count <= headers <= image_size,
                'Invalid pinned mapped file tail headers')
        last = max(pe.sections, key=lambda s: s.get_file_offset())  # last in the section table
        require(last.Characteristics & 0x20000000 and
                0 < last.PointerToRawData == last.VirtualAddress and
                0 < last.SizeOfRawData == last.Misc_VirtualSize and
                last.PointerToRawData + last.SizeOfRawData == image_size,
                'Invalid pinned mapped file tail layout')
        ranges[b'<mapped-file-tail>'] = (base + image_size, base + image_size + tail, image_size)
    for section in pe.sections:
        if tail and section.PointerToRawData:
            copy = min(section.Misc_VirtualSize or section.SizeOfRawData, section.SizeOfRawData)
            require(not copy or max(section.PointerToRawData, section.VirtualAddress) + copy <= image_size,
                    'Pinned section overlaps mapped file tail')
        name = section.Name.rstrip(b'\0')
        if name in ROUTER_SECTIONS and section.Characteristics & 0x20000000:
            lo = base + section.VirtualAddress
            hi = lo + min(section.Misc_VirtualSize, section.SizeOfRawData)
            if tail and section.get_file_offset() == last.get_file_offset():
                # An instruction can straddle SizeOfImage into its contiguous
                # file-backed tail, e.g. the MOV at 0239BAB6.
                require(hi == base + image_size, 'Pinned final code span is not contiguous with tail')
                hi += tail
            ranges[name] = (lo, hi, section.PointerToRawData)
    text_lo, text_hi, _ = ranges[b'.text']
    exits = graph['observed_native_exits']
    require(exits == sorted(set(exits)) and all(text_lo <= pc < text_hi for pc in exits),
            'Observed native exits must be unique, sorted and in original .text')

    md = Cs(CS_ARCH_X86, CS_MODE_32)
    md.detail = True
    sites = {}
    for address, encoded in graph['sites'].items():
        pc, data = int(address), bytes.fromhex(encoded)
        require(1 <= len(data) <= 15 and pc not in sites, f'Invalid site {pc:08X}')
        span = next(((lo, offset) for lo, hi, offset in ranges.values()
                     if lo <= pc and pc + len(data) <= hi), None)
        require(span is not None, f'Site outside file-backed resolver code: {pc:08X}')
        lo, offset = span
        at = offset + pc - lo
        require(0 <= at <= len(raw) - len(data), f'Resolver site outside PE file: {pc:08X}')
        require(raw[at:at + len(data)] == data, f'Original PE bytes differ at {pc:08X}')
        i = next(md.disasm(data, pc, count=1), None)
        require(i is not None and i.size == len(data), f'Invalid instruction at {pc:08X}')
        insn = Instruction(pc, i.size, i.mnemonic, i.op_str, bytes(i.bytes), list(i.operands))
        require(not any(i.group(g) for g in (CS_GRP_CALL, CS_GRP_JUMP, CS_GRP_RET)) or
                insn.is_call or insn.is_jump or insn.is_ret, f'Unsupported control flow at {pc:08X}')
        sites[pc] = insn
    coverage = graph['coverage']
    counts = (len(sites), len(set(graph['entries'])), len(exits))
    require(counts == tuple(coverage[k] for k in ('instruction_sites', 'thunk_entries', 'unique_native_exits')),
            'Resolver coverage metadata disagrees with graph')
    native = graph.get('static_native_tail_loop_coverage', {})
    selected = [int(pc, 0) for pc in module.get('resolver_native_entries', [])]
    require(selected == sorted(set(selected)) == native.get('entries', []),
            'Native CPS routing disagrees with graph')
    loop_sites = native.get('sites', [])
    require(loop_sites == sorted(set(loop_sites)) and set(selected) <= set(loop_sites) <= sites.keys() and
            all(text_lo <= pc < text_hi for pc in loop_sites), 'Invalid native loop sites')
    return graph, sites, (base, base + mapped_size), (text_lo, text_hi)


def make_blocks(sites, entries, edges):
    leaders = set(entries)
    require(leaders <= sites.keys(), 'Resolver entry without instruction bytes')
    for i in sites.values():
        if i.is_call or i.is_jump or i.is_ret:
            leaders.update((i.end_address, i.get_branch_target()))
    for a, b in edges:
        require(a in sites and b in sites, 'Observed edge without instruction bytes')
        i = sites[a]
        if i.is_call or i.is_jump or i.is_ret or b != i.end_address:
            leaders.add(b)
    # Include disconnected fragments from faulted traces. Never infer bytes to
    # fill a gap, and never use observed targets in place of computed ones.
    ends = {i.end_address for i in sites.values()}
    blocks, covered = {}, set()
    for start in sorted((leaders & sites.keys()) | (sites.keys() - ends)):
        block, pc = [], start
        while pc in sites:
            i = sites[pc]
            require(pc not in covered, f'Multiply owned resolver instruction at {pc:08X}')
            block.append(i)
            covered.add(pc)
            pc = i.end_address
            if i.is_jump or i.is_call or i.is_ret or pc in leaders:
                break
        blocks[start] = block
    require(covered == sites.keys(), f'Missing {len(sites.keys() - covered)} instruction sites')
    return blocks


def graph_entries(graph):
    return (graph['entries'] + graph.get('device_missing_continuations', []) +
            graph.get('static_return_continuations', []) +
            graph.get('static_helper_entries', {}).get('entries', []) +
            graph.get('static_switch_entries', []))


def emit_divide(i, lifter):
    # The vendor lowering leaves EDX:EAX unchanged on division by zero and
    # truncates an oversized quotient. Neither is a successful x86 DIV.
    require(len(i.operands) == 1 and i.operands[0].size == 4, f'Unsupported divide {i}')
    signed = i.mnemonic == 'idiv'
    wide, narrow = ('int64_t', 'int32_t') if signed else ('uint64_t', 'uint32_t')
    dividend = ('(int64_t)(int32_t)edx * INT64_C(4294967296) + eax' if signed else
                '((uint64_t)edx << 32) | eax')
    bad_divisor = ' || (_n == INT64_MIN && _d == -1)' if signed else ''
    bad_quotient = '_q < INT32_MIN || _q > INT32_MAX' if signed else '_q > UINT32_MAX'
    fault = f'{{ RECOMP_FLAGS_OUT(); RECOMP_REGS_OUT(); castaway_divide_fault(0x{i.address:08X}u); }}'
    return (f'    {{ {wide} _n = {dividend};',
            f'      {narrow} _d = ({narrow})({lifter._fmt_read(i.operands[0])});',
            f'      if (!_d{bad_divisor}) {fault}',
            f'      {wide} _q = _n / _d;',
            f'      if ({bad_quotient}) {fault}',
            '      eax = (uint32_t)_q; edx = (uint32_t)(_n % _d); }')


def emit_blocks(blocks, native_loop_sites=()):
    out = ['/* Generated by tools/lift_castaway_resolver.py: bounded original x86 sites. */']
    lifter = CheckedLifter(precise_carry=True, precise_sbb=True)
    for pc, block in blocks.items():
        out.extend((f'static uint32_t block_{pc:08X}(int *df)', '{',
                    '    uint32_t _cf, _flag_k, _flag_a, _flag_b, next; int _df = *df;',
                    f'    RECOMP_REGS_LOCALS RECOMP_ENTER(0x{pc:08X}u);'))
        lifter._flag_state = None  # the incoming lazy flags are not known at codegen time
        for i in block:
            m = i.mnemonic
            fallthrough = f'0x{i.end_address:08X}u'
            # Native backward branches poll even on the final untaken branch.
            # Preserve the poll before testing the condition in moved loops.
            if (i.address in native_loop_sites and i.is_jump and
                    i.get_branch_target() is not None and i.get_branch_target() < i.address):
                out.append('    RECOMP_BACKEDGE();')
            if i.is_ret:
                require(m == 'ret' and i.bytes[0] in (0xC2, 0xC3), f'Unsupported RET {i}')
                adjust = i.operands[0].imm & 0xFFFF if i.operands else 0
                out.append(f'    next = MEM32(esp); esp += {4 + adjust}u;')
            elif i.is_call or i.is_uncond_jump:
                require(m in ('call', 'jmp') and not _is_far_indirect(i) and i.operands[0].size == 4,
                        f'Unsupported transfer {i}')
                # For CALL [esp+...] / CALL esp the target is read before the push.
                out.append(f'    next = {lifter._fmt_read(i.operands[0])};')
                if i.is_call:
                    out.append(f'    PUSH32(esp, {fallthrough});')
            elif i.is_cond_jump:
                target = i.get_branch_target()
                require(target is not None, f'Unsupported Jcc {i}')
                if m in LOOP_BRANCHES:
                    opcode, zf_cc = LOOP_BRANCHES[m]
                    # In 32-bit mode, an address-size override would count CX.
                    require(len(i.bytes) == 2 and i.bytes[0] == opcode,
                            f'Unsupported LOOP encoding {i} ({i.bytes.hex(" ")}): expected unprefixed rel8')
                    condition = 'ecx != 0'
                    if zf_cc:
                        # The lazy ZF expression may reference the old ECX.
                        out.append(f'    int _loop_zf_ok = ({lifter._make_condition(zf_cc)});')
                        condition += ' && _loop_zf_ok'
                    out.append('    ecx -= 1u;')
                else:
                    require(m in COND_MAP, f'Unsupported Jcc {i}')
                    condition = lifter._make_condition(m)
                out.append(f'    next = ({condition}) ? 0x{target:08X}u : {fallthrough};')
            elif m in ('div', 'idiv'):
                out.extend(emit_divide(i, lifter))
            elif m.startswith('lock '):
                op, = i.operands
                require(m == 'lock dec' and op.type == X86_OP_MEM and op.size == 1,
                        f'Unsupported locked operation {i}')
                addr = lifter._fmt_mem_addr(op.mem)
                out.extend((f'    _flag_a = (uint32_t)__atomic_fetch_sub((uint8_t *)ADDR({addr}), '
                            '1, __ATOMIC_SEQ_CST) << 24;',
                            '    _flag_b = 1u << 24; _flag_k = FK_NARROW(FK_DEC, 24);'))
                lifter._flag_state = None
            else:
                body = lifter.lift_instruction(i)
                require(body and not any(token in line for line in body for token in
                                         ('void_lift_trap(', 'return;', 'RECOMP_')),
                        f'Unsupported lowering {i}: {body}')
                out.extend('    ' + line for line in body)
        if not (i.is_jump or i.is_call or i.is_ret):
            out.append(f'    next = {fallthrough};')
        out.extend(('    *df = _df; RECOMP_FLAGS_OUT(); RECOMP_REGS_OUT(); return next;', '}', ''))
    return '\n'.join(out)


def write_if_changed(path, text):
    data = text.encode('ascii')
    if not path.is_file() or path.read_bytes() != data:
        pending = path.with_suffix('.tmp')
        pending.write_bytes(data)
        pending.replace(path)


def emit_native_routes(graph, blocks):
    native = graph.get('static_native_tail_loop_coverage', {})
    loop_sites = set(native.get('sites', []))
    loop_blocks = {pc for pc, block in blocks.items() if any(i.address in loop_sites for i in block)}
    require(all(all(i.address in loop_sites for i in blocks[pc]) for pc in loop_blocks),
            'Native loop block mixes unrelated instructions')
    return '/* Source-verified ordinary native loops; included with two macro definitions. */\n' + ''.join(
        f'CASTAWAY_NATIVE_ENTRY({pc:08X})\n' for pc in native.get('entries', [])) + ''.join(
        f'CASTAWAY_NATIVE_LOOP_BLOCK({pc:08X})\n' for pc in sorted(loop_blocks))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', type=Path, help='Optional byte-identical copy of the configured SimsCS.exe')
    parser.add_argument('--output', type=Path, default=OUT, help='Private generated include directory')
    args = parser.parse_args()
    module = json.loads(CONFIG.read_text(encoding='utf-8'))
    graph, sites, image, text = read_graph(module, args.image or ROOT / module['file'])
    blocks = make_blocks(sites, graph_entries(graph), graph['edges'])
    require(len(blocks) == graph['coverage']['basic_blocks'], 'Block count differs from resolver metadata')
    body = emit_blocks(blocks, set(graph.get('static_native_tail_loop_coverage', {}).get('sites', [])))
    ranges = '/* Generated PE bounds (exclusive ends). */\n' + ''.join(
        f'#define CASTAWAY_{name}_{end} 0x{va:08X}u\n'
        for name, bounds in (('IMAGE', image), ('TEXT', text))
        for end, va in zip(('LO', 'HI'), bounds))
    entries = '/* Generated, sorted block VAs. Intentionally included more than once. */\n' + ''.join(
        f'CASTAWAY_ENTRY({pc:08X})\n' for pc in blocks)
    args.output.mkdir(parents=True, exist_ok=True)
    write_if_changed(args.output / 'blocks.inc', ranges + body)
    write_if_changed(args.output / 'entries.inc', entries)
    write_if_changed(args.output / 'native_routes.inc', emit_native_routes(graph, blocks))
    print(f"Castaway resolver: {len(blocks)} bounded static blocks, {len(sites)} verified instruction sites")


if __name__ == '__main__':
    main()
