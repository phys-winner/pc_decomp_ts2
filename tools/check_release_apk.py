"""Verify Legacy-only, merged and opt-in Stories production APKs using the packager's SDK and signing key.

Usage: python tools/check_release_apk.py path/to/sims2-both.apk
No device or installed package is accessed.
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import struct
import tempfile
import zipfile
import xml.etree.ElementTree as ET

import build_game_apk as build
import native_graph


CS_MARKER = 'TSData/Res/Sound/Island.package'


def forbidden_build_paths():
    """Byte strings no packed library may contain: the build machine's user name and the
    absolute NDK/SDK/home/project-root paths (both slash spellings), as -ffile-prefix-map
    must have removed them (hooks and glslang asserts used to record the NDK path)."""
    import build_game_apk as build
    tokens = {os.environ.get('USERNAME') or Path.home().name or '',
              str(Path.home())}
    try:
        tokens.update((str(build.NDK), str(build.SDK), str(build.ROOT)))
    except AttributeError:
        pass
    result = set()
    for token in tokens:
        if len(token) >= 6:
            result.update((token.encode('utf-8'), Path(token).as_posix().encode('utf-8')))
    return sorted(result)


def scan_library_bytes(name, data, forbidden):
    for token in forbidden:
        assert token not in data, f'{name}: build-machine path leak ({token[:24].decode("utf-8", "replace")}...)'


def run(*args, binary=False):
    result = subprocess.run([str(a) for a in args], capture_output=True, check=True)
    return result.stdout if binary else result.stdout.decode('utf-8', errors='replace').replace('\r', '')


def activities(tree):
    """Keep the activity's own attributes, excluding child intent-filter attributes."""
    result, current, depth = {}, None, -1
    for line in tree.splitlines():
        element = re.match(r'(\s*)E: (\S+)', line)
        if element:
            indent, tag = len(element[1]), element[2]
            if indent <= depth:
                current = None
            if tag == 'activity':
                current, depth = {}, indent
            continue
        attr = re.match(r'\s*A: android:(\w+)\([^)]*\)="([^"]*)"', line)
        if current is not None and attr and len(line) - len(line.lstrip()) == depth + 2:
            current[attr[1]] = attr[2]
            if attr[1] == 'name':
                name = attr[2]
                if name.startswith('.'):
                    name = 'org.sims2.port' + name
                result[name] = current
    return result


def dex_classes(data):
    """Defined class descriptors, excluding ordinary string references in shared helpers."""
    assert data.startswith(b'dex\n'), 'Invalid DEX header'
    string_count, strings, type_count, types = struct.unpack_from('<4I', data, 56)
    count, classes = struct.unpack_from('<2I', data, 96)
    result = []
    for i in range(count):
        class_index, = struct.unpack_from('<I', data, classes + i * 32)
        assert class_index < type_count, 'Invalid DEX class index'
        string_index, = struct.unpack_from('<I', data, types + class_index * 4)
        assert string_index < string_count, 'Invalid DEX descriptor index'
        offset, = struct.unpack_from('<I', data, strings + string_index * 4)
        while data[offset] & 128:  # Skip UTF-16 length (ULEB128).
            offset += 1
        offset += 1
        result.append(data[offset:data.index(b'\0', offset)].decode('utf-8'))
    return result


