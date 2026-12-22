"""Host check: every native module is stored ONCE on the device (shared lib/ directory per generation).

Models the layout and migration rules of android/app/src/org/sims2/port/NativeGraph.java and runs the real Java cache
on the fixture graph of check_native_graph.py. Fails on the old (v2) layout: objects/ plus one directory of copies per
edition root. Also usable on a device listing:  find native-v2 -type f -exec sha256sum {} +  > listing.txt
    python tools/check_native_dedup.py --listing listing.txt
"""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_native_graph as base

ROOT = Path(__file__).resolve().parents[1]
GEN = r'[a-f0-9]{64}'


def violations(entries):
    """entries: [(sha256, path relative to native-v2, 'a/b/c')]. Returns the list of rule violations."""
    bad, seen, gens = [], {}, {}
    for sha, rel in entries:
        parts = rel.replace('\\', '/').strip('./').split('/')
        if parts[-1] in ('prepare.lock', 'inuse.lock'):
            continue
        if sha in seen:
            bad.append('R1 duplicate content %s: %s and %s' % (sha[:12], seen[sha], rel))
        seen.setdefault(sha, rel)
        if len(parts) < 4 or not re.fullmatch(GEN, parts[0]) or parts[1] not in ('arm64-v8a', 'armeabi-v7a'):
            bad.append('R0 unexpected path ' + rel)
            continue
        gens.setdefault(parts[1], set()).add(parts[0])
        if 'objects' in parts[2:-1]:
            bad.append('R2 objects/ store (old layout): ' + rel)
        elif re.fullmatch(r'lib[\w+.-]+\.so(-dev-[a-f0-9]{64})?', parts[2]) and len(parts) > 3:
            bad.append('R3 per-edition directory of copies (old layout): ' + rel)
        elif parts[2] != 'lib' and not parts[2].startswith('dev-'):
            bad.append('R4 file outside lib/ or dev-*/: ' + rel)
        if re.search(r'\.(part|staging|obsolete-[\w-]+)(/|$)', rel):
            bad.append('R5 interrupted-extraction leftover: ' + rel)
    for abi, names in gens.items():
        if len(names) > 1:
            bad.append('R6 more than one generation for %s after start: %d' % (abi, len(names)))
    return bad


def scan(directory):
    entries = []
    for path in sorted(directory.rglob('*')):
        if path.is_file() and not path.is_symlink():
            entries.append((hashlib.sha256(path.read_bytes()).hexdigest(), path.relative_to(directory).as_posix()))
    return entries


