"""Release PGO preflight: all four editions, both ABIs, IR only; no objects or links.

Run without arguments at the freeze, before cold sharing. --plan checks required inputs.
The maintained builders prepare three deterministic hot translation units per edition.
All generated edition names are compared with the profile records (IJL excluded), then
the sampled TUs undergo normal IR verification. A sentinel stops before native objects.
Normal module builds retain their full job preparation and hottest-150 IR verification.
"""
import argparse
import json
import os
import re
import time
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
PROFILES = ('legacy.profdata', 'castaway.hot.txt', 'petstories.profdata', 'petstories.hot.txt',
            'lifestories.profdata', 'lifestories.hot.txt')


class ProfileChecked(Exception):
    pass


def probe(edition, abi):
    import build_android as build
    import pgo_profile
    import common_functions
    import share_lifted_build
    started = time.monotonic()
    folders={'legacy':'generated/sims2-x86','castaway':'generated/castaway-x86','petstories':'generated/petstories/petstories-x86','lifestories':'generated/lifestories/lifestories-x86'}
    directory=ROOT/folders[edition]
    import stories_pgo_transfer
    profile=stories_pgo_transfer.directory(ROOT)/('legacy.profdata' if edition in ('legacy','castaway') else edition+'.profdata')
    hot=pgo_profile.hottest(build.TOOLCHAIN/'bin/llvm-profdata.exe',profile,6000)
    rank={name.removesuffix('_lifted'):i for i,name in enumerate(hot)}
    ranked=[]
    for path in directory.glob('*.c'):
        positions=[rank[n.decode()] for n in pgo_profile.DEFINITION.findall(path.read_bytes()) if n.decode() in rank]
        if positions:ranked.append((min(positions),path.name,path))
    selected=[path for _,_,path in sorted(ranked)[:3]]
    if not selected:raise RuntimeError('No hot generated translation units for '+edition)
    print('sample',edition,abi,[p.name for p in selected],'selection seconds',round(time.monotonic()-started,2),flush=True)
    if edition=='petstories':out=ROOT/'build/g153-preflight-petstories'/abi
    elif edition=='lifestories':out=ROOT/'build/gen101/ls3/release-pgo-preflight'/abi
    else:out=ROOT/'build/gen153/full/prep/pgo'/(abi+'-'+edition)
    out.mkdir(parents=True, exist_ok=True)
    original = pgo_profile.verify
    verified = []

    def checked(*args, **kwargs):
        # A release preflight cannot waive stale profiles through an inherited setting.
        print('builder sample preparation seconds',round(time.monotonic()-started,2),flush=True)
        share = original(*args, **kwargs)
        verified.append(share)
        raise ProfileChecked()

    def forbidden(*args, **kwargs):
        raise RuntimeError('PGO preflight reached native object compilation')

    # Guard the subprocess boundary as well: -S -emit-llvm is the only allowed clang job.
    execute = subprocess.run

    def guarded(command, *args, **kwargs):
        name = Path(str(command[0])).name.lower()
        if name in ('clang.exe', 'clang++.exe', 'clang', 'clang++'):
            if '-emit-llvm' not in command or '-S' not in command or '-c' in command:
                raise RuntimeError('PGO preflight refused a non-IR compiler command')
        if name in ('ld.lld.exe', 'llvm-ar.exe', 'lld-link.exe'):
            raise RuntimeError('PGO preflight refused a link/archive command')
        return execute(command, *args, **kwargs)

    read_text=Path.read_text
    def sample_report(path,*args,**kwargs):
        text=read_text(path,*args,**kwargs)
        if edition in ('petstories','lifestories') and path.name=='report.json' and path.parent in (directory,directory.parent/'ijl15-x86'):
            report=json.loads(text);report['sources']=[p.name for p in selected] if path.parent==directory else [];return json.dumps(report)
        return text
    with mock.patch.object(Path,'read_text',sample_report), \
         mock.patch.object(build,'generated_sources',lambda:list(selected)), \
         mock.patch.object(pgo_profile, 'verify', checked), \
         mock.patch.object(build, 'compile_one', forbidden), \
         mock.patch.object(share_lifted_build, 'enabled', lambda: False), \
         mock.patch.object(common_functions, 'disabled_reason', lambda **kw: 'release PGO preflight'), \
         mock.patch.object(subprocess, 'run', guarded):
        try:
            if edition in ('legacy', 'castaway'):
                sys.argv = ['tools/build_android.py', '--abi', abi, '--shared', '--jobs', '4',
                            '--output', str(out), '--no-castaway' if edition == 'legacy' else '--castaway-only',
                            '--pgo-use', str(profile)]
                build.main()
            else:
                from petstories_build import configure_abi
                configure_abi(build, abi)
                if edition == 'petstories':
                    from build_petstories_module import compile_module
                else:
                    from build_lifestories_module import compile_module
                compile_module(build, SimpleNamespace(abi=abi, output=out, jobs=4))
        except ProfileChecked:
            pass
        else:
            raise RuntimeError('Builder returned without checking its profile')
    assert len(verified) == 1
    (out / 'verified.json').write_text(json.dumps(dict(edition=edition, abi=abi, share=verified[0],
        native_objects_compiled=0, linked=False, sampled_translation_units=[p.name for p in selected],seconds=round(time.monotonic()-started,2)))+'\n', encoding='utf-8')
    print(edition, abi, 'PGO PASS; no native objects or link', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', action='store_true')
    parser.add_argument('--probe', choices=('legacy', 'castaway', 'petstories', 'lifestories'))
    parser.add_argument('--abi', choices=('arm32', 'arm64'))
    args = parser.parse_args()
    os.chdir(ROOT)
    missing = [n for n in PROFILES if not (ROOT/'build/pgo'/n).is_file() or not (ROOT/'build/pgo'/n).stat().st_size]
    if missing:
        raise SystemExit('PGO freeze inputs missing/empty: '+', '.join(missing))
    os.environ.pop('PGO_STALE', None)
    os.environ.pop('STORIES_PGO', None)
    os.environ.pop('STORIES_PGO_PS', None)
    os.environ.pop('STORIES_PGO_LS', None)
    os.environ['RECOMP_REG_SYNC']=os.environ.get('FULL_REG_SYNC','0')
    os.environ.setdefault('RECOMP_CROSS_PGO', '1')
    os.environ.update(RECOMP_SHARE_LIFTED='0', RECOMP_EP9_REBASE='0',
                      RECOMP_DENSITY='1', RECOMP_DENSITY_DISP='0', RECOMP_DENSITY_COLD_ADDR='0')
    if args.plan:
        print('PGO inputs present; execution checks all four editions on arm32 and arm64 with IR only')
        return
    if args.probe:
        if not args.abi: parser.error('--probe requires --abi')
        probe(args.probe, args.abi)
        return
    for edition in ('legacy', 'castaway', 'petstories', 'lifestories'):
        for abi in ('arm32', 'arm64'):
            subprocess.run([sys.executable, '-X', 'utf8', '-B', str(Path(__file__).resolve()),
                            '--probe', edition, '--abi', abi], check=True)
    print('PASS release PGO freshness; all four editions, both ABIs; IR only')


if __name__ == '__main__':
    main()
