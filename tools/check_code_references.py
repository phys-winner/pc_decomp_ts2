"""Every function that lifted code can only reach through a stored address must have a dispatch entry.

The lifter takes a code pointer found in data or in an immediate operand as an entry when IDA knows the function or the
bytes before it end another one. SimsPS.exe has junk bytes between functions, so real functions named only by a vtable
slot or by a registered handler were dropped, and the game stopped with "unresolved guest control-flow target"
(Pet Stories: Plan Outfit 00477C74, discarding a Sim in Create-a-Sim 005606BD). Checked from the lifted code:
  1. vtables: `mov dword ptr [..], VT` installs a table in a data section; its slots up to the next installed table.
     A slot is noise when the table is not mostly lifted or the word reads as text at the end of the table;
  2. handlers: `push F` where F decodes as a function prologue;
  3. computed returns: the protected sections call through `ret` (or `jmp`) with a target calculated from constants of the image
     (`mov edi, [A]; sbb edi, [B]; xchg [esp], edi; ret`; Pet Stories 0048C326). The calculation is evaluated here.
Usage: python -X utf8 -B tools/check_code_references.py [sims2|castaway|petstories|lifestories ...]
"""
import bisect, re, struct, sys
from collections import defaultdict
from pathlib import Path

import capstone, pefile
from capstone.x86 import X86_OP_IMM, X86_OP_MEM, X86_OP_REG

ROOT = Path(__file__).resolve().parents[1]
EDITIONS = {
    'sims2': ('Sims2EP9.exe', 'generated/sims2-x86', ['generated/dispatch/recomp_dispatch.c']),
    'castaway': ('SimsCS.exe', 'generated/castaway-x86',
                 ['generated/dispatch/recomp_dispatch.c', 'generated/castaway-resolver/entries.inc']),
    'petstories': ('SimsPS.exe', 'generated/petstories/petstories-x86', ['generated/petstories/dispatch/recomp_dispatch.c']),
    'lifestories': ('SimsLS.exe', 'generated/lifestories/lifestories-x86', ['generated/lifestories/dispatch/recomp_dispatch.c']),
}
STORE = re.compile(r'/\* 0x([0-9A-F]{8}): mov dword ptr \[[^\]]*\], (0x[0-9a-f]{6,8}) \*/')
PUSH = re.compile(r'/\* 0x([0-9A-F]{8}): push (0x[0-9a-f]{6,8}) \*/')
ENTRY = re.compile(r'(?:\{0x|CASTAWAY_ENTRY\()([0-9A-Fa-f]{8})')
# Function head, a place where a constant calculation can begin, or a jump target handled inside the function
FLOW = re.compile(r'^void sub_([0-9A-F]{8})\(void\) \{|/\* 0x([0-9A-F]{8}): (?:mov e[a-ds][xip], (?:dword ptr \[)?0x[0-9a-f]+\]?'
                  r'|push (?:dword ptr \[)?0x[0-9a-f]+\]?|clc ?|stc ?) \*/|case 0x([0-9A-F]{8})u: goto L_', re.M)
MASK = 0xFFFFFFFF