def old_layout(files, manifest, payloads):
    """Writes what test9 left on the phone: objects/<sha>.so plus a directory of full copies per root."""
    g = base.graph.parse(manifest.read_bytes())
    gen = hashlib.sha256(manifest.read_bytes()).hexdigest()
    abi = files / 'native-v2' / gen / g['abi']
    (abi / 'objects').mkdir(parents=True)
    (files / 'native-v2' / gen / 'inuse.lock').write_bytes(b'')
    for name, mod in g['modules'].items():
        shutil.copy(payloads / name, abi / 'objects' / (mod['sha256'] + '.so'))
    for root in g['roots'].values():
        for mod in base.graph.closure(g, root):
            (abi / root).mkdir(exist_ok=True)
            shutil.copy(payloads / mod, abi / root / mod)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--listing', type=Path, help='device output of `sha256sum` over native-v2 (paths relative to native-v2)')
    args = parser.parse_args()
    if args.listing:
        entries = []
        for line in args.listing.read_text(encoding='utf-8').splitlines():
            m = re.match(r'([a-f0-9]{64})\s+\*?(.+)$', line.strip())
            if m:
                entries.append((m.group(1), m.group(2).removeprefix('native-v2/').removeprefix('./')))
        bad = violations(entries)
        print('\n'.join(bad) if bad else 'PASS device layout: %d files, every content once' % len(entries))
        return 1 if bad else 0

    # 1. The rule model must reject the old layout and accept the new one (self-test of the checker).
    work = ROOT / 'build' / 'native-dedup-check'
    work.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix='run-', dir=work))
    classes = run / 'classes'
    classes.mkdir()
    java_home = os.environ.get('JAVA_HOME')
    javac = str(Path(java_home) / 'bin/javac.exe') if java_home else shutil.which('javac')
    java = str(Path(java_home) / 'bin/java.exe') if java_home else shutil.which('java')
    subprocess.run([javac, '-encoding', 'UTF-8', '-d', str(classes), str(ROOT / 'android/app/src/org/sims2/port/NativeGraph.java'),
                    str(ROOT / 'tools/fixtures/native_graph/NativeGraphCheck.java')], check=True)
    manifest, payloads, _ = base.fixture(run / 'v1')
    old = run / 'old-files'
    old_layout(old, manifest, payloads)
    old_bad = violations(scan(old / 'native-v2'))
    assert any(v.startswith('R1') for v in old_bad) and any(v.startswith('R2') for v in old_bad) \
        and any(v.startswith('R3') for v in old_bad), old_bad
    print('PASS model rejects the old duplicating layout (%d violations, first: %s)' % (len(old_bad), old_bad[0]))

    def call(files, selected, sources, log):
        return [java, '-ea', '-cp', str(classes), 'org.sims2.port.NativeGraphCheck', 'prepare', str(selected), str(files), str(sources), str(log)]

    # 2. Migration: the same build (code-only update) over the old layout decodes nothing and leaves one copy.
    log = run / 'migrate.log'
    subprocess.run(call(old, manifest, payloads, log), check=True)
    assert not log.exists(), 'migration must not decode: ' + log.read_text()
    bad = violations(scan(old / 'native-v2'))
    assert not bad, bad
    print('PASS migration of the old layout: 0 modules decoded, 4 editions-worth of copies removed, rules R1-R6 hold')

    # 3. Cold start, then an update that changes ONE module: only that module is decoded, the old generation goes away.
    files = run / 'files'
    log1, log2 = run / 'cold.log', run / 'update.log'
    subprocess.run(call(files, manifest, payloads, log1), check=True)
    assert len(log1.read_text().split()) == 4
    manifest3, payloads3, _ = base.fixture(run / 'v3', 2, {'libsimsps.so'})
    subprocess.run(call(files, manifest3, payloads3, log2), check=True)
    assert log2.read_text().split() == ['libsimsps.so'], log2.read_text()
    bad = violations(scan(files / 'native-v2'))
    assert not bad, bad
    print('PASS update re-extracts only the changed module (libsimsps.so); old generation removed; every content once')

    # 3b. The real device case: an old-layout generation of the previous build, an update that changes one module.
    files2, log3 = run / 'files2', run / 'migrate-update.log'
    old_layout(files2, manifest, payloads)
    subprocess.run(call(files2, manifest3, payloads3, log3), check=True)
    assert log3.read_text().split() == ['libsimsps.so'], log3.read_text()
    bad = violations(scan(files2 / 'native-v2'))
    assert not bad, bad
    print('PASS old layout of the previous build + update: unchanged modules adopted by rename, one module decoded, old tree gone')

    # 4. Source rules.
    source = (ROOT / 'android/app/src/org/sims2/port/NativeGraph.java').read_text(encoding='utf-8')
    assert source.count('createLink') == 1 and source.index('createLink') > source.index('validDevelopmentBundle(destination,required,root,dev,devBytes)) {'), 'links only in the development bundle'
    assert 'Files.move(part.toPath(),target.toPath(),StandardCopyOption.ATOMIC_MOVE)' in source and 'sync.getFD().sync()' in source
    assert 'cleanupOldLayout(cache,abiDir)' in source and 'adopt(cache,abiDir,shared)' in source
    elf = (ROOT / 'tools/native_graph.py').read_text(encoding='utf-8')
    assert 'asset-extracted dependencies require ORIGIN RUNPATH' in elf, 'same-directory resolution relies on ORIGIN RUNPATH'
    print('PASS source rules (atomic rename, fsync, no links in production, migration present, ORIGIN runpath enforced at pack time)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
