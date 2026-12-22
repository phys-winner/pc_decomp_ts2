# PS-local source/stack proof rules adapted from build/gen102/px2/scan.py.
# Shared lifter behavior is deliberately unchanged.
"""Whole-executable, source-anchored saved-return arithmetic audit. No lifter/build invocation."""
from pathlib import Path
from collections import Counter, defaultdict
import argparse, bisect, copy, hashlib, importlib.util, json, os, re, struct, time
from capstone import Cs, CS_ARCH_X86, CS_MODE_32
from capstone.x86_const import X86_OP_IMM, X86_OP_MEM, X86_OP_REG

ROOT=Path(__file__).resolve().parents[1]; OUT=ROOT/'build/gen102/ps10/audit'
os.environ['TEMP']=os.environ['TMP']=str(OUT/'tmp')
loader=importlib.util.spec_from_file_location('existing_cs_audit',ROOT/'tools/check_castaway_continuations.py')
baseaudit=importlib.util.module_from_spec(loader);loader.loader.exec_module(baseaudit)
MASK=0xffffffff;RET=('return',)
SPECS={'ps':('PetStories','generated/petstories','petstories')}
ARITH={'add','sub','xor','and','or','rol','ror','shl','sal','shr','sar','adc','sbb','inc','dec','not','neg'}

def binary(op,a,b):
    if isinstance(a,int) and isinstance(b,int):
        n=b&31
        funcs={'add':lambda:a+b,'sub':lambda:a-b,'xor':lambda:a^b,'and':lambda:a&b,'or':lambda:a|b,
               'rol':lambda:a if not n else (a<<n)|(a>>(32-n)), 'ror':lambda:a if not n else (a>>n)|(a<<(32-n)),
               'shl':lambda:a<<n,'sal':lambda:a<<n,'shr':lambda:a>>n,'sar':lambda:(a if a<0x80000000 else a-0x100000000)>>n}
        return funcs[op]()&MASK
    if op=='xor':return baseaudit.binary(op,a,b)
    if op in ('add','sub','rol','ror','shl','sal','shr','sar') and b==0:return a
    if op=='and' and b==MASK:return a
    if op=='or' and b==0:return a
    if op in ('add','sub') and isinstance(a,tuple) and a[0]=='stack' and isinstance(b,int):
        signed=b if b<0x80000000 else b-0x100000000
        return ('stack',a[1]+signed*(1 if op=='add' else -1))
    return (op,a,b)

def depends(v):return v==RET or isinstance(v,tuple) and any(depends(a) for a in v[1:])
def evaluate(expr,value):
    if expr==RET:return value
    if isinstance(expr,int):return expr
    if isinstance(expr,tuple) and expr[0] in ARITH-{'inc','dec','not','neg','adc','sbb'}:
        args=[evaluate(a,value) for a in expr[1:]]
        if all(isinstance(a,int) for a in args):
            ans=args[0]
            for b in args[1:]:ans=binary(expr[0],ans,b)
            return ans
    return None

def insrow(img,i):return dict(pc=f'{i.address:08X}',file_offset=f'{img.pe.get_offset_from_rva(i.address-img.base):08X}' if i.address<img.base+img.pe.OPTIONAL_HEADER.SizeOfImage else f'{i.address-img.base:08X}',bytes=bytes(i.bytes).hex(),instruction=(i.mnemonic+' '+i.op_str).rstrip())

