"""Audit source-defined saved-return transformations against emitted dispatch entries.

Scan file-backed executable bytes independently of IDA/lifted reachability. Raw
branch candidates are deliberately decoded at every matching byte offset. A
small symbolic interpreter proves straight-line stack/register transformations;
it never substitutes mutable PE bindings for runtime control flow. Unknown or
nonlinear bodies are recorded separately, not silently counted as proven.
"""
import argparse
import bisect
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import struct

import pefile
from capstone import (Cs, CS_ARCH_X86, CS_MODE_32, CS_GRP_CALL, CS_GRP_JUMP,
                      CS_GRP_RET, CS_GRP_INT, CS_GRP_IRET)
from capstone.x86_const import X86_OP_IMM, X86_OP_MEM, X86_OP_REG

ROOT = Path(__file__).resolve().parents[1]
MASK = 0xFFFFFFFF
RET = ('return',)
REGISTER_ROOT = {alias: root for root, aliases in (
    ('eax', ('eax', 'ax', 'al', 'ah')), ('ebx', ('ebx', 'bx', 'bl', 'bh')),
    ('ecx', ('ecx', 'cx', 'cl', 'ch')), ('edx', ('edx', 'dx', 'dl', 'dh')),
    ('esi', ('esi', 'si')), ('edi', ('edi', 'di')),
    ('esp', ('esp', 'sp')), ('ebp', ('ebp', 'bp')),
) for alias in aliases}


def binary(op, a, b):
    if isinstance(a, int) and isinstance(b, int):
        return {'add': lambda: a+b, 'sub': lambda: a-b, 'xor': lambda: a^b,
                'and': lambda: a&b, 'or': lambda: a|b,
                'rol': lambda: (a << (b&31)) | (a >> ((-b)&31)),
                'ror': lambda: (a >> (b&31)) | (a << ((-b)&31))}[op]() & MASK
    if op == 'xor':
        terms = set()
        for value in (a, b):
            for term in value[1:] if isinstance(value, tuple) and value[0] == 'xor' else (value,):
                if term == 0:
                    continue
                if term in terms:
                    terms.remove(term)
                else:
                    terms.add(term)
        terms = sorted(terms, key=repr)
        return 0 if not terms else terms[0] if len(terms) == 1 else ('xor', *terms)
    if op in ('add', 'sub') and b == 0:
        return a
    return (op, a, b)


def evaluate(expr, value):
    if expr == RET:
        return value
    if isinstance(expr, int):
        return expr
    if expr[0] in ('add', 'sub', 'xor', 'and', 'or', 'rol', 'ror'):
        values = [evaluate(x, value) for x in expr[1:]]
        if all(isinstance(x, int) for x in values):
            out = values[0]
            for x in values[1:]:
                out = binary(expr[0], out, x)
            return out
    return None


def depends(expr):
    return expr == RET or (isinstance(expr, tuple) and any(depends(x) for x in expr[1:]))


class Image:
    def __init__(self, module):
        self.module = module
        raw = (ROOT / module['file']).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == module['sha256'], 'PE SHA mismatch'
        self.pe = pefile.PE(data=raw, fast_load=True)
        self.base = self.pe.OPTIONAL_HEADER.ImageBase
        # Import address/name tables contain HintName RVAs on disk, not guest
        # function VAs. Low image bases can make those RVAs look executable.
        self.pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_IMPORT']])
        self.import_pointer_slots = set()
        for descriptor in getattr(self.pe, 'DIRECTORY_ENTRY_IMPORT', []):
            names = descriptor.struct.OriginalFirstThunk or descriptor.struct.FirstThunk
            for index, imported in enumerate(descriptor.imports):
                self.import_pointer_slots.add(imported.address)
                self.import_pointer_slots.add(self.base+names+4*index)
        text = next(s for s in self.pe.sections if s.Name.rstrip(b'\0') == b'.text')
        self.text = (self.base+text.VirtualAddress,
                     self.base+text.VirtualAddress+min(text.Misc_VirtualSize, text.SizeOfRawData))
        self.data = self.pe.get_memory_mapped_image()
        self.ranges = [(self.base+s.VirtualAddress,
                        bytes(s.get_data()[:min(s.Misc_VirtualSize, s.SizeOfRawData)]))
                       for s in self.pe.sections if s.Characteristics & 0x20000000]
        tail = module.get('mapped_file_tail_bytes', 0)
        if tail:
            size = self.pe.OPTIONAL_HEADER.SizeOfImage
            assert len(raw) == size+tail
            assert self.ranges[-1][0]+len(self.ranges[-1][1]) == self.base+size
            self.ranges[-1] = (self.ranges[-1][0], self.ranges[-1][1]+raw[size:])
            self.data += raw[size:]
        self.md = Cs(CS_ARCH_X86, CS_MODE_32)
        self.md.detail = True
        self.cache = {}

    def code(self, pc):
        return any(lo <= pc < lo+len(data) for lo, data in self.ranges)

    def read(self, pc, n):
        return self.data[pc-self.base:pc-self.base+n] if pc >= self.base else b''

    def insn(self, pc):
        if pc not in self.cache:
            if len(self.cache) >= 32768:
                self.cache.clear()
            self.cache[pc] = next(self.md.disasm(self.read(pc, 15), pc, count=1), None)
        return self.cache[pc]


