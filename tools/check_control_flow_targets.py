"""Whole-image control-flow catalog audit for all four editions.

python -X utf8 -B tools/check_control_flow_targets.py --report build/flow-targets
Use --write-seeds to adopt proven transfers and decoded edges, then re-lift
and run again to a fixpoint. Raw/data-only generic candidates require review. A check never changes catalogs by default. Exit 1 means missing
dispatch entries or unresolved source-defined thunk expressions.

This is bounded static discovery, not a proof of arbitrary x86 reachability.
Unknown memory stays symbolic. Raw byte matches conflicting with an existing
instruction are rejected; cold matches do not require generated source.
"""
import argparse
import bisect
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import struct
import time

from control_flow_targets import (baseaudit, references, trace, evaluate,
                                  insrow, arithmetic_census, data_entry)
from capstone.x86_const import X86_OP_IMM, X86_OP_REG, X86_OP_MEM

ROOT = Path(__file__).resolve().parents[1]
SCANNER_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
TRACER_SHA256 = hashlib.sha256((ROOT/'tools/control_flow_targets.py').read_bytes()).hexdigest()
EDITIONS = {
    'Sims2EP9': (None, 'generated', 'sims2'),
    'SimsCS': ('Castaway', 'generated', 'castaway'),
    'SimsPS': ('PetStories', 'generated/petstories', 'petstories'),
    'SimsLS': ('LifeStories', 'generated/lifestories', 'lifestories'),
}
COMMENT = re.compile(rb'/\* 0x([0-9A-Fa-f]{8}): ([^*\r\n]+) \*/')
FUNCTION = re.compile(rb'^void sub_([0-9A-F]{8})\(void\) \{', re.M)
LABEL = re.compile(rb'^L_([0-9A-F]{8}):', re.M)
BRANCH = re.compile(rb'^(call|j\w+|loop\w*) 0x([0-9a-fA-F]+)$')


def load_spec(name):
    config = EDITIONS[name][0]
    if config:
        return json.loads((ROOT / f'config/{config}.json').read_bytes())
    return next(m for m in json.loads((ROOT/'port.json').read_bytes())['modules']
                if m['name'] == name)


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2)+'\n', encoding='utf-8')


def entry_like(img, pc, coverage):
    """Strict entry shapes for untyped pointers and cold raw direct edges."""
    if pc in coverage:
        return True
    if data_entry(img.read,img.code,pc):
        return False
    raw = img.read(pc, 16)
    previous = img.read(pc-1, 1)
    if raw.startswith(b'\xff\x25'):
        return True  # import/live-slot tail thunk; no binding is substituted
    if raw[:1] in (b'\xe9',b'\xeb'):
        ins=img.insn(pc)
        if ins and ins.operands[0].type==X86_OP_IMM and img.code(ins.operands[0].imm & 0xffffffff):
            return True
    framed = raw.startswith((b'\x55\x8b\xec', b'\x55\x89\xe5', b'\x8b\xff'))
    boundary = previous in (b'\xcc', b'\xc3', b'\x90')
    leaf = raw[:1] == b'\xb8' and raw[5:6] == b'\xc3'
    adjustor = bool(re.match(rb'\x83[\xc1\xe9].\xe9', raw, re.S))
    saved_reg = len(raw)>1 and 0x50<=raw[0]<=0x57 and raw[1]==0x8b
    if framed or leaf or adjustor or saved_reg:
        return True
    # Data-only entry points can be constant/return-transforming gates without
    # a compiler prologue. Prove those shapes too; the subsequent closure pass
    # scans every newly seeded entry, including ones no CALL names directly.
    if raw and (0x50 <= raw[0] <= 0x5f or 0xb8 <= raw[0] <= 0xbf
                or raw[0] in (0x68, 0x81, 0x83, 0x87, 0x8d)):
        cache = getattr(img, 'entry_proofs', None)
        if cache is None:
            cache = img.entry_proofs = {}
        if pc not in cache:
            expression, _, _, _ = trace(img, pc, limit=32, max_paths=4)
            cache[pc] = expression is not None
        return cache[pc]
    return False


def numeric_run(img, data, offset, coverage):
    """An isolated code-shaped integer in an otherwise numeric lookup array."""
    if offset < 16 or offset+20 > len(data):
        return False
    values = struct.unpack_from('<9I', data, offset-16)
    monotonic = all(a < b for a,b in zip(values, values[1:])) or all(
        a > b for a,b in zip(values, values[1:]))
    neighbors = sum(img.code(value) and entry_like(img, value, coverage)
                    for index,value in enumerate(values) if index != 4)
    return monotonic and neighbors < 2


