"""Hash-verified immutable local build cache. No compiler or project imports.

Payloads are content-addressed blobs; complete cohort directories are published
atomically. Import always copies into an owned private build directory. This
module deliberately never traverses reparse points or imports linked engines as
fresh products. CLI: export/import/list/verify/prune/lease/release.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
PRODUCTION = 'build/gen114/size/production'
FORMAT = 1
MIN_FREE_BYTES = 61_000_000_000
HEX = re.compile(r'^[0-9a-f]{64}$')
SKIP = {'link-preparation.json', 'link-command.json', 'engine.json',
        'petstories-build.json', 'lifestories-build.json', 'common-functions.json',
        'petstories-lifted.o', 'lifestories-lifted.o', 'proof.lock'}


def bash_executable():
    # Bare CreateProcess("bash") can pick System32's WSL launcher before PATH.
    # These /e/... machine drivers require Git Bash's mount namespace.
    if os.name == 'nt':
        git=Path(os.environ.get('ProgramFiles',r'C:\Program Files'))/'Git'
        for directory in ('bin','usr/bin'):
            path=git/directory/'bash.exe'
            if path.is_file():return str(path)
        raise FileNotFoundError('Git Bash is required for the local build chain')
    path=shutil.which('bash')
    if not path:raise FileNotFoundError('bash is required')
    return path


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def encoded(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':'))+'\n').encode('utf-8')


def safe_relative(name):
    if not isinstance(name, str) or '\\' in name or ':' in name:
        raise ValueError('Invalid cache relative path: '+str(name))
    path = PurePosixPath(name)
    if path.is_absolute() or not path.parts or any(p in ('', '.', '..') for p in name.split('/')):
        raise ValueError('Invalid cache relative path: '+name)
    reserved = {'con','prn','aux','nul',*[f'com{i}' for i in range(1,10)],*[f'lpt{i}' for i in range(1,10)]}
    if any(p.rstrip(' .') != p or p.split('.')[0].casefold() in reserved or re.search(r'[<>"|?*]',p) for p in path.parts):
        raise ValueError('Ambiguous Windows cache path: '+name)
    return path


def no_links(path, stop=None):
    path = Path(path).absolute()
    stop = Path(stop).absolute() if stop else Path(path.anchor)
    if not path.is_relative_to(stop):
        raise ValueError('Path escapes its declared root: '+str(path))
    for item in (path, *path.parents):
        reparse = item.exists() and bool(getattr(item.lstat(),'st_file_attributes',0) & 0x400)
        if item.is_symlink() or item.is_junction() or reparse:
            raise ValueError('Reparse point refused: '+str(item))
        if item == stop:
            break
    return path


def build_output(path):
    path=no_links(path)
    build=(ROOT/'build').resolve()
    if not path.resolve().is_relative_to(build) or path.resolve()==build:
        raise ValueError('Cache/private output must be a strict descendant of project build/')
    return path


def walk(path):
    """Strict recursive walker: a junction anywhere in the selected tree fails."""
    path = no_links(path)
    if path.is_file():
        yield path
        return
    for parent, directories, names in os.walk(path, followlinks=False):
        for name in sorted(directories+names):
            item = no_links(Path(parent)/name, path)
            if item.is_file():
                yield item


def atomic_json(path, data):
    path = Path(path)
    no_links(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    with temp.open('xb') as stream:
        stream.write(encoded(data)); stream.flush(); os.fsync(stream.fileno())
    os.replace(temp, path)


@contextmanager
def locked(cache):
    cache = build_output(cache)
    cache.mkdir(parents=True, exist_ok=True)
    lock = cache/'cache.lock'
    # Never steal a stale owner. Cleanup after a killed process is explicit.
    lock.mkdir()
    try:
        atomic_json(lock/'owner.json', dict(pid=os.getpid(), started=time.time()))
        yield cache
    finally:
        (lock/'owner.json').unlink(missing_ok=True)
        lock.rmdir()


def blob(cache, digest):
    if not HEX.fullmatch(digest):
        raise ValueError('Invalid SHA-256')
    return no_links(Path(cache)/'b'/digest[:2]/digest, cache)


def space(path, floor):
    path = Path(path)
    while not path.exists(): path = path.parent
    free = shutil.disk_usage(path).free
    if free < floor:
        raise RuntimeError(f'Cache disk floor: {free} free, require {floor}')
    return free


def compressed_file(path):
    """Set NTFS compression before copying; one writer, no per-file process."""
    if os.name != 'nt': return
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,
        ctypes.c_void_p,wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.DeviceIoControl.argtypes = [wintypes.HANDLE,wintypes.DWORD,ctypes.c_void_p,
        wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(wintypes.DWORD),ctypes.c_void_p]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    Path(path).touch(exist_ok=False)
    handle = kernel.CreateFileW(str(path),0xc0000000,3,None,3,0,None)
    if handle == ctypes.c_void_p(-1).value: raise ctypes.WinError(ctypes.get_last_error())
    try:
        mode = ctypes.c_ushort(1); returned = wintypes.DWORD()
        if not kernel.DeviceIoControl(handle,0x9c040,ctypes.byref(mode),2,None,0,ctypes.byref(returned),None):
            raise ctypes.WinError(ctypes.get_last_error())
    finally: kernel.CloseHandle(handle)


def should_compress(name, size):
    # Already compressed archives get no useful space saving from LZNT1.
    return size >= 65536 and Path(name).suffix.lower() not in {
        '.xz','.apk','.zip','.7z','.gz','.bz2','.png','.jpg','.jpeg','.webp'}


def hardlink_names(path):
    """Enumerate NTFS names without opening their contents or traversing links."""
    if os.name != 'nt':
        raise ValueError('Multiple donor names require NTFS name enumeration')
    import ctypes
    from ctypes import wintypes
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.FindFirstFileNameW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,ctypes.POINTER(wintypes.DWORD),wintypes.LPWSTR]
    kernel.FindFirstFileNameW.restype=wintypes.HANDLE
    kernel.FindNextFileNameW.argtypes=[wintypes.HANDLE,ctypes.POINTER(wintypes.DWORD),wintypes.LPWSTR]
    kernel.FindClose.argtypes=[wintypes.HANDLE]
    size=wintypes.DWORD(32768);buffer=ctypes.create_unicode_buffer(size.value)
    handle=kernel.FindFirstFileNameW(str(path),0,ctypes.byref(size),buffer)
    if handle==ctypes.c_void_p(-1).value:raise ctypes.WinError(ctypes.get_last_error())
    names=[]
    try:
        while True:
            names.append(Path(path.anchor)/buffer.value.lstrip('\\'))
            size.value=32768
            if not kernel.FindNextFileNameW(handle,ctypes.byref(size),buffer):
                error=ctypes.get_last_error()
                if error!=38:raise ctypes.WinError(error)
                break
    finally:kernel.FindClose(handle)
    return names


def donor_link_eligible(source, info, cache, donor_root, small_bytes):
    if donor_root is None or info.st_size < small_bytes:return False
    donor_root=no_links(donor_root)
    if not source.is_relative_to(donor_root):raise ValueError('Source outside declared retired donor')
    if source.stat().st_dev != cache.stat().st_dev:
        raise ValueError('Donor hard-link export requires the same volume')
    if info.st_nlink==1:return True
    # Existing immutable blobs are safe aliases; every other outside name may
    # be live and writable. Never change permissions/compression on an alias.
    names=hardlink_names(source)
    if len(names)!=info.st_nlink:raise ValueError('Donor link names changed during enumeration')
    return all(p.is_relative_to(donor_root) or p.is_relative_to(cache/'b') for p in names)


def put(cache, source, floor, donor_root=None, small_bytes=65536, stats=None):
    source = no_links(source)
    before = source.stat()
    digest = sha(source)
    target = blob(cache, digest)
    if target.exists():
        if target.stat().st_size != before.st_size or sha(target) != digest:
            raise ValueError('Corrupt existing blob: '+digest)
    else:
        linked=donor_link_eligible(source,before,cache,donor_root,small_bytes)
        space(cache, floor+(0 if linked else before.st_size))
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(digest+'.'+uuid.uuid4().hex+'.part')
        try:
            if linked:
                os.link(source,temp)
                now=source.stat()
                if now.st_nlink!=before.st_nlink+1 or temp.stat().st_ino!=before.st_ino:
                    raise ValueError('Donor alias changed during hard-link export')
            else:
                if should_compress(source,before.st_size): compressed_file(temp)
                shutil.copyfile(source, temp)
            if sha(temp) != digest:
                raise ValueError('Cache file changed during export: '+str(source))
            os.replace(temp, target)
            if stats is not None:
                kind='linked' if linked else 'copied'
                stats[kind+'_files']=stats.get(kind+'_files',0)+1
                stats[kind+'_bytes']=stats.get(kind+'_bytes',0)+before.st_size
        finally:
            temp.unlink(missing_ok=True)
    after = source.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError('Source changed during cache export: '+str(source))
    space(cache, floor)
    return dict(bytes=before.st_size, sha256=digest)


def selection(root):
    """Explicit closure; root-level reference/data junctions are never visited."""
    root = no_links(root)
    complete = json.loads(no_links(root/'BUILD_COMPLETE.json',root).read_bytes())
    recorded=Path(complete.get('shadow_root',str(root)))
    sharing=root/PRODUCTION/'roots/arm64/legacy/libsims2.so.sharing.json'
    active=json.loads(no_links(sharing,root).read_bytes())['fingerprint']
    if not HEX.fullmatch(active):raise ValueError('Invalid active sharing generation')
    generation=root/PRODUCTION/'generations'/active[:24]
    engine_hashes={}
    for abi in ('arm32','arm64'):
        for edition,code,library in (('legacy','B','libsims2.so'),('castaway','CS','libsimscs.so'),
            ('petstories-petstories','PS','libsimsps.so'),('lifestories','LS','libsimsls.so')):
            name=PRODUCTION+'/roots/'+abi+'/'+edition+'/'+library
            data=json.loads(no_links(root/(name+'.sharing.json'),root).read_bytes())
            if data['fingerprint']!=active or data['abi']!=abi or data['edition']!=code:
                raise ValueError('Mixed engine/generation cohort: '+name)
            if not no_links(root/name,root).is_file():raise ValueError('Missing recorded engine: '+name)
            engine_hashes[name]=data['root_sha256']
    selected = {}
    def add(path, role, required=False):
        path = no_links(path, root)
        name = path.relative_to(root).as_posix()
        safe_relative(name)
        if path.is_file():
            selected.setdefault(name, set()).add(role)
        elif required:raise ValueError('Missing required preserved input: '+name)
    for group in ('generations', 'roots', 'support', 'native-xz'):
        for path in walk(generation if group=='generations' else root/PRODUCTION/group):
            name = path.name
            relative=path.relative_to(root).as_posix()
            # Cut ELF link products are cheap derived outputs. Carrying these
            # generation-keyed filenames forward would retain old generations
            # indefinitely. Original compiler obj/ files remain the authority.
            if group=='roots' and '/shared-lifted/objects/' in relative:continue
            if group=='native-xz':
                graphs=complete.get('verification',{}).get('graphs',{})
                abi='arm32' if path.parent.name=='armthumb' else 'arm64'
                modules=graphs.get(abi,{}).get('modules',{})
                prefixes=[n+'.'+v['sha256'][:16]+'.' for n,v in modules.items()]
                if prefixes and not any(name.startswith(p) for p in prefixes):continue
                if name.endswith(('.part','.tmp')):continue
            stale = group in ('roots', 'support') and (
                path.suffix in ('.so', '.a', '.map', '.log', '.rsp') or name in SKIP)
            stale |= name.endswith(('.sharing.json', '.dependencies.json')) or name == 'proof.lock'
            add(path, 'provenance' if stale else 'seed')
            if path.name == 'objects.json' or path.suffix == '.so': add(path,'baseline')
    for name in ('BUILD_COMPLETE.json', 'SNAPSHOT.json', 'build/capture-commit.json'):
        add(root/name, 'provenance',required=True)
    for name in complete['source_files']:
        # Captured named inputs contain baselines and the frozen handwritten
        # recipe closure. No walk over live reference/game data is allowed.
        add(root/name, 'baseline' if name.endswith('.apk') else 'provenance',required=True)
    for name in complete['external_files']:
        if name.startswith(('build/pgo/', 'original/')):
            add(root/name, 'provenance',required=True)
    for path in walk(root/'build/gen114/rebase'):
        add(path, 'provenance')
    for name in ('pipeline-result.json', 'package-command.json', 'package-verification.json'):
        add(root/PRODUCTION/name, 'provenance',required=True)
    add(root/PRODUCTION/'integration.apk','baseline',required=True)
    generations=[active]
    if json.loads(no_links(generation/'production-inputs.json',root).read_bytes())['fingerprint']!=active:
        raise ValueError('Active production inputs disagree with the engine cohort')
    # Verify the original ready artifact contracts, not only our new manifest.
    for abi in ('arm32','arm64'):
        ready=generation/('ready-'+abi+'.json')
        record=json.loads(no_links(ready,root).read_bytes())
        if record['fingerprint']!=active or record['abi']!=abi or not record['artifacts']:
            raise ValueError('Incomplete/mixed active generation')
        for name, digest in record['artifacts'].items():
            relative=Path(name).relative_to(recorded).as_posix()
            safe_relative(relative)
            path = no_links(root/relative, root)
            if sha(path) != digest:
                raise ValueError('Original generation artifact mismatch: '+name)
    expected={n:r['sha256'] for group in ('source_files','external_files')
              for n,r in complete[group].items() if n in selected}
    expected.update({n:r['final_sha256'] for n,r in complete.get('stage_rewritten_files',{}).items() if n in selected})
    expected.update({n:d for n,d in complete.get('generated_outputs',{}).items() if n in selected})
    expected.update(engine_hashes)
    expected[PRODUCTION+'/integration.apk']=complete['apk_sha256']
    return selected, dict(generations=generations, original_root=str(recorded), expected_files=expected,
        snapshot_sha256=sha(root/'BUILD_COMPLETE.json'), identity=complete.get('capture_commit', {}),
        ndk_files_sha256=hashlib.sha256(json.dumps(complete['ndk_files'],sort_keys=True).encode()).hexdigest())


def publish(cache, root, selected, metadata, floor=MIN_FREE_BYTES, donor_root=None, small_bytes=65536, stats=None):
    root = no_links(root)
    # Validate the entire selection before writing anything, including links.
    names = sorted(selected)
    if len({n.casefold() for n in names}) != len(names):
        raise ValueError('Case-colliding cache paths')
    for name in names:
        safe_relative(name); no_links(root/name, root)
    metadata=dict(metadata)
    expected=metadata.pop('expected_files',{})
    with locked(cache) as cache:
        entries = []
        for i, name in enumerate(names):
            data=put(cache,root/name,floor,donor_root,small_bytes,stats)
            if name in expected and data['sha256']!=expected[name]:
                raise ValueError('Frozen provenance changed: '+name)
            entries.append(dict(path=name, roles=sorted(selected[name]), **data))
            if i % 500 == 0:
                print(f'cache export {i}/{len(names)}', flush=True)
        manifest = dict(format=FORMAT, **metadata, files=entries)
        identity = hashlib.sha256(encoded(manifest)).hexdigest()
        directory = cache/'cohorts'/identity[:24]
        if directory.exists():
            read_manifest(cache, identity[:24])
            if (directory/'manifest.json').read_bytes() != encoded(manifest):
                raise ValueError('Cohort identity collision')
            return identity[:24]
        directory.parent.mkdir(parents=True, exist_ok=True)
        pending = directory.with_name('.pending-'+uuid.uuid4().hex)
        pending.mkdir()
        atomic_json(pending/'manifest.json', manifest)
        atomic_json(pending/'COMPLETE.json', dict(sha256=identity, created=time.time()))
        pending.rename(directory)
        return identity[:24]


def cohorts(cache):
    result = []
    for path in sorted((Path(cache)/'cohorts').glob('*')):
        if not re.fullmatch('[0-9a-f]{24}', path.name):
            continue
        manifest, stamp = read_manifest(cache, path.name)
        result.append(dict(cohort=path.name, created=stamp['created'],
                           generations=manifest['generations'], files=len(manifest['files'])))
    return sorted(result, key=lambda x: (x['created'], x['cohort']), reverse=True)


def read_manifest(cache, cohort, fingerprint=None):
    if not re.fullmatch('[0-9a-f]{24}', cohort):
        raise ValueError('Invalid cohort identifier')
    directory = no_links(Path(cache)/'cohorts'/cohort, cache)
    raw = no_links(directory/'manifest.json',cache).read_bytes()
    stamp = json.loads(no_links(directory/'COMPLETE.json',cache).read_bytes())
    if sha(directory/'manifest.json') != stamp['sha256'] or not stamp['sha256'].startswith(cohort):
        raise ValueError('Incomplete/corrupt cohort publication')
    manifest = json.loads(raw)
    if manifest['format'] != FORMAT:
        raise ValueError('Unsupported cache format')
    if fingerprint is not None and fingerprint not in manifest['generations']:
        raise ValueError('Wrong generation fingerprint')
    names = set(); lengths = {}
    for row in manifest['files']:
        name = str(safe_relative(row['path']))
        if name.casefold() in names or not HEX.fullmatch(row['sha256']) or row['bytes'] < 0:
            raise ValueError('Invalid/duplicate manifest file')
        names.add(name.casefold())
        if row['sha256'] in lengths and lengths[row['sha256']] != row['bytes']:
            raise ValueError('Inconsistent lengths for the same content')
        lengths[row['sha256']] = row['bytes']
    return manifest, stamp


def verify(cache, cohort=None, fingerprint=None):
    chosen = [cohort] if cohort else [x['cohort'] for x in cohorts(cache)]
    if not chosen:
        raise ValueError('No complete cached cohort')
    checked = {}
    for identity in chosen:
        manifest, _ = read_manifest(cache, identity, fingerprint)
        for row in manifest['files']:
            if row['sha256'] in checked:
                if checked[row['sha256']]!=row['bytes']:raise ValueError('Cross-cohort content length mismatch')
                continue
            path = blob(cache, row['sha256'])
            if path.stat().st_size != row['bytes'] or sha(path) != row['sha256']:
                raise ValueError('Missing/tampered cache file: '+row['path'])
            checked[row['sha256']]=row['bytes']
    return dict(cohorts=chosen, verified_blobs=len(checked))


def lease(cache, cohort, owner):
    if not re.fullmatch('[A-Za-z0-9_-]{1,64}', owner):
        raise ValueError('Invalid lease name')
    with locked(cache):
        read_manifest(cache, cohort)
        path=Path(cache)/'leases'/(owner+'.json')
        if path.exists():raise ValueError('Lease owner already held: '+owner)
        atomic_json(path, dict(cohort=cohort, owner=owner, pid=os.getpid()))


def release(cache, owner):
    if not re.fullmatch('[A-Za-z0-9_-]{1,64}', owner):
        raise ValueError('Invalid lease name')
    with locked(cache):
        no_links(Path(cache)/'leases'/(owner+'.json'), cache).unlink()


def relocate_ready(path, old, new):
    data = json.loads(path.read_bytes())
    atomic_json(path, relocated_ready(data,old,new))


def relocated_ready(data, old, new):
    def rewrite(value):
        if isinstance(value, dict):
            return {rewrite(k):rewrite(v) for k,v in value.items()}
        if isinstance(value, list):
            return [rewrite(v) for v in value]
        if isinstance(value, str):
            # Only known absolute prefix; never replace arbitrary substrings.
            for a,b in ((str(Path(old)), str(Path(new))),
                        (Path(old).as_posix(), Path(new).as_posix())):
                if value == a or value.startswith(a+'\\') or value.startswith(a+'/'):
                    return b+value[len(a):]
        return value
    # ABI ready receipts consist of lookup fields and content identities.
    return rewrite(data)


def selected_files(manifest, roles):
    roles = set(roles)
    unknown = roles - {'seed', 'baseline', 'provenance'}
    if unknown:
        raise ValueError('Unknown cache role: ' + repr(sorted(unknown)))
    rows = [r for r in manifest['files'] if roles.intersection(r['roles'])]
    if not rows:
        raise ValueError('No files selected for private import or verification')
    return rows


def import_cache(cache, cohort, destination, fingerprint=None, roles=('seed',), floor=MIN_FREE_BYTES):
    destination = build_output(destination)
    manifest, stamp = read_manifest(cache, cohort, fingerprint)
    rows = selected_files(manifest, roles)
    lease(cache, cohort, 'import-'+str(os.getpid()))
    try:
        for row in rows:
            target = no_links(destination/str(safe_relative(row['path'])), destination)
            if target.exists():
                raise ValueError('Refuse to replace private build output: '+str(target))
        relocated = {}
        for i,row in enumerate(rows):
            source = blob(cache, row['sha256'])
            if source.stat().st_size != row['bytes'] or sha(source) != row['sha256']:
                raise ValueError('Missing/tampered import source: '+row['path'])
            space(destination if destination.exists() else destination.parent, floor+row['bytes'])
            target = destination/row['path']
            target.parent.mkdir(parents=True, exist_ok=True)
            if should_compress(row['path'],row['bytes']): compressed_file(target)
            shutil.copyfile(source, target)
            if sha(target) != row['sha256']:
                raise ValueError('Import destination SHA-256 mismatch: '+row['path'])
            if target.name.startswith('ready-') and target.parent.parent.name == 'generations':
                relocate_ready(target, manifest['original_root'], destination)
                relocated[row['path']] = dict(original_sha256=row['sha256'],derived_sha256=sha(target))
            if i % 500 == 0:
                print(f'cache import {i}/{len(rows)}', flush=True)
        receipt = dict(format=FORMAT, cohort=cohort, manifest_sha256=stamp['sha256'],
            original_root=manifest['original_root'], root=str(destination), imported_files=len(rows),
            generations=manifest['generations'], all_hashes_verified=True, relocated_receipts=relocated)
        receipt['ndk_files_sha256'] = manifest.get('ndk_files_sha256')
        atomic_json(destination/'build/lift-cache-import.json', receipt)
        return receipt
    finally:
        release(cache, 'import-'+str(os.getpid()))


def verify_private(cache,cohort,destination,roles=('seed',),fingerprint=None):
    destination=build_output(destination)
    manifest,stamp=read_manifest(cache,cohort,fingerprint)
    rows=selected_files(manifest,roles)
    receipt=json.loads((destination/'build/lift-cache-import.json').read_bytes())
    if receipt['cohort']!=cohort or receipt['manifest_sha256']!=stamp['sha256']:
        raise ValueError('Private import receipt differs from selected cohort')
    count=0
    for row in rows:
        target=no_links(destination/row['path'],destination)
        digest=row['sha256']
        if target.name.startswith('ready-') and target.parent.parent.name=='generations':
            original=json.loads(blob(cache,digest).read_bytes())
            digest=hashlib.sha256(encoded(relocated_ready(original,manifest['original_root'],destination))).hexdigest()
        if sha(target)!=digest:raise ValueError('Changed private import: '+row['path'])
        count+=1
    return dict(cohort=cohort,verified_private_files=count)


def prune(cache, retain=2):
    if retain not in (1, 2):
        raise ValueError('Retain one or two cohorts')
    with locked(cache):
        available = cohorts(cache)
        keep = {x['cohort'] for x in available[:retain]}
        for path in (Path(cache)/'leases').glob('*.json'):
            keep.add(json.loads(no_links(path, cache).read_bytes())['cohort'])
        remove = [r['cohort'] for r in available if r['cohort'] not in keep]
        retired={r['sha256'] for identity in remove
                 for r in read_manifest(cache,identity)[0]['files']}
        # List before deleting; reject unowned extra content in cohort folders.
        for identity in remove:
            directory = Path(cache)/'cohorts'/identity
            names = {p.name for p in directory.iterdir()}
            print('prune cohort', identity, sorted(names), flush=True)
            if names != {'manifest.json', 'COMPLETE.json'}:
                raise ValueError('Unknown cohort contents; leave in place')
            for name in names:
                no_links(directory/name, cache).unlink()
            directory.rmdir()
        wanted = {r['sha256'] for x in cohorts(cache)
                  for r in read_manifest(cache, x['cohort'])[0]['files']}
        removed = 0
        # Delete only content proved owned by a retired complete manifest.
        # Unknown/orphan files, including interrupted writes, remain for review.
        for digest in sorted(retired-wanted):
            path=blob(cache,digest)
            if not path.exists():continue
            if sha(path)!=digest:raise ValueError('Modified retired blob retained for review: '+digest)
            print('prune blob', path.name, path.stat().st_size, flush=True)
            path.unlink(); removed += 1
        return dict(kept=sorted(keep), removed_cohorts=remove, removed_blobs=removed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('export','import','list','verify','prune','lease','release'))
    parser.add_argument('--cache', type=Path, default=ROOT/'build/cache')
    parser.add_argument('--root', type=Path)
    parser.add_argument('--cohort')
    parser.add_argument('--fingerprint')
    parser.add_argument('--roles', default='seed')
    parser.add_argument('--retain', type=int, default=2)
    parser.add_argument('--owner')
    parser.add_argument('--min-free-gib', type=float, default=MIN_FREE_BYTES/(1 << 30))
    parser.add_argument('--hardlink-donor-root', type=Path, help='Explicit retired, immutable donor tree; same-volume export only')
    args = parser.parse_args()
    cache = args.cache.absolute()
    floor = int(args.min_free_gib*(1 << 30))
    if args.action == 'export':
        if not args.root: parser.error('--root required')
        selected, metadata = selection(args.root.absolute())
        if args.fingerprint and args.fingerprint not in metadata['generations']:
            raise ValueError('Wrong generation fingerprint')
        result = dict(cohort=publish(cache, args.root.absolute(), selected, metadata, floor, donor_root=args.hardlink_donor_root))
    elif args.action == 'import':
        if not args.root or not args.cohort: parser.error('--root and --cohort required')
        result = import_cache(cache,args.cohort,args.root.absolute(),args.fingerprint,args.roles.split(','),floor)
    elif args.action == 'verify':
        if args.root:
            if not args.cohort:parser.error('--cohort required for private verification')
            result=verify_private(cache,args.cohort,args.root.absolute(),args.roles.split(','),args.fingerprint)
        else:result = verify(cache,args.cohort,args.fingerprint)
    elif args.action == 'list': result = cohorts(cache)
    elif args.action == 'prune': result = prune(cache,args.retain)
    elif args.action == 'lease': result = lease(cache,args.cohort,args.owner)
    else: result = release(cache,args.owner)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
