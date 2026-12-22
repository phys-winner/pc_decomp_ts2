"""Copy immutable, fingerprint-identical objects from other local build caches."""
import hashlib
import json
from pathlib import Path
import shutil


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
        for source, digest in self.candidates.get(fingerprint, []):
            destination.parent.mkdir(parents=True, exist_ok=True)
            # Never hardlink compiler outputs: recompilation could truncate the
            # original worker's object. Verify the copied bytes as well.
            shutil.copyfile(source, destination)
            if sha(destination) == digest:
                return True
        return False
