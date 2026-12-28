"""Register-sync acceptance census, PGO hash coverage and ARM object sizes.

Focused compiler probes only; complete engines must use dev/build.sh.
"""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
import io
import hashlib
import json
from pathlib import Path
import re
import subprocess
import time

from elftools.elf.elffile import ELFFile
import build_android as B
import register_sync as R
from test_register_sync import EDITIONS, SUPPORT

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'build/gen153/perf/regsync2'
PROFILE = ROOT / 'build/gen153/perf/pgo/legacy-v1.profdata'


def census_file(row):
    filename, hot = row
    path = Path(filename); original = path.read_bytes(); data = B.localize_registers(original)
    _, report = R.apply(data, hot, '1')
    report['source_sha256'] = hashlib.sha256(original).hexdigest()
    return path.name, report


def census(jobs, hot_dir=None, support_only=False):
    identity = R.fingerprint()
    report = {'_qualification': {'fingerprint': identity}}
    for edition, (directory, listing) in EDITIONS.items():
        path = ROOT / listing
        if hot_dir and (hot_dir / (edition + '.hot.txt')).is_file(): path = hot_dir / (edition + '.hot.txt')
        if not path.is_file():
            report[edition] = {'missing_hot_list': listing}; continue
        listing_bytes = path.read_bytes()
        hot = set(listing_bytes.decode('utf-8').split())
        directories=SUPPORT.get(edition,()) if support_only else (directory,)
        files = [p for folder in directories for p in sorted((ROOT / folder).glob('*.c')) if p.name != 'recomp_dispatch.c']
        data = {'bodies': 0, 'refused': [], 'counts': {}, 'files': {}}
        with ProcessPoolExecutor(min(jobs, 8)) as executor:
            for name, result in executor.map(census_file, ((str(p), hot) for p in files)):
                data['bodies'] += result['bodies']; data['refused'] += result['refused']; data['files'][name] = result
                for k, v in result['counts'].items(): data['counts'][k] = data['counts'].get(k, 0) + v
        total = data['bodies'] + len(data['refused'])
        data['refused_percent'] = 100 * len(data['refused']) / max(total, 1)
        data['hot_sha256'] = hashlib.sha256(listing_bytes).hexdigest()
        assert path.read_bytes() == listing_bytes, 'Hot list changed during census'
        report[edition] = data
        print(edition, 'accepted', data['bodies'], 'refused', len(data['refused']), f'{data["refused_percent"]:.3f}%', data['counts'], flush=True)
    assert identity == R.fingerprint(), 'Tool changed during census'
    (OUT / ('census-support.json' if support_only else 'census.json')).write_text(json.dumps(report, indent=1) + '\n', encoding='utf-8')
    return report


