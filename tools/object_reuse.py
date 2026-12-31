"""Copy immutable, fingerprint-identical objects from other local build caches."""
import hashlib
import json
from pathlib import Path
import shutil
import re
import threading

_LOCK = threading.Lock()
_INDEX = {}
_SENSITIVE = re.compile(rb'\b(?:__FILE__|__FILE_NAME__|__BASE_FILE__|__builtin_FILE|__builtin_source_location|__DATE__|__TIME__|__TIMESTAMP__)\b|^\s*#\s*(?:line\b|[0-9])', re.M)


class Fingerprint(str):
    """A normal serialized hash with a verified old-path recipe candidate."""
    def __new__(cls, digest, legacy=()):
        obj = super().__new__(cls, digest)
        obj.legacy = tuple(legacy)
        obj.checked = False
        return obj


def _paths(value, root, replacement):
    if isinstance(value, (list, tuple)):
        return [_paths(v,root,replacement) for v in value]
    if not isinstance(value, str):
        return value
    # Only absolute compiler path operands, not arbitrary preprocessor text.
    for prefix in ('-I', '-fprofile-instr-use=', ''):
        tail = value[len(prefix):] if value.startswith(prefix) else ''
        for spelling, mapped in ((str(root),str(replacement)),
                                  (root.as_posix(),Path(replacement).as_posix() if replacement != '$ROOT' else replacement)):
            if tail == spelling or tail.startswith(spelling+'/') or tail.startswith(spelling+'\\'):
                result = mapped+tail[len(spelling):]
                return prefix+(result.replace('\\','/') if replacement == '$ROOT' else result)
    return str(value)


def fingerprint(value, root):
    """Normalize only root path operands; preserve source/header/compiler digests.

    The old exact hash is recomputed from the CURRENT complete recipe using the
    imported old root spelling. Nothing is accepted by renaming a saved hash.
    Unknown old recipes remain misses. Path-sensitive source/headers refuse
    cross-path matching in matches(). Legacy32 nested rebase keys stay strict.
    """
    root = Path(root)
    snapshot=root/'SNAPSHOT.json'
    context=None
    if snapshot.is_file():
        stat=snapshot.stat();key=('ndk',str(root),stat.st_size,stat.st_mtime_ns)
        with _LOCK:
            if key not in _INDEX:
                ndk=json.loads(snapshot.read_bytes())['ndk_files']
                _INDEX[key]=hashlib.sha256(json.dumps(ndk,sort_keys=True).encode()).hexdigest()
            context=_INDEX[key]
    digest = hashlib.sha256(json.dumps(['portable-v2',context,_paths(value,root,'$ROOT')]).encode()).hexdigest()
    old = [hashlib.sha256(json.dumps(value).encode()).hexdigest()] if context is None else []
    marker = root/'build/lift-cache-import.json'
    if marker.is_file():
        imported=json.loads(marker.read_bytes())
        origin = imported['original_root']
        if context and imported.get('ndk_files_sha256')==context:
            old.append(hashlib.sha256(json.dumps(_paths(value,root,origin)).encode()).hexdigest())
    return Fingerprint(digest,old)


