"""Certified runtime-value adaptation and density lowering for production N3a."""
from functools import lru_cache
import importlib.util
import json
from pathlib import Path
import sys

@lru_cache(maxsize=8)
def config(snapshot):
    path=Path(snapshot).parent/'production-config.json'
    return json.loads(path.read_bytes()) if path.is_file() else {}

@lru_cache(maxsize=1)
def rebaser():
    root=Path(__file__).resolve().parents[1];track=root/'build/gen114/rebase'
    sys.path.insert(0,str(track))
    spec=importlib.util.spec_from_file_location('shs_rebase_transform',track/'transform.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    module.proof()
    return module

def runtime_members(snapshot,ed,name,data,members):
    import share_lifted as s
    if ed!='B' or not config(str(snapshot)).get('rebase_b'):return members
    rebase=rebaser()
    try:wrapped=rebase.transform_original(data,name,active=True)
    except AssertionError:
        # The authorized common-RET emit changes no address-bearing statement.
        private=s.ROOT/'build/gen114/size/final/snapshot'/s.MODULES['B'][0]/name
        if not private.is_file() or s.sha(private.read_bytes())!=s.sha(data):raise
        wrapped=rebase.transform_build_copy(data,name,active=True)
    if rebase.inverse(wrapped)!=data:raise AssertionError('Rebase wrapper inversion failed')
    bodies={va:body for va,_,_,body in s.definitions(wrapped)}
    for row in members:
        lex=s.tokens(bodies[row['va']]);original=[];roles=[];i=0
        while i<len(lex):
            if lex[i]=='S2_EP9_VA' and lex[i+1]=='(':
                depth=1;i+=2
                while depth:
                    token=lex[i];i+=1
                    depth+=int(token=='(')-int(token==')')
                    if depth:original.append(token);roles.append(True)
            else:original.append(lex[i]);roles.append(False);i+=1
        norm=json.loads(row['norm']);bindings=json.loads(row['bindings']);values=json.loads(row['vals']);cursor=0;status={}
        if original!=s.tokens(row['body']):raise AssertionError('Rebased body lost original C tokens')
        for token in norm:
            value=bindings.get(token,token);run=value if isinstance(value,list) else [value]
            if original[cursor:cursor+len(run)]!=run:raise AssertionError('Rebase token alignment failed')
            if token.startswith('@') and not token.startswith(('@L','@F')):
                marked=any(roles[cursor:cursor+len(run)])
                if token in status and status[token]!=marked:
                    row['runtime_excluded']='rebase_mixed_fixed_and_address_role'
                status[token]=marked
            cursor+=len(run)
        if row.get('runtime_excluded'):continue
        runtime=dict(values)
        for token,marked in status.items():
            if marked:runtime[token]=(values[token]+0x64000000)&0xffffffff
        row['runtime_vals']=json.dumps(runtime)
        row['runtime_va']=(row['va']+0x64000000)&0xffffffff
        row['runtime_proof']=s.sha(json.dumps(dict(original=original,roles=roles,status=status)).encode())
    return members

def lower(folder,args,receipt):
    import share_lifted as s
    cfg=config(str(args.output/'snapshot'))
    if not cfg:return
    import density
    identity=args.abi=='arm32' and cfg['arm32_mode']=='identity'
    if identity:
        path=folder/'runtime/recomp_types.h';data=path.read_bytes()
        old=b'#define ADDR(va)     s2_arm32_addr((uint32_t)(va))'
        if old not in data:raise ValueError('Identity ADDR definition changed')
        data=data.replace(old,b'#define ADDR(va)     ((uintptr_t)(uint32_t)(va))')
        s.write(path,data)
    for name in receipt['sources']:
        if name.startswith('bodies_'):
            path=folder/name
            s.write(path,density.transform(path.read_bytes(),arm32_identity=identity))
    receipt['production_contract']=cfg
    receipt['abi']=args.abi
    receipt['density']=density.fingerprint()
