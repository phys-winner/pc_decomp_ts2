"""PS-only initial-image evidence for encoded control targets. Run with python -I.

Bounded constant propagation starts at instructions already decoded in PS chunks.
It stops at calls, conditional branches and unsupported operations. Results only
extend the catalog: no guest memory, instruction or runtime route is rewritten.
"""
import argparse,hashlib,json,re,struct
from pathlib import Path
import capstone,pefile
from capstone.x86 import X86_OP_IMM,X86_OP_REG,X86_OP_MEM

ROOT=Path(__file__).resolve().parents[1]
MASK=0xffffffff

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--control-slot-writes',action='store_true',help='Also inventory source writes of code pointers to known non-IAT indirect-JMP cells')
    parser.add_argument('--encoded-pushes',action='store_true',help='Start at all decoded immediate PUSHes, including encoded non-code constants')
    parser.add_argument('--output',type=Path,default=ROOT/'build/gen100/ps3/encoded-routes.json')
    args=parser.parse_args()
    spec=json.loads((ROOT/'config/PetStories.json').read_text())
    raw=(ROOT/spec['file']).read_bytes(); assert hashlib.sha256(raw).hexdigest()==spec['sha256']
    pe=pefile.PE(data=raw); image=pe.get_memory_mapped_image(); base=pe.OPTIONAL_HEADER.ImageBase
    iat={i.address for dll in pe.DIRECTORY_ENTRY_IMPORT for i in dll.imports}
    ranges=[(base+s.VirtualAddress,base+s.VirtualAddress+max(s.Misc_VirtualSize,s.SizeOfRawData)) for s in pe.sections if s.Characteristics&0x20000000]
    def code(a): return a is not None and any(lo<=a<hi for lo,hi in ranges)
    md=capstone.Cs(capstone.CS_ARCH_X86,capstone.CS_MODE_32); md.detail=True
    gen=ROOT/'generated/petstories/petstories-x86'
    entries=set(json.loads((gen/'functions.json').read_text()))
    starts=set(); control_slots=set()
    texts=[]
    pattern=r'/\* 0x([0-9A-F]{8}): (?:mov e(?:ax|bx|cx|dx|si|di|bp), (?:dword ptr \[0x[0-9a-f]+\]|0x[0-9a-f]+)|push (0x[0-9a-f]+)) \*/'
    for path in gen.glob('*.c'):
        text=path.read_text(); texts.append(text)
        for pc,immediate in re.findall(pattern,text):
            if not immediate or args.encoded_pushes or code(int(immediate,16)): starts.add(int(pc,16))
        control_slots.update(int(a,16) for a in re.findall(r'_itail_tgt = \(uint32_t\)\(MEM32\(0x([0-9A-Fa-f]+)\)\); goto _ljump;',text))
    for pc in entries:
        at=pc-base
        if image[at:at+2]==b'\xff\x25': control_slots.add(struct.unpack_from('<I',image,at+2)[0])
    control_slots-=iat
    if args.control_slot_writes:
        for text in texts:
            for pc,slot in re.findall(r'/\* 0x([0-9A-F]{8}): mov dword ptr \[0x([0-9a-f]+)\], (?:0x[0-9a-f]+|[0-9]+) \*/',text):
                if int(slot,16) in control_slots: starts.add(int(pc,16))
    del texts
    decoded={}; routes={}
    def instruction(pc):
        if pc not in decoded:
            decoded[pc]=next(md.disasm(image[pc-base:pc-base+15],pc,count=1),None) if code(pc) else None
        return decoded[pc]
    for origin in sorted(starts):
        regs={}; stack={}; memory={}; sp=0; pc=origin; trace=[]; seen=set(); carry=None
        def reg(name):
            if name in ('al','bl','cl','dl'): return (regs.get('e'+name[0]+'x')&255) if regs.get('e'+name[0]+'x') is not None else None
            return regs.get(name)
        def address(op):
            m=op.mem
            if m.segment: return (None,None)
            if m.base and md.reg_name(m.base)=='esp': return ('stack',sp+m.disp) if not m.index else (None,None)
            a=reg(md.reg_name(m.base)) if m.base else 0
            b=reg(md.reg_name(m.index)) if m.index else 0
            return ('image',(a+b*m.scale+m.disp)&MASK) if a is not None and b is not None else (None,None)
        def read(op):
            if op.type==X86_OP_IMM: return op.imm&MASK
            if op.type==X86_OP_REG: return reg(md.reg_name(op.reg))
            if op.type!=X86_OP_MEM or op.size!=4: return None
            kind,a=address(op)
            if kind=='stack': return stack.get(a)
            if kind=='image':
                if a in iat: return None # loader replaces IAT entries before any guest executes
                if a in memory: return memory[a]
                if base<=a<=base+len(image)-4: return struct.unpack_from('<I',image,a-base)[0]
            return None
        def write(op,value):
            if op.type==X86_OP_REG:
                name=md.reg_name(op.reg)
                if name in ('eax','ebx','ecx','edx','esi','edi','ebp'): regs[name]=value; return True
                return False
            if op.type==X86_OP_MEM and op.size==4:
                kind,a=address(op)
                if kind=='stack': stack[a]=value; return True
                if kind=='image' and (not code(a) or (args.control_slot_writes and a in control_slots)):
                    memory[a]=value
                    if args.control_slot_writes and a in control_slots:
                        record(value,'source write of a code pointer to a known non-IAT indirect-JMP cell')
                    return True
            return False
        def record(value,reason):
            if code(value) and value not in routes:
                routes[value]=dict(target=f'0x{value:08X}',origin=f'0x{origin:08X}',reason=reason,
                    trace=list(trace),already_lifted=value in entries)
        for step in range(32):
            if pc in seen or len(trace)>=32: break
            seen.add(pc); insn=instruction(pc)
            if insn is None: break
            trace.append(dict(pc=f'{pc:08X}',bytes=insn.bytes.hex(),instruction=insn.mnemonic+' '+insn.op_str))
            m=insn.mnemonic; ops=insn.operands; pc=insn.address+insn.size
            if m=='xor' and ops[0].type==X86_OP_REG and ops[1].type==X86_OP_MEM and ops[0].size==ops[1].size==4 and address(ops[1])[0]=='stack':
                # The exact three-XOR swap preserves a known encoded target
                # even when the saved register value is abstractly unknown.
                left,right=(part.strip() for part in insn.op_str.split(',',1))
                second=instruction(pc); third=instruction(pc+second.size) if second else None
                if second and third and second.mnemonic==third.mnemonic=='xor' and second.op_str==right+', '+left and third.op_str==insn.op_str:
                    if len(trace)+2>32: break
                    a,b=read(ops[0]),read(ops[1])
                    if not write(ops[0],b) or not write(ops[1],a): break
                    for part in (second,third):
                        trace.append(dict(pc=f'{part.address:08X}',bytes=part.bytes.hex(),instruction=part.mnemonic+' '+part.op_str))
                        seen.add(part.address)
                    pc=third.address+third.size
                    carry=0
                    continue
            if m=='push': sp-=4; stack[sp]=read(ops[0]) if ops[0].type!=X86_OP_MEM else None
            elif m in ('pushfd','pushf'): sp-=4; stack[sp]=None
            elif m=='pop':
                value=stack.get(sp); sp+=4
                if not write(ops[0],value): break
            elif m in ('popfd','popf'): sp+=4; carry=None
            elif m=='mov':
                if not write(ops[0],read(ops[1])): break
            elif m=='lea':
                kind,a=address(ops[1])
                if not write(ops[0],a if kind=='image' else None): break
            elif m=='xchg':
                a,b=read(ops[0]),read(ops[1])
                if not write(ops[0],b) or not write(ops[1],a): break
            elif m in ('add','sub','adc','sbb','xor','and','or','rol','ror','inc','dec','not','neg'):
                if ops[0].type==X86_OP_REG and md.reg_name(ops[0].reg)=='esp':
                    if m not in ('add','sub') or ops[1].type!=X86_OP_IMM: break
                    sp+=(ops[1].imm if m=='add' else -ops[1].imm); carry=None; continue
                a=read(ops[0]); b=read(ops[1]) if len(ops)>1 else 1
                value=None; old_carry=carry
                if a is not None and b is not None:
                    if m=='add': value=a+b
                    elif m=='sub': value=a-b
                    elif m=='adc' and carry is not None: value=a+b+carry
                    elif m=='sbb' and carry is not None: value=a-b-carry
                    elif m=='xor': value=a^b
                    elif m=='and': value=a&b
                    elif m=='or': value=a|b
                    elif m=='inc': value=a+1
                    elif m=='dec': value=a-1
                    elif m=='not': value=~a
                    elif m=='neg': value=-a
                    elif m=='rol': n=b&31; value=(a<<n)|(a>>((32-n)&31))
                    elif m=='ror': n=b&31; value=(a>>n)|(a<<((32-n)&31))
                    if value is not None: value&=MASK
                if m in ('xor','and','or'): carry=0
                elif m in ('inc','dec','not'): pass
                elif m=='neg': carry=int(a!=0) if a is not None else None
                elif m in ('rol','ror'):
                    if b is None: carry=None
                    elif b&31: carry=((value&1) if m=='rol' else (value>>31)) if value is not None else None
                elif a is None or b is None or (m in ('adc','sbb') and old_carry is None): carry=None
                elif m in ('add','adc'): carry=int(a+b+(old_carry if m=='adc' else 0)>MASK)
                elif m in ('sub','sbb'): carry=int(a<b+(old_carry if m=='sbb' else 0))
                if not write(ops[0],value): break
                if ops[0].type==X86_OP_MEM and address(ops[0])[0]=='stack': record(value,'arithmetic on a known pushed continuation')
            elif m=='jmp':
                target=read(ops[0])
                if ops[0].type==X86_OP_IMM: pc=target; continue
                record(target,'encoded indirect JMP from original initial memory'); break
            elif m in ('ret','retn'):
                record(stack.get(sp),'computed RET target from original initial memory/stack'); break
            elif m=='clc': carry=0
            elif m=='stc': carry=1
            elif m=='test': carry=0
            elif m=='cmp': carry=None
            elif m in ('nop','cld','std'): pass
            else: break
    assert 0x40125e in routes,'Known MOV+ADD+XCHG+RET witness was missed'
    assert 0x1cf702f in routes,'Known pushed-PC arithmetic witness was missed'
    assert 0x40ef38 in routes,'Known ROR/three-XOR swap/RET witness was missed'
    assert 0x4415d2 in routes,'Known CLC/ADC/XCHG/RET witness was missed'
    result=dict(source_sha256=spec['sha256'],starts=len(starts),decoded_instructions=len(decoded),
        iat_slots_unknown=True,segmented_memory_unknown=True,
        control_slots=len(control_slots),control_slot_writes_enabled=args.control_slot_writes,encoded_pushes_enabled=args.encoded_pushes,
        routes=[routes[a] for a in sorted(routes)],new_targets=[f'0x{a:08X}' for a in sorted(routes) if a not in entries],
        scope='Initial-image catalog evidence only, bounded at 32 instructions, no calls/conditional branches/unsupported operations crossed; original mutable memory and encoded calculations stay unchanged')
    out=args.output; out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:len(v) if isinstance(v,list) else v for k,v in result.items() if k!='scope'},indent=2))

if __name__=='__main__': main()
