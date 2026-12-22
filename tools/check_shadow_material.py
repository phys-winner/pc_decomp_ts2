"""Check the P5 data correction against installed read-only game packages."""
import argparse
import hashlib
from pathlib import Path
import tempfile

import dbpf
import dbpf_gate
from build_shadow_fix import SHADOW_KEY, FIXED_SHA256, build, shadow_material


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game-root', type=Path, default=Path('C:/Games/The Sims 2'))
    args = parser.parse_args()
    for edition in ('BasicGame', 'Mansion & Garden Stuff', 'Castaway Stories',
                    'Pet Stories', 'Life Stories'):
        source = args.game_root / edition / 'TSData/Res/Materials/Materials.package'
        if edition == 'Mansion & Garden Stuff' and not (args.game_root / edition).is_dir():
            print(f'SKIP {edition}: not installed in {args.game_root}')
            continue
        before = hashlib.sha256(source.read_bytes()).digest()
        package = dbpf.Package(source)
        entry = next(e for e in package.entries if package.key(e) == SHADOW_KEY)
        original = package.read(entry)
        fixed = shadow_material(original)
        alternate = next(e for e in package.entries if
                         package.key(e) == (*SHADOW_KEY[:3], 0xD2990BDE))
        assert fixed == package.read(alternate)
        assert hashlib.sha256(fixed).hexdigest() == FIXED_SHA256
        assert shadow_material(fixed) == fixed
        assert fixed.split(b'# First pass at material')[1] == original.split(b'# First pass at material')[1]
        try:
            shadow_material(original + b'\n# unrelated modification\n')
        except ValueError:
            pass
        else:
            raise AssertionError('unrecognized source accepted')
        with tempfile.TemporaryDirectory(prefix='s2-shadow-') as folder:
            output = Path(folder) / 'shadow.package'
            build(source, output)
            check = dbpf.Package(output)
            assert len(check.entries) == 1 and check.key(check.entries[0]) == SHADOW_KEY
            assert check.read(check.entries[0]) == fixed
            full = Path(folder) / 'Materials.package'
            build(source, full, full_package=True)
            check = dbpf.Package(full)
            expected = {package.key(e): fixed if package.key(e) == SHADOW_KEY else package.read(e)
                        for e in package.entries if e['type'] != dbpf.DIR_TYPE}
            actual = {check.key(e): check.read(e) for e in check.entries if e['type'] != dbpf.DIR_TYPE}
            assert actual == expected
            # The game's decompression rule (dbpf.py): unchanged resources keep their original stored bytes.
            dbpf_gate.check_package(full, edition, original=package, expected_changes={SHADOW_KEY: fixed}, exact_unchanged=True)
            try:
                build(source, output)
            except FileExistsError:
                pass
            else:
                raise AssertionError('existing output was overwritten')
            try:
                build(source, source)
            except ValueError:
                pass
            else:
                raise AssertionError('source overwrite accepted')
        assert hashlib.sha256(source.read_bytes()).digest() == before
        print(f'PASS {edition}: standalone/full overlay, all unrelated resources preserved, guarded output, original unchanged')


if __name__ == '__main__':
    main()
