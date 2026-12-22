"""Independent original-x86 oracle for supported forms and fail-closed guards."""
from pathlib import Path
import importlib.util,json,os,struct
from capstone import Cs,CS_ARCH_X86,CS_MODE_32
from unicorn import Uc,UC_ARCH_X86,UC_MODE_32,UC_HOOK_CODE
from unicorn import x86_const as X
OUT=Path(__file__).resolve().parents[1]/'build/control-flow-target-forms'
OUT.mkdir(parents=True,exist_ok=True)
import control_flow_targets as scan
class Image:
    base=0x400000
    def __init__(self,encoded):
        self.data=bytes.fromhex(encoded);self.ranges=[(self.base,self.data)];self.md=Cs(CS_ARCH_X86,CS_MODE_32);self.md.detail=True;self.cache={}
    def code(self,a):return self.base<=a<self.base+len(self.data)
    def read(self,a,n):return self.data[a-self.base:a-self.base+n] if a>=self.base else b''
    def insn(self,a):
        if a not in self.cache:self.cache[a]=next(self.md.disasm(self.data[a-self.base:a-self.base+15],a,count=1),None)
        return self.cache[a]
forms=[
    ('noncode pushed constant',(bytes.fromhex('6a018104241f004000c3').ljust(33,b'\x90')).hex()),
    ('adc carry across 32-bit wrap','b80a004000f983d0ff83d00050c3'),
    ('sbb borrow across 32-bit wrap','b80a004000f983d8ff83d80050c3'),
    ('neg sets carry','b801000000f7d8150a00400050c3'),
    ('lea return','588d402350c3'),
    ('lea indirect jump','588d4023ffe0'),
    ('chained tail gates','83042401eb0083042402c3'),
    ('add esp0','83042423c3'),('sub esp0','832c2423c3'),('xor esp0','81342478563412c3'),
    ('saved esp4','50834424042358c3'),('saved esp8','5051836c2408405958c3'),
    ('rotate left','c1042405c3'),('rotate right','c10c2407c3'),('shift left implicit','d12424c3'),
    ('shift right','c12c2403c3'),('shift signed','c13c2403c3'),('and','812424ffff0f00c3'),
    ('or','810c2400000010c3'),('neg','f71c24c3'),('not','f71424c3'),('inc','ff0424c3'),('dec','ff0c24c3'),
    ('adc known CF','f883142401c3'),('sbb known CF','f9831c2401c3'),
    ('pop/add/push','5883c02350c3'),('pop/xor/sub/push','5883f02083e80850c3'),
    ('branch join','83f8017402eb02909083042401c3'),('ret cleanup','83042401c20400'),
    ('helper preserved word','508344240423870424c3'),
]
rows=[]
for name,encoded in forms:
    img=Image(encoded);expr,paths,ops,reason=scan.trace(img,img.base)
    assert expr is not None,(name,reason)
    for saved in (0x12345000,0xF2345000):
        expected=scan.evaluate(expr,saved);assert expected is not None,(name,expr)
        for flags in (0x202,0xAD7,0x240AD7):
            u=Uc(UC_ARCH_X86,UC_MODE_32);u.mem_map(img.base,0x1000);u.mem_write(img.base,img.data);u.mem_map(0x200000,0x10000)
            sp=0x20F000;u.mem_write(sp-128,b'\xa5'*256);u.mem_write(sp,struct.pack('<I',saved))
            for n,reg in enumerate((X.UC_X86_REG_EAX,X.UC_X86_REG_EBX,X.UC_X86_REG_ECX,X.UC_X86_REG_EDX,X.UC_X86_REG_ESI,X.UC_X86_REG_EDI,X.UC_X86_REG_EBP)):u.reg_write(reg,(0x13579BDF*(n+1))&0xffffffff)
            u.reg_write(X.UC_X86_REG_ESP,sp);u.reg_write(X.UC_X86_REG_EFLAGS,flags);observed={}
            def at_ret(uc,pc,size,user):
                ins=img.insn(pc)
                if ins.mnemonic=='ret':
                    current=uc.reg_read(X.UC_X86_REG_ESP)
                    observed['value']=int.from_bytes(uc.mem_read(current+(4 if reason=='helper saved return' else 0),4),'little');uc.emu_stop()
                elif ins.mnemonic=='jmp' and ins.operands[0].type==1:
                    register=getattr(X,'UC_X86_REG_'+img.md.reg_name(ins.operands[0].reg).upper())
                    observed['value']=uc.reg_read(register);uc.emu_stop()
            u.hook_add(UC_HOOK_CODE,at_ret);u.emu_start(img.base,0,count=100)
            assert observed.get('value')==expected,(name,hex(saved),flags,expected,observed)
    rows.append(dict(name=name,bytes=encoded,expression=repr(expr),paths=len(paths),unicorn_cases=6))
