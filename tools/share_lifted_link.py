"""ELF-preserving production link preparation for shared lifted bodies."""
from pathlib import Path
import hashlib
import json
import subprocess
from share_elf import Object,prune

STATE={'g_m','void_lift32_span'}
DISPATCH={'recomp_dispatch_table','recomp_dispatch_count'}

def array_items(path,key):
    """Stream a large proof mapping without retaining all member token bindings."""
    decoder=json.JSONDecoder();anchor=json.dumps(key)+': ['
    with Path(path).open('r',encoding='utf-8') as handle:
        data=handle.read(1<<16);at=data.find(anchor)
        while at<0:
            more=handle.read(1<<16)
            if not more:raise ValueError('Missing proof mapping: '+key)
            data=data[-len(anchor):]+more;at=data.find(anchor)
        data=data[at+len(anchor):];pos=0
        while True:
            while pos<len(data) and (data[pos].isspace() or data[pos]==','):pos+=1
            if pos<len(data) and data[pos]==']':return
            try:row,end=decoder.raw_decode(data,pos)
            except json.JSONDecodeError:
                more=handle.read(1<<16)
                if not more:raise ValueError('Truncated proof mapping')
                data=data[pos:]+more;pos=0;continue
            yield row;pos=end
            if pos>1<<16:data=data[pos:];pos=0

def fold_source(data,chosen):
    """Remove proved definitions and redirect remaining generated native calls."""
    import re
    import share_lifted as s
    spans=[]
    for va,start,finish,_ in s.definitions(data):
        if f'sub_{va:08X}' not in chosen:continue
        # cold_minsize places a standalone attribute immediately before the
        # declaration. Leaving it would attach it to the following definition.
        # Only the immediately preceding line can match this anchored
        # attribute. Avoid rescanning/copying the whole file prefix per body.
        line=data.rfind(b'\n',0,max(0,start-1))+1
        if re.fullmatch(rb'__attribute__\([^\r\n]*\)\r?\n',data[line:start]):start=line
        spans.append((start,finish))
    parts=[];cursor=0
    for start,finish in spans:
        if start<cursor:raise ValueError('Overlapping selected function spans')
        parts.append(data[cursor:start]);cursor=finish
    parts.append(data[cursor:]);data=b''.join(parts)
    # cold_minsize uses an attributed forward declaration, independently of
    # the definition. It must not be rewritten into an API-table declarator.
    declaration=rb'^(?:__attribute__\([^\r\n]*\)[ \t]+)?void (sub_[0-9A-Fa-f]{8})\(void\);\r?\n'
    data=re.sub(declaration,lambda m:b'' if m[1].decode() in chosen else m[0],data,flags=re.M)
    used=sorted({name for name in re.findall(rb'\bsub_[0-9A-Fa-f]{8}\b',data) if name.decode() in chosen})
    if not used:return data,len(spans),0
    includes=list(re.finditer(rb'^#include [<\"][^>\"\r\n]+[>\"]\r?$',data,re.M))
    first=next(s.DEF.finditer(data),None)
    at=includes[-1].end() if includes else 0
    if first and at>first.start():raise ValueError('Unexpected include inside generated bodies')
    prefix=b'\n#include "shs_api.h"\n'+b''.join(b'#define '+name+f' (*shs_api.bodies[{chosen[name.decode()]}])\n'.encode() for name in used)
    data=data[:at]+prefix+data[at:]
    return data,len(spans),len(used)

