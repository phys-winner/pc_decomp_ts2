"""Default-off production integration for one proved lifted-body DSO per ABI.

RECOMP_SHARE_LIFTED=1 enables it. A content-addressed generation contains its
immutable source census, every-member reconstruction proof, common object cache
and per-edition binding tables. No generated source is hand-edited.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from contextlib import contextmanager

ROOT=Path(__file__).resolve().parents[1]
STORE=ROOT/'build/gen114/size/production'
LIBRARY='libsimslifted.so'
EDITION={'B':'legacy','CS':'castaway','PS':'petstories','LS':'lifestories'}
HOST_INPUTS=('petstories_audio.h','lifestories_audio.h','stories_features.h','stories_kernels.h','petstories_runtime.h','lifestories_runtime.h')
_SELECTION={}
_ACTIVE={}
_PACK_ROOTS={}

def enabled():return os.environ.get('RECOMP_SHARE_LIFTED','0')=='1'

def same_shared_builder(before,after):
    """Only host-library ownership/link glue may differ; guest code stays exact."""
    import ast
    # compile_one names the source root of host files ("." for __FILE__). Lifted
    # C has no file macro, so its objects are byte-identical with and without.
    maps=[ast.dump(ast.parse(text).body[0],include_attributes=False) for text in (
        'paths = ["-ffile-prefix-map=" + spelling + "=." for spelling in (str(ROOT), ROOT.as_posix())]',
        'command = [str(CLANGXX if source.suffix == ".cpp" else CLANG)] + flags + paths + ["-c", str(source), "-o", str(obj)]')]
    plain='command = [str(CLANGXX if source.suffix == ".cpp" else CLANG)] + flags + ["-c", str(source), "-o", str(obj)]'
    class HostGlue(ast.NodeTransformer):
        def visit_FunctionDef(self,node):
            if node.name=='compile_one':
                text=[ast.dump(item,include_attributes=False) for item in node.body]
                for at in range(len(text)-1):
                    if text[at:at+2]==maps:node.body[at:at+2]=ast.parse(plain).body;break
                return node
            if node.name!='main':return node
            self.in_main=True
            result=self.generic_visit(node)
            self.in_main=False
            return result
        def visit_If(self,node):
            text=ast.unparse(node.test)
            if getattr(self,'in_main',False) and text=='args.shared_support and shader_support.owns(source, sys.modules[__name__])' and len(node.body)==1 and isinstance(node.body[0],ast.Continue) and not node.orelse:return None
            return self.generic_visit(node)
        def visit_Assign(self,node):
            if getattr(self,'in_main',False) and len(node.targets)==1 and ast.unparse(node.targets[0])=='(objects, host_library)' and isinstance(node.value,ast.Call) and ast.unparse(node.value.func)=='shader_support.prepare_host_link':
                expected=ast.parse('objects, host_library = shader_support.prepare_host_link(sys.modules[__name__], args.abi, objects, support_library, args.jobs)').body[0]
                if ast.dump(node,include_attributes=False)==ast.dump(expected,include_attributes=False):return None
            return self.generic_visit(node)
        def visit_Call(self,node):
            if getattr(self,'in_main',False) and not node.keywords:
                name=ast.unparse(node.func)
                if name in ('shader_support.link_flags','shader_support.receipt') and node.args and isinstance(node.args[-1],ast.Name) and node.args[-1].id=='host_library':
                    expected='shader_support.link_flags(support_library, host_library)' if name.endswith('link_flags') else 'shader_support.receipt(sys.modules[__name__], output, support_library, host_library)'
                    if ast.dump(node,include_attributes=False)==ast.dump(ast.parse(expected,mode='eval').body,include_attributes=False):node.args.pop()
            return self.generic_visit(node)
    try:return ast.dump(HostGlue().visit(ast.parse(before)),include_attributes=False)==ast.dump(HostGlue().visit(ast.parse(after)),include_attributes=False)
    except (SyntaxError,UnicodeDecodeError):return False

def sha(path):
    with Path(path).open('rb') as handle:return hashlib.file_digest(handle,'sha256').hexdigest()

def owned_output(path):
    return enabled() and Path(path).resolve().is_relative_to(STORE.resolve())

@contextmanager
def generation_lock(directory):
    directory.mkdir(parents=True,exist_ok=True)
    with (directory/'proof.lock').open('a+b') as handle:
        if not handle.tell():handle.write(b'0');handle.flush()
        handle.seek(0)
        if os.name=='nt':
            import msvcrt
            while True:
                try:msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1);break
                except OSError:time.sleep(.25)
            try:yield
            finally:handle.seek(0);msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)
        else:
            import fcntl
            fcntl.flock(handle,fcntl.LOCK_EX)
            try:yield
            finally:fcntl.flock(handle,fcntl.LOCK_UN)

def inputs():
    import share_lifted as s
    import register_sync
    hot = register_sync.frozen_hot(ROOT)
    files=set()
    files.update(Path(row['path']) if Path(row['path']).is_absolute() else ROOT/row['path'] for row in hot.values() if row['sha256'])
    for folder,catalog in s.MODULES.values():
        directory=ROOT/folder;report=directory/'report.json'
        if not report.is_file():raise ValueError('Lift every edition before enabling sharing: '+folder)
        data=json.loads(report.read_bytes());files.update([report,directory/'functions.json',ROOT/data['input_image']])
        files.update(directory/name for name in data['sources']);files.update(directory.glob('*.h'))
        files.update((ROOT/'config').glob(catalog+'*.json'))
    files.update((ROOT/'android/runtime').glob('*.h'))
    files.update(ROOT/'android/host'/name for name in HOST_INPUTS)
    files.update((ROOT/'build/pgo').glob('*symbols.txt'))
    for name in ('hot-functions.txt','order.txt','castaway.hot.txt','petstories.hot.txt','lifestories.hot.txt'):  # gen153: Stories hot lists change the plan, so they join the fingerprint
        if (ROOT/'build/pgo'/name).is_file():files.add(ROOT/'build/pgo'/name)
    files.update(ROOT/'tools'/name for name in ('share_lifted.py','share_lifted_build.py','map_stories_kernels.py','share_lifted_link.py','share_lifted_production.py','share_elf.py','density.py','build_android.py','build_petstories_module.py','build_lifestories_module.py','castaway_drag_sites.py','ts2_extender_patches.py'))
    files.update(ROOT/'tools'/name for name in ('common_functions.py','liftlib.py','lift_sims2.py','petstories_flags.py','sse_ext.py','control_flow_targets.py'))
    files.update(ROOT/name for name in ('port.json','config/Castaway.json','config/PetStories.json','config/LifeStories.json'))
    mode=os.environ.get('RECOMP_SHARE_ARM32_MODE','identity')
    if mode not in ('identity','window'):raise ValueError('RECOMP_SHARE_ARM32_MODE must be identity or window')
    if mode=='identity':
        track=ROOT/'build/gen114/rebase'
        # Joined native-gate receipts can advance without changing address
        # provenance. The B adapter validates those at root build time; common
        # bodies depend on these actual decoding/role manifests instead.
        files.update(track/name for name in ('transform.py','audit.py','audit-summary.json','literal-origins.json','unchanged-constants.json','unexplained.json','ambiguous-origins.json','missing-relocated-operands.json'))
        from ep9_rebase import PRODUCTION_FILES
        # Common C uses the decoder, literal roles, transforms and runtime
        # policy, all retained here. The installer/native validation driver
        # and its joined certificate are rechecked by the B edition builder;
        # receipt/validation-only edits cannot change emitted common C.
        files.update(ROOT/name for name in PRODUCTION_FILES if name!='tools/ep9_rebase.py')
    if any(not p.is_file() for p in files):raise ValueError('Missing sharing/rebase input: '+str(next(p for p in files if not p.is_file())))
    ordered=sorted(files)
    with ThreadPoolExecutor(max_workers=2) as pool:digests=list(pool.map(sha,ordered))
    rows=[dict(path=p.relative_to(ROOT).as_posix(),sha256=digest) for p,digest in zip(ordered,digests)]
    cfg=dict(format=1,arm32_mode=mode,rebase_b=mode=='identity',density=os.environ.get('RECOMP_DENSITY','0'),
             density_disp=os.environ.get('RECOMP_DENSITY_DISP','0'),density_cold_addr=os.environ.get('RECOMP_DENSITY_COLD_ADDR','0'))
    import build_android
    cfg['register_sync_hot']=hot
    cfg['compiler_sha256']=sha(build_android.CLANG)
    if cfg['density_disp']!='0':raise ValueError('Shared DISP needs the documented guard/observer proof; use its default OFF')
    fingerprint=hashlib.sha256(json.dumps(dict(files=rows,config=cfg),sort_keys=True).encode()).hexdigest()
    return fingerprint,rows,cfg

def generation():
    fingerprint,rows,cfg=inputs();directory=STORE/'generations'/fingerprint[:24]
    # Generated C is the authority. Editing a lifter without re-lifting does
    # not change any shared body. Likewise this cache driver's implementation
    # is not an emitted-C input when its requested generation options agree.
    # Reuse only a COMPLETE two-ABI cohort with identical actual code inputs;
    # keep its original fingerprint/API signature and immutable provenance.
    unexecuted={'tools/liftlib.py','tools/lift_sims2.py','tools/share_lifted_build.py'}
    actual={r['path']:r['sha256'] for r in rows if r['path'] not in unexecuted}
    expected=dict(editions=['B','CS','PS','LS'],all_entries=True,min_editions=2,limit=0,
        sample=False,dispatch_only=False,layout='unique',state='import',address_bases=True,
        shared_only=True,call_policy='slots',include_hot=False,inherit_census=None,library_name=LIBRARY)
    compatible=all(all(getattr(args_for(directory,abi,1),key)==value for key,value in expected.items())
                   for abi in ('arm32','arm64'))
    # A host-only link integration can land after source proof but before native
    # compilation. Reuse that exact complete two-ABI emission, with every other
    # actual input identical and a narrowly checked AST projection of the builder.
    if compatible:
        for source in sorted((STORE/'generations').glob('*/production-inputs.json'),key=lambda p:p.stat().st_mtime,reverse=True):
            candidate=source.parent;previous=json.loads(source.read_bytes())
            if previous['config']!=cfg:continue
            proof=candidate/'proof-ready.json'
            emitted=[candidate/'emit'/('unique-import-production32' if abi=='arm32' else 'unique-import-production64') for abi in ('arm32','arm64')]
            if not proof.is_file() or not all((p/'emission.json').is_file() and (p/'proof.json').is_file() for p in emitted):continue
            prior={r['path']:r['sha256'] for r in previous['files'] if r['path'] not in unexecuted}
            changed={name for name in set(prior)|set(actual) if prior.get(name)!=actual.get(name)}
            if changed-{'tools/build_android.py'}:continue
            frozen=candidate/'snapshot/tools/build_android.py'
            if 'tools/build_android.py' in changed and (not frozen.is_file() or sha(frozen)!=prior['tools/build_android.py'] or
                not same_shared_builder(frozen.read_bytes(),(ROOT/'tools/build_android.py').read_bytes())):continue
            if sha(candidate/'plan.json')!=json.loads(proof.read_bytes())['plan_sha256']:raise ValueError('Cached sharing proof plan changed')
            import share_lifted as s
            s.dump(candidate/'host-link-input-alias.json',dict(artifact_fingerprint=previous['fingerprint'],observed_fingerprint=fingerprint,
                changed=sorted(changed),observed_files=rows,reason='Both ABI emissions complete. All generated C, catalogs, overrides, guest transforms, runtime headers and compiler inputs identical; only precisely normalized host ownership/link glue differs.'))
            return candidate,previous['fingerprint'],previous['files'],cfg
    if compatible:
        for ready in sorted((STORE/'generations').glob('*/ready-arm64.json'),key=lambda p:p.stat().st_mtime,reverse=True):
            candidate=ready.parent
            other=candidate/'ready-arm32.json';source=candidate/'production-inputs.json'
            if not other.is_file() or not source.is_file():continue
            previous=json.loads(source.read_bytes())
            if previous['config']!=cfg:continue
            prior={r['path']:r['sha256'] for r in previous['files'] if r['path'] not in unexecuted}
            if prior!=actual:continue
            records=[json.loads(path.read_bytes()) for path in (ready,other)]
            if any(record['fingerprint']!=previous['fingerprint'] for record in records):continue
            if not all(Path(name).is_file() and sha(name)==digest
                for record in records for name,digest in record['artifacts'].items()):continue
            if previous['fingerprint']!=fingerprint:
                import share_lifted as s
                s.dump(candidate/'unexecuted-input-alias.json',dict(
                    artifact_fingerprint=previous['fingerprint'],observed_fingerprint=fingerprint,
                    ignored_sources=sorted(unexecuted),observed_files=rows,
                    reason='All generated C, catalogs, headers, emitter/decoder/runtime inputs and generation options are identical. Both complete ABI artifact sets verified. No lifting executes in this build.'))
            return candidate,previous['fingerprint'],previous['files'],cfg
    return directory,fingerprint,rows,cfg

def census_key(snapshot):
    """Scanner inputs; native builders hash unrelated UI/control headers themselves."""
    import ast
    manifest=json.loads((snapshot/'manifest.json').read_bytes())
    native={'petstories_audio.h','lifestories_audio.h','stories_features.h','stories_kernels.h'}
    rows=[]
    for original in manifest['files']:
        path=original['path']
        if path.startswith('android/host/') and Path(path).name not in native:continue
        row=dict(original)
        if path in ('tools/share_lifted.py','tools/build_android.py'):
            tree=ast.parse((snapshot/path).read_text(encoding='utf-8'))
            definitions={node.name:node for node in tree.body if isinstance(node,(ast.FunctionDef,ast.ClassDef))}
            if path.endswith('/share_lifted.py'):
                names={'sha','tokens','restore_tokens','definitions','Image','canonical','audit','kernel_section','kernel_targets','scan_native','native_targets','scan_init','scan_file','census'}
            else:names={'Image','override_source','direct_jump_tables'}
            # Retain import-time constants/branches (including native override
            # tables), and every statically reachable scanner helper. main's
            # source/link orchestration cannot change census classifications.
            nodes=[node for node in tree.body if not isinstance(node,(ast.FunctionDef,ast.ClassDef)) and not
                (isinstance(node,ast.If) and '__name__' in ast.unparse(node.test))]
            pending=list(names)+[node.id for item in nodes for node in ast.walk(item) if isinstance(node,ast.Name)]
            reachable=set()
            while pending:
                name=pending.pop()
                if name in reachable or name not in definitions:continue
                reachable.add(name);pending.extend(node.id for node in ast.walk(definitions[name]) if isinstance(node,ast.Name))
            nodes.extend(definitions[name] for name in sorted(reachable))
            data=ast.dump(ast.Module(body=nodes,type_ignores=[]),include_attributes=False).encode()
            row['sha256']=hashlib.sha256(data).hexdigest();row['bytes']=len(data)
        rows.append(row)
    return hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest()

def reuse_census(directory):
    """Reuse a complete immutable census, then re-prove every member normally."""
    import share_lifted as s
    key=census_key(directory/'snapshot')
    for candidate in sorted((STORE/'generations').glob('*'),reverse=True):
        if candidate==directory:continue
        summary=candidate/'census.json';database=candidate/'classes.sqlite';manifest=candidate/'snapshot/manifest.json'
        if not summary.is_file() or not database.is_file() or not manifest.is_file():continue
        if set(json.loads(summary.read_bytes()))!={'B','CS','PS','LS'} or census_key(candidate/'snapshot')!=key:continue
        # A completed plan (including a generation-drift refusal afterwards) is
        # sufficient evidence that the census writer closed this owned database.
        # All C reconstruction is repeated against the NEW frozen sources.
        prior=candidate/'census-ready.json'
        if not prior.is_file() and not (candidate/'plan.json').is_file():continue
        digest=sha(database)
        if prior.is_file() and json.loads(prior.read_bytes()).get('database_sha256')!=digest:
            raise ValueError('Cached census was modified: '+str(database))
        target=directory/'classes.sqlite'
        if target.exists():raise ValueError('Refuse to replace an unfinished census')
        os.link(database,target)
        s.dump(directory/'census.json',json.loads(summary.read_bytes()))
        s.dump(directory/'census-ready.json',dict(key=key,database_sha256=digest,inherited_from=str(candidate)))
        print('Reused complete census',candidate.name,'; every member will be re-proved',flush=True)
        return True
    return False

def args_for(directory,abi,jobs):
    from types import SimpleNamespace
    return SimpleNamespace(output=directory,editions=['B','CS','PS','LS'],jobs=min(jobs,8),all_entries=True,
        min_editions=2,limit=0,sample=False,dispatch_only=False,layout='unique',abi=abi,state='import',
        cohort='production32' if abi=='arm32' else 'production64',address_bases=True,shared_only=True,
        call_policy='slots',include_hot=False,inherit_census=None,library_name=LIBRARY,stories_hot='auto')

def ensure(abi,jobs=4):
    import share_lifted as s
    directory,fingerprint,rows,cfg=generation();ready=directory/('ready-'+abi+'.json')
    if ready.is_file():
        record=json.loads(ready.read_bytes())
        if record['fingerprint']==fingerprint and all(Path(name).is_file() and sha(name)==digest for name,digest in record['artifacts'].items()):return record
    arguments=prove(abi,jobs)
    owner=ROOT/'build/gen114/build.lock/owner'
    if not owner.is_file():raise ValueError('Compile sharing through bash build/gen114/build.sh -p 7')
    s.build(arguments)
    folder=directory/'emit'/s.variant_name(arguments)
    proof_stamp=directory/'proof-ready.json'
    native=directory/'native'/abi/s.variant_name(arguments)
    library=native/LIBRARY;emission=json.loads((folder/'emission.json').read_bytes())
    record=dict(format=1,fingerprint=fingerprint,generation=str(directory),abi=abi,config=cfg,
        folder=str(folder),native=str(native),library=str(library),proof_members=emission['proof_all_plan_members'],
        emitted_members=emission['proof_emitted_members'],classes=emission['classes'],
        artifacts={str(path):sha(path) for path in [library,folder/'emission.json',folder/'proof.json',proof_stamp,native/'imports.json']})
    if generation()[1]!=fingerprint:raise ValueError('Sharing inputs changed during compilation; no ready stamp published')
    s.dump(ready,record);return record

def prove(abi,jobs=4):
    """CPU/file-only work, allowed while the one native-build ticket waits."""
    import share_lifted as s
    directory,fingerprint,rows,cfg=generation()
    with generation_lock(directory):return _prove_locked(abi,jobs,directory,fingerprint,rows,cfg)

def _prove_locked(abi,jobs,directory,fingerprint,rows,cfg):
    import share_lifted as s
    directory.mkdir(parents=True,exist_ok=True);s.dump(directory/'production-config.json',dict(cfg,input_fingerprint=fingerprint))
    s.dump(directory/'production-inputs.json',dict(fingerprint=fingerprint,files=rows,config=cfg))
    arguments=args_for(directory,abi,jobs)
    proof_stamp=directory/'proof-ready.json'
    if not proof_stamp.is_file():
        s.freeze(arguments)
        if not (directory/'census-ready.json').is_file():
            if not reuse_census(directory):
                s.census(arguments)
                s.dump(directory/'census-ready.json',dict(key=census_key(directory/'snapshot'),database_sha256=sha(directory/'classes.sqlite')))
        elif json.loads((directory/'census-ready.json').read_bytes())['database_sha256']!=sha(directory/'classes.sqlite'):
            raise ValueError('Cached census was modified')
        s.plan(arguments)
        current=generation()
        if current[1]!=fingerprint:
            prior={row['path']:row['sha256'] for row in rows};now={row['path']:row['sha256'] for row in current[2]}
            changed=sorted(name for name in set(prior)|set(now) if prior.get(name)!=now.get(name))
            s.dump(directory/'proof-drift.json',dict(changed=changed,next_generation=str(current[0])))
            raise ValueError('Sharing inputs changed during proof: '+repr(changed))
        s.dump(proof_stamp,dict(fingerprint=fingerprint,plan_sha256=sha(directory/'plan.json'),inputs=rows))
    elif json.loads(proof_stamp.read_bytes())['plan_sha256']!=sha(directory/'plan.json'):
        raise ValueError('Sharing proof/plan was modified')
    folder=directory/'emit'/s.variant_name(arguments)
    if not (folder/'emission.json').is_file():s.emit(arguments)
    return arguments

def module_ready(build,args,edition):
    if not enabled():return None
    args.jobs=min(getattr(args,'jobs',4),8)
    if any(getattr(args,name,False) for name in ('lto','pgo_generate','global_regs','trace','release','volatile_memory','host_only')):
        raise ValueError('Lifted sharing requires the proved normal, local-register, non-LTO/non-trace pipeline')
    record=ensure(args.abi,min(getattr(args,'jobs',4),8));_ACTIVE[args.abi]=record
    if edition in ('PS','LS') and getattr(args,'module_object',None):validate_module(args.abi,edition,args.module_object)
    return record

def selection(abi,edition):
    from share_lifted_link import array_items
    record=_ACTIVE.get(abi) or ensure(abi)
    key=(record['fingerprint'],abi,edition)
    if key not in _SELECTION:
        _SELECTION[key]={f"sub_{m['va']:08X}":cls['index'] for cls in array_items(Path(record['folder'])/'emission.json','mapping') for m in cls['members'] if m['ed']==edition}
    return _SELECTION[key]

def compile_flags(abi):
    if not enabled():return []
    record=_ACTIVE.get(abi) or ensure(abi)
    return ['-I'+record['folder'],'-DSHS_COHORT_'+record['fingerprint'][:24]]

def filter_source(abi,edition,data):
    if not enabled():return data
    import register_sync
    register_sync.assert_unshared(register_sync.hot_names(edition, ROOT) or (), selection(abi,edition))
    from share_lifted_link import fold_source
    return fold_source(data,selection(abi,edition))[0]

def stage_source(abi,edition,path,out):
    if not enabled():return path,[]
    import share_lifted as s
    path=Path(path);data=filter_source(abi,edition,path.read_bytes())
    target=Path(out)/'shared-lifted/sources'/path.parent.name/path.name
    s.write(target,data)
    return target,[*compile_flags(abi),'-I'+str(path.parent)]

def module_written(abi,edition,path):
    if not enabled():return
    record=_ACTIVE[abi]
    if generation()[1]!=record['fingerprint']:raise ValueError('Sharing inputs changed during module compilation; module is not certified')
    path=Path(path)
    path.with_name(path.name+'.sharing-input.json').write_text(json.dumps(dict(format=1,fingerprint=record['fingerprint'],abi=abi,edition=edition,sha256=sha(path))),encoding='utf-8')

def validate_module(abi,edition,path):
    if not enabled():return
    path=Path(path);stamp=path.with_name(path.name+'.sharing-input.json')
    if not stamp.is_file():raise ValueError('Rebuild the lifted module with sharing enabled: '+str(path))
    row=json.loads(stamp.read_bytes());record=_ACTIVE[abi]
    if row.get('fingerprint')!=record['fingerprint'] or row.get('sha256')!=sha(path) or row.get('abi')!=abi or row.get('edition')!=edition:
        raise ValueError('Lifted module belongs to a different or changed sharing generation: '+str(path))

def prepare_link(build,abi,edition,objects,out,jobs=4):
    if not enabled():return list(objects),[],None
    import share_lifted as s
    import share_lifted_link as link
    previous=_ACTIVE.get(abi)
    record=ensure(abi,jobs);folder=Path(record['folder']);native=Path(record['native']);generation_id=record['fingerprint']
    if previous and previous['fingerprint']!=generation_id:raise ValueError('Sharing inputs changed during edition compilation; refuse a mixed-generation link')
    _ACTIVE[abi]=record
    chosen=selection(abi,edition)
    import register_sync
    register_sync.assert_unshared(register_sync.hot_names(edition, ROOT) or (), chosen)
    stage=Path(out)/'shared-lifted';stage.mkdir(parents=True,exist_ok=True)
    result=[];needed=set();dispatch=None
    # The binding adapter also references g_m. Its hidden undefined declaration
    # would otherwise downgrade the protected definition during the final link.
    # Normalize it through the same metadata-only state visibility pass.
    for obj in map(Path,[*objects,native/f'edition_{edition}.o']):
        transformed,refs,rows=link.cut_object(obj,set(chosen),stage/'objects',generation_id)
        if rows is not None:
            if dispatch is not None:raise ValueError('Two guest dispatch definitions in one edition root')
            dispatch=rows
        result.append(transformed);needed.update(refs)
    if dispatch is None:raise ValueError('Sharing requires one real edition dispatch object')
    if abi=='arm32' and record['config']['arm32_mode']=='identity' and edition=='B':
        old=any(0xA0000000<=va<0xA120F000 for va,_ in dispatch)
        low=any(0x04000000<=va<0x0520F000 for va,_ in dispatch)
        if old or not low:raise ValueError('Identity B sharing requires the documented RECOMP_EP9_REBASE=1 builder/runtime; old window root rejected')
    elif abi=='arm32' and edition=='B' and any(0x04000000<=va<0x0520F000 for va,_ in dispatch):
        raise ValueError('Window fallback cannot bind a rebased B root; select the identity cohort')
    code,count=link.dispatch_source(dispatch,chosen)
    source=stage/'dispatch.c';s.write(source,code)
    arguments=args_for(Path(record['generation']),abi,jobs);_,flags=s.native_flags(arguments,False)
    flags=[*flags,'-I'+str(folder)]
    result.append(link.compile_source(build,source,stage/'dispatch.o',flags))
    # Internal native callers retain hidden tail entries. Dispatch itself points
    # straight to shs_api.bodies and never enters these compatibility functions.
    for offset in range(0,len(needed),400):
        names=sorted(needed)[offset:offset+400];source=stage/f'entries-{offset//400:04d}.c'
        s.write(source,'#include "shs_api.h"\n'+'\n'.join(f'void {name}(void){{shs_api.bodies[{chosen[name]}]();}}' for name in names)+'\n')
        result.append(link.compile_source(build,source,source.with_suffix('.o'),flags))
    record=dict(record,edition=edition,dispatch_members=count,compatibility_entries=len(needed))
    s.dump(stage/'link-preparation.json',record)
    return result,[str(record['library']),'-Wl,-rpath,${ORIGIN}'],record

def linked(root,record):
    if record is None:return
    import native_graph
    path=Path(root);file=path.with_name(path.name+'.dependencies.json')
    prior=json.loads(file.read_bytes()) if file.is_file() else {}
    modules=prior.get('modules',[]) if prior.get('root_sha256')==sha(path) else []
    library=Path(record['library']);modules=[row for row in modules if row.get('name')!=LIBRARY]
    modules.append(dict(name=LIBRARY,path=str(library),sha256=sha(library),contract='lifted-v2:'+record['fingerprint']))
    info=native_graph.elf_info(path,record['abi'])
    if LIBRARY not in info['needed']:raise ValueError('Shared root lost its common DT_NEEDED')
    if record.get('edition')=='B' and record['abi']=='arm32' and record['config']['arm32_mode']=='identity':
        runtime=path.parent/'private-runtime';source=runtime/'android/unpack/unpack.c'
        certificate=path.parent/'rebase-build.json'
        if not certificate.is_file() or not json.loads(certificate.read_bytes()).get('enabled'):
            raise ValueError('Identity B root has no provenance-gated rebase runtime receipt')
        inputs=[source,*[runtime/'android/runtime'/name for name in ('arm32_image.h','arm32_image_window.h')]]
        if any(not item.is_file() for item in inputs):raise ValueError('Rebased B early-loader inputs are missing')
        record=dict(record,unpacker=dict(source=str(source),files={str(item):sha(item) for item in inputs},
            original_source_sha256=sha(ROOT/'android/unpack/unpack.c')))
    file.write_text(json.dumps(dict(format=1,root=path.name,root_sha256=sha(path),modules=modules),indent=2)+'\n',encoding='utf-8')
    graph=native_graph.discover({EDITION[record['edition']]:path},record['abi'],required=True)
    native_graph.audit_symbols([row['path'] for row in graph['modules'].values()],record['abi'],__import__('build_android').NDK)
    path.with_name(path.name+'.sharing.json').write_text(json.dumps(dict(record,root_sha256=sha(path)),indent=2)+'\n',encoding='utf-8')

def validate_packaging(abis,roots):
    if not enabled():return
    if set(abis)!={'arm32','arm64'}:raise ValueError('Lifted sharing deliverables require both ABIs')
    if set(roots)!=set(abis) or any(not paths for paths in roots.values()):raise ValueError('Provide sharing roots for both ABIs')
    import native_graph
    _PACK_ROOTS.clear();edition_sets={}
    fingerprint=generation()[1]
    for abi,paths in roots.items():
        edition_sets[abi]=set()
        for root in paths:
            file=Path(root).with_name(Path(root).name+'.sharing.json')
            if not file.is_file():raise ValueError('Rebuild every native root with RECOMP_SHARE_LIFTED=1: '+str(root))
            record=json.loads(file.read_bytes())
            if record['fingerprint']!=fingerprint:raise ValueError('Sharing source/density/rebase inputs changed; rebuild both ABIs')
            if record.get('root_sha256')!=sha(root):raise ValueError('Sharing root changed after its verified link: '+str(root))
            if record.get('abi')!=abi:raise ValueError('Sharing receipt ABI mismatch: '+str(root))
            if LIBRARY not in native_graph.elf_info(root,abi)['needed']:raise ValueError('Root has no actual shared lifted DT_NEEDED: '+str(root))
            modules=native_graph.dependencies(root)
            common=next((row for row in modules if row.get('name')==LIBRARY),None)
            if not common or common.get('contract')!='lifted-v2:'+fingerprint:
                raise ValueError('Root has no matching lifted dependency contract: '+str(root))
            library=Path(record['library'])
            if Path(common['path']).resolve()!=library.resolve() or record['artifacts'].get(str(library))!=sha(library):
                raise ValueError('Root/common library bytes do not match the proved sharing cohort')
            edition_sets[abi].add(record.get('edition'))
            if record.get('edition')=='B':_PACK_ROOTS[abi]=Path(root)
    if edition_sets['arm32']!=edition_sets['arm64']:raise ValueError('Selected sharing edition sets differ between ABIs')

def unpacker_source(abi,original):
    """Use the exact low-address header pair that belongs to the B root."""
    if not enabled() or abi!='arm32' or os.environ.get('RECOMP_SHARE_ARM32_MODE','identity')!='identity':return original,[]
    if os.environ.get('RECOMP_SHARE_MANIFEST'):return original,[]  # Historical window-only input adapter.
    root=_PACK_ROOTS.get(abi)
    if root is None:raise ValueError('Validate both-ABI sharing roots before building the identity unpacker')
    record=json.loads(root.with_name(root.name+'.sharing.json').read_bytes());loader=record.get('unpacker')
    if not loader or loader['original_source_sha256']!=sha(original):raise ValueError('Rebuild rebased B after an early-loader source change')
    if any(not Path(name).is_file() or sha(name)!=digest for name,digest in loader['files'].items()):
        raise ValueError('The rebased B early-loader source/header cohort changed')
    return Path(loader['source']),['-DRECOMP_EP9_REBASE=1']

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--prepare',action='store_true');parser.add_argument('--prove-only',action='store_true');parser.add_argument('--abi',choices=('arm32','arm64','both'),default='both');parser.add_argument('--jobs',type=int,default=6)
    args=parser.parse_args()
    if not 1<=args.jobs<=8:parser.error('Use at most eight compile jobs')
    os.environ['RECOMP_SHARE_LIFTED']='1'
    for abi in (('arm64','arm32') if args.abi=='both' else (args.abi,)):
        if args.prove_only:prove(abi,args.jobs);print('Proof/emission complete',abi,flush=True)
        else:print(json.dumps(ensure(abi,args.jobs)),flush=True)

if __name__=='__main__':main()