def trace(img, entry, limit=80, capture=None):
    """Return transformed return expression plus byte-verified thunk path.

    Memory outside the local stack is symbolic. RET can transfer to an unknown
    helper while leaving the changed caller return on top of the stack. This
    is the SecuROM swap/RET gate; the helper itself remains fully dynamic.
    """
    regs, stack, sp, path, seen = {}, {0: RET}, 0, [], set()
    def read(o):
        if o.type == X86_OP_IMM:
            return o.imm & MASK
        if o.type == X86_OP_REG:
            name = img.md.reg_name(o.reg)
            return ('stack', sp) if name == 'esp' else regs.get(name, ('reg', name))
        if o.type == X86_OP_MEM:
            m = o.mem
            base = read_reg(m.base)
            if not m.index and isinstance(base, tuple) and base[0] == 'stack' and not m.segment:
                return stack.get(base[1]+m.disp, ('slot', base[1]+m.disp))
            return ('mem', img.md.reg_name(m.segment), base, img.md.reg_name(m.index), m.scale, m.disp, o.size)
        return ('unknown',)
    def read_reg(reg):
        if not reg:
            return 0
        name = img.md.reg_name(reg)
        return ('stack', sp) if name == 'esp' else regs.get(name, ('reg', name))
    def write(o, value):
        if o.size != 4:
            return False
        if o.type == X86_OP_REG:
            name = img.md.reg_name(o.reg)
            if name == 'esp':
                return False
            regs[name] = value
            return True
        if o.type == X86_OP_MEM:
            base = read_reg(o.mem.base)
            if not o.mem.index and not o.mem.segment and isinstance(base, tuple) and base[0] == 'stack':
                stack[base[1]+o.mem.disp] = value
                return True
        return False
    pc = entry
    for _ in range(limit):
        if pc in seen or not img.code(pc):
            return None, path, 'loop/outside'
        seen.add(pc)
        i = img.insn(pc)
        if i is None:
            return None, path, 'decode'
        path.append(i)
        ops, mnemonic = i.operands, i.mnemonic
        pc += i.size
        if mnemonic in ('nop', 'endbr32') or (mnemonic in ('sar', 'shr', 'shl', 'rol', 'ror') and
                                             len(ops) == 2 and ops[1].type == X86_OP_IMM and ops[1].imm == 0):
            continue
        if mnemonic == 'push':
            if ops[0].size != 4:
                return None, path, 'non-dword push'
            value = read(ops[0]); sp -= 4; stack[sp] = value
        elif mnemonic == 'pop':
            if ops[0].size != 4:
                return None, path, 'non-dword pop'
            value = stack.get(sp, ('slot', sp)); sp += 4
            if not write(ops[0], value):
                return None, path, 'pop destination'
        elif mnemonic in ('mov', 'movzx', 'movsx') and len(ops) == 2:
            if not write(ops[0], read(ops[1])):
                return None, path, 'memory write'
        elif mnemonic == 'xchg':
            a, b = read(ops[0]), read(ops[1])
            if not (write(ops[0], b) and write(ops[1], a)):
                return None, path, 'xchg write'
        elif mnemonic == 'lea':
            m = ops[1].mem
            value = read_reg(m.base)
            if m.index:
                return None, path, 'indexed lea'
            value = ('stack', value[1]+m.disp) if isinstance(value, tuple) and value[0] == 'stack' else binary('add', value, m.disp & MASK)
            if not write(ops[0], value):
                return None, path, 'lea write'
        elif mnemonic in ('inc', 'dec'):
            if not write(ops[0], binary('add' if mnemonic == 'inc' else 'sub', read(ops[0]), 1)):
                return None, path, 'increment write'
        elif mnemonic in ('add', 'sub', 'xor', 'and', 'or', 'rol', 'ror'):
            if ops[0].type == X86_OP_REG and img.md.reg_name(ops[0].reg) == 'esp' and ops[1].type == X86_OP_IMM and mnemonic in ('add', 'sub'):
                sp += ops[1].imm * (1 if mnemonic == 'add' else -1)
            elif not write(ops[0], binary(mnemonic, read(ops[0]), read(ops[1]))):
                return None, path, 'arithmetic write'
        elif mnemonic in ('ret', 'jmp'):
            old_sp = sp
            target = stack.get(sp, ('slot', sp)) if mnemonic == 'ret' else read(ops[0])
            if mnemonic == 'ret':
                sp += 4 + (ops[0].imm if ops else 0)
            if capture is not None:
                capture.append((target, stack.get(sp), sp, i.address))
            # A direct jump continues the thunk, including chained wrappers.
            if mnemonic == 'jmp' and isinstance(target, int) and img.code(target):
                pc = target
                continue
            if mnemonic == 'ret' and old_sp == 0 and isinstance(target, int):
                return target, path, 'constant replacement return'
            saved = stack.get(sp)
            if saved is not None and saved != RET and depends(saved):
                return saved, path, 'helper saved return'
            if sp == 0 and isinstance(saved, int):
                return saved, path, 'helper constant return'
            if depends(target) and target != RET:
                return target, path, 'changed transfer'
            # A push/RET wrapper is a tail transfer, just like direct JMP.
            if mnemonic == 'ret' and isinstance(target, int) and img.code(target) and sp <= 0:
                pc = target
                continue
            return None, path, 'ordinary/dynamic transfer'
        else:
            return None, path, mnemonic
    return None, path, 'instruction limit'


