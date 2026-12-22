"""Default-off production EP9 guest rebase; ARM32 only, certified inputs only.

Existing runtime/generated source files and compiler flags are untouched when
disabled. Enabled builds stage their runtime and literals under their own OUT.
No density/sharing switch is set here. The old guest names remain useful to IDA;
runtime keys/pointers move to 04000000 and known diagnostic PCs map back.
"""
from functools import lru_cache
import ast
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
TRACK=Path(os.environ.get('RECOMP_REBASE_TRACK',str(ROOT/'build/gen114/rebase'))).resolve()
if not TRACK.is_relative_to(ROOT/'build'):
    raise ValueError('RECOMP_REBASE_TRACK must be inside build/')
PRODUCTION_FILES=('tools/ep9_rebase.py','tools/ep9_rebase_lex.py','tools/ep9_rebase_cohort.py',
    'tools/ep9_rebase_transform.py','tools/ep9_rebase_runtime.py',
    'android/runtime/ep9_rebase/addresses.h','android/runtime/ep9_rebase/image.h',
    'android/runtime/ep9_rebase/relocate.h')


def sha(path):
    with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def enabled(abi):
    return abi=='arm32' and os.environ.get('RECOMP_EP9_REBASE','0')=='1'


def production_inputs():return {name:sha(ROOT/name) for name in PRODUCTION_FILES}


def read(name):return json.loads((TRACK/name).read_bytes())


def require(condition,message):
    if not condition:raise ValueError('EP9 rebase certificate: '+message)


@lru_cache(maxsize=1)
def verify_certificate():
    certificate=read('code-proof.json')
    require(certificate.get('passed'),'joined proof did not pass')
    require(certificate.get('production_inputs')==production_inputs(),
            'maintained helper/policy inputs changed; regenerate the proof')
    for group in ('evidence_sha256','proof_tools_sha256'):
        for name,digest in certificate[group].items():
            require(sha(TRACK/name)==digest,'stale proof evidence '+name)
    import ep9_rebase_cohort
    require(certificate.get('cohort_inputs')==ep9_rebase_cohort.inputs(),
            'generated/config/lifter or baseline-entry cohort changed')
    audit=read('audit-summary.json')
    require(audit['code_provenance_complete'],'address provenance is incomplete')
    require(sha(ROOT/'config/Sims2EP9.functions.json')==certificate['catalog_sha256'],'catalog changed')
    require(sha(ROOT/'original/Sims2EP9.exe')==sha(ROOT/'generated/input/Sims2EP9.exe')==certificate['image_sha256'],
            'pinned image changed')
    for row in audit['files']:
        require(sha(ROOT/'generated/sims2-x86'/row['file'])==row['sha256'],'generated source changed: '+row['file'])
    for name in ('unexplained.json','ambiguous-origins.json','mixed-role-operands.json'):
        require(not read(name),'unresolved address roles: '+name)
    return certificate


def verify_native():
    """Verify native generator inputs, binaries and exact compile/run binding."""
    functions={'loader':('check_loader.py',{'loader_copy','compile_fixtures'}),
        'batch':('native_batch.py',{'select','compile_probe'}),
        'startup':('check_startup.py',{'compile_fixture'}),
        'runtime-compile':('check_runtime_compile.py',{'main'})}
    for kind,(script,names) in functions.items():
        compiled=read(kind+'/result.json' if kind=='runtime-compile' else kind+'/compile.json')
        for path,digest in compiled['inputs'].items():
            if path.startswith('native-generator:'):
                tree=ast.parse((TRACK/script).read_text(encoding='utf-8'))
                nodes=[n for n in tree.body if
                    (isinstance(n,ast.FunctionDef) and n.name in names) or
                    (isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id in
                        ('PREFIX','SUFFIX','RUNTIME') for t in n.targets))]
                actual=hashlib.sha256('\n'.join(ast.dump(n,include_attributes=False) for n in nodes).encode()).hexdigest()
            else:actual=sha(ROOT/path)
            require(actual==digest,'stale '+kind+' native input: '+path)
        if kind=='runtime-compile':
            require(compiled.get('success'),'host compilation did not pass')
            continue
        result=read(kind+'/result.json')
        require(result.get('passed') and result.get('compile_sha256')==sha(TRACK/kind/'compile.json'),
                kind+' execution does not match the compiled fixture')
        if kind=='startup':
            require(sha(TRACK/kind/'fixture.c')==compiled['source_sha256'] and
                    sha(TRACK/kind/'fixture.so')==compiled['binary_sha256'],'startup fixture changed')
        else:
            for row in compiled['rows']:
                for suffix,key in (('.c','source_sha256'),('.so','binary_sha256')):
                    require(sha(TRACK/kind/(row['mode']+suffix))==row[key],kind+' retained fixture changed')