def compile_probes(count, jobs):
    hot = set((ROOT / 'build/pgo/hot-functions.txt').read_text(encoding='utf-8').split())
    candidates = []
    for path in sorted((ROOT / 'generated/sims2-x86').glob('sims2_*.c')):
        names = {m[1].decode() for m in R.FUNCTION.finditer(path.read_bytes())}
        if names & hot: candidates.append((len(names & hot), path))
    candidates.sort(key=lambda row: (-row[0], row[1].name))
    files = [p for _, p in candidates[:count]]
    B.HOT_FUNCTIONS = frozenset(hot); B.OUT = OUT / 'compile-staging'
    staged = []
    for path in files:
        before, extra = B.override_source(path, local_xmm=True)
        text, report = R.apply(before.read_bytes(), hot, '1')
        after = OUT / 'compile-on' / path.name; after.parent.mkdir(parents=True, exist_ok=True); after.write_bytes(text)
        staged.append((before, after, extra, report))
    base = ['-fno-strict-aliasing', '-fwrapv', '-fvisibility=hidden', '-fPIC', '-ffp-contract=off', '-fno-math-errno', '-g0', '-ffunction-sections', '-O2', '-w',
            '-DRECOMP_GENERATED_CODE', '-DRECOMP_LOCAL_REGS', '-DRECOMP_PLAIN_MEMORY', '-Iandroid/runtime', '-Igenerated/sims2-x86', '-Iandroid/host',
            '-fno-asynchronous-unwind-tables', '-fno-unwind-tables', '-mllvm', '-enable-machine-outliner=never']
    prof = ['-fprofile-instr-use=' + PROFILE.as_posix()]
    report = {'transform_fingerprint': R.fingerprint(), 'files': [p.name for p in files], 'profile': str(PROFILE.relative_to(ROOT)), 'pgo': [], 'size': {}}

    def pgo(row):
        before, after, extra, _ = row
        sets, errors = [], []
        for source in (before, after):
            command = [str(B.CLANG), '--target=aarch64-linux-android29', *base, *extra, *prof, '-O1', '-Xclang', '-disable-llvm-passes', '-S', '-emit-llvm', str(source), '-o', '-']
            result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=180)
            if result.returncode: raise RuntimeError(source.name + result.stderr[-2500:])
            ids = set(re.findall(r'^!(\d+) = !\{!"function_entry_count", i64 \d+', result.stdout, re.M))
            valid = set()
            for m in re.finditer(r'^define [^\n]*@(\w+)\([^\n]*', result.stdout, re.M):
                metadata = re.search(r'!prof !(\d+)', m[0])
                if metadata and metadata[1] in ids: valid.add(m[1])
            sets.append(valid); errors.append(result.stderr[-1000:])
        return {'file': before.name, 'before': sorted(sets[0]), 'after': sorted(sets[1]), 'equal': sets[0] == sets[1], 'diagnostics': errors}

    with ThreadPoolExecutor(min(jobs, 8)) as executor:
        for result in executor.map(pgo, staged[:5]):
            report['pgo'].append(result); print('PGO', result['file'], len(result['before']), len(result['after']), result['equal'], flush=True)
    (OUT / 'compile.json').write_text(json.dumps(report, indent=1) + '\n', encoding='utf-8')

    def obj(row):
        abi, state, source, extra = row
        output = OUT / 'objects' / abi / state / (source.stem + '.o'); output.parent.mkdir(parents=True, exist_ok=True)
        flags = ['--target=aarch64-linux-android29', '-fsplit-machine-functions'] if abi == 'arm64' else ['--target=armv7a-linux-androideabi29', '-mthumb', '-mfpu=neon', '-fmax-type-align=1']
        command = [str(B.CLANG), *flags, *base, *extra, *prof, '-c', str(source), '-o', str(output)]
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=300)
        if result.returncode: raise RuntimeError(source.name + result.stderr[-2500:])
        elf = ELFFile(io.BytesIO(output.read_bytes()))
        size = sum(s['sh_size'] for s in elf.iter_sections() if s['sh_flags'] & 4)
        return abi, state, source.name, size

    tasks = [(abi, state, row[index], row[2]) for abi in ('arm64', 'arm32') for state, index in (('off', 0), ('on', 1)) for row in staged]
    with ThreadPoolExecutor(min(jobs, 8)) as executor:
        for abi, state, name, size in executor.map(obj, tasks):
            report['size'].setdefault(abi, {}).setdefault(state, {})[name] = size
    for abi in ('arm64', 'arm32'):
        sizes = report['size'][abi]; sizes['totals'] = {s: sum(sizes[s].values()) for s in ('off', 'on')}
        print('text', abi, sizes['totals'], flush=True)
    (OUT / 'compile.json').write_text(json.dumps(report, indent=1) + '\n', encoding='utf-8')
    assert report['transform_fingerprint'] == R.fingerprint(), 'Tool changed during measurements'
    assert all(r['equal'] for r in report['pgo']), 'PGO valid-profile sets differ'
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--support-only', action='store_true')
    parser.add_argument('--hot-dir', type=Path)
    parser.add_argument('--census', action='store_true')
    parser.add_argument('--compile', type=int, default=0, metavar='FILES')
    parser.add_argument('--jobs', type=int, default=4)
    args = parser.parse_args(); OUT.mkdir(parents=True, exist_ok=True); started = time.time()
    if args.census: census(args.jobs, args.hot_dir, args.support_only)
    if args.compile: compile_probes(args.compile, args.jobs)
    print('seconds', round(time.time() - started, 1))


if __name__ == '__main__': main()