def trace(img,entry,limit=96,max_paths=16):
    """All bounded branch paths must prove the same return expression.

    External reads remain symbolic. Unknown writes may alias the saved return
    and fail closed. Absolute counter writes are tracked; no PE target slot is
    assumed immutable. Flags-dependent arithmetic fails closed without CF.
    """
    todo=[dict(pc=entry,regs={},stack={0:RET},sp=0,external={},cf=None,path=[],seen=set(),ops=[])]
    terminals=[];failure=None
    while todo:
        if len(todo)+len(terminals)>max_paths:return None,[],[], 'branch budget'
        s=todo.pop()
        def rr(reg):
            if not reg:return 0
            name=img.md.reg_name(reg)
            return ('stack',s['sp']) if name=='esp' else s['regs'].get(name,('reg',name))
        def addr(o):
            m=o.mem
            if m.segment or m.index:return None
            v=rr(m.base)
            return binary('add',v,m.disp&MASK)
        def read(o):
            if o.type==X86_OP_IMM:return o.imm&MASK
            if o.type==X86_OP_REG:return rr(o.reg)
            if o.type==X86_OP_MEM:
                a=addr(o)
                if isinstance(a,tuple) and a[0]=='stack':return s['stack'].get(a[1],('slot',a[1]))
                if isinstance(a,int):return s['external'].get(a,('mem',a))
                return ('unknown memory',repr(a),o.size)
            return ('unknown',)
        def write(o,v):
            if o.size!=4:return False
            if o.type==X86_OP_REG:
                name=img.md.reg_name(o.reg)
                if name=='esp':
                    if not isinstance(v,tuple) or v[0]!='stack':return False
                    s['sp']=v[1]
                else:s['regs'][name]=v
                return True
            if o.type==X86_OP_MEM:
                a=addr(o)
                if isinstance(a,tuple) and a[0]=='stack':s['stack'][a[1]]=v;return True
                if isinstance(a,int):s['external'][a]=v;return True
            return False
        for step in range(limit):
            pc=s['pc']
            if pc in s['seen'] or not img.code(pc):failure='loop/outside';break
            s['seen'].add(pc);i=img.insn(pc)
            if i is None:failure='decode';break
            s['path'].append(i);s['pc']=pc+i.size
            ops=i.operands;m=i.mnemonic
            if m in ('nop','endbr32') or (m in ('sar','shr','shl','rol','ror') and len(ops)==2 and ops[1].type==X86_OP_IMM and ops[1].imm==0):continue
            if m in ('clc','stc'):s['cf']=int(m=='stc');continue
            if m=='cmc':s['cf']=None if s['cf'] is None else 1-s['cf'];continue
            if m in ('pushfd','pushf'):s['sp']-=4;s['stack'][s['sp']]=('flags',);continue
            if m in ('popfd','popf'):s['sp']+=4;s['cf']=None;continue
            if m=='push':
                if ops[0].size!=4:failure='partial push';break
                v=read(ops[0]);s['sp']-=4;s['stack'][s['sp']]=v
            elif m=='pop':
                v=s['stack'].get(s['sp'],('slot',s['sp']));s['sp']+=4
                if not write(ops[0],v):failure='pop write';break
            elif m=='mov':
                if not write(ops[0],read(ops[1])):failure='mov alias/partial write';break
            elif m=='xchg':
                a,b=read(ops[0]),read(ops[1])
                if not(write(ops[0],b) and write(ops[1],a)):failure='xchg alias/partial write';break
            elif m=='lea':
                a=addr(ops[1])
                if a is None or not write(ops[0],a):failure='lea indexed/partial';break
            elif m=='leave':
                bp=s['regs'].get('ebp')
                if not isinstance(bp,tuple) or bp[0]!='stack':failure='leave unknown';break
                s['sp']=bp[1];s['regs']['ebp']=s['stack'].get(s['sp'],('slot',s['sp']));s['sp']+=4
            elif m in ARITH:
                a=read(ops[0]);implicit=m in ('inc','dec','not','neg')
                b=1 if m in ('inc','dec') else MASK if m=='not' else 0 if m=='neg' else read(ops[1])
                operation={'inc':'add','dec':'sub','not':'xor','neg':'sub','adc':'add','sbb':'sub'}.get(m,m)
                if m in ('adc','sbb'):
                    if s['cf'] is None:failure='unknown carry';break
                    b=binary('add',b,s['cf'])
                value=binary(operation,0,a) if m=='neg' else binary(operation,a,b)
                immediate=implicit or ops[1].type==X86_OP_IMM
                location=addr(ops[0]) if ops[0].type==X86_OP_MEM else None
                if immediate and (depends(a) or location==('stack',0)):s['ops'].append(i)
                oldcf=s['cf']
                if m in ('xor','and','or'):s['cf']=0
                elif m in ('add','sub','adc','sbb'):
                    s['cf']=int((a+b)>MASK) if isinstance(a,int) and isinstance(b,int) and operation=='add' else int(a<b) if isinstance(a,int) and isinstance(b,int) else None
                elif m not in ('inc','dec','not'):s['cf']=None
                if not write(ops[0],value):failure='arith alias/partial write';break
            elif m in ('cmp','test'):s['cf']=None
            elif m.startswith('j') and m!='jmp':
                if not ops or ops[0].type!=X86_OP_IMM:failure='conditional indirect';break
                other=copy.deepcopy({k:v for k,v in s.items() if k not in ('path','ops')})
                other['path']=s['path'][:];other['ops']=s['ops'][:];other['pc']=ops[0].imm&MASK
                todo.append(other)
            elif m in ('ret','jmp'):
                oldsp=s['sp'];target=s['stack'].get(oldsp,('slot',oldsp)) if m=='ret' else read(ops[0])
                if m=='ret':s['sp']+=4+(ops[0].imm if ops else 0)
                # Direct JMPs and literal PUSH/RET wrappers may enter a remote
                # arithmetic gate; preserve the symbolic frame across them.
                if m=='jmp' and isinstance(target,int) and img.code(target):s['pc']=target;continue
                saved=s['stack'].get(s['sp'])
                expr=None;reason=None
                if m=='ret' and oldsp==0 and target!=RET and depends(target):expr=target;reason='changed return'
                elif s['sp']==0 and saved is not None and saved!=RET and (depends(saved) or isinstance(saved,int)):expr=saved;reason='helper saved return'
                elif depends(target) and target!=RET:expr=target;reason='changed transfer'
                if expr is not None and s['ops']:
                    terminals.append((expr,s['path'],s['ops'],reason));break
                if m=='ret' and isinstance(target,int) and img.code(target) and s['sp']<=0:s['pc']=target;continue
                failure='ordinary/dynamic transfer';break
            else:failure=m;break
        else:failure='instruction budget'
        if failure:return None,[],[],failure
    if not terminals:return None,[],[],'no terminal'
    if len({repr(t[0]) for t in terminals})!=1:return None,[],[],'branch expressions differ'
    ops={i.address:i for t in terminals for i in t[2]}
    return terminals[0][0],[t[1] for t in terminals],list(ops.values()),terminals[0][3]