def cold_conditionals(img, coverage):
    result = []
    for lo, data in img.ranges:
        for match in re.finditer(rb'[\x70-\x7f\xe0-\xe3]|\x0f[\x80-\x8f]', data):
            at = match.start()
            near = data[at] == 0x0f
            size = 6 if near else 2
            if at+size > len(data):
                continue
            delta = struct.unpack_from('<i' if near else '<b', data, at+(2 if near else 1))[0]
            target = (lo+at+size+delta) & 0xffffffff
            if target not in coverage and img.code(target) and entry_like(img, target, coverage):
                result.append(dict(source=f'{lo+at:08X}', target=f'{target:08X}', kind='raw-conditional'))
    return result


def relative_table(img, source, entry):
    """Prove CALL-next/POP + masked relative-table dispatch, without executing it."""
    call = img.insn(source)
    if not call or call.mnemonic != 'call' or call.address+call.size != entry:
        return None
    pc, instructions = entry, []
    for _ in range(12):
        ins = img.insn(pc)
        if not ins:
            return None
        instructions.append(ins)
        pc += ins.size
        if ins.mnemonic == 'jmp':
            break
    if len(instructions) < 5:
        return None
    pop, lea, load, add = instructions[:4]
    if [i.mnemonic for i in (pop, lea, load, add)] != ['pop', 'lea', 'mov', 'add']:
        return None
    if (pop.operands[0].type != X86_OP_REG or lea.operands[1].type != X86_OP_MEM
            or load.operands[1].type != X86_OP_MEM):
        return None
    base = pop.operands[0].reg
    lm, tm = lea.operands[1].mem, load.operands[1].mem
    if (lm.base != base or lm.index or lm.segment or tm.segment or tm.disp
            or tm.base != lea.operands[0].reg or not tm.index or tm.scale != 4
            or add.operands[0].type != X86_OP_REG or add.operands[1].type != X86_OP_REG
            or add.operands[0].reg != load.operands[0].reg or add.operands[1].reg != base):
        return None
    target_reg = add.operands[0].reg
    for ins in instructions[4:-1]:
        if ins.mnemonic == 'nop':
            continue
        if not (ins.mnemonic == 'xor' and len(ins.operands) == 2
                and ins.operands[0].type == ins.operands[1].type == X86_OP_REG
                and ins.operands[0].reg == ins.operands[1].reg != target_reg):
            return None
    last = instructions[-1]
    if last.mnemonic != 'jmp' or last.operands[0].type != X86_OP_REG or last.operands[0].reg != target_reg:
        return None
    mask = None
    for candidate in range(source-32, source):
        ins = img.insn(candidate)
        if not (ins and ins.mnemonic == 'and' and len(ins.operands) == 2
                and ins.operands[0].type == X86_OP_REG and ins.operands[0].reg == tm.index
                and ins.operands[1].type == X86_OP_IMM and 0 <= ins.operands[1].imm < 256):
            continue
        cursor = candidate+ins.size
        while cursor < source:
            following = img.insn(cursor)
            if not following or not (following.mnemonic == 'nop' or
                    following.mnemonic.startswith('j') and following.mnemonic != 'jmp'
                    and following.operands[0].type == X86_OP_IMM):
                break
            cursor += following.size
        if cursor == source:
            mask = ins.operands[1].imm
            break
    if mask is None:
        return None
    table = (entry+lm.disp) & 0xffffffff
    raw = img.read(table, 4*(mask+1))
    if len(raw) != 4*(mask+1):
        return None
    targets = [(entry+offset) & 0xffffffff for (offset,) in struct.iter_unpack('<I', raw)]
    if not all(img.code(target) for target in targets):
        return None
    return dict(source=f'{source:08X}', entry=f'{entry:08X}', table=f'{table:08X}',
                mask=mask, targets=[f'{target:08X}' for target in targets],
                instructions=[insrow(img, ins) for ins in instructions])