def path_independent(source, root, flags=()):
    root = Path(root)
    # Debug, coverage and profile-generation records can embed source paths
    # without any path macro in the C source. Treat those recipes as local.
    if any((flag.startswith('-g') and flag != '-g0') or
           flag.startswith(('-fcoverage', '-fprofile-instr-generate',
                            '-fprofile-generate', '-fdebug-', '-grecord-',
                            '-fsanitize', '-frecord-', '-fembed-bitcode',
                            '-funique-internal-linkage-names', '-save-temps', '-Wa,'))
           for flag in flags):
        return False
    includes = [root/'android/runtime', root/'android/host']
    forced = []
    for i, flag in enumerate(flags):
        if flag.startswith('-I') and len(flag)>2:
            includes.append(root/flag[2:])
        if flag == '-include' and i+1<len(flags):
            forced.append(root/flags[i+1])
    pending = [Path(source), *forced]; seen = set()
    while pending:
        path = pending.pop()
        if path in seen: continue
        seen.add(path)
        data = path.read_bytes()
        if _SENSITIVE.search(data): return False
        # Macro-expanded includes and include_next require the preprocessor's
        # complete environment to establish their closure. No guess is safe.
        if re.search(rb'^\s*#\s*(?:include_next\b|include\s+(?![<"\s]))', data, re.M):
            return False
        allowed_system = {b'stdint.h',b'stddef.h',b'stdlib.h',b'string.h',b'stdio.h',
                          b'math.h',b'setjmp.h',b'fenv.h',b'stdbool.h',b'limits.h',b'float.h',b'stdarg.h'}
        if any(name not in allowed_system for name in re.findall(rb'^\s*#\s*include\s*<([^>\n]+)>',data,re.M)):
            return False
        for name in re.findall(rb'^\s*#\s*include\s*"([^"\n]+)"', data, re.M):
            candidates = [path.parent/name.decode(), *[p/name.decode() for p in includes]]
            target = next((p for p in candidates if p.is_file()), None)
            if target is None: return False
            pending.append(target)
    return True


def compile_key(current, source, flags, root):
    if not isinstance(current,Fingerprint): return current
    if path_independent(source,root,flags):
        current.checked=True
        return current
    # __FILE__ and friends can embed the compiler's source spelling. Keep this
    # key local; an unchanged source at another path must compile afresh.
    return hashlib.sha256(json.dumps([str(current),str(source),str(root)]).encode()).hexdigest()


def matches(recorded, current, source, root):
    if recorded == current:
        return True
    return bool(getattr(current,'checked',False) and recorded in getattr(current,'legacy',()))


def imported_copy(root, source, obj, current):
    """All builders using compile_one share this private-import fallback."""
    root = Path(root)
    if not (root/'build/lift-cache-import.json').is_file() or not getattr(current,'checked',False):
        return False
    directory = next((p for p in Path(obj).parents if (p/'objects.json').is_file()),None)
    if directory is None:
        return False
    with _LOCK:
        key = ('objects',str(directory))
        if key not in _INDEX:
            _INDEX[key] = ObjectReuse(root,[directory])
        index = _INDEX[key]
    for candidate in (str(current),*getattr(current,'legacy',())):
        if index.copy(candidate,obj):
            return True
    return False


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


class ObjectReuse:
    def __init__(self, root, directories):
        self.candidates = {}
        build_root = (root / 'build').resolve()
        for directory in directories:
            directory = (root / directory).resolve()
            if not directory.is_relative_to(build_root) or directory == build_root:
                raise ValueError('Object reuse directories must be strict descendants of build/')
            cache = json.loads((directory / 'objects.json').read_bytes())
            # Cache schemas used by the existing root builders contain the exact
            # options/header/source/compiler fingerprint and object byte hash.
            by_hash = {}
            for path in (directory / 'obj').rglob('*.o'):
                by_hash.setdefault(sha(path), []).append(path)
            for row in cache.values():
                digest = row.get('object_sha256')
                for path in by_hash.get(digest, []):
                    self.candidates.setdefault(row['fingerprint'], []).append((path, digest))

    def copy(self, fingerprint, destination):
        legacy=getattr(fingerprint,'legacy',()) if getattr(fingerprint,'checked',False) else ()
        for key in (str(fingerprint),*legacy):
            for source, digest in self.candidates.get(key, []):
                destination.parent.mkdir(parents=True, exist_ok=True)
                # Never hardlink compiler outputs: recompilation could truncate
                # the donor. Destination bytes must match its recorded hash.
                if source.resolve()!=destination.resolve():shutil.copyfile(source, destination)
                if sha(destination) == digest:
                    return True
        return False