def arithmetic_census(img):
    rows=[]
    # All matching offsets, including unaligned ones. This pass is independent
    # of catalogs and reachability and includes every executable section.
    pattern=re.compile(rb'[\x80\x81\x83\xc0\xc1\xd0\xd1\xf6\xf7\xfe\xff].\x24',re.S)
    for lo,data in img.ranges:
        for match in pattern.finditer(data):
            if data[match.start()+1]&0xc7 not in (0x04,0x44,0x84):continue
            i=img.insn(lo+match.start())
            if not i or i.mnemonic not in ARITH or not i.operands:continue
            o=i.operands[0]
            if o.type!=X86_OP_MEM or img.md.reg_name(o.mem.base)!='esp' or o.mem.index or o.mem.segment:continue
            if len(i.operands)==2 and i.operands[1].type!=X86_OP_IMM:continue
            rows.append(dict(**insrow(img,i),width=o.size,stack_displacement=o.mem.disp))
    return rows

def inert(i):
    if i.mnemonic in ('nop','endbr32'):return True
    o=i.operands
    if i.mnemonic in ('mov','xchg') and len(o)==2:
        return o[0].type==o[1].type==X86_OP_REG and o[0].size==o[1].size==4 and o[0].reg==o[1].reg
    if i.mnemonic=='lea' and len(o)==2:
        return o[0].type==X86_OP_REG and o[0].size==4 and o[1].type==X86_OP_MEM and o[1].mem.base==o[0].reg and not(o[1].mem.index or o[1].mem.disp or o[1].mem.segment)
    return i.mnemonic in ('sar','shr','shl','sal','rol','ror') and len(o)==2 and o[1].type==X86_OP_IMM and o[1].imm==0