def generated_audit(img, directory, candidates, coverage):
    """Use byte-verified emitted boundaries to reject embedded opcode matches.

    Direct edges are checked within their own function: a label in another
    function cannot stand in for a dispatch entry. Check all declared switch
    entries, including executable-section tables. No function is hot-filtered.
    """
    wanted = sorted(candidates)
    overlaps, starts, missing = {}, set(), []
    stats = Counter()
    switches_path = ROOT / img.module.get('ida_switches',
                                         f"research/ida/{img.module['name']}.switches.json")
    switches = json.loads(switches_path.read_bytes()) if switches_path.exists() else {}
    # IDA switch export schema is intentionally shared with the lifter.
    import lift_sims2 as lift
    tables = lift.load_tables(img.module)
    declared, switches = tables[:2]
    active_sources=json.loads((directory/'report.json').read_bytes())['sources']
    for path in sorted(directory/name for name in active_sources):
        data = path.read_bytes()
        funcs = list(FUNCTION.finditer(data))
        for index, match in enumerate(funcs):
            owner = int(match[1], 16)
            end = funcs[index+1].start() if index+1 < len(funcs) else len(data)
            body = data[match.end():end]
            labels = {int(m[1], 16) for m in LABEL.finditer(body)}
            for cm in COMMENT.finditer(body):
                pc = int(cm[1], 16)
                starts.add(pc)
                at = bisect.bisect_right(wanted, pc)
                if at < len(wanted) and wanted[at] < pc+15:
                    ins = img.insn(pc)
                    if ins:
                        while at < len(wanted) and wanted[at] < pc+ins.size:
                            overlaps[wanted[at]] = pc
                            at += 1
                edge = BRANCH.fullmatch(cm[2])
                if edge:
                    target = int(edge[2], 16)
                    stats['direct_edges'] += 1
                    if img.code(target) and target not in coverage and (
                            edge[1] == b'call' or target not in labels):
                        missing.append(dict(source=f'{pc:08X}', target=f'{target:08X}',
                                            owner=f'{owner:08X}', kind='direct'))
                # Callback values stored in objects or outgoing stack slots
                # need a genuine entry shape. Numeric stack temporaries are
                # deliberately not treated as callbacks by lifter closure.
                stored = re.fullmatch(rb'mov dword ptr \[[^]]+\], 0x([0-9a-fA-F]+)',cm[2])
                if stored and not re.search(rb'\[(?:esp(?:[ +\-]|\])|ebp -)', cm[2]):
                    target=int(stored[1],16)
                    if img.code(target) and target not in coverage and entry_like(img,target,coverage):
                        missing.append(dict(source=f'{pc:08X}',target=f'{target:08X}',
                                            owner=f'{owner:08X}',kind='stored-code-pointer'))
                if pc in switches:
                    table, count = switches[pc]
                    raw = img.read(table, 4*count)
                    for (target,) in struct.iter_unpack('<I', raw):
                        stats['jump_table_entries'] += 1
                        if img.code(target) and target not in coverage and target not in labels:
                            missing.append(dict(source=f'{pc:08X}', target=f'{target:08X}',
                                                kind='jump-table', table=f'{table:08X}'))
    # Every explicit table is also checked; local labels are valid only at an
    # actual emitted instruction boundary. This covers tables not in IDA's map.
    for table, shape in declared.items():
        first, count = (0, shape) if isinstance(shape, int) else shape
        for (target,) in struct.iter_unpack('<I', img.read(table+4*first, 4*count)):
            stats['declared_table_entries'] += 1
            if img.code(target) and target not in coverage and target not in starts:
                missing.append(dict(source=f'{table:08X}', target=f'{target:08X}', kind='declared-table'))
    return overlaps, starts, missing, stats


