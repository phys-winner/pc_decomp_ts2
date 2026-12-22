"""Current sharing builder adapter to the provenance-gated private B rebase.

The neighbouring experiment deliberately executes a frozen builder. This
adapter proves all current B post-transform TUs equal that certified pipeline,
then uses its unchanged install()/native gates with the current builder hooks.
It never changes the neighbouring proof inputs or generated files.
"""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import hashlib
import json
import os
import subprocess
import sys
import types

ROOT=Path(__file__).resolve().parents[1]
TRACK=Path(os.environ.get('RECOMP_REBASE_TRACK',str(ROOT/'build/gen114/rebase'))).resolve()
OUT=ROOT/'build/gen114/size/production/rebase-adapter'
sys.path.insert(0,str(TRACK))
_BUILDS=None

def sha(path):
    with Path(path).open('rb') as handle:return hashlib.file_digest(handle,'sha256').hexdigest()


def verify_track():
    if TRACK==ROOT/'build/gen114/rebase':return
    if not TRACK.is_relative_to(ROOT/'build/gen114/size/production'):
        raise ValueError('Private rebase certificates must stay in the sharing output directory')
    manifest=json.loads((TRACK/'adapter-relocation.json').read_bytes())
    if manifest.get('format')!=1 or Path(manifest['root'])!=ROOT:
        raise ValueError('Private rebase tool relocation is not certified')
    for row in manifest['files']:
        source=ROOT/'build/gen114/rebase'/row['name'];target=TRACK/row['name']
        if sha(source)!=row['source_sha256'] or sha(target)!=row['relocated_sha256']:
            raise ValueError('Private rebase tool inputs changed: '+row['name'])

def initialize(snapshot,destination):
    global _BUILDS
    _BUILDS=[]
    for mode,directory in [('current',ROOT),('certified',Path(snapshot))]:
        density=types.ModuleType('density');density.__file__=str(ROOT/'tools/density.py')
        exec(compile((directory/'tools/density.py').read_bytes(),density.__file__,'exec'),density.__dict__)
        sys.modules['density']=density
        build=types.ModuleType('sharing_oracle_'+mode);build.__file__=str(ROOT/'tools/build_android.py')
        sys.modules[build.__name__]=build
        exec(compile((directory/'tools/build_android.py').read_bytes(),build.__file__,'exec'),build.__dict__)
        build.OUT=Path(destination)/mode/str(os.getpid());build.OUT.mkdir(parents=True,exist_ok=True)
        build.HOT_FUNCTIONS=build.load_hot_functions(ROOT/'build/pgo/hot-functions.txt')
        _BUILDS.append((build,density))

def compare(name):
    source=ROOT/'generated/sims2-x86'/name;results=[]
    for build,density in _BUILDS:
        sys.modules['density']=density
        transformed,flags=build.override_source(source,local_xmm=True)
        results.append((transformed.read_bytes(),flags))
    if results[0]!=results[1]:raise ValueError('Current rebase source passes differ from the certified frozen builder: '+name)
    return dict(file=name,source_sha256=sha(source),transformed_sha256=hashlib.sha256(results[0][0]).hexdigest(),identical=True)