def digest(path):
    with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def dispatch_entries(raw):
    elf=Object(raw);symbols=list(elf.symbols())
    table=next((sym for sym in symbols if sym[4] and elf.name(sym[1])=='recomp_dispatch_table'),None)
    if table is None:return None
    _,_,_,_,owner,offset,size=table;stride=8 if elf.bits==32 else 16;pointer=elf.word
    data=elf.data(elf.sections[owner])[offset:offset+size];relocations={}
    if len(data)!=size or size%stride:raise ValueError('Malformed guest dispatch')
    for section in elf.sections:
        if section[1] not in (4,9) or section[7]!=owner:continue
        for at,index in elf.relocations(section):
            at-=offset
            if 0<=at<len(data) and at%stride==pointer:relocations[at//stride]=elf.name(symbols[index][1])
    rows=[(int.from_bytes(data[i:i+4],'little'),relocations.get(i//stride)) for i in range(0,len(data),stride)]
    if any(not name for _,name in rows):raise ValueError('Unrecognized guest dispatch relocation')
    if any(a[0]>=b[0] for a,b in zip(rows,rows[1:])):raise ValueError('Guest dispatch is not strictly ordered')
    return rows

def cut_object(path,wanted,destination,generation):
    """Change symbol metadata only; selected sections disappear through linker GC."""
    path=Path(path);raw=path.read_bytes()
    if raw[:4]!=b'\x7fELF':return path,set(),None
    key=hashlib.sha256(raw+generation.encode()).hexdigest()
    target=destination/(key[:24]+'-'+path.name);stamp=target.with_suffix('.json')
    if target.is_file() and stamp.is_file():
        row=json.loads(stamp.read_bytes())
        if row['sha256']==digest(target):return target,set(row['needed']),row['dispatch']
    elf=Object(raw);dead=set();dispatch=dispatch_entries(raw)
    for index,name,info,other,section,value,size in elf.symbols():
        if section and elf.name(name) in DISPATCH:dead.add(section)
    output,needed,removed=prune(raw,wanted,dead);data=bytearray(output);elf=Object(output)
    other_at=13 if elf.bits==32 else 5
    for index,name,info,other,section,value,size in elf.symbols():
        label=elf.name(name)
        if section and label in DISPATCH:elf.undefined_symbol(data,index)
        if label in STATE:
            pos=elf.symtab[4]+index*elf.symtab[9]+other_at
            data[pos]=(data[pos]&~3)|(3 if section else 0)
    destination.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
    stamp.write_text(json.dumps(dict(sha256=digest(target),needed=sorted(needed),removed=sorted(removed),dispatch=dispatch)),encoding='utf-8')
    return target,needed,dispatch

def compile_source(build,source,target,flags):
    command=[str(build.CLANG),*flags,'-c',str(source),'-o',str(target)]
    stamp=target.with_suffix('.json');fingerprint=hashlib.sha256(json.dumps(command).encode()+source.read_bytes()).hexdigest()
    if stamp.is_file() and target.is_file():
        old=json.loads(stamp.read_bytes())
        if old.get('fingerprint')==fingerprint and old.get('sha256')==digest(target):return target
    target.parent.mkdir(parents=True,exist_ok=True)
    result=subprocess.run(command,cwd=build.ROOT,capture_output=True,text=True)
    if result.returncode:raise RuntimeError('Lifted sharing glue compile failed:\n'+result.stderr[-12000:])
    stamp.write_text(json.dumps(dict(fingerprint=fingerprint,sha256=digest(target))),encoding='utf-8')
    return target

def dispatch_source(rows,chosen):
    declarations='\n'.join('void '+name+'(void);' for name in sorted({name for _,name in rows}))
    bindings=[(i,chosen[name]) for i,(_,name) in enumerate(rows) if name in chosen]
    source='#include <stdint.h>\n#include <stdlib.h>\n#include "shs_api.h"\n'
    source+='typedef void (*recomp_func_t)(void);\ntypedef struct{uint32_t address;recomp_func_t func;} recomp_dispatch_entry_t;\n'+declarations+'\n'
    source+='recomp_dispatch_entry_t recomp_dispatch_table[]={\n'+''.join(f'{{0x{va:08X}u,'+('0' if name in chosen else name)+'},\n' for va,name in rows)+'};\n'
    source+=f'const uint32_t recomp_dispatch_count={len(rows)}u;\nint shs_edition_init(void);\n'
    source+='static const uint32_t shs_bindings[][2]={'+','.join(f'{{{i}u,{index}u}}' for i,index in bindings)+'};\n'
    source+='__attribute__((constructor)) static void shs_dispatch_init(void){if(shs_edition_init())abort();'
    source+=f'for(uint32_t i=0;i<{len(bindings)}u;++i)recomp_dispatch_table[shs_bindings[i][0]].func=shs_api.bodies[shs_bindings[i][1]];}}\n'
    return source,len(bindings)