def install(build,args):
    if not enabled(args.abi) or getattr(args,'castaway_only',False):return False
    if getattr(build,'_EP9_REBASE_INSTALLED',False):return True
    require(not any(getattr(args,name,False) for name in ('release','global_regs','lto','host_only','module')),
            'use the proved normal local-register EP9 root pipeline')
    from ep9_rebase_transform import proof,transform_build_copy,transform_dispatch
    import ep9_rebase_runtime as runtime_helper
    import common_functions
    certificate=verify_certificate();verify_native();proof()
    require(not set(read('dead-code-proof.json')['noreturn'])&set(build.NATIVE_OVERRIDES),
            'a proved nonreturning function gained a native override')
    target=build.OUT.resolve()
    require(target.is_relative_to(ROOT/'build') and target!=ROOT/'build','output must be inside build/')
    runtime=target/'private-runtime';freeze=runtime_helper.stage(runtime,True)
    native=read('runtime-compile/result.json')
    root_sources={p.relative_to(ROOT).as_posix() for p in build.host_sources()}
    for row in freeze['rows']:
        if ((row['changed'] and row['file'] in root_sources) or
            Path(row['file']).suffix in ('.h','.inc') or row['file'] in native['inputs']):
            require(native['inputs'].get(row['file'])==row['input_sha256'],
                    'staged input differs from native certificate: '+row['file'])
    for row in native['rows']:
        require(sha(runtime/row['source'])==row['source_sha256'],'host validation changed: '+row['source'])
    fingerprint=hashlib.sha256(json.dumps(dict(freeze=freeze,helpers=production_inputs(),
        certificate=sha(TRACK/'code-proof.json')),sort_keys=True).encode()).hexdigest()
    basic=['-DRECOMP_EP9_REBASE=1','-DREBASE_INPUT_'+fingerprint[:24],
        '-I'+str(runtime/'android/runtime'),'-I'+str(runtime/'android/host')]
    extra=basic+['-include',str(runtime/'android/runtime/recomp_types.h')]
    build.GENERATED_FLAGS=build.GENERATED_FLAGS+extra
    build.HOST_FLAGS=build.HOST_FLAGS+basic
    # Hostshare's storage policy is defined on canonical root sources. Delegate
    # its flag decision only after validating both sides of our certified copy.
    import shader_support
    original_root_flags=getattr(shader_support,'root_flags',None)
    frozen_rows={Path(row['file']):row for row in freeze['rows']}
    if original_root_flags is not None:
        def root_flags(module,source,enabled):
            source=Path(source)
            if (enabled and module is build and source.is_relative_to(runtime) and
                source.stem in getattr(shader_support,'STATE_ROOTS',())):
                relative=source.relative_to(runtime)
                require(relative.parent==Path('android/host'),'unexpected hostshare storage source')
                row=frozen_rows[relative];canonical=ROOT/relative
                require(sha(canonical)==row['input_sha256'],'canonical host input changed: '+str(relative))
                require(sha(source)==row['output_sha256'],'certified host copy changed: '+str(relative))
                source=canonical
            return original_root_flags(module,source,enabled)
        shader_support.root_flags=root_flags
    certified={r['file']:r['production_copy_sha256'] for r in read('build-copy-oracle.json')['rows']}
    original_override=build.override_source
    def override(source,*a,**kw):
        result,flags=original_override(source,*a,**kw)
        data=result.read_bytes()
        if source.parent.name=='sims2-x86':
            require(hashlib.sha256(data).hexdigest()==certified[source.name],
                    'post-transform source differs from proof: '+source.name)
            data=transform_build_copy(data,source.name,active=True)
        elif source.name=='recomp_dispatch.c':data=transform_dispatch(data,active=True)
        # Transform before external sharing removes proved definitions. This
        # preserves fixed-immediate roles even when sharing is independently ON.
        copied=target/'rebase-generated'/source.parent.name/source.name
        copied.parent.mkdir(parents=True,exist_ok=True);copied.write_bytes(data)
        return copied,[*flags,'-I'+str(source.parent)]
    build.override_source=override
    original_sources=build.host_sources
    build.host_sources=lambda:[runtime/p.relative_to(ROOT) if p.parent==ROOT/'android/host' else p
                               for p in original_sources()]
    original_enum=build.resource_enumeration_source
    def enumeration(*a,**kw):
        source=original_enum(*a,**kw)
        if source is not None:
            require(not [r for r in proof()[2] if r['owner']=='A09AC040'],
                    'review fixed operands in the renamed enumeration clone')
            data=transform_build_copy(source.read_bytes(),'sims2_A09A8000.c',active=True)
            source.write_bytes(data.replace(b'#include "recomp_types.h"',
                ('#include "'+(runtime/'android/runtime/recomp_types.h').as_posix()+'"').encode()))
        return source
    build.resource_enumeration_source=enumeration
    original_resolver=build.castaway_resolver_source
    def resolver(source):
        result=original_resolver(source)
        if source.name=='castaway_resolver.c':
            data=result.read_bytes().replace(b'#include "../runtime/recomp_types.h"',
                ('#include "'+(runtime/'android/runtime/recomp_types.h').as_posix()+'"').encode())
            data=data.replace(b'#include "host.h"',('#include "'+(runtime/'android/host/host.h').as_posix()+'"').encode())
            result.write_bytes(data)
        return result
    build.castaway_resolver_source=resolver
    original_compile=build.compile_one
    def compile_one(source,obj,flags,fp,cache):
        if source.suffix=='.c' and source.is_relative_to(ROOT/'android/render'):
            copied=runtime/source.relative_to(ROOT);copied.parent.mkdir(parents=True,exist_ok=True)
            copied.write_bytes(source.read_bytes());source=copied
            flags=['-I'+str(runtime/'android/runtime'),'-I'+str(runtime/'android/host')]+flags
            fp=hashlib.sha256(json.dumps([fp,sha(source),flags,fingerprint]).encode()).hexdigest()
        return original_compile(source,obj,flags,fp,cache)
    build.compile_one=compile_one
    # Local outlining currently parses numeric entry tokens. External N3a uses
    # its independently proved class/role model and remains independently ON.
    common_functions.disabled_reason=lambda **kw:'certified EP9 address wrappers; local outlining disabled'
    unpack=runtime/'android/unpack/unpack.c';unpack.parent.mkdir(parents=True,exist_ok=True)
    unpack_data=(ROOT/'android/unpack/unpack.c').read_bytes()
    old=b'arm32 image window hold failed: %d'
    require(unpack_data.count(old)==1,'early-loader failure-message anchor changed')
    unpack.write_bytes(unpack_data.replace(old,
        b'EP9 identity range 04000000..0520F000 unavailable; translated fallback disabled: %d',1))
    record=dict(format=2,enabled=True,abi='arm32',base='04000000',delta='64000000',
        inputs_sha256=fingerprint,certificate_sha256=sha(TRACK/'code-proof.json'),
        production_inputs=production_inputs(),unpack_source=str(unpack),apk_packaging_integrated=True)
    (target/'rebase-build.json').write_text(json.dumps(record,indent=2)+'\n',encoding='utf-8')
    build._EP9_REBASE_INSTALLED=True
    print('[rebase] certified EP9 identity 04000000+0120F000; input '+fingerprint[:24],flush=True)
    return True