def data_pointers(img, starts, coverage):
    """Census pointers in every section; only structured code entries qualify.

    Data: aligned pointers with a decoded entry boundary/prologue; unaligned
    pointers require a run of >=3. Executable data: require >=3 adjacent code
    pointers (jump/vtables), to avoid treating instruction immediates as data.
    Resource/relocation payloads are counted but require that same table proof.
    """
    missing, stats = [], Counter()
    known_heads = set(coverage)
    executable_bytes = dict(img.ranges)
    def plausible(pc):
        return entry_like(img, pc, known_heads)
    for section in img.pe.sections:
        data = bytes(section.get_data()[:min(section.Misc_VirtualSize, section.SizeOfRawData)])
        lo = img.base+section.VirtualAddress
        executable = bool(section.Characteristics & 0x20000000)
        if executable and lo in executable_bytes:
            data = executable_bytes[lo]  # includes the hash-pinned CS mapped tail
        special = section.Name.rstrip(b'\0') in (b'.rsrc', b'.reloc')
        string_spans = sorted((m.start(), m.end()) for pattern in (
            rb'[\x20-\x7e]{8,}', rb'(?:[\x20-\x7e]\x00){6,}')
            for m in re.finditer(pattern, data))
        string_starts = [lo for lo, hi in string_spans]
        for offset in range(len(data)-3):
            if lo+offset in getattr(img, 'import_pointer_slots', ()):
                stats['excluded_import_rvas'] += 1
                continue
            target = struct.unpack_from('<I', data, offset)[0]
            if not img.code(target):
                continue
            stats['raw_code_pointers'] += 1
            if target in coverage:
                continue
            # A pointer stored in an instruction is not a data-table slot.
            if executable and any(lo+offset-back in starts for back in range(4)):
                stats['excluded_instruction_operands'] += 1
                continue
            table = False
            for shift in (-8, -4, 0):
                begin = offset+shift
                if 0 <= begin and begin+12 <= len(data):
                    values = struct.unpack_from('<3I', data, begin)
                    if all(img.code(v) and (plausible(v) or v in starts) for v in values) and (
                            sum(v in coverage for v in values) >= 2 or
                            max(values)-min(values) < 0x10000 and all(plausible(v) for v in values)):
                        table = True
                        break
            if (executable or special or offset % 4) and not table:
                stats['excluded_unstructured_pointers'] += 1
                continue
            string_index = bisect.bisect_right(string_starts, offset)-1
            if string_index >= 0 and offset < string_spans[string_index][1]:
                stats['excluded_string_pointers'] += 1
                continue
            if not plausible(target):
                stats['excluded_non_entries'] += 1
                continue
            if not table and numeric_run(img, data, offset, coverage):
                stats['excluded_numeric_arrays'] += 1
                continue
            # An internal block pointer is already implemented, unless its
            # section is non-executable (a vtable/callback requires dispatch).
            if executable and target in starts:
                stats['local_table_entries'] += 1
                continue
            missing.append(dict(source=f'{lo+offset:08X}', target=f'{target:08X}',
                                kind='data-table' if table else 'data-pointer'))
    return missing, stats



def trace_entries(img, entries):
    """Close proven constant transfers without waiting for another full lift.

    This is still whole-image discovery: callers supply all raw/catalog roots.
    Only successful proofs add executable PCs; failed child paths roll back
    their transfer evidence in trace(). Each newly reached entry is visited.
    """
    pending = sorted(entries)
    img.constant_new_entries = set()
    cursor = 0
    while cursor < len(pending):
        entry = pending[cursor]
        cursor += 1
        begin = len(img.constant_targets)
        result = trace(img, entry)
        if result[0] is not None:
            successors = {target for _, _, target in img.constant_targets[begin:]}
            if isinstance(result[0], int):
                successors.add(result[0])
            for target in sorted(successors):
                if target not in entries and img.code(target):
                    entries.add(target)
                    img.constant_new_entries.add(target)
                    pending.append(target)
        yield entry, result



def valid_constant_entries(proven, transitive, successors, overlaps, starts, rows, trusted=()):
    """Reject descendants whose only root was an opcode inside an operand.

    A proven transfer from a legitimate root may intentionally enter an
    overlapping instruction. Such targets remain valid; merely discovering a
    fresh PC from a discarded byte match must not make it self-confirming.
    """
    good = lambda pc: pc not in overlaps or pc in starts
    valid = {pc for pc in proven if pc not in transitive and good(pc)}
    valid.update(set(proven) & set(trusted))
    valid.update(int(row['thunk'],16) for row in rows
                 if row['kind'] != 'context-independent' and good(int(row['source'],16)))
    pending = list(valid)
    while pending:
        entry = pending.pop()
        for target in successors.get(entry, ()):
            if target in proven and target not in valid:
                valid.add(target)
                pending.append(target)
    return valid