def references(img):
    refs,targets,stats=baseaudit.references(img);seen=set(refs);padded=0
    for lo,data in img.ranges:
        for match in re.finditer(rb'\x68(.{4})',data,re.S):
            literal=int.from_bytes(match[1],'little')
            if not img.code(literal):continue
            site=lo+match.start();pc=site+5;transfer=None;second=False;kind=None
            for _ in range(12):
                i=img.insn(pc)
                if i is None:break
                pc+=i.size
                if inert(i):continue
                if not second and i.mnemonic=='jmp' and i.operands[0].type==X86_OP_IMM:
                    transfer=i.operands[0].imm&MASK;kind='push/padded-jmp';break
                if not second and i.mnemonic=='push' and i.operands[0].type==X86_OP_IMM:
                    transfer=i.operands[0].imm&MASK;second=True;continue
                if second and i.mnemonic=='ret' and not i.operands:kind='push/padded-push/ret';break
                break
            if kind is None or transfer is None or not img.code(transfer):continue
            # Adjacent forms are already supplied by the existing reference pass.
            if any((transfer,site,literal,k) in seen for k in ('push/jmp','push/push/ret')):continue
            ref=(transfer,site,literal,kind)
            if ref not in seen:seen.add(ref);refs.append(ref);targets.add(transfer);padded+=1
    return refs,targets,dict(Counter(r[3] for r in refs)),padded


