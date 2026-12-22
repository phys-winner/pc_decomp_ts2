"""PS-only source-verified closure extension, emitting changed buckets only."""
import argparse,collections,hashlib,json,sys,struct,re
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0,str(Path(__file__).resolve().parent))
import lift_sims2 as lift
from liftlib import CHUNK_BITS,write_header

_EMIT={}

def _emit_init(image,tables,old_entries,entries,module,before,directory):
    _EMIT.update(image=image,tables=tables,old_entries=old_entries,entries=entries,
                 module=module,before=before,directory=directory)

def _emit_pair(bucket):
    w=_EMIT; module=w['module']
    previous=[a for a in w['old_entries'] if a>>CHUNK_BITS==bucket]
    current=[a for a in w['entries'] if a>>CHUNK_BITS==bucket]
    lift._worker_init(w['image'],w['tables'],w['old_entries'],module['prefix'],w['before'],module.get('computed_ret',False),module.get('call_pop',[]))
    old=lift._worker_bucket((bucket,previous)) if previous else (None,0,[],0,0)
    lift._worker_init(w['image'],w['tables'],w['entries'],module['prefix'],w['directory'],module.get('computed_ret',False),module.get('call_pop',[]))
    return old,lift._worker_bucket((bucket,current))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('entries',nargs='+',type=lambda x:int(x,16))
    parser.add_argument('--initial-indirect',action='store_true',help='Also catalog original initial targets of already lifted FF25 absolute JMP thunks; never rewrites their runtime slots')
    parser.add_argument('--all-indirect-slots',action='store_true',help='Catalog original initial targets of constant absolute JMP slots already emitted inside PS functions')
    parser.add_argument('--import-continuations',action='store_true',help='Catalog source PUSH continuation; PUSH [IAT]; RET and PUSH continuation; JMP [IAT] frames already decoded in PS chunks')
    parser.add_argument('--indirect-continuations',action='store_true',help='Include literal continuation frames for runtime-bound indirect transfers')
    parser.add_argument('--encoded-routes',type=Path,help='Source-pinned initial-image route evidence from catalog_petstories_routes.py')
    parser.add_argument('--data-indirect-boundaries',action='store_true',help='PS data-referenced function heads immediately following a source-verified indirect JMP terminator')
    parser.add_argument('--data-heads',action='store_true',help='Also accept original data references to conventional, EH and small leaf function heads; PS only')
    parser.add_argument('--data-stack-heads',action='store_true',help='Original data references to stack-argument heads with a bounded straight-line RET; PS only')
    parser.add_argument('--max-added',type=int,default=8000)
    parser.add_argument('--jobs',type=int,choices=range(1,9),default=8)
    parser.add_argument('--reemit',action='append',type=lambda x:int(x,16),default=[])
    args=parser.parse_args(); root=lift.ROOT; module=lift.module_spec('SimsPS')
    lift.GENERATED=root/'generated/petstories'
    directory=lift.GENERATED/'petstories-x86'
    image=lift.GENERATED/'input/SimsPS.exe'
    assert hashlib.sha256(image.read_bytes()).hexdigest()==module['sha256']
    old_entries=json.loads((directory/'functions.json').read_text()); old_set=set(old_entries)
    report=json.loads((directory/'report.json').read_text()); tables=lift.load_tables(module)
    catalog=json.loads((root/'config/SimsPS.functions.json').read_text())
    lift._closure_init(image,tables,module,catalog,old_entries+args.entries)
    found=set(old_entries); pending=list(args.entries); added=[]; initial_edges=[]; rejected=[]
    decoder=lift._CLOSURE['decoder']
    indirect_iat=set()
    if args.initial_indirect or args.all_indirect_slots:
        import pefile
        initial_pe=pefile.PE(str(image))
        indirect_iat={item.address for dll in initial_pe.DIRECTORY_ENTRY_IMPORT for item in dll.imports}
    if args.data_indirect_boundaries or args.data_heads or args.data_stack_heads:
        import pefile,capstone
        pe=pefile.PE(str(image)); mapped=pe.get_memory_mapped_image(); base=pe.OPTIONAL_HEADER.ImageBase
        rebound_iat={item.address for dll in pe.DIRECTORY_ENTRY_IMPORT for item in dll.imports}
        md=capstone.Cs(capstone.CS_ARCH_X86,capstone.CS_MODE_32); references={}
        for section in pe.sections:
            if section.Characteristics&0x20000000: continue
            data=section.get_data(); length=len(data)&~3
            for index,(target,) in enumerate(struct.iter_unpack('<I',data[:length])):
                if base+section.VirtualAddress+index*4 in rebound_iat: continue
                if target not in found and decoder.is_code_address(target):
                    references.setdefault(target,base+section.VirtualAddress+index*4)
        for target,slot in sorted(references.items()):
            head=decoder.read_bytes(target,16)
            if args.data_stack_heads and head and head.startswith((b'\x8b\x44\x24\x04',b'\x8b\x4c\x24\x04',b'\x8b\x54\x24\x04')):
                # The observed 00902410 colour conversion callback is one such
                # unframed procedure. Only catalog data-referenced code with a
                # complete, bounded linear return; no branch route is inferred.
                block=decoder.read_bytes(target,128); witness=[]
                for insn in md.disasm(block or b'',target,count=24):
                    witness.append(dict(pc=hex(insn.address),bytes=insn.bytes.hex(),instruction=insn.mnemonic+' '+insn.op_str))
                    if insn.mnemonic in ('ret','retn'):
                        cleanup=int(insn.op_str,0) if insn.op_str else 0
                        if cleanup<=64 and cleanup%4==0:
                            pending.append(target)
                            initial_edges.append(dict(pc=hex(target),slot=hex(slot),initial_target=hex(target),kind='original data reference to a bounded stack-argument procedure',original_instructions=witness))
                        break
                    if (insn.mnemonic.startswith(('j','loop','int')) or insn.mnemonic in ('hlt','ud2','retf') or
                            (insn.mnemonic=='call' and not insn.op_str.startswith('0x'))): break
                if target in pending: continue
            if args.data_heads and head and len(head)>=10:
                conventional=head.startswith((b'\x55\x8b\xec',b'\x8b\xff\x55\x8b\xec',b'\x56\x8b\xf1',b'\x57\x8b\xf9',b'\x53\x8b\xd9'))
                eh=head[0]==0xb8 and head[5]==0xe8 and ((target+10+struct.unpack_from('<i',head,6)[0])&0xffffffff)==0x00c8ebfc
                leaf=(head[0]==0xb8 and (head[5]==0xc3 or (head[5]==0xc2 and struct.unpack_from('<H',head,6)[0]<=64))) or head.startswith(b'\x33\xc0\xc3')
                if conventional or eh or leaf:
                    pending.append(target)
                    initial_edges.append(dict(pc=hex(target),slot=hex(slot),initial_target=hex(target),bytes=head.hex(),kind='original data reference to a conventional/EH/leaf function head'))
                    continue
            for size in range(2,9):
                pc=target-size; code=decoder.read_bytes(pc,size)
                if not code or len(code)!=size or code[0]!=0xff: continue
                insn=next(md.disasm(code,pc,count=1),None)
                if insn and insn.mnemonic=='jmp' and insn.size==size:
                    pending.append(target)
                    initial_edges.append(dict(pc=hex(pc),slot=hex(slot),initial_target=hex(target),bytes=code.hex(),kind='original data reference after an indirect JMP terminator'))
                    break
        print(f'PS data-referenced function head candidates: {len(initial_edges)}',flush=True)
    if args.encoded_routes:
        evidence=json.loads(args.encoded_routes.read_text())
        assert evidence['source_sha256']==module['sha256'] and evidence['iat_slots_unknown'] and evidence['segmented_memory_unknown']
        for route in evidence['routes']:
            target=int(route['target'],0)
            if target not in found:
                assert decoder.is_code_address(target)
                pending.append(target)
                initial_edges.append(dict(initial_target=hex(target),kind='bounded encoded initial-image route',witness=route))
    import_continuations=[]
    if args.import_continuations or args.indirect_continuations:
        import pefile,capstone
        pe=pefile.PE(str(image)); iat={i.address for dll in pe.DIRECTORY_ENTRY_IMPORT for i in dll.imports}
        md=capstone.Cs(capstone.CS_ARCH_X86,capstone.CS_MODE_32); md.detail=True
        for path in directory.glob('*.c'):
            for pc in {int(a,16) for a in re.findall(r'/\* 0x([0-9A-F]{8}): push 0x[0-9a-f]+ \*/',path.read_text())}:
                code=decoder.read_bytes(pc,20)
                if len(code)<7 or code[0]!=0x68: continue
                instructions=list(md.disasm(code,pc,count=3))
                if len(instructions)<2: continue
                transfer=instructions[1]; operand=transfer.operands[0] if transfer.operands else None
                if operand is None or operand.size!=4 or operand.type not in (capstone.x86.X86_OP_MEM,capstone.x86.X86_OP_REG): continue
                frame=transfer.mnemonic=='jmp' or (transfer.mnemonic=='push' and len(instructions)==3 and instructions[2].mnemonic in ('ret','retn') and not instructions[2].operands)
                if not frame: continue
                slot=operand.mem.disp&0xffffffff if operand.type==capstone.x86.X86_OP_MEM and not operand.mem.base and not operand.mem.index and not operand.mem.segment else None
                target=struct.unpack_from('<I',code,1)[0]
                if (args.indirect_continuations or slot in iat) and decoder.is_code_address(target) and target not in found:
                    import_continuations.append(dict(pc=hex(pc),slot=hex(slot) if slot is not None else None,continuation=hex(target),bytes=code[:sum(i.size for i in instructions[:3 if transfer.mnemonic=='push' else 2])].hex(),transfer=transfer.mnemonic+' '+transfer.op_str))
        pending.extend(int(edge['continuation'],0) for edge in import_continuations)
        print(f'PS source import-frame continuation candidates: {len(import_continuations)}',flush=True)
    if args.initial_indirect:
        for address in old_entries:
            code=decoder.read_bytes(address,6)
            if code[:2]!=b'\xff\x25' or len(code)!=6: continue
            slot=struct.unpack_from('<I',code,2)[0]; data=decoder.read_bytes(slot,4)
            if slot in indirect_iat: continue
            if not data or len(data)!=4: continue
            target=struct.unpack('<I',data)[0]
            if decoder.is_code_address(target) and target not in found:
                pending.append(target)
                initial_edges.append(dict(pc=hex(address),slot=hex(slot),initial_target=hex(target),bytes=code.hex()))
        print(f'PS initial absolute JMP candidates: {len(initial_edges)}',flush=True)
    if args.all_indirect_slots:
        slots={}
        for path in directory.glob('*.c'):
            for value in re.findall(r'_itail_tgt = \(uint32_t\)\(MEM32\(0x([0-9A-Fa-f]+)\)\); goto _ljump;',path.read_text()):
                slots.setdefault(int(value,16),path.name)
        for slot,source in sorted(slots.items()):
            if slot in indirect_iat: continue
            data=decoder.read_bytes(slot,4)
            if not data or len(data)!=4: continue
            target=struct.unpack('<I',data)[0]
            if decoder.is_code_address(target) and target not in found:
                pending.append(target)
                initial_edges.append(dict(emitted_source=source,slot=hex(slot),initial_target=hex(target),kind='decoded absolute JMP inside a lifted PS function'))
        print(f'PS in-function absolute JMP slots: {len(slots)}; candidate edges: {len(initial_edges)}',flush=True)
    while pending:
        batch=sorted({a for a in pending if a not in found}); pending=[]
        found.update(batch)
        for address,ok,targets in lift._closure_batch(batch):
            if not ok:
                if address in args.entries: raise ValueError(f'Cannot decode observed PS entry {address:08X}')
                rejected.append(address)
                continue
            added.append(address)
            pending.extend(a for a in targets if a not in found)
        if len(added)>args.max_added: raise ValueError('PS extension budget exceeded; no generated output replaced')
    entries=sorted(found-set(rejected)); buckets=sorted({a>>CHUNK_BITS for a in added+args.reemit})
    before=root/'build/arm64-engine-petstories/extend-before'; before.mkdir(parents=True,exist_ok=True)
    changes=[]
    if buckets:
        with ProcessPoolExecutor(max_workers=args.jobs,initializer=_emit_init,
                initargs=(image,tables,old_entries,entries,module,before,directory)) as pool:
            for done,(old,new) in enumerate(pool.map(_emit_pair,buckets),1):
                report['emitted_instructions_with_overlap']+=new[1]-old[1]
                report['functions_containing_traps']+=len(new[2])-len(old[2])
                report['eh_owners']+=new[3]-old[3]
                report['cold_eh_added_instructions']+=new[4]-old[4]
                if new[0] not in report['sources']: report['sources'].append(new[0])
                changes.append(new[0])
                print(f'PS reemit {done}/{len(buckets)}: {new[0]}',flush=True)
    report['sources'].sort(); report['functions']=len(entries)
    trap_list,census=lift.static_traps(directory,report['sources'])
    report['unique_static_trap_sites']=len(trap_list); report['trap_census']=census.most_common()
    (directory/'functions.json').write_text(json.dumps(entries)+'\n')
    (directory/'static-traps.json').write_text(json.dumps(trap_list,indent=1)+'\n')
    (directory/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    write_header(directory,'petstories_funcs.h',entries); lift.finish([module])
    seeds_path=root/'config/SimsPS.seeds.json'
    seeds=sorted({int(a,0) for a in json.loads(seeds_path.read_text())}|set(args.entries)|{int(e['initial_target'],0) for e in initial_edges if int(e['initial_target'],0) in entries}|{int(e['continuation'],0) for e in import_continuations if int(e['continuation'],0) in entries})
    seeds_path.write_text(json.dumps([f'0x{a:08X}' for a in seeds],indent=2)+'\n')
    result=dict(source_sha256=module['sha256'],requested=[hex(a) for a in args.entries],
        added=[hex(a) for a in sorted(added)],changed_sources=changes,total=len(entries),
        initial_indirect_edges=initial_edges,import_continuations=import_continuations,rejected_non_observed=[hex(a) for a in rejected],iat_slots_excluded_from_initial_jumps=True,scope='Initial image targets and original import-frame continuations are catalog evidence only; original mutable JMP slots and runtime dispatch are unchanged; undecodable non-observed candidates remain unresolved')
    label='-'.join(f'{a:08X}' for a in args.entries)
    if len(label)>120: label='bulk-'+hashlib.sha256(label.encode()).hexdigest()[:16]
    receipt=root/'build/arm64-engine-petstories'/('extension-'+label+'.json')
    receipt.write_text(json.dumps(result,indent=2)+'\n'); print(json.dumps(result,indent=2))

if __name__=='__main__': main()
