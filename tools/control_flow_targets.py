"""Whole-executable, source-anchored saved-return arithmetic audit. No lifter/build invocation."""
from pathlib import Path
from collections import Counter, defaultdict
import copy, re, struct
from capstone import Cs, CS_ARCH_X86, CS_MODE_32
from capstone.x86_const import X86_OP_IMM, X86_OP_MEM, X86_OP_REG

import check_castaway_continuations as baseaudit
ROOT = Path(__file__).resolve().parents[1]
MASK=0xffffffff;RET=("return",)
ARITH={'add','sub','xor','and','or','rol','ror','shl','sal','shr','sar','adc','sbb','inc','dec','not','neg'}

def data_entry(read,code,pc):
    """Reject untyped references to strings, FuncInfo and executable vtables.

    This guard is for speculative pointers only. Explicit catalog/seed entries
    and decoded control-flow edges remain authoritative, including overlaps.
    """
    raw=read(pc,16) or b''
    if len(raw)<8:return False
    if all(32<=byte<127 for byte in raw[:8]):return True
    if all(32<=raw[index]<127 and raw[index+1]==0 for index in range(0,8,2)):return True
    if struct.unpack_from('<I',raw)[0] in (0x19930520,0x19930521,0x19930522,0x19930523):return True
    first,second=struct.unpack_from('<2I',raw)
    if code(first) and code(second):return True
    # Single-method vtables are frequently followed immediately by a format
    # string, rather than a second function pointer (CS 01D100F0).
    return code(first) and len(raw)>=12 and all(32<=byte<127 for byte in raw[4:12])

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

def substitute(expr,value):
    """Compose two saved-return transformations without assuming a caller VA."""
    if expr==RET:return value
    if isinstance(expr,int):return expr
    if isinstance(expr,tuple) and expr[0] in ARITH-{'inc','dec','not','neg','adc','sbb'}:
        args=[substitute(a,value) for a in expr[1:]]
        result=args[0]
        for arg in args[1:]:result=binary(expr[0],result,arg)
        return result
    return expr

def insrow(img,i):return dict(pc=f'{i.address:08X}',file_offset=f'{img.pe.get_offset_from_rva(i.address-img.base):08X}' if i.address<img.base+img.pe.OPTIONAL_HEADER.SizeOfImage else f'{i.address-img.base:08X}',bytes=bytes(i.bytes).hex(),instruction=(i.mnemonic+' '+i.op_str).rstrip())

def trace(img,entry,limit=96,max_paths=16,_tail_depth=0,_origin=None):
    # Failed speculative child/branch paths must not leak constant-transfer
    # evidence into a successful parent that stops at the helper boundary.
    capture=getattr(img,'constant_targets',None)
    begin=len(capture) if capture is not None else 0
    result=_trace(img,entry,limit,max_paths,_tail_depth,_origin)
    if result[0] is None and capture is not None:del capture[begin:]
    return result