def linked(root):
    """Bind early-loader source/header bytes to a successfully linked B root."""
    root=Path(root);runtime=root.parent/'private-runtime';source=runtime/'android/unpack/unpack.c'
    files=[source,*[runtime/'android/runtime'/n for n in ('arm32_image.h','arm32_image_window.h')]]
    record=dict(format=2,root_sha256=sha(root),source=str(source),files={str(p):sha(p) for p in files},
        original_source_sha256=sha(ROOT/'android/unpack/unpack.c'),flags=['-DRECOMP_EP9_REBASE=1'])
    root.with_name(root.name+'.rebase-loader.json').write_text(json.dumps(record,indent=2)+'\n',encoding='utf-8')


def unpacker_source(root,original):
    if root is None:raise ValueError('EP9 rebase unpacker requires the explicit rebuilt Legacy root')
    root=Path(root);record=json.loads(root.with_name(root.name+'.rebase-loader.json').read_bytes())
    require(record.get('format')==2 and record['root_sha256']==sha(root),'root/early-loader cohort changed')
    require(record['original_source_sha256']==sha(original),'early-loader source changed')
    require(all(sha(p)==digest for p,digest in record['files'].items()),'early-loader header cohort changed')
    return Path(record['source']),record['flags']


if __name__=='__main__':
    verify_certificate();verify_native();print('EP9 provenance and native certificate PASS')