def scan(name, report, write_seeds=False):
    began = time.monotonic()
    spec = load_spec(name)
    img = baseaudit.Image(spec)
    # The base loader's .bind is not a guest module: load_catalog and the PE
    # loader exclude it too. Its loader transformations are outside this audit.
    if name == 'Sims2EP9':
        excluded_ranges = {img.base+s.VirtualAddress for s in img.pe.sections
                           if s.Name.rstrip(b'\0') == b'.bind'}
        img.ranges = [(lo, data) for lo, data in img.ranges if lo not in excluded_ranges]
    _, gen, prefix = EDITIONS[name]
    directory = ROOT/gen/f'{prefix}-x86'
    coverage = set(json.loads((directory/'functions.json').read_bytes()))
    # The CS native resolver supplies additional legitimate dispatch entries.
    resolver = ROOT/'generated/castaway-resolver/entries.inc'
    if name == 'SimsCS' and resolver.exists():
        coverage.update(int(v, 16) for v in re.findall(rb'CASTAWAY_ENTRY\(([0-9A-Fa-f]+)\)', resolver.read_bytes()))
    catalog = {r['address'] for r in json.loads((ROOT/f'config/{name}.functions.json').read_bytes())}
    seeds_path = ROOT/f'config/{name}.seeds.json'
    seeds = {int(v, 0) for v in json.loads(seeds_path.read_bytes())} if seeds_path.exists() else set()
    arithmetic_sites = arithmetic_census(img)
    write_json(report/f'{name}-arithmetic-sites.json', arithmetic_sites)
    refs, targets, refstats, padded = references(img)
    # Seed-independent gate roots: the initial literal need not itself point
    # into code (PUSH small / ADD [ESP], delta / RET is equally valid).
    # MOV immediate and stack allocation cover register/XCHG/LEA variants.
    roots = {lo+match.start() for lo,data in img.ranges
             for match in re.finditer(rb'[\x68\x6a\xb8-\xbf]|\x8d\x64\x24\xfc', data)}
    roots.update(int(row['pc'],16) for row in arithmetic_sites)
    # Include every raw immediate code address, regardless of current catalog.
    targets |= catalog | seeds | coverage | roots
    print(f'{name}: tracing {len(targets)} global candidates', flush=True)
    img.constant_targets=[]
    proven, rejected = {}, Counter()
    initial_entries = len(targets)
    for index, (target, result) in enumerate(trace_entries(img, targets)):
        expr, paths, ops, reason = result
        if expr is not None:
            proven[target] = (expr, paths, ops, reason)
        else:
            rejected[reason] += 1
        if index and index % 100000 == 0:
            print(f'{name}: traced {index}; proven {len(proven)}', flush=True)
    steps={}
    for origin,pc,target in img.constant_targets:
        steps.setdefault(origin,set()).add(target)
    for entry, (expr, _, _, _) in proven.items():
        if isinstance(expr, int) and img.code(expr):
            steps.setdefault(entry,set()).add(expr)
    rows, unresolved, relative_tables = [], [], []
    for target, pc, saved, kind in refs:
        if target not in proven:
            continue
        expr, paths, ops, reason = proven[target]
        for intermediate in steps.get(target,set())-({expr} if isinstance(expr,int) else set()):
            rows.append(dict(source=f'{pc:08X}',thunk=f'{target:08X}',return_base=None,
                             target=f'{intermediate:08X}',kind=kind,reason='constant forwarding transfer',
                             expression=str(intermediate),paths=[[insrow(img,i) for i in p]for p in paths]))
        if saved is None and not isinstance(expr, int):
            continue  # JMP does not define an incoming saved return word.
        continuation = evaluate(expr, saved)
        if continuation is None:
            table = relative_table(img, pc, target)
            if table:
                relative_tables.append(table)
                continue
            unresolved.append(dict(source=f'{pc:08X}', thunk=f'{target:08X}', expression=repr(expr)))
            continue
        if not img.code(continuation):
            continue
        rows.append(dict(source=f'{pc:08X}', thunk=f'{target:08X}',
                         return_base=None if saved is None else f'{saved:08X}',
                         target=f'{continuation:08X}', kind=kind, reason=reason,
                         expression=repr(expr), paths=[[insrow(img, i) for i in p] for p in paths]))
    # Constant transfers need no caller's return input. An indirectly entered
    # catalog function can have no direct source reference anywhere in the PE.
    for entry, (expr, paths, ops, reason) in proven.items():
        for intermediate in steps.get(entry,set())-({expr} if isinstance(expr,int) else set()):
            rows.append(dict(source=f'{entry:08X}',thunk=f'{entry:08X}',return_base=None,
                             target=f'{intermediate:08X}',kind='context-independent',reason='constant forwarding transfer',
                             expression=str(intermediate),paths=[[insrow(img,i)for i in p]for p in paths]))
        if isinstance(expr, int) and img.code(expr):
            rows.append(dict(source=f'{entry:08X}', thunk=f'{entry:08X}', return_base=None,
                             target=f'{expr:08X}', kind='context-independent', reason=reason,
                             expression=repr(expr), paths=[[insrow(img, i) for i in p] for p in paths]))
    # Also census cold direct edges, independently of generated reachability.
    # The target must have an entry shape and survive the canonical decoder;
    # raw branches inside an already decoded operand are not instructions.
    raw_generic = [dict(source=f'{pc:08X}', target=f'{target:08X}', kind='raw-'+kind)
                   for target, pc, saved, kind in refs
                   if target not in coverage and kind.startswith(('call', 'jmp'))
                   and entry_like(img, target, coverage)]
    raw_generic += cold_conditionals(img, coverage)
    candidates = {int(r['source'], 16) for r in rows+raw_generic}
    print(f'{name}: {len(rows)} resolved source contexts; auditing all generated bodies/data', flush=True)
    overlaps, starts, generic, genstats = generated_audit(img, directory, candidates, coverage)
    for table in relative_tables:
        generic += [dict(source=table['source'], target=target, kind='relative-jump-table',
                         table=table['table']) for target in table['targets'] if int(target, 16) not in coverage]
    valid_entries = valid_constant_entries(proven, img.constant_new_entries, steps,
                                           overlaps, starts, rows, coverage|catalog|seeds)
    def valid_source(row):
        if row['kind'] == 'context-independent':
            return int(row['source'],16) in valid_entries
        return int(row['source'],16) not in overlaps or int(row['source'],16) in starts
    excluded = [dict(r, exclusion='operand match or descendant without a valid root')
                for r in rows if not valid_source(r)]
    rows = [r for r in rows if valid_source(r)]
    generic += [r for r in raw_generic if (int(r['source'], 16) not in overlaps
                or int(r['source'], 16) in starts) and
                ('call' in r['kind'] or int(r['target'], 16) not in starts)]
    genstats['raw_jumps_to_existing_blocks'] = sum(
        'call' not in r['kind'] and int(r['target'], 16) in starts for r in raw_generic)
    genstats['raw_direct_entry_candidates'] = len(raw_generic)
    pointers, ptrstats = data_pointers(img, starts, coverage)
    generic += pointers
    print(f'{name}: validating {len({r["target"] for r in generic})} generic target bodies', flush=True)
    # Validate candidate bodies with the same decoder used to produce C. Keep
    # decoder rejections as evidence, rather than inventing entries in strings
    # already spuriously decoded by an older catalog.
    import lift_sims2 as lift
    from liftlib import analyze_pe, build_iat_map
    raw = (ROOT/spec['file']).read_bytes()
    info = analyze_pe(str(ROOT/spec['file']))
    decoder = lift.make_decoder(raw, info, lift.load_tables(spec), computed_ret=False)
    imports = build_iat_map(info)
    valid, invalid = set(), {}
    candidate_targets = {int(r['target'], 16) for r in generic+rows} - coverage
    for index, pc in enumerate(sorted(candidate_targets)):
        if index % 1000 == 0:
            print(f'{name}: validating {index}/{len(candidate_targets)} at {pc:08X}', flush=True)
        try:
            function = decoder.disassemble_function(pc, imports)
        except ValueError as error:
            invalid[f'{pc:08X}'] = str(error)
            continue
        if function and function.blocks:
            valid.add(pc)
        else:
            invalid[f'{pc:08X}'] = 'canonical decoder rejects target as data/noncompiled bytes'
    implemented_or_decodable = valid | coverage
    unresolved_generic = [dict(**r, reason=invalid.get(r['target'], 'target is not compiled'))
                          for r in generic if r['kind'] in {'direct','jump-table',
                            'relative-jump-table','declared-table','stored-code-pointer'}
                          and int(r['target'],16) not in implemented_or_decodable]
    rejected_direct_edges = len(unresolved_generic)
    from control_flow_reviews import reviewed_dead_edges
    unresolved_generic, reviewed_dead, review_errors = reviewed_dead_edges(
        name, img, directory, unresolved_generic, root=ROOT)
    generic = [r for r in generic if int(r['target'], 16) in implemented_or_decodable]
    rejected_thunks = [r for r in rows if int(r['target'], 16) not in implemented_or_decodable]
    unresolved += [dict(source=r['source'], thunk=r['thunk'], target=r['target'],
                        reason='computed target from a decoded source cannot be lifted')
                   for r in rejected_thunks if int(r['source'], 16) in starts]
    rows = [r for r in rows if int(r['target'], 16) in implemented_or_decodable]
    missing_thunks = {int(r['target'], 16) for r in rows} - coverage
    missing_generic = {int(r['target'], 16) for r in generic} - coverage
    confirmed_generic = {int(r['target'],16) for r in generic
                         if r['kind'] in {'direct','jump-table','relative-jump-table',
                                          'declared-table','stored-code-pointer'}} - coverage
    adoptable = missing_thunks | confirmed_generic
    missing = missing_thunks | missing_generic
    for row in rows:
        row['missing'] = int(row['target'], 16) not in coverage
        row['in_catalog'] = int(row['target'], 16) in catalog
        row['in_seeds'] = int(row['target'], 16) in seeds
    summary = dict(edition=name, source_sha256=spec['sha256'],
                   scanner_sha256=SCANNER_SHA256,
                   tracer_sha256=TRACER_SHA256,
                   executable_sections=[dict(start=f'{lo:08X}', bytes=len(data)) for lo, data in img.ranges],
                   candidate_entries=len(targets), transitive_constant_entries=len(targets)-initial_entries,
                   emitted_entries_scanned=len(coverage),
                   seed_independent_gate_roots=len(roots),
                   thunk_entries_resolved=len(proven),
                   raw_stack_arithmetic_sites=len(arithmetic_sites),
                   relative_tables=len(relative_tables),
                   thunk_source_contexts=len(rows), unresolved=len(unresolved),
                   unresolved_generic_edges=len(unresolved_generic),
                   rejected_direct_edges=rejected_direct_edges,
                   reviewed_dead_edges=len(reviewed_dead), review_errors=len(review_errors),
                   missing_thunk_targets=len(missing_thunks), missing_generic_targets=len(missing_generic),
                   missing_confirmed_generic_targets=len(confirmed_generic),
                   generic_targets_for_review=len(missing_generic-confirmed_generic),
                   missing_targets=len(missing), missing=[f'0x{v:08X}' for v in sorted(missing)],
                   reference_kinds=refstats, excluded_overlapping_sources=len(excluded),
                   rejected_thunk_contexts=len(rejected_thunks),
                   rejected_candidates=dict(rejected), generic_counts=dict(genstats+ptrstats),
                   seconds=round(time.monotonic()-began, 1))
    write_json(report/f'{name}.json', dict(summary=summary, thunks=rows, generic_missing=generic,
                                         unresolved=unresolved, unresolved_generic=unresolved_generic,
                                         reviewed_dead=reviewed_dead, review_errors=review_errors,
                                         excluded_sources=excluded,
                                         rejected_generic_targets=invalid, rejected_thunks=rejected_thunks,
                                         relative_tables=relative_tables))
    if write_seeds and adoptable:
        original = seeds_path.read_bytes() if seeds_path.exists() else b''
        current_seeds = {int(v, 0) for v in json.loads(original)} if original else set()
        newline = '\r\n' if b'\r\n' in original else '\n'
        text = json.dumps([f'0x{v:08X}' for v in sorted(current_seeds|adoptable)], indent=2)+'\n'
        seeds_path.write_bytes(text.replace('\n', newline).encode('utf-8'))
    print(f'{name}: {len(proven)} thunk entries; {len(missing_thunks)} thunk / '
          f'{len(missing_generic)} generic missing targets; {len(unresolved)} unresolved', flush=True)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--module', action='append', choices=EDITIONS)
    parser.add_argument('--report', type=Path, default=ROOT/'build/control-flow-targets')
    parser.add_argument('--write-seeds', action='store_true',
                        help='Adopt proven transfers/decoded edges; raw/data candidates remain review-only')
    parser.add_argument('--thunks-only', action='store_true',
                        help='Check computed transfers; still report the bounded generic census')
    args = parser.parse_args()
    results = [scan(name, args.report, args.write_seeds) for name in args.module or EDITIONS]
    write_json(args.report/'summary.json', results)
    key = 'missing_thunk_targets' if args.thunks_only else 'missing_targets'
    raise SystemExit(int(any(r[key] or r['unresolved'] or
                            (not args.thunks_only and r['unresolved_generic_edges']) for r in results)))


if __name__ == '__main__':
    main()