rejects=[('partial word','6683042401c3'),('unknown carry','83142401c3'),('unknown alias','830104c3'),('different branches','83f801740583042401c383042402c3'),('callee call','e80000000083042401c3')]
for name,encoded in rejects:
    expr,paths,ops,reason=scan.trace(Image(encoded),0x400000)
    assert expr is None,(name,expr)
    rows.append(dict(name=name,rejected=reason))
padded_cases=[]
for name,prefix,expected in [
    ('padded push/push/ret',b'\x68'+struct.pack('<I',0x400020)+b'\x90\x68'+struct.pack('<I',0x400020)+b'\x90\xc3',True),
    ('padded push/jmp',b'\x68'+struct.pack('<I',0x400020)+b'\x90\xeb\x18',True),
    ('non-inert intervening write',b'\x68'+struct.pack('<I',0x400020)+bytes.fromhex('66bb0100eb15'),False),
]:
    payload=prefix+b'\x90'*(32-len(prefix))+bytes.fromhex('83042401c3');im=Image(payload.hex())
    refs,targets,stats,padded=scan.references(im)
    found=any(r[0]==0x400020 and r[1]==0x400000 and r[2]==0x400020 for r in refs)
    assert found==expected,(name,refs)
    padded_cases.append(dict(name=name,accepted=found))
