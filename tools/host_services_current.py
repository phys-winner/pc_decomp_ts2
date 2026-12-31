"""Matched extraction gate using a build's own four complete root link recipes.

This compares current static/OFF/shared arms. It cannot reproduce the lost
November three-root before/after cohort. No historical receipt is consumed.
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
from itertools import groupby
import json
import os
from pathlib import Path
import shutil
import subprocess

import host_services as host
import native_graph
from shader_support import object_response

EDITIONS = ('legacy', 'castaway', 'petstories', 'lifestories')
CODES = dict(zip(EDITIONS, ('BCS', 'CS', 'PS', 'LS')))
HISTORICAL = 'DROPPED (historical, not passed): November before/after split; recovered Step1 and attempt11 inputs no longer exist'


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2)+'\n', encoding='utf-8')


def sources(root):
    paths = [root/p for p in host.SOURCES]
    for folder in ('android/host', 'android/runtime', 'android/support'):
        paths += list((root/folder).glob('*.h'))
    paths += [root/'android/launcher/native/zipmount.h',
              root/'tools/host_services.py', root/'tools/host_services_current.py']
    return {p.relative_to(root).as_posix(): sha(p) for p in sorted(set(paths))}


def execute(command, root, log):
    # All compiler/linker parallelism is capped, including inherited recipes.
    command = [str(x) for x in command]
    command = ['-Wl,--threads=4' if x.startswith('-Wl,--threads=') else
               '-Wl,--thinlto-jobs=4' if x.startswith('-Wl,--thinlto-jobs=') else x for x in command]
    if '-c' not in command and Path(command[0]).name.startswith(('clang', 'gcc')):
        command += ['-Wl,--threads=4']
    log.parent.mkdir(parents=True, exist_ok=True)
    # Keep the audited object order, including archives and any intervening
    # linker flags. Each control owns its responses, separate from production.
    compact = []
    for index, (objects, items) in enumerate(groupby(command, lambda arg: arg.endswith(('.o', '.a')))):
        if objects:
            compact.append(object_response(log.with_suffix(f'.{index}.rsp'), items))
        else:
            compact.extend(items)
    command = compact
    write(log.with_suffix('.command.json'), command)
    result = subprocess.run(command, cwd=root, capture_output=True, text=True, encoding='utf-8', errors='replace')
    log.write_text(result.stdout+result.stderr, encoding='utf-8')
    if result.returncode:
        raise RuntimeError('Current-cohort command failed: '+str(log)+'\n'+result.stderr[-6000:])


def expanded(command, root):
    result = []
    for item in command:
        if item.startswith('@'):
            path = Path(item[1:]);path = path if path.is_absolute() else root/path
            # Maintained builders use one object per line, optionally quoted.
            result += [line.strip().strip('"') for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]
        else:
            result.append(item)
    return result


def measure(path, abi, directory, build, xz_cache):
    """Use exactly the maintained release XZ recipe, one encoder at a time."""
    import build_game_apk as apk
    from verify_stories_edition_apk import validate_chunks
    target = directory/path.name
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, target)
    raw = target.stat().st_size
    raw_digest = sha(target)
    execute([build.CLANG.with_name('llvm-strip.exe'), '--strip-all', target], build.ROOT, directory/'strip.log')
    digest = sha(target)
    # Equal OFF bytes reuse the same content-keyed encode; every arm still
    # independently validates stream boundaries and the decoded hash.
    apk.NATIVE_XZ = xz_cache
    apk.ThreadPoolExecutor = lambda max_workers=None, *a, **k: ThreadPoolExecutor(max_workers=1, *a, **k)
    previous = os.environ.get('FULL_NATIVE_COMPRESSION')
    os.environ['FULL_NATIVE_COMPRESSION'] = 'release'
    try:
        packed, expected, size, streams = apk.compress_library(target, 'armthumb' if abi=='arm32' else 'arm64', low_memory=False)
        decoded = directory/'roundtrip.so'
        validate_chunks(packed, decoded, size, apk.CHUNK, list(map(int, streams.split(','))), abi)
        assert sha(decoded) == digest == expected, 'XZ roundtrip drift'
        decoded.unlink()  # only this gate's temporary duplicate
    finally:
        if previous is None: os.environ.pop('FULL_NATIVE_COMPRESSION', None)
        else: os.environ['FULL_NATIVE_COMPRESSION'] = previous
    row = dict(raw_bytes=raw, raw_sha256=raw_digest, stripped_bytes=target.stat().st_size, sha256=digest,
               xz_bytes=packed.stat().st_size, xz_sha256=sha(packed), streams=streams,
               compression='release preset9e CRC32 BCJ 128MiB independent streams', roundtrip=True)
    target.unlink()  # exact bytes retained in the verified XZ
    return row


def check_abi(build, abi, roots, commands, common, out, static_objects):
    """Root set is explicit; partial edition cohorts are never accepted."""
    from elftools.elf.elffile import ELFFile
    assert set(roots) == set(commands) == set(EDITIONS), 'All four complete roots required'
    assert host.NAME in common
    out.mkdir(parents=True, exist_ok=True)
    common={name:Path(path) for name,path in common.items()}
    library = common[host.NAME]
    host_audit = host.audit(library)
    public = set(host_audit['exports'])-{'SIMS_HOST_FILES_1'}
    pins = sources(build.ROOT)
    evidence = dict(abi=abi, source_sha256=pins, historical_comparison=HISTORICAL,
                    host_audit=host_audit, roots=[], shared=[])
    input_pins = {str(p):sha(p) for p in [*roots.values(), *common.values()]}
    for edition in EDITIONS:
        root = roots[edition];directory = out/edition
        directory.mkdir(exist_ok=True)
        original = expanded(list(map(str, commands[edition])), build.ROOT)
        write(directory/'captured-link.json', original)
        objects = [Path(p) for p in original if p.endswith(('.o', '.a'))]
        assert objects and all(p.is_file() for p in objects), 'Missing current link objects'
        # Capture hashes while these exact private build objects exist.
        input_pins.update({str(p):sha(p) for p in objects})
        assert sum(Path(p).name==host.NAME for p in original)==1
        with root.open('rb') as stream:
            elf=ELFFile(stream)
            callbacks={s.name:s['st_other']['visibility'] for s in elf.get_section_by_name('.dynsym').iter_symbols()
                       if s.name in host.ROOT_IMPORTS and s['st_shndx']!='SHN_UNDEF'}
            assert set(callbacks)==host.ROOT_IMPORTS and set(callbacks.values())=={'STV_PROTECTED'}
            defs={s.name for s in elf.get_section_by_name('.symtab').iter_symbols() if s['st_shndx']!='SHN_UNDEF'}
            assert not (defs & public), ('Duplicate host implementation', defs & public)
        row=dict(edition=edition, callbacks=callbacks, objects=len(objects), variants={})
        off_hash=raw_off_hash=None
        for variant in ('before', 'off', 'after'):
            target=directory/variant/root.name;target.parent.mkdir(exist_ok=True)
            deps=[p for n,p in common.items() if variant=='after' or n!=host.NAME]
            if variant=='after':
                candidate=root
            else:
                code=CODES[edition]
                additions=static_objects[code][variant]
                command=[p for p in original if Path(p).name!=host.NAME and not p.startswith('-Wl,-Map=')]
                command[command.index('-o')+1]=str(target)
                # Prevent a production LTO cache from being changed by controls.
                command=[p for p in command if not p.startswith('-Wl,--thinlto-cache-dir=')]
                command += list(map(str, additions))
                execute(command, build.ROOT, target.parent/'link.log')
                candidate=target
            info=native_graph.elf_info(candidate,abi)
            assert (host.NAME in info['needed']) == (variant=='after')
            group=native_graph.audit_symbols([candidate,*deps],abi,build.NDK)
            # measure uses a different subfolder, preserving the raw link until
            # symbol and graph checks finish, then reclaims only its own output.
            sizes=measure(candidate,abi,target.parent/'packed',build,out/'xz')
            sizes.update(elf=info,group=group)
            row['variants'][variant]=sizes
            if variant=='before':off_hash=sizes['sha256'];raw_off_hash=sizes['raw_sha256']
            if variant=='off':
                assert sizes['sha256']==off_hash, ('Complete OFF byte inequality',abi,edition)
                assert sizes['raw_sha256']==raw_off_hash, ('Complete raw OFF byte inequality',abi,edition)
                sizes['equal']=True
            if variant!='after':target.unlink()
        evidence['roots'].append(row)
        write(out/'progress.json',evidence)
    # Every unchanged dependency is counted once in each arm, host once ON.
    for name,path in sorted(common.items()):
        row=dict(name=name,**measure(path,abi,out/'shared'/name,build,out/'xz'))
        evidence['shared'].append(row)
    evidence['totals']={}
    for variant in ('before','off','after'):
        rows=[r['variants'][variant] for r in evidence['roots']]
        rows += [r for r in evidence['shared'] if variant=='after' or r['name']!=host.NAME]
        evidence['totals'][variant]={key:sum(r[key] for r in rows) for key in ('stripped_bytes','xz_bytes')}
    assert all(sha(path)==digest for path,digest in input_pins.items()), 'Current immutable cohort drift'
    assert pins==sources(build.ROOT), 'Current source drift'
    evidence.update(passed=True,input_sha256=input_pins,complete_roots=4)
    write(out/'RESULT.json',evidence)
    return evidence


def production(root):
    """Called before packaging, after all eight native links actually exist."""
    import build_android as build
    from petstories_build import configure_abi
    import production_measure
    import check_host_services as fixtures
    assert sha(Path(__file__))==sha(root/'tools/host_services_current.py'), 'Gate code differs from captured sources'
    assert sha(Path(fixtures.__file__))==sha(root/'build/gen114/hostshare/check_host_services.py'), 'Fixture code differs from capture'
    directory=root/'build/gen114/hostshare/current'
    prep=json.loads((root/'build/gen114/hostshare/current-fixtures.json').read_bytes())
    assert prep.get('passed') is True and prep.get('complete_roots')=='deferred to own native links'
    assert all((root/name).is_file() and sha(root/name)==digest for name,digest in prep['source_sha256'].items()), 'Fixture source binding stale'
    build.ROOT=root;fixtures.b=build
    fixtures.OUT=directory;fixtures.SNAP=root
    # Admission only: never invoke the retired worker's cleanup function.
    import lift_cache
    fixtures.guard=lambda path,minimum=15<<30:lift_cache.space(path,max(minimum,15<<30))
    # No historical report updater is invoked by current measurements.
    fixtures.write=write
    results=[]
    for abi in ('arm32','arm64'):
        configure_abi(build,abi)
        roots=production_measure.roots_for(abi)
        graph=native_graph.discover(roots,abi,required=True)
        assert all(host.NAME in native_graph.closure(graph,p.name) for p in roots.values())
        common={name:row['path'] for name,row in graph['modules'].items() if name not in {p.name for p in roots.values()}}
        commands={ed:json.loads(p.with_name('link-command.json').read_bytes()) for ed,p in roots.items()}
        _,off=fixtures.native_objects(abi)
        static={CODES[ed]:{v:[directory/abi/'objects'/CODES[ed]/v/(Path(s).stem+'.o') for s in host.SOURCES]
                            for v in ('before','off')} for ed in EDITIONS}
        result=check_abi(build,abi,roots,commands,common,directory/abi/'matched',static)
        result['off_objects']=off
        results.append(result)
    result=dict(passed=True,checkpoint='current-file-services-complete-roots',abis=results,
                historical_comparison=HISTORICAL,source_sha256=prep['source_sha256'])
    write(directory/'RESULT.json',result)
    return result