def computed_targets(pe, starts):
    """Targets of `ret` and indirect `jmp` that follow from constants of the original image: {(end, kind): {target: start}}.

    Bounded constant propagation (32 instructions); it stops at calls, conditional jumps and unsupported operations.
    kind 'carry' marks a result that needed an assumed carry flag."""
    image, base = pe.get_memory_mapped_image(), pe.OPTIONAL_HEADER.ImageBase
    if not hasattr(pe, 'DIRECTORY_ENTRY_IMPORT'):
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_IMPORT']])
    iat = {i.address for dll in pe.DIRECTORY_ENTRY_IMPORT for i in dll.imports}
    code = [(base + s.VirtualAddress, base + s.VirtualAddress + max(s.Misc_VirtualSize, s.SizeOfRawData))
            for s in pe.sections if s.Characteristics & 0x20000000]
    decoder = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
    decoder.detail = True
    decoded, sites = {}, {}

    def is_code(a):
        return any(lo <= a < hi for lo, hi in code)

    def fetch(pc):
        if pc not in decoded:
            insn = next(decoder.disasm(image[pc - base:pc - base + 15], pc, count=1), None) if is_code(pc) else None
            decoded[pc] = insn and (insn.mnemonic, [
                (o.type, o.size, o.imm & MASK if o.type == X86_OP_IMM else decoder.reg_name(o.reg) if o.type == X86_OP_REG else
                 (o.mem.segment, decoder.reg_name(o.mem.base) if o.mem.base else None,
                  decoder.reg_name(o.mem.index) if o.mem.index else None, o.mem.scale, o.mem.disp)) for o in insn.operands], pc + insn.size)
        return decoded[pc]

    def run(origin, assumed):
        regs, stack, memory, sp, pc, carry, seen, guess = {}, {}, {}, 0, origin, None, set(), False

        def place(op):
            segment, first, index, scale, disp = op[2]
            if segment or op[1] != 4:
                return None, None
            if first == 'esp':
                return ('stack', sp + disp) if not index else (None, None)
            a, b = regs.get(first) if first else 0, regs.get(index) if index else 0
            return (None, None) if a is None or b is None else ('image', (a + b * scale + disp) & MASK)

        def read(op):
            if op[0] == X86_OP_IMM:
                return op[2]
            if op[0] == X86_OP_REG:
                return regs.get(op[2]) if op[2] != 'esp' else None
            kind, a = place(op)
            if kind == 'stack':
                return stack.get(a)
            if kind == 'image' and a not in iat:
                if a in memory:
                    return memory[a]
                if base <= a <= base + len(image) - 4:
                    return struct.unpack_from('<I', image, a - base)[0]
            return None

        def write(op, value):
            if op[0] == X86_OP_REG:
                if op[2] not in ('eax', 'ebx', 'ecx', 'edx', 'esi', 'edi', 'ebp'):
                    return False
                regs[op[2]] = value
                return True
            kind, a = place(op)
            if kind == 'stack':
                stack[a] = value
            elif kind == 'image' and not is_code(a):
                memory[a] = value
            else:
                return False
            return True

        def record(value):
            if value is not None and is_code(value):
                sites.setdefault((at, 'carry' if guess else 'exact'), {})[value] = origin

        for _ in range(32):
            insn = fetch(pc) if pc not in seen else None
            if insn is None:
                return
            seen.add(pc)
            at = pc
            m, ops, pc = insn
            if m == 'push':
                value = read(ops[0])
                sp -= 4
                stack[sp] = value
            elif m in ('pushfd', 'pushf'):
                sp -= 4
                stack[sp] = None
            elif m == 'pop':
                value = stack.get(sp)
                sp += 4
                if not write(ops[0], value):
                    return
            elif m in ('popfd', 'popf'):
                sp, carry = sp + 4, None
            elif m == 'mov':
                if not write(ops[0], read(ops[1])):
                    return
            elif m == 'lea':
                kind, a = place((ops[1][0], 4, ops[1][2]))
                if not write(ops[0], a if kind == 'image' else None):
                    return
            elif m == 'xchg':
                a, b = read(ops[0]), read(ops[1])
                if not write(ops[0], b) or not write(ops[1], a):
                    return
            elif m in ('add', 'sub', 'adc', 'sbb', 'xor', 'and', 'or', 'inc', 'dec', 'not', 'neg', 'rol', 'ror'):
                if ops[0][0] == X86_OP_REG and ops[0][2] == 'esp':
                    if m not in ('add', 'sub') or ops[1][0] != X86_OP_IMM:
                        return
                    delta = ops[1][2] - (1 << 32) if ops[1][2] >> 31 else ops[1][2]
                    sp, carry = sp + (delta if m == 'add' else -delta), None
                    continue
                a, b, value = read(ops[0]), read(ops[1]) if len(ops) > 1 else 1, None
                if m in ('adc', 'sbb') and carry is None and a is not None and b is not None:
                    if assumed is None:
                        return
                    carry, guess = assumed, True
                c = carry if m in ('adc', 'sbb') else 0
                if m == 'xor' and ops[0] == ops[1]:
                    value, carry = 0, 0
                elif a is None or b is None:
                    carry = 0 if m in ('xor', 'and', 'or') else carry if m in ('inc', 'dec', 'not') else None
                elif m in ('add', 'adc'):
                    value, carry = (a + b + c) & MASK, int(a + b + c > MASK)
                elif m in ('sub', 'sbb'):
                    value, carry = (a - b - c) & MASK, int(a < b + c)
                elif m in ('xor', 'and', 'or'):
                    value, carry = a ^ b if m == 'xor' else a & b if m == 'and' else a | b, 0
                elif m in ('inc', 'dec', 'not'):
                    value = (a + 1 if m == 'inc' else a - 1 if m == 'dec' else ~a) & MASK
                elif m == 'neg':
                    value, carry = -a & MASK, int(a != 0)
                else:
                    n = b & 31
                    value = ((a << n | a >> (32 - n)) if m == 'rol' else (a >> n | a << (32 - n))) & MASK if n else a
                    carry = carry if not n else value & 1 if m == 'rol' else value >> 31
                if not write(ops[0], value):
                    return
            elif m == 'jmp':
                if ops[0][0] == X86_OP_IMM:
                    pc = ops[0][2]
                    continue
                return record(read(ops[0]))
            elif m in ('ret', 'retn'):
                return record(stack.get(sp))
            elif m in ('shl', 'shr', 'sar') and ops[1][0] == X86_OP_IMM and not ops[1][2] & 31:
                pass  # a filler: neither the value nor the flags change
            elif m in ('clc', 'stc'):
                carry = int(m == 'stc')
            elif m == 'test':
                carry = 0
            elif m == 'cmp':
                a, b = read(ops[0]), read(ops[1])
                carry = int(a < b) if a is not None and b is not None and ops[0][1] == 4 else None
            elif m not in ('nop', 'cld', 'std'):
                return

    for origin in sorted(starts):
        for assumed in (None, 0, 1):
            run(origin, assumed)
    return sites


