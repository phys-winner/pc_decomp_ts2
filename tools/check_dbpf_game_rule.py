"""Host check for the DBPF compression rule and the P5 Materials packaging (gen114 -6/-7/-8 defect).

The game decompresses a resource only when the compression directory lists it AND its uncompressed
size exceeds the stored size (tools/dbpf.py docstring; SimsPS.exe sub_75B790/sub_762540). The -8
packages stored the shadow config as literal-only QFS of 634 bytes for 618 decoded: the game handed the
raw stream to nGZCommandParser ("Unknown command"). This check models the rule and proves:

  * fixture made from the -8 package: the gate FAILS on it (failing-before) and the shadow config
    reads as the 634 raw bytes under the rule, 618 after the fix;
  * the fixed writer keeps unchanged resources byte for byte, changes exactly the P5 resource, passes;
  * the real QFS compressor, writer modes, gate negatives, archive gate, the update path
    (the real GameAssets.java on a JVM replaces a cached broken package by content version).

    python -X utf8 -B tools/check_dbpf_game_rule.py
    python -X utf8 -B tools/check_dbpf_game_rule.py --apk build/gen114/common/sims2-gen114-8.apk --expect-fail
    python -X utf8 -B tools/check_dbpf_game_rule.py --apk NEW.apk            # gate the packages of a built APK
    python -X utf8 -B tools/check_dbpf_game_rule.py --make-fixture OLD_BAD.apk   # regenerate tools/fixtures/dbpf_p5
"""
import argparse
import base64
import hashlib
import io
import json
import os
import random
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import dbpf
import dbpf_gate
import build_shadow_fix as fix
from build_shadow_fix import SHADOW_KEY

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'tools/fixtures/dbpf_p5'
CONFIG_KEY = (0xCD7FE87A, 0x1C0532FA, 0xFFC68F31, 0xD0242144)   # the shadow config text the game parses
ALTERNATE_KEY = (*SHADOW_KEY[:3], 0xD2990BDE)
CONFIG_SHA256 = 'fb99c7055bde8f25449c299df3a1dbf2c16bb938f53a99b44ad0d2bcb5de4480'
FIXTURE_KEYS = (CONFIG_KEY, (0xCD7FE87A, 0x1C0532FA, 0xFF8281EB, 0xE55E5272), SHADOW_KEY, ALTERNATE_KEY)
EDITIONS = ('castaway', 'petstories', 'lifestories')


def fixture_bytes(name):
    """tools/fixtures/dbpf_p5/<name>.json (git tracks .json, not .package): base64 package + sha256."""
    row = json.loads((FIXTURES / f'{name}.json').read_text(encoding='utf-8'))
    data = base64.b64decode(row['package_base64'])
    assert hashlib.sha256(data).hexdigest() == row['sha256'], f'fixture {name} is damaged'
    return data


BAD, STOCK = 'castaway-gen114-8-reduced', 'castaway-original-reduced'


def fixture_file(name, folder):
    path = Path(folder) / f'{name}.package'
    path.write_bytes(fixture_bytes(name))
    return path


def make_fixture(apk):
    """Cut a small failing-before fixture out of the -8 package (raw blobs and directory sizes kept)."""
    FIXTURES.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(apk) as outer:
        runtime = zipfile.ZipFile(io.BytesIO(outer.read('assets/runtime.zip')))
        bad = dbpf.Package.from_bytes(runtime.read('castaway/TSData/Res/Materials/Materials.package'))
        stock = dbpf.Package.from_bytes(runtime.read('castaway/TSData/Res/Materials/.Materials.package.source'))
    for name, package in ((BAD, bad), (STOCK, stock)):
        entries = {package.key(e): e for e in package.entries}
        resources = [(key, None, dbpf.Stored(package.raw(entries[key]), package.compressed.get(key)))
                     for key in FIXTURE_KEYS]
        with tempfile.TemporaryDirectory(prefix='s2-dbpf-fixture-') as folder:
            path = Path(folder) / 'fixture.package'
            dbpf.write_package(path, resources, package.index_minor)
            data = path.read_bytes()
        kind = 'gen114 -8 Castaway Materials.package (defective: literal-only QFS)' if name == BAD else \
            'original Castaway Materials.package (.Materials.package.source of -8)'
        row = {'description': 'Reduced DBPF package, raw blobs and directory sizes cut from the ' + kind +
               '; keys ' + ', '.join('/'.join(f'{v:08X}' for v in key) for key in FIXTURE_KEYS) +
               '; regenerate with tools/check_dbpf_game_rule.py --make-fixture APK',
               'sha256': hashlib.sha256(data).hexdigest(), 'package_base64': base64.b64encode(data).decode()}
        (FIXTURES / f'{name}.json').write_text(json.dumps(row, indent=1) + '\n', encoding='utf-8', newline='\n')
        print('wrote', FIXTURES / f'{name}.json')


