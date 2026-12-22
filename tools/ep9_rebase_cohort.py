"""Current guest-entry/lifter input binding for the EP9 address certificate."""
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
MODULES=('sims2-x86','ijl15-x86','castaway-x86',
         'petstories/petstories-x86','lifestories/lifestories-x86','lifestories/ijl15-x86')


def sha(path):
    with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def paths():
    files=set()
    for folder in MODULES:
        directory=ROOT/'generated'/folder
        report=directory/'report.json';data=json.loads(report.read_bytes())
        files.update((report,directory/'functions.json'))
        files.update(directory/name for name in data['sources'])
        files.update(directory.glob('*.h'))
        files.update(directory.glob('*.json'))
    for folder in ('input','petstories/input','lifestories/input'):
        files.update(p for p in (ROOT/'generated'/folder).glob('*') if p.suffix.lower() in ('.exe','.dll'))
    for folder in ('dispatch','petstories/dispatch','lifestories/dispatch'):
        files.update(p for p in (ROOT/'generated'/folder).glob('*') if p.suffix in ('.c','.h'))
    files.update(p for p in (ROOT/'generated/castaway-resolver').glob('*') if p.suffix in ('.inc','.h','.json'))
    for prefix in ('Sims2EP9','SimsCS','SimsPS','SimsLS','ijl15'):
        files.update((ROOT/'config').glob(prefix+'*.json'))
    files.update(ROOT/'config'/name for name in ('test8-dispatch-baseline.json','Castaway.json','PetStories.json','LifeStories.json'))
    files.update((ROOT/'tools').glob('lift*.py'))
    files.update(ROOT/'tools'/name for name in ('sse_ext.py','control_flow_targets.py','density.py',
        'build_android.py','ts2_extender_patches.py','castaway_drag_sites.py','prepare_dependencies.py'))
    files.update((ROOT/'reference/pcrecomp/tools').rglob('*.py'))
    files.update((ROOT/'patches').glob('*pcrecomp*'))
    files.update((ROOT/'android/runtime').glob('*.h'))
    files.update(ROOT/'android/host'/name for name in ('eh.c','pe.c','memory.c'))
    files.update((ROOT/'original').glob('Sims*.exe'))
    files.update((ROOT/'original').glob('ijl15.dll'))
    files.update((ROOT/'config').glob('vtable-slot-entries.json'))
    files.update(ROOT/name for name in ('dependencies.json','build/pgo/hot-functions.txt',
        'build/gen114/integ/check_entry_baseline.py','build/gen114/integ/task5-relift.json'))
    return sorted(p for p in files if p.is_file())


def inputs():return {p.relative_to(ROOT).as_posix():sha(p) for p in paths()}