def references(img):
    """Find direct CALL/JMP, initial absolute indirect bindings, and push calls.

    Every raw byte offset is examined (including undecoded cold paths). Binding
    candidates are labelled as initial-image evidence, not immutable pointers.
    """
    refs, targets, stats = [], set(), Counter()
    for lo, data in img.ranges:
        for match in re.finditer(rb'[\xe8\xe9\xeb\x68]|\xff[\x15\x25]', data):
            pc = lo+match.start()
            offset = match.start()
            opcode = data[offset]
            size = 2 if opcode == 0xEB else 6 if opcode == 0xFF else 5
            if offset+size > len(data):
                continue
            if opcode != 0x68:
                is_call = opcode == 0xE8 or (opcode == 0xFF and data[offset+1] == 0x15)
                kind = 'call' if is_call else 'jmp'
                if opcode == 0xFF:
                    address = struct.unpack_from('<I', data, offset+2)[0]
                    if address in getattr(img, 'import_pointer_slots', ()):
                        continue
                    b = img.read(address, 4)
                    target = None
                    if len(b) == 4:
                        target = int.from_bytes(b, 'little'); kind += '-initial-binding'
                else:
                    delta = struct.unpack_from('<b' if opcode == 0xEB else '<i', data, offset+1)[0]
                    target = (pc+size+delta) & MASK
                if target is not None and img.code(target):
                    targets.add(target); stats[kind] += 1
                    refs.append((target, pc, pc+size if is_call else None, kind))
            else:
                continuation = struct.unpack_from('<I', data, offset+1)[0]
                if not img.code(continuation):
                    continue
                targets.add(continuation)
                j = img.insn(pc+size)
                if not j or not j.operands:
                    continue
                o = j.operands[0]
                target = o.imm & MASK if o.type == X86_OP_IMM else None
                if j.mnemonic == 'push' and target is not None and img.read(j.address+j.size, 1) == b'\xc3':
                    kind = 'push/push/ret'
                elif j.mnemonic == 'jmp' and target is not None:
                    kind = 'push/jmp'
                else:
                    continue
                if img.code(target):
                    targets.add(target); stats[kind] += 1
                    refs.append((target, pc, continuation, kind))
        # A materialized address followed by CALL/JMP through that register.
        # Do not assume values survive intervening writes or control flow.
        for match in re.finditer(rb'[\xb8-\xbf].{4}', data, re.S):
            target = struct.unpack_from('<I', data, match.start()+1)[0]
            if not img.code(target):
                continue
            start = lo+match.start()
            first = img.insn(start)
            if first is None or first.mnemonic != 'mov' or first.operands[0].type != X86_OP_REG:
                continue
            targets.add(target)
            register = first.operands[0].reg
            pc = start+first.size
            for _ in range(8):
                i = img.insn(pc)
                if i is None:
                    break
                if i.mnemonic in ('call', 'jmp') and i.operands[0].type == X86_OP_REG and i.operands[0].reg == register:
                    kind = 'mov/'+i.mnemonic+'-register'
                    stats[kind] += 1
                    refs.append((target, pc, pc+i.size if i.mnemonic == 'call' else None, kind))
                    break
                root = REGISTER_ROOT.get(img.md.reg_name(register))
                clobbered = any(REGISTER_ROOT.get(img.md.reg_name(r)) == root for r in i.regs_access()[1])
                if (any(i.group(g) for g in (CS_GRP_CALL, CS_GRP_JUMP, CS_GRP_RET, CS_GRP_INT, CS_GRP_IRET))
                        or i.mnemonic in ('hlt', 'ud2', 'sysenter', 'sysexit') or clobbered):
                    break
                pc += i.size
    return refs, targets, stats