def check(name):
    exe, generated, tables = EDITIONS[name]
    pe = pefile.PE(str(ROOT / 'original' / exe), fast_load=True)
    base = pe.OPTIONAL_HEADER.ImageBase
    sections = [(base + s.VirtualAddress, s.get_data(), bool(s.Characteristics & 0x20000000)) for s in pe.sections]
    first_code = next(s for s in sections if s[2])
    entries = set()
    for path in tables:
        entries |= {int(x, 16) for x in ENTRY.findall((ROOT / path).read_text(encoding='utf-8'))}

    def word(address):
        for lo, data, code in sections:
            if lo <= address <= lo + len(data) - 4:
                return struct.unpack_from('<I', data, address - lo)[0], code
        return None, None

    def is_code(address):
        return first_code[0] <= address < first_code[0] + len(first_code[1])

    installed, pushed, constants, inside = defaultdict(list), defaultdict(list), defaultdict(set), defaultdict(set)
    for path in sorted((ROOT / generated).glob('*_*.c')):
        text = path.read_text(encoding='utf-8', errors='ignore')
        for site, value in STORE.findall(text):
            target, code = word(int(value, 16))
            if target is not None and not code and is_code(target):
                installed[int(value, 16)].append(site)
        for head, site, label in FLOW.findall(text):
            if head:
                owner = head
            elif site:
                constants[int(site, 16)].add(owner)
            else:
                inside[owner].add(int(label, 16))
        for site, value in PUSH.findall(text):
            value = int(value, 16)
            # `push F; add esp, 4` is a decoy of the protected sections: the value is dropped at once
            decoy = pe.get_data(int(site, 16) - base + 5, 3) == b'\x83\xc4\x04'
            if is_code(value) and value not in entries and not decoy:
                pushed[value].append(site)

    decoder = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)

    def head(address, count=4):
        return list(decoder.disasm(pe.get_data(address - base, 48), address))[:count]

    def prologue(address):
        code = head(address)
        text = [f'{i.mnemonic} {i.op_str}' for i in code]
        if len(text) < 4:
            return False
        if text[0].startswith('mov eax, 0x') and text[1].startswith('call 0x') and text[2].startswith(('sub esp', 'push')):
            return is_code(int(text[1][5:], 16))
        return (text[0] == 'push ebp' and text[1] == 'mov ebp, esp') or \
               (text[0].startswith('sub esp, ') and text[1].startswith('push e')) or \
               (text[0] in ('push esi', 'push edi', 'push ebx') and text[1] in ('mov esi, ecx', 'mov edi, ecx', 'mov ebx, ecx')) or \
               (text[0] == 'test byte ptr [esp + 4], 1' and text[1] == 'push esi')

    missing = []
    starts = sorted(installed)
    for i, table in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else 1 << 32
        slots = []
        while table + 4 * len(slots) < end:
            target, code = word(table + 4 * len(slots))
            if target is None or not is_code(target):
                break
            slots.append(target)
        gaps = [k for k, target in enumerate(slots) if target not in entries]
        for k in gaps:
            if prologue(slots[k]):
                missing.append(f'{slots[k]:08X} slot {k} of {len(slots)} in vtable {table:08X} ({len(slots) - len(gaps)} lifted), installed at {installed[table][0]}')
    for target, sites in sorted(pushed.items()):
        if prologue(target):
            missing.append(f'{target:08X} handler pushed at {sites[0]}')
    computed, assumed = computed_targets(pe, constants), []
    for (end, kind), targets in sorted(computed.items()):
        for target, origin in sorted(targets.items()) if kind == 'exact' else ():
            if target not in entries and not all(target in inside[f] for f in constants[origin]):
                missing.append(f'{target:08X} computed from {origin:08X}, entered at {end:08X}')
        # Without the carry flag there are two candidates; one lifted candidate is enough.
        if kind == 'carry' and (end, 'exact') not in computed and not entries & targets.keys():
            assumed.append('/'.join(f'{t:08X}' for t in sorted(targets)) + f' at {end:08X}')
    print(f'{name}: {len(entries)} entries, {len(starts)} installed tables, {len(pushed)} pushed non-entry constants, '
          f'{len(computed)} computed returns, missing {len(missing)}')
    if assumed:
        print(f'  not counted, carry flag unknown and no candidate lifted: {len(assumed)}: ' + ', '.join(assumed[:12]))
    for line in missing:
        print('  ' + line)
    return not missing


if __name__ == '__main__':
    names = sys.argv[1:] or list(EDITIONS)
    ok = [check(name) for name in names]
    print('PASS' if all(ok) else 'FAIL')
    raise SystemExit(not all(ok))