def fixtures():
    return dbpf.Package.from_bytes(fixture_bytes(BAD), BAD), dbpf.Package.from_bytes(fixture_bytes(STOCK), STOCK)


def expect_gate_failure(label, text, *args, **kwargs):
    try:
        dbpf_gate.check_package(*args, **kwargs)
    except dbpf_gate.GateError as error:
        assert text in str(error), f'{label}: unexpected message {error}'
        return str(error)
    raise AssertionError(f'{label}: the gate accepted a defective package')


def p5_fixture():
    bad, stock = fixtures()
    entry = next(e for e in bad.entries if bad.key(e) == CONFIG_KEY)
    # Observed on the phone (stories/material-config-runtime-bytes.json): the parser received all 634 raw bytes.
    assert entry['size'] == 634 and bad.compressed[CONFIG_KEY] == 618 and not bad.is_compressed(entry)
    assert bad.read(entry) == bad.raw(entry) and bad.read(entry)[4:6] == b'\x10\xfb'
    original = next(e for e in stock.entries if stock.key(e) == CONFIG_KEY)
    assert original['size'] == 385 and stock.is_compressed(original)
    text = stock.read(original)
    assert len(text) == 618 and hashlib.sha256(text).hexdigest() == CONFIG_SHA256
    # The expanded stream does decode as QFS - a host reader that ignores the size rule hid the defect.
    assert dbpf.qfs_decompress(bad.raw(entry)) == text
    message = expect_gate_failure('-8 fixture', 'stored as a complete QFS stream', fixture_bytes(BAD), '-8 fixture')
    assert 'FFC68F31' in message, message
    with tempfile.TemporaryDirectory(prefix='s2-dbpf-rule-') as folder:
        output = Path(folder) / 'Materials.package'
        fix.build(fixture_file(STOCK, folder), output, full_package=True)
        fixed = dbpf.Package(output)
        report = dbpf_gate.check_package(output, 'fixed fixture', original=stock, exact_unchanged=True,
                                         expected_changes={SHADOW_KEY: fix.shadow_material(stock.read_all()[SHADOW_KEY])})
        assert report['changed'] == 1 and report['unchanged_identical'] == len(FIXTURE_KEYS) - 1, report
        entry = next(e for e in fixed.entries if fixed.key(e) == CONFIG_KEY)
        assert fixed.raw(entry) == stock.raw(original) and fixed.compressed[CONFIG_KEY] == 618 and fixed.is_compressed(entry)
        assert hashlib.sha256(fixed.read(entry)).hexdigest() == CONFIG_SHA256
        assert fixed.read_all()[SHADOW_KEY] == fix.shadow_material(stock.read_all()[SHADOW_KEY])
        assert hashlib.sha256(fixed.read_all()[SHADOW_KEY]).hexdigest() == fix.FIXED_SHA256
        assert fixed.read_all()[ALTERNATE_KEY] == stock.read_all()[ALTERNATE_KEY]
    print('PASS -8 fixture: config reads as 634 raw QFS bytes (game rule), gate fails; fixed build keeps the 385-byte original, reads 618 bytes, changes only the P5 resource')


