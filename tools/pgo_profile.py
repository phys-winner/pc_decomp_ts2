"""Does a PGO profile still belong to the code that is being compiled?

Clang matches a profile record to a function by a hash of its control flow and drops the
record silently when the lifter or a build hook changed the function (the lifted code is built
with -w). The Legacy profile of October 2026 rotted that way: by December 0.2 % of the frame
time ran in functions with a valid record. The module builds call verify() with their real
compile jobs; it compiles the files of the hottest profiled functions to IR and requires that
at least `minimum` of those functions keep their counts.

PGO_STALE=allow turns the error into a warning (retraining needs an engine to run).
"""
import hashlib
import json
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TOP = re.compile(r"^\s+(\S+), max count = (\d+)", re.M)
DEFINITION = re.compile(rb"^void (\w+)\(void\) \{\r?$", re.M)
ENTRY = re.compile(r'^!(\d+) = !\{!"function_entry_count", i64 (\d+)\}', re.M)


def hottest(profdata_exe, profile, count):
    """The functions with the largest block counts, hottest first."""
    text = subprocess.run([str(profdata_exe), "show", f"--topn={count}", str(profile)], capture_output=True, text=True,
                          check=True).stdout
    return [name.split(";")[-1] for name, _ in TOP.findall(text)]


def counted(clang, source, flags, root):
    """The functions of one translation unit whose profile record was accepted."""
    drop = {"-c", "-w"}
    command = [str(clang), *[f for f in flags if f not in drop], "-w", "-Xclang", "-disable-llvm-passes", "-S", "-emit-llvm",
               str(source), "-o", "-"]
    result = subprocess.run(command, cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode:
        raise RuntimeError(f"{source}: clang failed ({result.returncode}, 0x{result.returncode & 0xFFFFFFFF:08X}): {result.stderr[-1500:]}")
    entries = dict(ENTRY.findall(result.stdout))
    found = set()
    for match in re.finditer(r"^define [^\n]*@(\w+)\([^\n]*", result.stdout, re.M):
        record = re.search(r"!prof !(\d+)", match.group(0))
        if record and record.group(1) in entries:
            found.add(match.group(1))
    return found


def profile_functions(profdata_exe, profile):
    """All global lifted records, including zero-count records; helpers cannot supply edition coverage."""
    text = subprocess.run([str(profdata_exe), 'show', '--all-functions', str(profile)],
                          capture_output=True, text=True, check=True).stdout
    return set(re.findall(r'^  (sub_[0-9A-Fa-f]{8}(?:_lifted)?):\s*$', text, re.M))


def edition_functions(root, edition):
    directories = {'legacy':'generated/sims2-x86', 'castaway':'generated/castaway-x86',
                   'PS':'generated/petstories/petstories-x86', 'LS':'generated/lifestories/lifestories-x86'}
    names = set()
    for path in (Path(root)/directories[edition]).glob('*.c'):
        names.update(n.decode() for n in re.findall(rb'^void (sub_[0-9A-Fa-f]{8})(?:_lifted)?\(void\) \{', path.read_bytes(), re.M))
    if not names: raise RuntimeError('No generated functions for PGO edition '+edition)
    return names


def verify(clang, profdata_exe, profile, jobs, root, receipt, workers=12, count=150, minimum=0.9, log=print, edition=None):
    """Verify all supplied jobs' hottest functions; edition coverage also counts absent records as stale."""
    import time
    started=time.monotonic()
    receipt = Path(receipt)
    defined={}; sources=[]
    # Keep one TU in memory at a time; the former texts list retained the entire lifted image.
    for index,(source,flags) in enumerate(jobs):
        source=Path(source);sources.append((source,flags))
        defined.update((n.decode(),index) for n in DEFINITION.findall(source.read_bytes()))
    expected=edition_functions(root,edition) if edition else set(defined)
    records=profile_functions(profdata_exe,profile)
    present={n for n in expected if n in records or n+'_lifted' in records}
    coverage=len(present)/len(expected) if expected else 0.0
    # Measured real new profiles: complete generated-name coverage; 99% permits only a small native override tail.
    coverage_minimum=0.99
    if coverage < coverage_minimum:
        raise SystemExit(f'[pgo] {edition or "module"}: profile records cover {len(present)}/{len(expected)} functions ({coverage:.2%}), need {coverage_minimum:.0%}; missing expected records are stale')
    hot=hottest(profdata_exe,profile, max(count*40,6000))
    # An edition cannot pass using IJL, helpers, or another edition's functions.
    wanted=[n for n in hot if n in defined and n.removesuffix('_lifted') in expected][:count]
    where={}
    digest=hashlib.sha256(Path(profile).read_bytes()+Path(__file__).read_bytes())
    digest.update(json.dumps([edition,sorted(expected),wanted]).encode())
    with Path(clang).open('rb') as stream:digest.update(hashlib.file_digest(stream,'sha256').digest())
    for folder in ('android/runtime','android/host'):
        for header in sorted((Path(root)/folder).rglob('*.h')):
            digest.update(header.relative_to(root).as_posix().encode()+b'\0')
            digest.update(hashlib.sha256(header.read_bytes()).digest())
    for index in sorted({defined[n] for n in wanted if n in defined}):
        source,flags=sources[index]
        digest.update(hashlib.sha256(source.read_bytes()).digest()+json.dumps(flags).encode())
        where[source]=(flags,{n for n in wanted if defined.get(n)==index})
    key=digest.hexdigest()
    prepared=time.monotonic()
    old=json.loads(receipt.read_text(encoding='utf-8')) if receipt.is_file() else {}
    if old.get('key')==key:
        share,stale=old['share'],old['stale']
    else:
        with ThreadPoolExecutor(min(workers,int(os.environ.get('FULL_JOBS','4')))) as pool:
            valid=set().union(set(),*pool.map(lambda item:counted(clang,item[0],item[1][0],root)&item[1][1],where.items()))
        stale=[n for n in wanted if n not in valid]
        share=1-len(stale)/len(wanted) if wanted else 0.0
        receipt.parent.mkdir(parents=True,exist_ok=True)
        receipt.write_text(json.dumps(dict(key=key,share=share,stale=stale,edition=edition,
            expected_functions=len(expected),profile_functions=len(present),coverage=coverage,
            wanted=len(wanted),translation_units=len(where),prepare_seconds=round(prepared-started,2),
            ir_seconds=round(time.monotonic()-prepared,2)),indent=1)+'\n',encoding='utf-8')
    text=f'[pgo] {Path(profile).name}: {share:.0%} of {len(wanted)} hottest {edition or "module"} functions match; edition records {coverage:.2%}; {len(where)} IR TUs, {time.monotonic()-started:.1f}s'
    if share<minimum:
        text+='; stale: '+', '.join(stale[:6])+'. Retrain the profile'
        if os.environ.get('PGO_STALE')!='allow':raise SystemExit(text)
    log(text,flush=True)
    return share