def coverage():
    dispatch = {int(x, 16) for x in re.findall(r'\{0x([0-9A-Fa-f]+)u,', (ROOT/'generated/dispatch/recomp_dispatch.c').read_text())}
    entries = {int(x, 16) for x in re.findall(r'CASTAWAY_ENTRY\(([0-9A-Fa-f]+)\)', (ROOT/'generated/castaway-resolver/entries.inc').read_text())}
    return dispatch | entries


def overlapping_sources(img, rows):
    """Reject raw opcode matches inside byte-verified emitted instructions.

    This does not require the source to have been decoded: a cold self-call
    motif can still prove a missing continuation. Only a positive conflicting
    instruction span disqualifies a raw match. Keep the rejected evidence.
    """
    calls = sorted({int(r['call_site'], 16) for r in rows})
    prefix = img.module['prefix']
    paths = {ROOT/f'generated/{prefix}-x86/{prefix}_{pc & ~0x7FFF:08X}.c' for pc in calls}
    overlaps = {}
    for path in sorted(paths):
        if not path.is_file():
            continue
        for match in re.finditer(r'/\* 0x([0-9A-Fa-f]{8}):', path.read_text()):
            pc = int(match[1], 16)
            index = bisect.bisect_right(calls, pc)
            if index < len(calls) and calls[index] < pc+15:
                i = img.insn(pc)
                if i is not None and calls[index] < pc+i.size:
                    overlaps[calls[index]] = dict(instruction=f'{pc:08X}', bytes=bytes(i.bytes).hex(),
                                                 text=f'{i.mnemonic} {i.op_str}')
    return overlaps


def check_forms():
    """Guard the supported return-word operations, including combined forms."""
    forms = [
        ('83042423c3', 0x1023),                  # add [esp], 23h
        ('832c2423c3', 0x0FDD),                  # sub [esp], 23h
        ('81342478563412c3', 0x12344678),         # xor [esp], 12345678h
        ('c7042478563412c3', 0x12345678),         # mov [esp], constant
        ('5883c02350c3', 0x1023),                # pop/add/push/ret
        ('588d4023ffe0', 0x1023),                # pop/lea/jmp
        ('5883f02083e80850c3', 0x1018),          # pop/xor/sub/push/ret
        ('508b44240483c0238944240458c3', 0x1023), # saved register + changed slot
        ('c704247856341250c3', 0x12345678),       # constant return below helper
    ]
    img = Image.__new__(Image)
    img.base = 0x400000
    img.md = Cs(CS_ARCH_X86, CS_MODE_32); img.md.detail = True
    for encoded, expected in forms:
        img.data = bytes.fromhex(encoded); img.ranges = [(img.base, img.data)]; img.cache = {}
        expr, _, reason = trace(img, img.base)
        assert expr is not None and evaluate(expr, 0x1000) == expected, (encoded, expr, reason)
    for middle, accepted in (('90', True), ('66b80100', False)):
        img.data = bytes.fromhex('b840004000'+middle+'ffd0')+b'\x90'*80
        img.ranges = [(img.base, img.data)]; img.cache = {}
        refs, _, _ = references(img)
        assert any(kind == 'mov/call-register' for _, _, _, kind in refs) == accepted
    print(f'PASS: {len(forms)} saved-return instruction forms; 2 register-call guards', flush=True)


