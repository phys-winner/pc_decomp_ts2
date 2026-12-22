"""Compare edition dispatch/native-hook contracts and verify split ELF roots."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile

import build_android as build

ROOT = build.ROOT
ENTRY = re.compile(rb'\{0x([0-9A-Fa-f]+)u,\s*(\w+)\}')


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def table(path):
    rows = [(int(va, 16), name.decode()) for va, name in ENTRY.findall(path.read_bytes())]
    assert len(rows) == len({va for va, _ in rows}), 'Duplicate dispatch VA'
    return dict(rows)


def address(row):
    value = row['va'] if isinstance(row, dict) else row
    return int(value, 0) if isinstance(value, str) else value


def sources(work, full):
    before = table(ROOT / 'generated/dispatch/recomp_dispatch.c')
    build.load_hot_functions(ROOT / 'build/pgo/hot-functions.txt')
    result = {}
    os.environ['RECOMP_DENSITY'] = '0'
    with tempfile.TemporaryDirectory(prefix='source-contract-', dir=work) as temporary:
        build.OUT = Path(temporary)
        for edition, modules in (('castaway', ('ijl15', 'castaway')), ('legacy', ('sims2', 'ijl15'))):
            build.MODULES = modules
            build.CASTAWAY_ONLY = edition == 'castaway'
            selected = build.generated_sources()
            after = table(next(p for p in selected if p.name == 'recomp_dispatch.c'))
            expected_vas = {address(row)
                            for module in modules
                            for row in json.loads((ROOT / f'generated/{module}-x86/functions.json').read_bytes())}
            expected = {va: name for va, name in before.items() if va in expected_vas}
            assert after == expected and set(after) == expected_vas, edition + ' dispatch mismatch'
            hooks = sorted(name for name in build.NATIVE_OVERRIDES if int(name[4:], 16) in expected_vas)
            changed = []
            count = 0
            if full:
                for source in selected:
                    if source.name == 'recomp_dispatch.c':
                        continue
                    build.MODULES = ('sims2', 'ijl15', 'castaway')
                    build.CASTAWAY_ONLY = False
                    combined, flags_before = build.override_source(source, local_xmm=True)
                    digest_before = sha(combined)
                    build.MODULES = modules
                    build.CASTAWAY_ONLY = edition == 'castaway'
                    isolated, flags_after = build.override_source(source, local_xmm=True)
                    if sha(isolated) != digest_before or flags_before != flags_after:
                        changed.append(source.relative_to(ROOT).as_posix())
                    count += 1
                assert not changed, 'Changed native injection/source transforms: ' + str(changed)
            build.MODULES = modules
            build.CASTAWAY_ONLY = edition == 'castaway'
            transformed, _ = build.override_source(next(p for p in selected if p.name == 'recomp_dispatch.c'), True)
            mapped = table(transformed)
            assert set(mapped) == set(after)
            differences = [(hex(va), after[va], mapped[va]) for va in after if mapped[va] != after[va]]
            assert differences == ([] if edition == 'castaway' else [('0xa09ac040', 'sub_A09AC040', 'sims2_resource_enumerate')])
            result[edition] = dict(dispatch_entries=len(after), differences=[], native_overrides=hooks,
                                   transformed_units_compared=count, transform_differences=changed,
                                   native_dispatch_routing=differences)
            print(f'PASS {edition}: {len(after)} dispatch entries, {len(hooks)} native overrides, {count} transformed TUs; zero entry/transform differences', flush=True)
    return result


def elf(path, abi, edition):
    import native_graph
    from elftools.elf.elffile import ELFFile
    native_graph.elf_info(path, abi)
    with path.open('rb') as f:
        # Symbol/string tables are far apart in these large roots. BytesIO
        # avoids a disk seek per symbol and keeps this full census bounded.
        e = ELFFile(io.BytesIO(f.read()))
        symbols = {}
        for s in e.get_section_by_name('.symtab').iter_symbols():
            if s['st_shndx'] != 'SHN_UNDEF' and (s.name in ('recomp_dispatch_table', 'DirectSoundCreate_shim')
                    or s.name.startswith('sub_')):
                symbols[s.name] = s
        dispatch = symbols['recomp_dispatch_table']
        section = e.get_section(dispatch['st_shndx'])
        start = dispatch['st_value'] - section['sh_addr']
        data = section.data()[start:start+dispatch['st_size']]
        stride = 8 if abi == 'arm32' else 16
        addresses = [int.from_bytes(data[offset:offset+4], 'little') for offset in range(0, len(data), stride)]
        modules = ('ijl15', 'castaway') if edition == 'castaway' else ('sims2', 'ijl15')
        expected = set()
        for module in modules:
            for entry in json.loads((ROOT / f'generated/{module}-x86/functions.json').read_bytes()):
                expected.add(address(entry))
        assert len(addresses) == len(expected) and set(addresses) == expected, 'Linked dispatch differs from catalog'
        hooks = [name for name in build.NATIVE_OVERRIDES if int(name[4:], 16) in expected]
        assert all(name in symbols for name in hooks), 'Missing linked native override'
        ep9_lifted = sorted(n for n in symbols if re.fullmatch(r'sub_A[01][0-9A-Fa-f]{6}_lifted', n))
        if edition == 'castaway':
            assert not ep9_lifted, ep9_lifted
            # SimsCS imports DSOUND.dll ordinal 1 even with the native SND
            # driver. A link can succeed while the PE import becomes a trap.
            sound = symbols.get('DirectSoundCreate_shim')
            assert sound is not None and e.get_section(sound['st_shndx']).name == 'void_shims', 'Missing required CS DirectSoundCreate import hook'
        audit = native_graph.audit_symbols([path], abi, build.NDK)
        assert not audit['unresolved'], audit
        result = dict(path=path.relative_to(ROOT).as_posix(), sha256=sha(path),
                      linked_dispatch=len(addresses), native_overrides=len(hooks),
                      ep9_lifted_symbols=len(ep9_lifted), imports=audit,
                      required_sound_hook_verified=(edition == "castaway"))
        print(f'PASS {edition}/{abi}: linked dispatch exact, {len(hooks)} native overrides present, imports resolved', flush=True)
        return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--work-dir', type=Path, default=ROOT / 'build/test/castaway-split')
    p.add_argument('--full-transforms', action='store_true')
    p.add_argument('--elf', type=Path)
    p.add_argument('--abi', choices=('arm64', 'arm32'))
    p.add_argument('--edition', choices=('legacy', 'castaway'))
    a = p.parse_args()
    work = a.work_dir.resolve()
    if not work.is_relative_to((ROOT / 'build').resolve()) or work == (ROOT / 'build').resolve():
        p.error('Work directory must be a strict descendant of build/')
    work.mkdir(parents=True, exist_ok=True)
    if a.elf:
        if not a.abi or not a.edition:
            p.error('--elf requires --abi and --edition')
        result = elf(a.elf.resolve(), a.abi, a.edition)
        filename = a.abi + '-' + a.edition + '-elf.json'
    else:
        result = sources(work, a.full_transforms)
        filename = 'source-contracts.json'
    (work / filename).write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