def qfs_and_rule():
    random.seed(7)
    for _ in range(400):
        size, alphabet = random.randint(0, 4000), random.choice((2, 3, 16, 256))
        data = bytes(random.randrange(alphabet) for _ in range(size))
        assert dbpf.qfs_decompress(dbpf.qfs_compress(data)) == data
    for data in (b'', b'a', b'abcd' * 5000, bytes(300000), os.urandom(70000), (b'x' * 3 + os.urandom(2)) * 9000):
        assert dbpf.qfs_decompress(dbpf.qfs_compress(data)) == data
    for stream in (dbpf.qfs_compress(b'abc' * 100)[:-3], dbpf.qfs_compress(b'abc' * 100)[:12], b'\0' * 12):
        try:
            dbpf.qfs_decompress(stream)
        except ValueError:
            pass
        else:
            raise AssertionError('damaged QFS accepted')
    # a literal-only stream is never smaller, so the writer never stores it compressed
    assert len(dbpf.qfs_compress_stored(b'z' * 618)) > 618 and dbpf.smaller_qfs(os.urandom(500)) is None
    assert dbpf.smaller_qfs(b'material ' * 200) is not None
    # every real compressed original must decode under the rule and survive a recompression round trip
    for key, data in fixtures()[1].read_all().items():
        assert dbpf.qfs_decompress(dbpf.qfs_compress(data)) == data
    print('PASS QFS decoder strictness and real compressor round trips; literal-only streams never smaller')


def writer_modes():
    text = b'ShadowShader line\r\n' * 80
    noise = os.urandom(400)
    keys = [(1, 2, n, 0) for n in range(1, 6)]
    with tempfile.TemporaryDirectory(prefix='s2-dbpf-writer-') as folder:
        for minor in (1, 2):
            path = Path(folder) / f'm{minor}.package'
            resources = [(keys[0], text, False), (keys[1], text, True), (keys[2], noise, True), (keys[3], b'', True)]
            if minor == 1:
                resources = [((t, g, i, 0), d, h) for (t, g, i, _), d, h in resources]
            dbpf.write_package(path, resources, minor)
            package = dbpf.Package(path)
            assert package.index_minor == minor and package.read_all() == {k: d for k, d, _ in resources}
            by_key = {package.key(e): e for e in package.entries if e['type'] != dbpf.DIR_TYPE}
            assert not package.is_compressed(by_key[keys[0]]) and keys[0] not in package.compressed
            assert package.is_compressed(by_key[keys[1]]) and by_key[keys[1]]['size'] < len(text)
            assert keys[2] not in package.compressed and package.raw(by_key[keys[2]]) == noise   # incompressible: plain, no directory entry
            assert keys[3] not in package.compressed
            # Stored copies blob and directory size verbatim
            copy = Path(folder) / f'copy{minor}.package'
            dbpf.write_package(copy, [(k, None, dbpf.Stored(package.raw(e), package.compressed.get(k)))
                                      for k, e in by_key.items()], minor)
            again = dbpf.Package(copy)
            assert again.read_all() == package.read_all()
            assert all(again.raw(e) == package.raw(by_key[again.key(e)]) and again.compressed.get(again.key(e)) == package.compressed.get(again.key(e))
                       for e in again.entries if e['type'] != dbpf.DIR_TYPE)
        # A Stored blob whose directory size no QFS decoding supports must not be written silently.
        try:
            dbpf.write_package(Path(folder) / 'x.package', [(keys[0], None, dbpf.Stored(b'not a stream' * 4, 5000))])
        except ValueError:
            pass
        else:
            raise AssertionError('undecodable compressed blob written')
        try:
            dbpf.write_package(Path(folder) / 'dup.package', [(keys[0], b'a', False), (keys[0], b'b', False)])
        except ValueError:
            pass
        else:
            raise AssertionError('duplicate keys accepted')
        assert not (Path(folder) / 'x.package').exists() and not (Path(folder) / 'dup.package').exists()
    print('PASS writer: plain / auto-compress only when smaller / verbatim Stored, index 7.1 and 7.2, undecodable blobs refused')