def unicorn_returns(img, rows):
    """Execute each original thunk up to its transfer, with dirty registers.

    This checks the scanner's computed continuation, not a native game callee.
    The production lifted continuation differential is a separate check.
    """
    from unicorn import Uc, UcError, UC_ARCH_X86, UC_MODE_32, UC_HOOK_CODE, UC_ERR_FETCH_UNMAPPED
    from unicorn import x86_const as x
    cpu = Uc(UC_ARCH_X86, UC_MODE_32)
    cpu.mem_map(img.base, (len(img.data)+4095) & ~4095)
    cpu.mem_write(img.base, img.data)
    stack, sp = 0x200000, 0x20F000
    cpu.mem_map(stack, 0x10000)
    registers = [x.UC_X86_REG_EAX, x.UC_X86_REG_ECX, x.UC_X86_REG_EDX,
                 x.UC_X86_REG_EBX, x.UC_X86_REG_EBP, x.UC_X86_REG_ESI, x.UC_X86_REG_EDI]
    count = 0
    visited = []
    cpu.hook_add(UC_HOOK_CODE, lambda uc, pc, size, data: visited.append(pc))
    for row in rows:
        pc, call = int(row['thunk'], 16), int(row['call_site'], 16)
        source = img.insn(call)
        value = source.operands[0].imm & MASK if source.mnemonic == 'push' else call+source.size
        expr, path, reason = trace(img, pc)
        assert evaluate(expr, value) == int(row['continuation'], 16)
        for flags in (0x202, 0xAD7, 0x240AD7):
            for index, reg in enumerate(registers):
                cpu.reg_write(reg, (0x13579BDF*(index+1)) & MASK)
            cpu.reg_write(x.UC_X86_REG_ESP, sp)
            cpu.reg_write(x.UC_X86_REG_EFLAGS, flags)
            cpu.mem_write(sp-128, b'\xA5'*256)
            cpu.mem_write(sp, struct.pack('<I', value))
            visited.clear()
            try:
                cpu.emu_start(pc, 0, count=len(path))
            except UcError as error:
                # The final RET may select an intentionally unexecuted helper
                # outside the mapped image. It has already changed ESP/EIP.
                if error.errno != UC_ERR_FETCH_UNMAPPED or visited != [i.address for i in path]:
                    raise AssertionError((row['thunk'], visited, str(error))) from error
            assert visited == [i.address for i in path], row['thunk']
            if reason in ('helper saved return', 'helper constant return'):
                actual = int.from_bytes(cpu.mem_read(cpu.reg_read(x.UC_X86_REG_ESP), 4), 'little')
            else:
                actual = cpu.reg_read(x.UC_X86_REG_EIP)
            assert actual == int(row['continuation'], 16), (row['thunk'], hex(actual))
            count += 1
    print(f'PASS: {count} original-x86 thunk/flags cases', flush=True)
    return count