def _trace(img,entry,limit=96,max_paths=16,_tail_depth=0,_origin=None):
    """All bounded branch paths must prove the same return expression.

    External reads remain symbolic. Unknown writes may alias the saved return
    and fail closed. Absolute counter writes are tracked; no PE target slot is
    assumed immutable. Flags-dependent arithmetic fails closed without CF.
    """
    if _origin is None:_origin=entry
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
                if depends(a):s['ops'].append(i)
            elif m=='leave':
                bp=s['regs'].get('ebp')
                if not isinstance(bp,tuple) or bp[0]!='stack':failure='leave unknown';break
                s['sp']=bp[1];s['regs']['ebp']=s['stack'].get(s['sp'],('slot',s['sp']));s['sp']+=4
            elif m in ARITH:
                a=read(ops[0]);implicit=m in ('inc','dec','not','neg')
                b=1 if m in ('inc','dec') else MASK if m=='not' else 0 if m=='neg' else read(ops[1])
                operation={'inc':'add','dec':'sub','not':'xor','neg':'sub','adc':'add','sbb':'sub'}.get(m,m)
                full_b=b
                if m in ('adc','sbb'):
                    if s['cf'] is None:failure='unknown carry';break
                    full_b=b+s['cf'] if isinstance(b,int) else None
                    b=binary('add',b,s['cf'])
                value=binary(operation,0,a) if m=='neg' else binary(operation,a,b)
                immediate=implicit or ops[1].type==X86_OP_IMM
                location=addr(ops[0]) if ops[0].type==X86_OP_MEM else None
                if immediate and (depends(a) or location==('stack',0)):s['ops'].append(i)
                oldcf=s['cf']
                if m in ('xor','and','or'):s['cf']=0
                elif m in ('add','sub','adc','sbb'):
                    s['cf']=int((a+full_b)>MASK) if isinstance(a,int) and isinstance(full_b,int) and operation=='add' else int(a<full_b) if isinstance(a,int) and isinstance(full_b,int) else None
                elif m=='neg':s['cf']=int(a!=0) if isinstance(a,int) else None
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
                # A tail call consumes the already adjusted return word just
                # as RET does. Do not lose it by decoding the callee (which can
                # contain PUSHAD, calls and arbitrary game logic). In PS the
                # 01CD20F4 gate adds 12 then jumps to 0140E6C0, a RET 8 wrapper.
                saved=s['stack'].get(s['sp'])
                if m=='jmp' and s['sp']==0 and saved!=RET and depends(saved) and s['ops']:
                    # Preserve chained ADD/XOR/LEA gates. Only stop at the
                    # ordinary callee boundary after trying its own transformer.
                    # Never summarize a CALL as preserving a return word.
                    if isinstance(target,int) and img.code(target) and _tail_depth<4:
                        child,child_paths,child_ops,_=trace(img,target,limit-step-1,max_paths,_tail_depth+1,_origin)
                        if child is not None and depends(child):
                            saved=substitute(child,saved)
                            s['ops']+=child_ops
                            if len(terminals)+len(todo)+len(child_paths)>max_paths:
                                return None,[],[],'branch budget'
                            terminals.extend((saved,s['path']+path,s['ops'],'tail-call saved return')
                                             for path in child_paths)
                            break
                    terminals.append((saved,s['path'],s['ops'],'tail-call saved return'));break
                if m=='jmp' and ops[0].type==X86_OP_REG and isinstance(target,int) and img.code(target):
                    terminals.append((target,s['path'],s['ops'],'constant register transfer'));break
                # Direct JMPs and literal PUSH/RET wrappers may enter a remote
                # arithmetic gate; preserve the symbolic frame across them.
                if m=='jmp' and isinstance(target,int) and img.code(target):s['pc']=target;continue
                saved=s['stack'].get(s['sp'])
                expr=None;reason=None
                if m=='ret' and oldsp==0 and target!=RET and depends(target):expr=target;reason='changed return'
                # Only a word retaining the original return's provenance is
                # a helper continuation. A constant below a transfer can be
                # an argument (including a string/vtable address), not a PC.
                elif s['sp']==0 and saved is not None and saved!=RET and depends(saved):expr=saved;reason='helper saved return'
                elif depends(target) and target!=RET:expr=target;reason='changed transfer'
                if expr is not None and s['ops']:
                    terminals.append((expr,s['path'],s['ops'],reason));break
                if m=='ret' and isinstance(target,int) and img.code(target) and oldsp<=0:
                    capture=getattr(img,'constant_targets',None)
                    if capture is not None:capture.append((_origin,pc,target))
                    # A PUSH/RET forwarding thunk can enter another return
                    # transformer. Keep the original return's identity across
                    # this transfer, and retain every intermediate PC as well.
                    if s['sp']==0 and saved==RET and _tail_depth<4:
                        child,child_paths,child_ops,child_reason=trace(img,target,limit-step-1,max_paths,_tail_depth+1,_origin)
                        if child is not None:
                            if len(terminals)+len(todo)+len(child_paths)>max_paths:
                                return None,[],[],'branch budget'
                            terminals.extend((child,s['path']+path,s['ops']+child_ops,child_reason)
                                             for path in child_paths)
                            break
                    reason='constant return replacement' if oldsp==0 else 'constant return transfer'
                    terminals.append((target,s['path'],s['ops'],reason));break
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