def gate_negatives():
    bad, stock = fixtures()
    good = fixture_bytes(STOCK)
    expected = {SHADOW_KEY: fix.shadow_material(stock.read_all()[SHADOW_KEY])}
    keys = [k for k in stock.read_all()]
    originals = {stock.key(e): e for e in stock.entries}
    plain = stock.read_all()
    with tempfile.TemporaryDirectory(prefix='s2-dbpf-gate-') as folder:
        def make(resources, name='m.package'):
            path = Path(folder) / name
            dbpf.write_package(path, resources, 2)
            return path.read_bytes()
        stored = lambda key: (key, None, dbpf.Stored(stock.raw(originals[key]), stock.compressed.get(key)))
        full = lambda changed=None, drop=(), extra=(): (
            [((k, (changed or {}).get(k, plain[k]), False) if k in (changed or {}) else stored(k)) for k in keys if k not in drop] + list(extra))
        corrected = make(full({SHADOW_KEY: expected[SHADOW_KEY]}))
        dbpf_gate.check_package(corrected, 'ok', original=stock, expected_changes=expected, exact_unchanged=True)
        # 1. everything re-stored plain with directory sizes smaller: raw QFS leak
        expect_gate_failure('expanded stream', 'stored as a complete QFS stream', _expanded(stock, plain, folder), 'expanded')
        # 2. unchanged resource not byte-identical (recompressed with the real compressor)
        recompressed = make([(k, plain[k], k in stock.compressed) if k != SHADOW_KEY else (k, expected[k], False) for k in keys])
        dbpf_gate.check_package(recompressed, 'recompressed decodes right', original=stock, expected_changes=expected)
        expect_gate_failure('not byte-identical', 'does not keep its original stored bytes', recompressed, 'recompressed',
                            original=stock, expected_changes=expected, exact_unchanged=True)
        # 3. wrong bytes in a resource, missing key, extra key, unexpected change
        expect_gate_failure('wrong bytes', 'differ from the corrected', make(full({SHADOW_KEY: expected[SHADOW_KEY] + b'#'})), 'wrong',
                            original=stock, expected_changes=expected)
        expect_gate_failure('missing', 'resource keys differ', make(full({SHADOW_KEY: expected[SHADOW_KEY]}, drop=(ALTERNATE_KEY,))), 'missing',
                            original=stock, expected_changes=expected)
        expect_gate_failure('extra', 'resource keys differ', make(full({SHADOW_KEY: expected[SHADOW_KEY]}, extra=[((9, 9, 9, 9), b'x', False)])),
                            'extra', original=stock, expected_changes=expected)
        expect_gate_failure('unexpected change', 'differ from the original', make(full({SHADOW_KEY: expected[SHADOW_KEY], ALTERNATE_KEY: b'changed'})),
                            'unexpected', original=stock, expected_changes=expected)
        expect_gate_failure('shadow unchanged', 'differ from the corrected', good, 'uncorrected', original=stock, expected_changes=expected)
        # 4. directory claims compression but the blob is not a decodable QFS stream
        broken = bytearray(corrected)
        package = dbpf.Package.from_bytes(bytes(broken))
        entry = next(e for e in package.entries if package.key(e) == CONFIG_KEY)
        broken[entry['offset'] + 4] ^= 0xFF
        expect_gate_failure('bad header', 'cannot decode', bytes(broken), 'broken header')
        # 5. stream decodes to a different size than the directory records
        entry = next(e for e in package.entries if e['type'] == dbpf.DIR_TYPE)
        directory = bytearray(broken)
        directory = bytearray(corrected)
        for at in range(entry['offset'], entry['offset'] + entry['size'], 20):
            if struct.unpack_from('<IIII', directory, at)[:4] == CONFIG_KEY:
                struct.pack_into('<I', directory, at + 16, 700)
        expect_gate_failure('size mismatch', 'directory says 700', bytes(directory), 'size mismatch')
        expect_gate_failure('not a package', 'unreadable DBPF', b'DBPF' + bytes(20), 'junk')
    print('PASS gate negatives: raw QFS leak, recompressed unchanged resource, wrong/missing/extra/unexpected resources, broken streams')