def scan(module, output, unicorn=False):
    img = Image(module)
    refs, targets, stats = references(img)
    proven, rejected = {}, Counter()
    for target in sorted(targets):
        expr, path, reason = trace(img, target)
        if expr is not None:
            proven[target] = (expr, path, reason)
        else:
            rejected[reason] += 1
    print(f"{module['name']}: {len(targets)} candidate entries scanned; {len(proven)} raw transformations", flush=True)
    covered = coverage()
    catalog = json.loads((ROOT/f"config/{module['name']}.functions.json").read_text())
    starts = [r['address'] for r in catalog]
    rows, unresolved = [], []
    for target, call, ret, kind in refs:
        if target not in proven or ret is None:
            continue
        expr, path, reason = proven[target]
        continuation = evaluate(expr, ret)
        if continuation is None:
            unresolved.append(dict(thunk=f'{target:08X}', call_site=f'{call:08X}',
                                   return_address=f'{ret:08X}', kind=kind, expression=repr(expr)))
            continue
        if not img.code(continuation):
            continue
        index = bisect.bisect_right(starts, continuation)-1
        owner = catalog[index] if index >= 0 and continuation < starts[index]+catalog[index]['size'] else None
        preview = []
        for i in img.md.disasm(img.read(continuation, 32), continuation):
            preview.append(f'{i.mnemonic} {i.op_str}'.rstrip())
            if i.mnemonic.startswith(('j', 'ret', 'call')) or len(preview) == 6:
                break
        rows.append(dict(thunk=f'{target:08X}', call_site=f'{call:08X}', continuation=f'{continuation:08X}',
                         bytes=img.read(continuation, 16).hex(),
                         containing_function=f"{owner['address']:08X}" if owner else 'uncatalogued',
                         continuation_code='; '.join(preview),
                         explanation=f'{kind}; {reason}; '+ '; '.join(f'{i.address:08X} {i.mnemonic} {i.op_str}' for i in path),
                         missing=continuation not in covered))
    overlaps = overlapping_sources(img, rows)
    excluded = [dict(r, source_overlap=overlaps[int(r['call_site'], 16)]) for r in rows if int(r['call_site'], 16) in overlaps]
    rows = [r for r in rows if int(r['call_site'], 16) not in overlaps]
    rows.sort(key=lambda r: (r['continuation'], r['call_site'], r['thunk']))
    native_rows = [r for r in rows if img.text[0] <= int(r['continuation'], 16) < img.text[1]]
    oracle_cases = unicorn_returns(img, native_rows) if unicorn else 0
    summary = dict(module=module['name'], source_sha256=module['sha256'],
                   executable_bytes=sum(len(d) for _, d in img.ranges),
                   raw_references=dict(stats), candidate_entries=len(targets),
                   proven_thunk_entries=len(proven), continuation_sites=len(rows),
                   unique_continuations=len({r['continuation'] for r in rows}),
                   missing_sites=sum(r['missing'] for r in rows),
                   native_continuation_sites=len(native_rows),
                   native_missing_sites=sum(r['missing'] for r in native_rows),
                   missing_continuations=sorted({r['continuation'] for r in rows if r['missing']}),
                   excluded_overlapping_opcode_matches=len(excluded),
                   unicorn_cases=oracle_cases,
                   unresolved_continuation_sites=len(unresolved),
                   rejected=dict(rejected),
                   scope='All raw direct branches, immediate push calls, materialized-register calls and initial absolute bindings. Straight-line symbolic proof; runtime-selected indirect calls and nonlinear thunks remain unproven.')
    output.mkdir(parents=True, exist_ok=True)
    (output/'summary.json').write_text(json.dumps(summary, indent=2)+'\n')
    (output/'excluded.json').write_text(json.dumps(excluded, indent=2)+'\n')
    (output/'unresolved.json').write_text(json.dumps(unresolved, indent=2)+'\n')
    (output/'thunks.tsv').write_text('entry\texpression\tterminal\tbytes\n'+''.join(
        f"{pc:08X}\t{expr!r}\t{reason}\t"+' '.join(bytes(i.bytes).hex() for i in path)+'\n'
        for pc, (expr, path, reason) in sorted(proven.items())))
    columns = ['thunk', 'call_site', 'continuation', 'bytes', 'containing_function', 'continuation_code', 'explanation', 'missing']
    for filename, selected in [('all.tsv', rows), ('missing.tsv', [r for r in rows if r['missing']]),
                               ('native-missing.tsv', [r for r in native_rows if r['missing']])]:
        (output/filename).write_text('\t'.join(columns)+'\n'+''.join('\t'.join(str(r[k]) for k in columns)+'\n' for r in selected))
    compact = {k:v for k,v in summary.items() if k not in ('rejected', 'missing_continuations')}
    compact['first_missing_continuations'] = summary['missing_continuations'][:12]
    print(json.dumps(compact, indent=2), flush=True)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT/'build/gen91/pf')
    parser.add_argument('--legacy', action='store_true')
    parser.add_argument('--unicorn', action='store_true', help='Check original thunk return words with Unicorn')
    parser.add_argument('--native-only', action='store_true', help='Fail only for ordinary .text continuation holes; still report all protected candidates')
    args = parser.parse_args()
    module = json.loads((ROOT/'config/Castaway.json').read_text())
    if args.legacy:
        module = next(m for m in json.loads((ROOT/'port.json').read_text())['modules'] if m['name'] == 'Sims2EP9')
    check_forms()
    result = scan(module, args.output, args.unicorn)
    raise SystemExit(1 if result['native_missing_sites' if args.native_only else 'missing_sites'] else 0)


if __name__ == '__main__':
    main()