def check(apk, legacy_only=False, min_version_code=None, version_name=None):
    assert apk.is_file(), apk
    if version_name is None:
        manifest = ET.parse(build.ROOT / 'android/app/AndroidManifest.xml').getroot()
        version_name = manifest.attrib['{http://schemas.android.com/apk/res/android}versionName']
    assert version_name, 'Expected versionName must be nonempty'
    badging = run(build.TOOLS / 'aapt2.exe', 'dump', 'badging', apk)
    package = re.search(r"^package: name='([^']+)' versionCode='([^']+)' versionName='([^']+)'", badging, re.M)
    assert package and package[1] == 'org.sims2.port' and package[3] == version_name, 'production package/version'
    assert int(package[2]) >= (min_version_code if min_version_code is not None else (11 if legacy_only else 10)), 'production versionCode too low'
    assert 'application-debuggable' not in badging, 'debuggable APK'
    tree = run(build.TOOLS / 'aapt2.exe', 'dump', 'xmltree', apk, '--file', 'AndroidManifest.xml')
    tree = tree.replace('http://schemas.android.com/apk/res/android:', 'android:')
    debug = re.search(r'android:debuggable\([^)]*\)=(false|\(type 0x12\)0x0)\s*$', tree, re.M)
    assert debug, 'manifest debuggable must be explicitly false'
    declared = activities(tree)
    assert 'org.sims2.port.GameActivity' in declared, declared.keys()
    assert declared['org.sims2.port.GameActivity'].get('process', 'org.sims2.port') == 'org.sims2.port'
    if legacy_only:
        assert 'castaway' not in tree.lower(), 'Castaway manifest activity/process/component'
    else:
        assert declared['org.sims2.port.CastawayActivity'].get('process') == ':castaway', declared
    assert 'org.sims2.port.launcher.LauncherActivity' in declared, declared.keys()

    with zipfile.ZipFile(apk) as archive:
        assert archive.testzip() is None, 'APK ZIP CRC'
        names = set(archive.namelist())
        forbidden = forbidden_build_paths()
        for name in sorted(n for n in names if n.startswith('lib/') and n.endswith('.so')):
            with archive.open(name) as entry:
                data = entry.read()
            scan_library_bytes(name, data, forbidden)
        print(f'PASS {sum(n.startswith("lib/") and n.endswith(".so") for n in names)} packed libraries carry no build-machine paths')
        spec = json.loads(archive.read('assets/launcher/port.json'))
        games = {d['id']: d for d in spec['distributions']}
        stories = set(games) - {'legacy', 'castaway'}
        if legacy_only:
            assert set(games) == {'legacy'}, games.keys()
        else:
            assert {'legacy', 'castaway'}.issubset(games) and stories.issubset({'petstories', 'lifestories'}), games.keys()
        assert games['legacy']['activity'] == 'org.sims2.port.GameActivity'
        if legacy_only:
            assert not any('castaway' in n.lower() for n in names), 'Castaway APK entry'
            assert 'castaway' not in json.dumps(spec).lower(), 'Castaway launcher configuration'
            for name in names:
                if re.fullmatch(r'classes[0-9]*\.dex', name):
                    assert not any(c.startswith(('Lorg/sims2/port/CastawayActivity;', 'Lorg/sims2/port/CastawayActivity$'))
                                   for c in dex_classes(archive.read(name))), 'CastawayActivity class in DEX'
        else:
            assert games['castaway']['activity'] == 'org.sims2.port.CastawayActivity'
            cs_part, = games['castaway']['parts']
            assert cs_part['marker'] == CS_MARKER and CS_MARKER in cs_part['required'], cs_part
            assert 'TSData/Res/Config/globalProps.xml' in cs_part['required'], 'old Config path compatibility'
        with zipfile.ZipFile(io.BytesIO(archive.read('assets/runtime.zip'))) as runtime:
            assert runtime.testzip() is None, 'runtime ZIP CRC'
            if legacy_only:
                assert not any('castaway' in n.lower() or 'csconfig' in n.lower() for n in runtime.namelist()), 'Castaway runtime/config overlay'
            else:
                for folder in ('Config', 'CSConfig'):
                    for filename in ('globalProps.xml', 'Graphics Rules.sgr'):
                        path = f'castaway/TSData/Res/{folder}/{filename}'
                        assert runtime.getinfo(path).file_size > 0, path
        for abi, prefix in (('arm64-v8a', 'assets/native/'), ('armeabi-v7a', 'assets/native/armeabi-v7a/')):
            assert any(n.startswith(f'lib/{abi}/') and n.endswith('.so') for n in names), abi
            rows = [line.split() for line in archive.read(prefix + 'index.txt').decode('ascii').splitlines()]
            expected_engines = {'libsims2.so'} | ({'libsimsps.so'} if 'petstories' in stories else set()) | ({'libsimsls.so'} if 'lifestories' in stories else set())
            if native_graph.has_manifest(archive, prefix):
                from verify_stories_edition_apk import validate_chunks
                with tempfile.TemporaryDirectory(prefix='sims2-release-graph-') as graph_work:
                    graph = native_graph.check_archive(archive, 'arm32' if abi == 'armeabi-v7a' else 'arm64', prefix, graph_work, validate_chunks)
                expected_roots = {'legacy': 'libsims2.so'}
                if not legacy_only: expected_roots['castaway'] = graph['roots'].get('castaway', '')
                for edition in stories: expected_roots[edition] = 'libsimsps.so' if edition == 'petstories' else 'libsimsls.so'
                assert graph['roots'] == expected_roots and all(graph['roots'].values()), 'Native graph selected editions/roots'
                print(f'PASS {abi} complete native graph: {len(graph["modules"])} modules, generation {graph["generation"]}')
            else:
                assert len(rows) == len(expected_engines) and {row[0] for row in rows} == expected_engines, (abi, rows)
            engines = [row for row in rows if row and row[0] == 'libsims2.so']
            assert len(engines) == 1 and len(engines[0]) == 5, (abi, engines)
            row, digest, size = engines[0], hashlib.sha256(), 0
            assert int(row[3]) > 0 and sum(map(int, row[4].split(','))) == archive.getinfo(prefix + row[0] + '.xz').file_size
            with tempfile.TemporaryDirectory(prefix='sims2-release-engine-') as tmp:
                packed = Path(tmp) / 'engine.xz'
                with archive.open(prefix + 'libsims2.so.xz') as source, packed.open('wb') as out:
                    while chunk := source.read(1 << 20):
                        out.write(chunk)
                with subprocess.Popen([build.xz_tool(), '-dc', str(packed)], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as decoder:
                    first, tail = b'', b''
                    # Check module symbols plus resolver diagnostics retained after stripping.
                    forbidden = (b'castaway_', b'castaway_run', b'castaway_enter',
                                 b'Castaway resolver ', b'[castaway-resolver]')
                    while chunk := decoder.stdout.read(1 << 20):
                        if not first:
                            first = chunk[:20]
                        if legacy_only:
                            scan = tail + chunk
                            assert not any(marker in scan for marker in forbidden), f'{abi}: Castaway engine module'
                            tail = scan[-256:]
                        digest.update(chunk)
                        size += len(chunk)
                    errors = decoder.stderr.read()
                    assert decoder.wait() == 0, errors
                assert first[:6] == (b'\x7fELF\x01\x01' if abi == 'armeabi-v7a' else b'\x7fELF\x02\x01'), (abi, first)
                assert int.from_bytes(first[18:20], 'little') == (40 if abi == 'armeabi-v7a' else 183), (abi, first)
            assert size == int(row[1]) and digest.hexdigest() == row[2], (abi, size, digest.hexdigest(), row)
            support = prefix + 'libsimssupport.so.xz'
            if support in names:
                with tempfile.TemporaryDirectory(prefix='sims2-release-support-') as support_tmp:
                    support_packed = Path(support_tmp) / 'support.so.xz'
                    with archive.open(support) as source, support_packed.open('wb') as out:
                        while chunk := source.read(1 << 20):
                            out.write(chunk)
                    with subprocess.Popen([build.xz_tool(), '-dc', str(support_packed)], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as decoder:
                        support_data, _ = decoder.communicate()
                        assert decoder.wait() == 0, _
                scan_library_bytes(support, support_data, forbidden_build_paths())
            print(f'PASS {abi} decoded engine {size} bytes sha256 {digest.hexdigest()}')

    if stories:
        # Lazy import avoids the verifier's shared manifest/DEX parser import cycle.
        import verify_stories_edition_apk as verifier
        with tempfile.TemporaryDirectory(prefix='sims2-release-stories-') as temporary:
            proof = verifier.check(apk, Path(temporary))
        assert not proof['internal_development'], 'Production Stories must not use a dev-single-ABI exception'
        expected = {(edition, abi) for edition in stories for abi in ('arm64', 'arm32')}
        assert {(row['edition'], row['abi']) for row in proof['receipts']} == expected, 'Both Stories ABI receipts required'
        assert all(row['bootstrap'] == '1' and row['arm32Ready'] == '1' for row in proof['receipts']), 'Every Stories engine must be ready'
        print('PASS Stories entries/private owners, both ABI engines/receipts, contracts, helper libraries and exact chunk hashes')

    certificate = run(build.TOOLS / 'apksigner.bat', 'verify', '--verbose', '--print-certs', apk)
    assert re.search(r'^Number of signers: 1$', certificate, re.M), certificate
    actual = set(re.findall(r'certificate SHA-256 digest: ([0-9a-fA-F]+)', certificate))
    assert len(actual) == 1, certificate
    key = run(build.JAVA_HOME / 'bin/keytool.exe', '-J-Duser.language=en', '-J-Duser.country=US',
              '-list', '-v', '-keystore', build.ROOT / 'build/android/debug.keystore', '-storepass', 'android')
    expected = re.findall(r'SHA256:\s*([0-9A-Fa-f:]+)', key)
    assert len(expected) == 1 and next(iter(actual)).lower() == expected[0].replace(':', '').lower(), 'project signing certificate'
    run(build.TOOLS / 'zipalign.exe', '-c', '-P', '16', '4', apk)
    print('PASS package/version, nondebuggable, activities/process, distributions/identity, both ABIs, '
          + ('Legacy-only runtime/engines/DEX, ' if legacy_only else 'CS overlays, ')
          + 'project signer, 16 KiB zipalign')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('apk', type=Path)
    parser.add_argument('--legacy-only', action='store_true', help='Reject Castaway manifest, launcher, runtime, native module and activity DEX')
    parser.add_argument('--min-version-code', type=int, help='Minimum accepted production versionCode')
    parser.add_argument('--version-name', help='Expected versionName (default: source AndroidManifest.xml)')
    args = parser.parse_args()
    check(args.apk.resolve(), legacy_only=args.legacy_only, min_version_code=args.min_version_code, version_name=args.version_name)


if __name__ == '__main__':
    main()
