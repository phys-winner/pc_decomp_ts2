"""Compare a fresh exported IDA census without importing or running IDA.

python tools/compare_ida_census.py --export EXPORT --catalog CATALOG \
  --dispatch recomp_dispatch.c --pe private.exe --output comparison.json
Address references are static evidence, not proof of runtime reachability.
"""
import argparse
import bisect
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import struct


def compare(export, catalog, dispatch, pe_path):
    import pefile
    raw = pe_path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != export['source_sha256']:
        raise ValueError('PE hash differs from export')
    pe = pefile.PE(data=raw)
    base = pe.OPTIONAL_HEADER.ImageBase
    if base != export['image_base']:
        raise ValueError('image base differs from export')
    functions = {f['address']: f for f in export['functions']}
    cats = {r['address']: r for r in catalog}
    dispatched = {int(v, 16) for v in re.findall(
        rb'\{0x([0-9A-Fa-f]+)u?,\s*sub_', dispatch)}
    dispatched.update(int(v,16) for v in re.findall(rb'CASTAWAY_ENTRY\(([0-9A-Fa-f]+)\)',dispatch))
    excluded = export['excluded_segments']
    segments = export['segments']

    def section(ea):
        return next((s for s in segments if s['start'] <= ea < s['end']), None)

    def omitted(ea):
        return any(s['start'] <= ea < s['end'] for s in excluded)

    def code(ea):
        s = section(ea)
        return bool(s and s['permissions'] & 1 and not omitted(ea))

    def original(ea, size=32):
        try:
            return pe.get_data(ea-base, size).hex()
        except pefile.PEFormatError:
            return ''

    controls={}
    def control_kind(ea):
        if ea in controls:
            return controls[ea]
        raw=bytes.fromhex(original(ea,15));i=0
        while i<len(raw) and raw[i] in (0x26,0x2e,0x36,0x3e,0x64,0x65,0x66,0x67,0xf0,0xf2,0xf3):i+=1
        op=raw[i] if i<len(raw) else 0
        reg=(raw[i+1]>>3)&7 if i+1<len(raw) else -1
        kind='call' if op in (0xe8,0x9a) or op==0xff and reg in (2,3) else 'jump' if op in (0xe9,0xeb,0xea) or op==0xff and reg in (4,5) else 'branch' if 0x70<=op<=0x7f or 0xe0<=op<=0xe3 or op==0x0f and i+1<len(raw) and 0x80<=raw[i+1]<=0x8f else 'unknown'
        controls[ea]=kind
        return kind

    chunks = sorted((lo, hi, f['address']) for f in functions.values()
                    for lo, hi in f['chunks'])
    starts = [c[0] for c in chunks]

    def owner(ea):
        i = bisect.bisect_right(starts, ea)-1
        return chunks[i][2] if i >= 0 and ea < chunks[i][1] else None

    tables = sorted((s['table'], s['table']+s['count']*s['element_size'])
                    for s in export['switches'])
    table_starts = [a for a,b in tables]

    def in_switch(slot):
        i = bisect.bisect_right(table_starts,slot)-1
        return i >= 0 and slot < tables[i][1]

    evidence = defaultdict(list)
    thunk_starts = {ea for ea,f in functions.items() if f['thunk']}
    thunk_refs = defaultdict(list)
    for src, dst, kind, iscode, source_code in export['references']:
        src_owner = owner(src)
        if src_owner in thunk_starts:
            thunk_refs[src_owner].append([src,dst,kind,iscode])
        if not code(dst):
            continue
        if iscode and control_kind(src)=='call':
            evidence[dst].append(dict(kind='direct_call', source=src))
        elif iscode and control_kind(src) in ('jump','branch') and owner(src) != owner(dst):
            evidence[dst].append(dict(kind='cross_function_jump', source=src))
        elif not iscode:
            evidence[dst].append(dict(kind='switch_table_slot' if in_switch(src) else
                                     'code_address_operand' if source_code
                                     else 'data_reference', source=src))
    switch_targets = set()
    for switch in export['switches']:
        for dst in switch['targets']:
            if code(dst):
                switch_targets.add(dst)
                evidence[dst].append(dict(kind='switch_target', source=switch['jump'],
                                          table=switch['table']))
    # Independent aligned pointer runs, including tables embedded in .text.
    # Isolated pointers in non-executable sections remain callback candidates.
    pointer_runs = []
    for s in pe.sections:
        # Relocation blocks encode page offsets/type bits, not pointer slots.
        if s.Name.rstrip(b'\0') == b'.reloc':
            continue
        lo = base+s.VirtualAddress
        seg = section(lo)
        if not seg or omitted(lo):
            continue
        data = s.get_data()
        run = []
        for off in range(0, len(data)//4*4, 4):
            target = struct.unpack_from('<I', data, off)[0]
            slot = lo+off
            if code(target) and not in_switch(slot):
                run.append((slot,target))
                if not seg['permissions'] & 1:
                    evidence[target].append(dict(kind='raw_data_pointer',source=slot))
            else:
                if len(run) >= 3:
                    pointer_runs.append(run)
                run = []
        if len(run) >= 3:
            pointer_runs.append(run)
    for run in pointer_runs:
        for slot,target in run:
            evidence[target].append(dict(kind='vtable_candidate_slot', source=slot,
                                         table=run[0][0], slots=len(run)))
    missing, proposals = [], []
    for ea in sorted(set(functions)-set(cats) | (set(evidence)-set(cats))):
        if omitted(ea):
            continue
        f = functions.get(ea)
        own = owner(ea)
        refs = evidence[ea]
        kinds = Counter(r['kind'] for r in refs)
        entry_ref = bool(set(kinds) & {'direct_call','cross_function_jump','code_address_operand','raw_data_pointer',
                                      'data_reference','vtable_candidate_slot'})
        # A local switch label is represented by its containing lifted function.
        local_only = bool(refs) and not entry_ref and (own in cats or own in dispatched)
        row = dict(address=ea, bytes=original(ea), ida_function=f,
                   ida_owner=own, dispatch=ea in dispatched,
                   evidence=refs, evidence_counts=dict(kinds),
                   classification='local_switch_label' if local_only else
                   'referenced_entry' if f and entry_ref else
                   'untyped_address_candidate' if entry_ref else
                   'ida_only_function' if f else 'unowned_switch_target')
        missing.append(row)
        if f and entry_ref:
            proposals.append(dict(address=ea,size=f['size'],name=f['name'],
                                  bytes=original(ea),thunk=f['thunk'],
                                  original_chunks=[dict(start=lo,end=hi,bytes=original(lo,hi-lo))
                                                   for lo,hi in f['chunks']],
                                  evidence_counts=dict(kinds),
                                  review='static referenced IDA start; confirm incoming root and noncontiguous chunks before adoption'))
    reverse = [dict(address=ea, catalog_entry=cats[ea], bytes=original(ea),
                    section=(section(ea) or {}).get('name'), excluded=omitted(ea),
                    ida_owner=owner(ea),dispatch=ea in dispatched,
                    evidence=evidence[ea]) for ea in sorted(set(cats)-set(functions))]
    dispatch_missing = [dict(address=ea,bytes=original(ea),
                             evidence_counts=dict(Counter(r['kind'] for r in evidence[ea])))
                        for ea in sorted(cats) if not omitted(ea) and ea not in dispatched]
    call_entries=[]
    for row in missing:
        if not row['dispatch'] and any(r['kind']=='direct_call' for r in row['evidence']):
            i=bisect.bisect_right(starts,row['address'])-1
            bound=chunks[i][1]-row['address'] if i>=0 and row['address']<chunks[i][1] else None
            call_entries.append(dict(address=row['address'],bytes=row['bytes'],
                ida_owner=row['ida_owner'],evidence=row['evidence'],
                conditional_catalog_entry=None if bound is None else dict(address=row['address'],size=bound),
                condition='prove incoming caller/root executable; size is containing IDA chunk bound, not a confirmed standalone function'))
    return dict(module=export['module'],source_sha256=digest,
                catalog_canonical_sha256=hashlib.sha256(json.dumps(catalog).encode()).hexdigest(),
                combined_dispatch_sha256=hashlib.sha256(dispatch).hexdigest(),
                analysis_complete=export['scoped_queue_complete'],
                excluded_segments=excluded,
                counts=dict(ida_functions=len(functions),catalog=len(cats),
                            ida_thunks=sum(f['thunk'] for f in functions.values()),
                            switches=len(export['switches']),switch_targets=len(switch_targets),
                            pointer_runs=len(pointer_runs),
                            ida_not_catalog=len(set(functions)-set(cats)),
                            catalog_not_ida=len(reverse),
                            catalog_not_dispatch=len(dispatch_missing),
                            undispatched_direct_call_targets=len(call_entries),
                            classifications=dict(Counter(r['classification'] for r in missing)),
                            proposals=len(proposals)),
                missing=missing,reverse=reverse,proposals=proposals,
                thunks=[dict(address=ea,bytes=original(ea),catalog=ea in cats,
                             dispatch=ea in dispatched,outgoing=thunk_refs[ea])
                        for ea in sorted(thunk_starts)],
                pointer_runs=pointer_runs,
                catalog_not_dispatch=dispatch_missing,undispatched_direct_calls=call_entries,
                flow_probes=export['flow_probes'])


def lifted_branch_proofs(directory, wanted):
    emitted=defaultdict(list)
    marker=re.compile(rb'/\* 0x([0-9A-Fa-f]{8}):')
    header=re.compile(rb'^void sub_([0-9A-Fa-f]{8})\(void\) \{')
    label=re.compile(rb'^\s*L_([0-9A-Fa-f]{8}):')
    for path in sorted(directory.glob('*.c')):
        content=path.read_bytes()
        if not any(int(m[1],16) in wanted for m in marker.finditer(content)):
            continue
        pcs=defaultdict(set);labels={};rows=[];owner=None
        for number,line in enumerate(content.splitlines(),1):
            h=header.match(line)
            if h:owner=(number,int(h[1],16))
            lab=label.match(line)
            if lab:labels[owner,int(lab[1],16)]=b'RECOMP_ITAIL(' not in line
            m=marker.search(line)
            if not m:continue
            ea=int(m[1],16)
            if owner:pcs[owner].add(ea)
            if ea not in wanted:continue
            for target in wanted[ea]:
                row=dict(file=path.name,line=number,
                         local_goto=f'goto L_{target:08X};'.encode() in line,
                         owner=owner[1] if owner else None,
                         text=line.decode('utf-8',errors='replace').strip())
                emitted[ea,target].append(row);rows.append((row,owner,target))
        for row,owner,target in rows:
            row['target_instruction_emitted']=target in pcs.get(owner,set())
            row['target_label_has_body']=labels.get((owner,target),False)
    return emitted


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ('export','catalog','dispatch','pe','output'):
        p.add_argument('--'+key, type=Path, required=True)
    p.add_argument('--lifted-source',type=Path,
                   help='optionally verify local goto coverage of missing dispatch entries')
    p.add_argument('--extra-dispatch',type=Path,action='append',default=[],
                   help='additional dispatch tables, including CASTAWAY_ENTRY lists')
    a = p.parse_args()
    data = compare(json.loads(a.export.read_bytes()),json.loads(a.catalog.read_bytes()),
                   a.dispatch.read_bytes()+b''.join(b'\n'+p.read_bytes() for p in a.extra_dispatch),a.pe)
    data['input_sha256'] = {key:hashlib.sha256(getattr(a,key).read_bytes()).hexdigest()
                            for key in ('export','catalog','dispatch','pe')}
    data['extra_dispatch_sha256']={p.name:hashlib.sha256(p.read_bytes()).hexdigest()
                                  for p in a.extra_dispatch}
    data['comparator_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    missing = {r['address']:r for r in data['missing']}
    wanted = defaultdict(set)
    for row in data['missing']:
        if row['classification']=='referenced_entry' and not row['dispatch']:
            for r in row['evidence']:
                if r['kind']=='cross_function_jump':
                    wanted[r['source']].add(row['address'])
    emitted = defaultdict(list)
    if a.lifted_source:
        emitted=lifted_branch_proofs(a.lifted_source,wanted)
    for row in data['proposals']:
        entry=missing[row['address']]
        refs=entry['evidence']
        local=bool(refs) and all(r['kind']=='cross_function_jump' and
                    emitted[r['source'],row['address']] and all(x['local_goto'] and x['target_instruction_emitted'] and x['target_label_has_body'] for x in emitted[r['source'],row['address']])
                    for r in refs)
        row['coverage']='already_dispatched' if entry['dispatch'] else 'lifted_local_branch' if local else 'entry_gap_candidate'
        if local:
            row['lifted_branch_proof']={r['source']:emitted[r['source'],row['address']] for r in refs}
    data['counts']['proposal_coverage']=dict(Counter(r['coverage'] for r in data['proposals']))
    a.output.write_text(json.dumps(data,separators=(',',':'))+'\n',encoding='utf-8')
    print(json.dumps(data['counts']))


if __name__ == '__main__':
    main()