result=dict(result='PASS',positive_forms=len(forms),original_x86_cases=len(forms)*6,negative_guards=len(rejects),padded_source_guards=padded_cases,cases=rows)
(OUT/'scanner-fixtures.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
print('PASS',len(forms),'forms;',len(forms)*6,'Unicorn cases;',len(rejects),'fail-closed guards; 3 padded-source guards')

# The reported failure: a self-return literal is advanced before a tail call.
# Stop Unicorn at the tail transfer: this verifies the original gate without
# executing unrelated game/helper code or assuming a mutable binding constant.
from check_control_flow_targets import load_spec
original = scan.baseaudit.Image(load_spec('SimsPS'))
gate, saved, expected = 0x01CD20F4, 0x01CD20F4, 0x01CD2100
expr, paths, ops, reason = scan.trace(original, gate)
assert reason == 'tail-call saved return' and scan.evaluate(expr, saved) == expected
u=Uc(UC_ARCH_X86,UC_MODE_32)
u.mem_map(gate & ~0xfff,0x1000)
u.mem_write(gate,original.read(gate,12))
u.mem_map(0x200000,0x1000)
u.reg_write(X.UC_X86_REG_ESP,0x200800)
u.mem_write(0x200800,struct.pack('<I',saved))
u.emu_start(gate,gate+7,count=2)
assert int.from_bytes(u.mem_read(0x200800,4),'little') == expected

# Check closure discovery itself, with no added seed and no gameplay reachability.
import lift_sims2 as lift
spec=load_spec('SimsPS')
catalog=json.loads((scan.ROOT/'config/SimsPS.functions.json').read_bytes())
lift._closure_init(scan.ROOT/spec['file'],lift.load_tables(spec),spec,catalog,[])
[(entry,ok,found)] = lift._closure_batch([0x01CD2080])
assert ok and expected in found,(entry,ok,found)
print('PASS original PS gate in Unicorn; unseeded lifter closure discovers 01CD2100')

# Indexed PC-relative tables are a different transfer shape: enumerate all
# masked slots rather than pretending the table value is a constant return.
from check_control_flow_targets import relative_table
cs=scan.baseaudit.Image(load_spec('SimsCS'))
relative_cases=0
for source,entry in ((0x01A15067,0x01A1506C),(0x01A15244,0x01A15249)):
    table=relative_table(cs,source,entry)
    assert table and table['mask']==7
    u=Uc(UC_ARCH_X86,UC_MODE_32)
    u.mem_map(entry&~0xfff,0x1000)
    u.mem_write(entry&~0xfff,cs.read(entry&~0xfff,0x1000))
    u.mem_map(0x200000,0x1000)
    for index,target in enumerate(table['targets']):
        u.reg_write(X.UC_X86_REG_EBP,index)
        u.reg_write(X.UC_X86_REG_ESP,0x200800)
        u.mem_write(0x200800,struct.pack('<I',entry))
        terminal=int(table['instructions'][-1]['pc'],16)
        u.emu_start(entry,terminal,count=12)
        assert u.reg_read(X.UC_X86_REG_EBP)==int(target,16)
        relative_cases+=1
    call=cs.insn(source)
    from tools.disasm.disasm32 import Instruction
    instruction=Instruction(address=source,size=call.size,mnemonic=call.mnemonic,
                            op_str=call.op_str,bytes=bytes(call.bytes),operands=list(call.operands))
    from liftlib import CheckedLifter
    emitted=CheckedLifter(computed_ret=True).lift_instruction(instruction)
    assert len(emitted)==1 and f'PUSH32(esp, 0x{entry:08X}u)' in emitted[0]
    assert 'RECOMP_CALL' not in emitted[0] and 'RECOMP_ITAIL' not in emitted[0]
print('PASS',relative_cases,'original relative-table cases; CALL-next preserves original EIP')

from check_control_flow_targets import numeric_run
coverage=set(json.loads((scan.ROOT/'generated/castaway-x86/functions.json').read_bytes()))
assert numeric_run(cs,cs.read(0x0126BB30,36),16,coverage)
ls=scan.baseaudit.Image(load_spec('SimsLS'))
assert not numeric_run(ls,ls.read(0x0109E334,36),16,set())
print('PASS numeric lookup-array false positive and genuine callback controls')

# A normal CALL into a return-adjusting helper must use its original return PC.
# Merely cataloging the destination would still compute DEAD0000 + 3 at runtime.
from tools.pe.pe_analyze import Section
from liftlib import BoundedDisassembler,function_dispatch_targets
base,callee=0x400000,0x400020
payload=(b'\xe8'+struct.pack('<i',callee-base-5)+b'\x90\x90\x90\xc3').ljust(32,b'\xcc')+bytes.fromhex('83042403c3')
decoder=BoundedDisassembler(payload,base,[Section('.text',0,len(payload),0,len(payload),0x60000020)],computed_ret=True)
function=decoder.disassemble_function(base)
call=function.blocks[base].instructions[0]
assert call.needs_original_return and base+8 in function_dispatch_targets(function)
assert base+5 not in {i.address for block in function.blocks.values() for i in block.instructions}
assert callee in function.calls_to
emitted=CheckedLifter(computed_ret=True).lift_instruction(call)
assert 'PUSH32(esp, 0x00400005u)' in emitted[0] and 'RECOMP_ITAIL(0x00400020u)' in emitted[0]
assert 'RECOMP_CALL(' not in emitted[0]
print('PASS arithmetic CALL discovers its adjusted continuation and preserves the original return word')

# A cold entry can start in a flag-restoring epilogue. Its constant stack word
# is an argument, not automatically a helper return PC. Check the original
# SecuROM overlap gate up to its real RET; do not execute the helper.
entry=0x0178A440
expression,paths,_,reason=scan.trace(cs,entry)
assert isinstance(expression,int) and expression!=0x01D04328
u=Uc(UC_ARCH_X86,UC_MODE_32)
u.mem_map(entry&~0xfff,0x1000);u.mem_write(entry&~0xfff,cs.read(entry&~0xfff,0x1000))
u.mem_map(0x200000,0x1000);u.reg_write(X.UC_X86_REG_ESP,0x200800)
u.mem_write(0x200800,struct.pack('<4I',0x202,0x11223344,0x55667788,0x99aabbcc))
u.emu_start(entry,int(paths[0][-1].address),count=96)
assert int.from_bytes(u.mem_read(u.reg_read(X.UC_X86_REG_ESP),4),'little')==expression
spec=load_spec('SimsCS')
catalog=json.loads((scan.ROOT/'config/SimsCS.functions.json').read_bytes())
trusted=lift.TrustedEntries(spec,(scan.ROOT/spec['file']).read_bytes(),catalog,[])
assert not trusted.accepts_immediate(0x01D04328,stored=True)
trusted.starts.add(0x01D04328)
assert trusted.accepts_immediate(0x01D04328,stored=True)
print('PASS original helper argument is not a return PC; strings rejected only for speculative discovery')

# This original counter gate stores a code-shaped scalar in a stack local,
# rotates it and overwrites it before use. It is not a callback pointer.
lift._closure_init(scan.ROOT/spec['file'],lift.load_tables(spec),spec,catalog,[])
[(entry,ok,found)]=lift._closure_batch([0x018F8EA7])
assert ok and 0x01AE3FC7 not in found
legacy=load_spec('Sims2EP9')
catalog_legacy=json.loads((scan.ROOT/'config/Sims2EP9.functions.json').read_bytes())
trusted_legacy=lift.TrustedEntries(legacy,(scan.ROOT/legacy['file']).read_bytes(),catalog_legacy,[])
assert trusted_legacy.accepts_immediate(0xA08A0397,stored=True)
print('PASS code-shaped stack scalar rejected; genuine stored callback remains discoverable')

# A failed child explores a constant RET on one branch and ordinary RET on
# another. Its discarded speculative transfer must not become a catalog seed.
im=Image((b'\x68'+struct.pack('<I',0x400020)+b'\xc3').ljust(32,b'\xcc').hex()+
         (bytes.fromhex('7406')+b'\x68'+struct.pack('<I',0x400030)+b'\xc3\xc3').ljust(32,b'\xcc').hex())
im.constant_targets=[]
expr,_,_,_=scan.trace(im,im.base)
assert expr==0x400020 and {v[2] for v in im.constant_targets}=={0x400020},im.constant_targets
# Live non-import slots remain candidate evidence. Only PE import/name slots
# are excluded, because their initial words are RVAs rather than function VAs.
payload=(b'\xff\x15'+struct.pack('<I',0x400010)).ljust(16,b'\xcc')+struct.pack('<I',0x400020)+b'\xcc'*12+b'\xc3'
im=Image(payload.hex())
assert any(r[0]==0x400020 for r in scan.references(im)[0])
im.import_pointer_slots={0x400010}
assert not any(r[0]==0x400020 for r in scan.references(im)[0])
print('PASS failed child proof cannot leak targets; import RVAs excluded and live slots retained')

# A chain of register-materialized constant RET gates exceeds one trace's
# forwarding depth. The worklist must discover every intermediate PC in the
# same scan, before adopting seeds or re-lifting.
from check_control_flow_targets import trace_entries
count=12
payload=b''
for index in range(count):
    destination=0x400000+16*(index+1)
    gate=bytes.fromhex('5050b8')+struct.pack('<I',destination)+bytes.fromhex('8944240458c3')
    payload+=gate.ljust(16,b'\xcc')
payload+=b'\xc3'
im=Image(payload.hex());im.constant_targets=[];entries={im.base}
proofs=dict(trace_entries(im,entries))
assert entries=={im.base+16*i for i in range(count+1)},entries
assert len(proofs)==count+1
u=Uc(UC_ARCH_X86,UC_MODE_32);u.mem_map(im.base,0x1000);u.mem_write(im.base,im.data)
u.mem_map(0x200000,0x1000);u.reg_write(X.UC_X86_REG_ESP,0x200800)
u.reg_write(X.UC_X86_REG_EAX,0x12345678);u.reg_write(X.UC_X86_REG_EFLAGS,0xAD7)
u.mem_write(0x200800,struct.pack('<I',0x23456789))
u.emu_start(im.base,im.base+16*count,count=256)
assert u.reg_read(X.UC_X86_REG_ESP)==0x200800 and u.reg_read(X.UC_X86_REG_EAX)==0x12345678
assert u.reg_read(X.UC_X86_REG_EFLAGS)==0xAD7
assert int.from_bytes(u.mem_read(0x200800,4),'little')==0x23456789
print('PASS 12-gate constant-transfer fixpoint and original x86 frame/flags preservation')

# A PUSH/RET byte sequence embedded inside a MOV's displacement/immediate
# is not a root. Its transitive targets must not become self-confirming.
# A real computed transfer into those same bytes is a legitimate overlap.
from check_control_flow_targets import valid_constant_entries
base=0x400000;fake=base+2;middle=base+0x20;end=base+0x40;sender=base+0x60
payload=bytes.fromhex('c7056820004000c30000c3').ljust(0x20,b'\xcc')
payload+=(bytes.fromhex('5050b8')+struct.pack('<I',end)+bytes.fromhex('8944240458c3')).ljust(0x20,b'\xcc')
payload+=b'\xc3'+b'\xcc'*31+b'\x68'+struct.pack('<I',fake)+b'\xc3'
im=Image(payload.hex());owner=im.insn(base)
assert owner.size==10 and owner.mnemonic=='mov' and base<fake<base+owner.size
for with_sender in(False,True):
    entries={fake,sender}if with_sender else{fake};im.constant_targets=[]
    results=dict(trace_entries(im,entries));proven={p:r for p,r in results.items()if r[0]is not None}
    successors={}
    for origin,_,target in im.constant_targets:successors.setdefault(origin,set()).add(target)
    for origin,result in proven.items():
        if isinstance(result[0],int):successors.setdefault(origin,set()).add(result[0])
    valid=valid_constant_entries(proven,im.constant_new_entries,successors,{fake:base},{base,base+10,sender},[])
    assert (not valid)if not with_sender else {fake,middle,sender}<=valid,valid
u=Uc(UC_ARCH_X86,UC_MODE_32);u.mem_map(base,0x1000);u.mem_write(base,im.data)
u.mem_map(0x200000,0x1000);u.reg_write(X.UC_X86_REG_ESP,0x200800)
u.reg_write(X.UC_X86_REG_EAX,0x12345678);u.mem_write(0x200800,struct.pack('<I',0x23456789))
u.emu_start(sender,end,count=64)
assert u.reg_read(X.UC_X86_REG_ESP)==0x200800 and u.reg_read(X.UC_X86_REG_EAX)==0x12345678
print('PASS discarded operand roots cannot leak transitive entries; real overlapping transfer verified in x86')