def _expanded(stock, plain, folder):
    """The -8 recipe: every compressed original re-encoded literal-only and listed in the directory."""
    path = Path(folder) / 'expanded.package'
    header, body, index, directory = bytearray(96), bytearray(), [], []
    for key, data in plain.items():
        blob = dbpf.qfs_compress_stored(data) if key in stock.compressed else data
        if key in stock.compressed:
            directory.append(struct.pack('<IIIII', *key, len(data)))
        index.append((*key, 96 + len(body), len(blob)))
        body += blob
    blob = b''.join(directory)
    index.append((dbpf.DIR_TYPE, 0xE86B1EEF, 0x286B1F03, 0, 96 + len(body), len(blob)))
    body += blob
    table = b''.join(struct.pack('<IIIIII', *e) for e in index)
    header[0:4] = b'DBPF'
    struct.pack_into('<II', header, 4, 1, 1)
    struct.pack_into('<IIII', header, 32, 7, len(index), 96 + len(body), len(table))
    struct.pack_into('<I', header, 60, 2)
    return bytes(header) + bytes(body) + table


def archive_gate():
    bad, stock = fixtures()
    with tempfile.TemporaryDirectory(prefix='s2-dbpf-archive-') as folder:
        folder = Path(folder)
        source = fixture_file(STOCK, folder)
        staged = {}
        for edition in EDITIONS:
            fix.write_overlay(source, folder / edition / 'Materials.package')
            staged[edition] = (folder / edition / 'Materials.package', folder / edition / '.Materials.package.source')
        good = folder / 'good.zip'
        with zipfile.ZipFile(good, 'w') as archive:
            for edition, (package, guard) in staged.items():
                archive.write(package, f'{edition}/TSData/Res/Materials/Materials.package')
                archive.write(guard, f'{edition}/TSData/Res/Materials/.Materials.package.source')
            archive.writestr('overlay/readme.txt', 'not a package')
        reports = dbpf_gate.check_archive(good, game=folder / 'none', castaway_game=folder / 'none')
        assert len(reports) == 3 and all(r['changed'] == 1 for r in reports), reports
        failing = folder / 'bad.zip'
        with zipfile.ZipFile(failing, 'w') as archive:
            archive.writestr('castaway/TSData/Res/Materials/Materials.package', fixture_bytes(BAD))
            archive.write(source, 'castaway/TSData/Res/Materials/.Materials.package.source')
        try:
            dbpf_gate.check_archive(failing, game=folder / 'none', castaway_game=folder / 'none')
        except dbpf_gate.GateError as error:
            assert 'FFC68F31' in str(error) or 'complete QFS stream' in str(error)
        else:
            raise AssertionError('archive gate accepted the -8 Materials package')
        # a package without its original on this machine: required in the release build
        with zipfile.ZipFile(folder / 'ui.zip', 'w') as archive:
            archive.write(source, 'overlay/EP9/TSData/Res/UI/ui.package')
        try:
            dbpf_gate.check_archive(folder / 'ui.zip', require_originals=True, game=folder / 'none', castaway_game=folder / 'none')
        except dbpf_gate.GateError as error:
            assert 'is required' in str(error)
        else:
            raise AssertionError('missing original accepted under require_originals')
    print('PASS archive gate: corrected CS/PS/LS runtime entries pass, the -8 Materials package fails, originals required for packaging')