def oracle(jobs=2):
    import frozen_passes
    snapshot=frozen_passes.current();report=json.loads((ROOT/'generated/sims2-x86/report.json').read_bytes())
    names=[name for name in report['sources'] if name.endswith('.c')]
    files=[ROOT/'tools/build_android.py',ROOT/'tools/density.py',Path(__file__),TRACK/'pass-snapshot.json',
        ROOT/'build/pgo/hot-functions.txt',*(ROOT/'generated/sims2-x86'/name for name in names)]
    files += [ROOT/'tools'/name for name in ('castaway_drag_sites.py','ts2_extender_patches.py')]
    inputs={str(path.relative_to(ROOT)):sha(path) for path in files}
    identity=hashlib.sha256(json.dumps(inputs,sort_keys=True).encode()).hexdigest()
    directory=OUT/identity[:24];receipt=directory/'source-pass-oracle.json'
    if receipt.is_file():
        record=json.loads(receipt.read_bytes())
        if record.get('passed') and record.get('inputs')==inputs:return record
    directory.mkdir(parents=True,exist_ok=True)
    rows=[]
    with ProcessPoolExecutor(max_workers=min(jobs,8),initializer=initialize,initargs=(snapshot['directory'],str(directory))) as pool:
        for i,row in enumerate(pool.map(compare,names)):
            rows.append(row)
            if i%50==0:print('Current/certified B build-copy equality',i+1,'/',len(names),flush=True)
    if inputs!={str(path.relative_to(ROOT)):sha(path) for path in files}:raise ValueError('B source-pass inputs changed during adapter oracle')
    record=dict(passed=True,translation_units=len(rows),inputs=inputs,frozen_snapshot=snapshot['identity'],rows=rows)
    receipt.write_text(json.dumps(record,indent=2)+'\n',encoding='utf-8')
    print('PASS current/certified B source passes',len(rows),'TUs',flush=True)
    return record

def loader_receipt(root):
    root=Path(root);runtime=root.parent/'private-runtime'
    source=runtime/'android/unpack/unpack.c'
    files=[source,*[runtime/'android/runtime'/name for name in ('arm32_image.h','arm32_image_window.h')]]
    if not root.is_file() or any(not item.is_file() for item in files):raise ValueError('Rebased root/early-loader outputs are missing')
    record=dict(format=1,root_sha256=sha(root),source=str(source),files={str(item):sha(item) for item in files},
        original_source_sha256=sha(ROOT/'android/unpack/unpack.c'))
    root.with_name(root.name+'.rebase-loader.json').write_text(json.dumps(record,indent=2)+'\n')

def unpacker_source(root,original):
    """The same early loader for an unshared, otherwise matched speed control."""
    if root is None:raise ValueError('A rebased control unpacker requires its explicit B root')
    root=Path(root);receipt=root.with_name(root.name+'.rebase-loader.json')
    if not receipt.is_file():raise ValueError('Rebuild the rebased control with tools/share_lifted_rebase.py')
    record=json.loads(receipt.read_bytes())
    if record.get('format')==2:
        import ep9_rebase
        return ep9_rebase.unpacker_source(root,original)
    if record.get('format')!=1 or record['root_sha256']!=sha(root) or record['original_source_sha256']!=sha(original):
        raise ValueError('Rebased control/loader cohort changed')
    if any(not Path(path).is_file() or sha(path)!=digest for path,digest in record['files'].items()):
        raise ValueError('Rebased control early-loader headers changed')
    return Path(record['source']),['-DRECOMP_EP9_REBASE=1']

def main():
    os.environ.update(RECOMP_DENSITY='1',RECOMP_DENSITY_DISP='0',RECOMP_DENSITY_COLD_ADDR='0')
    verify_track()
    if sys.argv[1:]==['--prove-only']:
        oracle(2);return
    if os.environ.get('RECOMP_EP9_REBASE')!='1':
        raise SystemExit('This adapter requires RECOMP_EP9_REBASE=1; RECOMP_SHARE_LIFTED selects shared/control')
    if '--no-castaway' not in sys.argv or '--abi' not in sys.argv or sys.argv[sys.argv.index('--abi')+1]!='arm32':
        raise SystemExit('The sharing rebase adapter requires a split Legacy-only ARM32 root')
    if not (ROOT/'build/gen114/build.lock/owner').is_file():raise SystemExit('Run native work through gen114/build.sh -p 7')
    oracle(2)
    import build_android as build
    if TRACK!=ROOT/'build/gen114/rebase':
        # Select private receipts; the maintained implementation and all its
        # provenance/native checks are identical to the canonical builder.
        import ep9_rebase
        import ep9_rebase_transform
        ep9_rebase.TRACK=TRACK;ep9_rebase_transform.OUT=TRACK
    # The canonical builder now installs and records the maintained rebase.
    build.main()

if __name__=='__main__':main()