def audit(output):
    started=time.monotonic();output.mkdir(parents=True,exist_ok=True)
    spec=json.loads((ROOT/'config/PetStories.json').read_text(encoding='utf-8'))
    assert hashlib.sha256((ROOT/spec['file']).read_bytes()).hexdigest()==spec['sha256']
    img=baseaudit.Image(spec)
    generated=ROOT/'generated/petstories/petstories-x86'
    known=set(json.loads((generated/'functions.json').read_text(encoding='utf-8')))
    dispatch={int(a,16) for a in re.findall(rb'\{0x([0-9A-Fa-f]+)u,',(ROOT/'generated/petstories/dispatch/recomp_dispatch.c').read_bytes())}
    assert known==dispatch,'PS generated/dispatch membership disagrees'
    refs,targets,refstats,padded=references(img)
    targets &= known
    proven={};rejected=Counter()
    for target in sorted(targets):
        expression,paths,ops,reason=trace(img,target)
        if expression is not None:proven[target]=(expression,paths,ops,reason)
        else:rejected[reason]+=1
    rows=[];unresolved=[]
    for target,pc,ret,kind in refs:
        if ret is None or target not in proven:continue
        expr,paths,ops,reason=proven[target];continuation=evaluate(expr,ret)
        if continuation is None:
            unresolved.append(dict(thunk=f'{target:08X}',source=f'{pc:08X}',expression=repr(expr)));continue
        if not img.code(continuation):continue
        source=img.insn(pc)
        if source is None:continue
        source_path=[insrow(img,source)]
        if source.mnemonic=='push':
            cursor=pc+source.size
            for _ in range(12):
                j=img.insn(cursor)
                if j is None:break
                source_path.append(insrow(img,j));cursor+=j.size
                if j.mnemonic in ('jmp','ret'):break
                if not(inert(j) or j.mnemonic=='push'):break
        preview=[]
        cursor=continuation
        for _ in range(6):
            j=img.insn(cursor)
            if not j:break
            preview.append(insrow(img,j));cursor+=j.size
        rows.append(dict(thunk=f'{target:08X}',source=f'{pc:08X}',return_base=f'{ret:08X}',continuation=f'{continuation:08X}',source_kind=kind,reason=reason,expression=repr(expr),source_instructions=source_path,arithmetic=[insrow(img,i) for i in ops],paths=[[insrow(img,i) for i in p] for p in paths],in_generated_functions=continuation in known,in_dispatch=continuation in dispatch,missing=continuation not in known or continuation not in dispatch,thunk_in_generated=True,continuation_preview=preview))
    # Reject source opcode matches inside independently emitted instructions.
    # Explicit thunk branches into immediate bytes remain intentional paths.
    relevant={int(r['source'],16) for r in rows}|{int(i['pc'],16) for r in rows for p in r['paths'] for i in p}
    sorted_relevant=sorted(relevant);overlaps={};source_lines={}
    for path in sorted({generated/f'petstories_{a&~0x7fff:08X}.c' for a in relevant}):
        if not path.exists():continue
        for lineno,line in enumerate(path.read_bytes().splitlines(),1):
            for match in re.finditer(rb'/\* 0x([0-9A-Fa-f]{8}):',line):
                pc=int(match[1],16)
                if pc in relevant and pc not in source_lines:source_lines[pc]=dict(file=path.relative_to(ROOT).as_posix(),line=lineno)
                index=bisect.bisect_right(sorted_relevant,pc)
                if index<len(sorted_relevant) and sorted_relevant[index]<pc+15:
                    i=img.insn(pc)
                    if i:
                        while index<len(sorted_relevant) and sorted_relevant[index]<pc+i.size:
                            overlaps[sorted_relevant[index]]=dict(file=path.relative_to(ROOT).as_posix(),line=lineno,pc=f'{pc:08X}',bytes=bytes(i.bytes).hex());index+=1
    accepted=[];excluded=[]
    for r in rows:
        pcs={int(i['pc'],16) for p in r['paths'] for i in p}
        r['path_instruction_overlaps']={f'{a:08X}':overlaps[a] for a in pcs&overlaps.keys()}
        if int(r['source'],16) in overlaps:excluded.append(dict(row=r,overlap=overlaps[int(r['source'],16)]));continue
        r['source_generated_evidence']=source_lines.get(int(r['source'],16))
        for a in r['arithmetic']:a['generated_evidence']=source_lines.get(int(a['pc'],16))
        accepted.append(r)
    accepted.sort(key=lambda r:(r['continuation'],r['source'],r['thunk']))
    missing=sorted({r['continuation'] for r in accepted if r['missing']})
    summary=dict(result='FAIL' if missing else 'PASS',source_sha256=spec['sha256'],generated_entries=len(known),referenced_generated_thunks=len(targets),proven_generated_thunks=len(proven),proven_source_sites=len(accepted),uncovered_generated_thunk_continuations=len(missing),missing=missing,source_conflicts=len(excluded),unresolved=unresolved,rejected=dict(rejected),seconds=round(time.monotonic()-started,3),scope='Only original source-defined arithmetic return frames whose thunk entry is already generated. Full-dword bounded symbolic proof, all branches agree; external memory remains symbolic. Unknown carry/alias/partial writes/calls/loops fail closed. Cold thunks are not proposed.')
    result=dict(summary=summary,rows=accepted,excluded=excluded)
    (output/'audit.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    (output/'missing.json').write_text(json.dumps(dict(summary=summary,rows=[r for r in accepted if r['missing']]),indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in summary.items() if k not in ('rejected','unresolved')},indent=2),flush=True)
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,default=OUT);p.add_argument('--allow-missing',action='store_true');a=p.parse_args()
    output=a.out.resolve();assert output.is_relative_to((ROOT/'build').resolve())
    r=audit(output)
    if r['summary']['missing'] and not a.allow_missing:raise SystemExit(1)

if __name__=='__main__':main()