def update_path():
    """The real GameAssets.java: a runtime cache holding the -8 package is replaced by the fixed content version."""
    import check_game_assets
    bad, stock = fixtures()
    with tempfile.TemporaryDirectory(prefix='s2-dbpf-update-') as folder:
        folder = Path(folder)
        fixed_root = folder / 'fixed'
        source = fixture_file(STOCK, folder)
        fix.write_overlay(source, fixed_root / 'Materials.package')
        members = {}
        for edition in EDITIONS:
            members[f'{edition}/TSData/Res/Materials/Materials.package'] = (
                fixture_bytes(BAD), (fixed_root / 'Materials.package').read_bytes())
            members[f'{edition}/TSData/Res/Materials/.Materials.package.source'] = (source.read_bytes(), source.read_bytes())

        def runtime(index):
            path = folder / f'runtime{index}.zip'
            with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as archive:
                for name, pair in sorted(members.items()):
                    archive.writestr(name, pair[index])
            return path

        old, new = runtime(0), runtime(1)
        # build_game_apk.py: runtime.version = sha256 of the archive; reuse_runtime keeps the old archive only when every member is equal
        old_version, new_version = (hashlib.sha256(p.read_bytes()).hexdigest() for p in (old, new))
        assert old_version != new_version
        import stories_editions
        assert stories_editions.reuse_runtime(new, old.read_bytes()) is False and hashlib.sha256(new.read_bytes()).hexdigest() == new_version
        for archive_path, label, expect_bad in ((old, 'old', True), (new, 'new', False)):
            try:
                dbpf_gate.check_archive(archive_path, game=folder / 'none', castaway_game=folder / 'none', log=lambda *a: None)
                assert not expect_bad, f'{label} runtime unexpectedly passes'
            except dbpf_gate.GateError:
                assert expect_bad, f'{label} runtime unexpectedly fails'
        java = r'''
package org.sims2.port;
import java.io.*;
import java.nio.file.*;
import android.content.res.AssetManager;
public class UpdateCheck {
 public static void main(String[] args)throws Exception{
  File files=new File(args[0]);AssetManager assets=new AssetManager();
  File downloads=new File(files.getParentFile(),"player/Downloads");downloads.mkdirs();
  File mod=new File(downloads,"mod.package");Files.write(mod.toPath(),"player-mod".getBytes("UTF-8"));
  assets.version=args[1];assets.zip=Files.readAllBytes(Paths.get(args[2]));
  File root=GameAssets.prepare(assets,files);
  for(String edition:new String[]{"castaway","petstories","lifestories"}){
   String name=edition+"/TSData/Res/Materials/Materials.package";
   Files.copy(root.toPath().resolve(name),Paths.get(args[3],edition+"-installed-old.package"),StandardCopyOption.REPLACE_EXISTING);
  }
  assets.version=args[4];assets.zip=Files.readAllBytes(Paths.get(args[5]));
  File again=GameAssets.prepare(assets,files);
  assert again.equals(root);
  for(String edition:new String[]{"castaway","petstories","lifestories"}){
   String name=edition+"/TSData/Res/Materials/Materials.package";
   Files.copy(root.toPath().resolve(name),Paths.get(args[3],edition+"-installed-new.package"),StandardCopyOption.REPLACE_EXISTING);
   Files.copy(root.toPath().resolve(edition+"/TSData/Res/Materials/.Materials.package.source"),Paths.get(args[3],edition+"-installed-source.package"),StandardCopyOption.REPLACE_EXISTING);
  }
  int opened=assets.opened;GameAssets.prepare(assets,files);assert assets.opened==opened;
  assert new String(Files.readAllBytes(mod.toPath()),"UTF-8").equals("player-mod");
  System.out.println("java installer update done");
 }
}
'''
        base = folder / 'jvm'
        sources = []
        for name, text in (('android/content/res/AssetManager.java', check_game_assets.STUB), ('org/sims2/port/UpdateCheck.java', java)):
            path = base / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding='utf-8')
            sources.append(path)
        jdk = check_game_assets.JDK
        subprocess.run([str(jdk / 'bin/javac.exe'), '--release', '8', '-d', str(base), *map(str, sources),
                        str(ROOT / 'android/app/src/org/sims2/port/GameAssets.java')], check=True)
        files, out = base / 'files', folder / 'out'
        files.mkdir(parents=True)
        out.mkdir()
        subprocess.run([str(jdk / 'bin/java.exe'), '-ea', '-cp', str(base), 'org.sims2.port.UpdateCheck', str(files), old_version, str(old),
                        str(out), new_version, str(new)], check=True, capture_output=True)
        for edition in EDITIONS:
            installed_old, installed_new = out / f'{edition}-installed-old.package', out / f'{edition}-installed-new.package'
            assert installed_old.read_bytes() == fixture_bytes(BAD)
            assert installed_new.read_bytes() == (fixed_root / 'Materials.package').read_bytes()
            assert out.joinpath(f'{edition}-installed-source.package').read_bytes() == source.read_bytes()
            dbpf_gate.check_package(installed_new, f'{edition} installed', original=stock,
                                    expected_changes={SHADOW_KEY: fix.shadow_material(stock.read_all()[SHADOW_KEY])}, exact_unchanged=True)
            expect_gate_failure('installed old', 'complete QFS stream', installed_old, f'{edition} cached -8')
    print('PASS update path: cached -8 package fails the gate, install -r runtime.version (sha256 of runtime.zip) differs, the real GameAssets installer replaces it with the fixed package, player Downloads untouched')


def real_inputs(game_root):
    """Fix every installed CS/PS/LS Materials.package and gate the result against the read-only original."""
    for edition in ('Castaway Stories', 'Pet Stories', 'Life Stories'):
        source = Path(game_root) / edition / 'TSData/Res/Materials/Materials.package'
        if not source.is_file():
            print('SKIP real input (not installed):', source)
            continue
        before = hashlib.sha256(source.read_bytes()).digest()
        original = dbpf.Package(source)
        with tempfile.TemporaryDirectory(prefix='s2-dbpf-real-') as folder:
            output = Path(folder) / 'Materials.package'
            fix.build(source, output, full_package=True)
            report = dbpf_gate.check_package(output, edition, original=original, exact_unchanged=True,
                                             expected_changes={SHADOW_KEY: fix.shadow_material(original.read_all()[SHADOW_KEY])})
            standalone = Path(folder) / 'standalone.package'
            fix.build(source, standalone)
            assert standalone.read_bytes() == (ROOT / 'build/gen114/render/p5-shared-shadow-fix.package').read_bytes() \
                if (ROOT / 'build/gen114/render/p5-shared-shadow-fix.package').is_file() else True
        assert hashlib.sha256(source.read_bytes()).digest() == before
        print(f'PASS real {edition}: {report}')


def apk_gate(apk, expect_fail, require_originals):
    with zipfile.ZipFile(apk) as outer:
        runtime = outer.read('assets/runtime.zip')
    with tempfile.TemporaryDirectory(prefix='s2-dbpf-apk-') as folder:
        path = Path(folder) / 'runtime.zip'
        path.write_bytes(runtime)
        try:
            reports = dbpf_gate.check_archive(path, require_originals=require_originals)
        except dbpf_gate.GateError as error:
            if expect_fail:
                print('EXPECTED FAIL', apk, '->', error)
                return
            raise
    assert not expect_fail, 'gate accepted a package set that was expected to fail'
    for report in reports:
        print('PASS', report)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--apk', type=Path, help='also gate the packages of this APK (assets/runtime.zip)')
    parser.add_argument('--expect-fail', action='store_true', help='with --apk: the gate must reject it (the -8 APK)')
    parser.add_argument('--require-originals', action='store_true', help='with --apk: Legacy/CS originals must be installed')
    parser.add_argument('--make-fixture', type=Path, metavar='APK', help='regenerate tools/fixtures/dbpf_p5 from a -8 APK and exit')
    parser.add_argument('--game-root', type=Path, default=Path('C:/Games/The Sims 2'))
    parser.add_argument('--skip-java', action='store_true', help='skip the JVM update-path test')
    args = parser.parse_args()
    if args.make_fixture:
        make_fixture(args.make_fixture)
        return
    p5_fixture()
    qfs_and_rule()
    writer_modes()
    gate_negatives()
    archive_gate()
    if not args.skip_java:
        update_path()
    real_inputs(args.game_root)
    if args.apk:
        apk_gate(args.apk, args.expect_fail, args.require_originals)
    print('PASS check_dbpf_game_rule')


if __name__ == '__main__':
    main()
