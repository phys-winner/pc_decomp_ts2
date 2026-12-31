"""Opt-in per-ABI CPU-independent shader DSO, shared by every edition builder."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

NAME = "libsimssupport.so"
CONTRACT = "simssupport-v1"
CONSUMERS = {"d3d9_shader", "d3dx9", "s2r_shaderlib", "s2r_vulkan"}
STATE_EXPORTS = {"s2_host_bind_v1", "s2_host_state_v1"}
STATE_ROOTS = {"core", "threads", "state_storage", "files", "iostat"}
EXPORTS = {"s2_support_abi", "s2_support_free", "s2r_glslang_compile", "s2r_translate",
           "s2r_translation_free", "MOJOSHADER_parse", "MOJOSHADER_freeParseData", "MOJOSHADER_assemble"}


def add_arguments(parser):
    parser.add_argument("--shared-support", action="store_true", help="Opt in to one shared shader support DSO (default off)")
    parser.add_argument("--support-dir", type=Path, help="Shared support cache directory; one subdirectory per ABI")


def owns(source, build):
    source = Path(source).resolve()
    if source.is_relative_to(build.ROOT / build.MOJO_DIR) or source.is_relative_to(build.GLSLANG):
        return True
    original = None
    if source.name in ("s2r_translate.c", "s2r_glslang.cpp"):
        original = build.ROOT / "android/render" / source.name
    else:
        for name in build.MOJO_SOURCES:
            relative = Path(build.MOJO_DIR) / name
            if source.parts[-len(relative.parts):] == relative.parts:
                original = build.ROOT / relative
                break
    if original is None:
        import host_services
        return host_services.owns(source, build)
    if source != original.resolve() and source.read_bytes() != original.read_bytes():
        raise ValueError("Edition-specific shader overlay cannot be shared: " + str(source))
    return True


def consumer_flags(build):
    # Do not force system headers before a TU's _GNU_SOURCE/feature definitions.
    return ["-DS2_SHARED_SUPPORT=1", '-DDECLSPEC=__attribute__((visibility("default")))',
            "-I" + str(build.ROOT / "android/render"),
            "-I" + str(build.ROOT / "android/runtime"), "-I" + str(build.ROOT / build.MOJO_DIR)]


def root_flags(build, source, enabled):
    if not enabled:return []
    source=Path(source)
    if source.stem in STATE_ROOTS:
        canonical=build.ROOT/'android/host'/source.name
        if source.resolve()!=canonical.resolve() and source.read_bytes()!=canonical.read_bytes():
            raise ValueError('Shared host binding requires the canonical root runtime: '+str(source))
        return ['-DS2_SHARED_SUPPORT=1', '-include', str(build.ROOT/'android/host/host_services_exports.h')]
    return consumer_flags(build) if source.stem in CONSUMERS else []


def prepare_sources(build, sources, enabled):
    result=[]
    for source,flags in sources:
        if source.stem=='state_storage' and not enabled:continue
        if enabled and owns(source,build):continue
        result.append((source,list(flags)+root_flags(build,source,enabled)))
    if enabled and not any(p.stem=='state_storage' for p,_ in result):
        flags=next((f for p,f in result if p.stem=='core'),None)
        if flags is None:raise ValueError('Root runtime Core TU missing')
        result.append((build.ROOT/'android/host/state_storage.c',list(flags)))
    return result


def object_response(path, objects):
    """Keep ordered object paths off the Windows process command line."""
    path.write_text(''.join(f'"{Path(obj).as_posix()}"\n' for obj in objects), encoding='utf-8')
    return '@' + str(path)


def check_disk(directory):
    free = shutil.disk_usage(directory).free
    if free < 15 << 30:
        raise RuntimeError(f"Native link stopped: {free} bytes free, at least 15 GiB required; remove only superseded private intermediates")
    return free


def audit(build, library, require_state=False):
    from elftools.elf.elffile import ELFFile
    with Path(library).open("rb") as stream:
        elf = ELFFile(stream)
        assert not any(p['p_type'] == 'PT_TLS' for p in elf.iter_segments()), "support has native TLS"
        table = elf.get_section_by_name('.dynsym')
        exports = {s.name for s in table.iter_symbols() if s['st_shndx'] != 'SHN_UNDEF'
                   and s['st_info']['type'] == 'STT_FUNC' and s['st_info']['bind'] in ('STB_GLOBAL', 'STB_WEAK')}
        accepted=(EXPORTS | STATE_EXPORTS,) if require_state else (EXPORTS,EXPORTS | STATE_EXPORTS)
        if exports not in accepted:
            expected=EXPORTS | STATE_EXPORTS if require_state or exports & STATE_EXPORTS else EXPORTS
            raise RuntimeError(f"Support export mismatch: extra={exports-expected}, missing={expected-exports}")
        public = {s.name for s in table.iter_symbols() if s['st_shndx'] != 'SHN_UNDEF'
                  and s['st_info']['bind'] in ('STB_GLOBAL','STB_WEAK') and s.name}
        allowed=EXPORTS | STATE_EXPORTS | {'SIMS_SUPPORT_1','SIMS_HOST_STATE_1'}
        if public - allowed:
            raise RuntimeError('Support exported C++/data symbols: ' + str(sorted(public-allowed)))
        imports = {s.name for s in table.iter_symbols() if s['st_shndx'] == 'SHN_UNDEF' and s.name}
        if any(s.startswith(('g_m','g_cpu','ADDR','recomp_','sub_','void_','s2_cs_','__emutls_v.g_cpu')) for s in imports):
            raise RuntimeError("Guest state/code leaked into shader support")
        dynamic = elf.get_section_by_name('.dynamic')
        tags = list(dynamic.iter_tags())
        if not any(t.entry.d_tag == 'DT_SONAME' and t.soname == NAME for t in tags):
            raise RuntimeError("Support SONAME mismatch")
        if any(t.entry.d_tag == 'DT_TEXTREL' for t in tags):
            raise RuntimeError("Support text relocations")
    return {"exports": sorted(exports), "imports": sorted(imports), "contract": CONTRACT, "host_state_abi": 1 if STATE_EXPORTS <= exports else 0}


def prefix_maps(build):
    """Recorded paths carry no build-machine folders: glslang asserts expand the NDK path of the
    shaderc sources into libsimssupport.so (__FILE__ under -g0 too). -ffile-prefix-map covers both
    the debug and the macro forms; both slash spellings are mapped. Only the support library's own
    objects take these flags, so the lifted code's fingerprints (build.COMMON) stay unchanged."""
    import os
    ndk = Path(os.environ.get('ANDROID_NDK', build.NDK))
    sdk = Path(os.environ.get('ANDROID_SDK', ndk.parent.parent))
    prefixes = [(ndk, 'ndk'), (sdk, 'sdk'), (Path.home(), '~'), (build.ROOT, '.')]
    result = []
    for absolute, alias in prefixes:
        windows = str(Path(absolute))
        for spelling in dict.fromkeys((windows, Path(windows).as_posix())):
            result += [f'-ffile-prefix-map={spelling}={alias}', f'-fmacro-prefix-map={spelling}={alias}']
    return result


def build_library(build, abi, jobs=4, directory=None):
    root = build.ROOT
    directory = Path(directory or root / 'build/native-support').resolve() / abi
    if not directory.is_relative_to(root / 'build'):
        raise ValueError("Support output must be below build/")
    directory.mkdir(parents=True, exist_ok=True)
    generated = directory / 'gen'
    previous = build.RENDER_GEN
    try:
        build.RENDER_GEN = generated
        build.glslang_build_info()
    finally:
        build.RENDER_GEN = previous
    triple = 'armv7a-linux-androideabi26' if abi == 'arm32' else 'aarch64-linux-android26'
    common = [f for f in build.COMMON if not f.startswith(('--target=', '-flto'))] + ['--target=' + triple]
    common += prefix_maps(build)
    imported = consumer_flags(build)
    mojo = [f for f in build.MOJO_FLAGS if f not in build.COMMON] + common + imported
    cxx = common + build.EMULATED_TLS + ['-O2', '-std=c++17', '-fno-exceptions', '-fno-rtti',
        '-DGLSLANG_OSINCLUDE_UNIX', '-I' + str(build.GLSLANG), '-I' + str(generated)] + imported
    c = common + ['-O2', '-std=gnu11'] + imported
    sources = [(root / build.MOJO_DIR / n, mojo) for n in build.MOJO_SOURCES]
    sources += [(root / 'android/render/s2r_translate.c', c), (root / 'android/support/shader_support.c', c), (root / 'android/support/host_binding.c', c)]
    sources += [(p, cxx) for p in [root / 'android/render/s2r_glslang.cpp'] + [build.GLSLANG / n for n in build.GLSLANG_SOURCES]]
    cache_path = directory / 'objects.json'
    cache = json.loads(cache_path.read_text(encoding='utf-8')) if cache_path.exists() else {}
    headers = sorted((root / build.MOJO_DIR).rglob('*.h')) + sorted((root / 'android/render').glob('*.h'))
    headers.append(root / 'android/runtime/mojoshader_version.h')
    headers += sorted((root / 'android/support').glob('*.h'))
    headers += sorted(generated.rglob('*.h'))
    # Pinned NDK headers are outside ROOT; changes there must also invalidate the cache.
    header_hash = hashlib.sha256(build.header_digest(headers).encode())
    for header in sorted(p for p in build.GLSLANG.rglob('*') if p.suffix in ('.h','.hpp','.inc')):
        header_hash.update(header.relative_to(build.GLSLANG).as_posix().encode())
        header_hash.update(build.sha_file(header).encode())
    digest = header_hash.hexdigest()
    compilers = {suffix: build.sha_file(compiler) for suffix,compiler in
                 (('.c',build.CLANG),('.cpp',build.CLANGXX))}
    tasks = []
    for source, flags in sources:
        tag = hashlib.sha256(str(source).encode()).hexdigest()[:10]
        obj = directory / 'obj' / (source.stem + '-' + tag + '.o')
        fingerprint = hashlib.sha256(json.dumps([build.sha_file(source), digest, flags,
            compilers[source.suffix]]).encode()).hexdigest()
        tasks.append((source, obj, flags, fingerprint))
    with ThreadPoolExecutor(max_workers=min(jobs, 4)) as pool:
        for key, status, elapsed, entry in pool.map(lambda task: build.compile_one(*task, cache), tasks):
            cache[key] = entry
    cache_path.write_text(json.dumps(cache, indent=1) + '\n', encoding='utf-8')
    library = directory / NAME
    link_inputs = [build.sha_file(t[1]) for t in tasks] + [build.sha_file(root / 'android/support/shader_support.map')]
    fingerprint = hashlib.sha256(json.dumps(link_inputs).encode()).hexdigest()
    stamp = directory / 'support.json'
    old = json.loads(stamp.read_text(encoding='utf-8')) if stamp.exists() else {}
    if not library.exists() or old.get('fingerprint') != fingerprint or old.get('sha256') != build.sha_file(library):
        free = check_disk(directory)
        command = [str(build.CLANGXX), '--target=' + triple, '-shared', '-static-libstdc++', '-fuse-ld=lld',
            '-Wl,--no-undefined', '-Wl,--threads='+str(min(jobs,4)), '-Wl,--gc-sections', '-Wl,--exclude-libs,ALL', '-Wl,-z,max-page-size=16384',
            '-Wl,--pack-dyn-relocs=android', '-Wl,-soname,' + NAME, '-Wl,-rpath,${ORIGIN}',
            '-Wl,--version-script=' + str(root / 'android/support/shader_support.map'),
            object_response(directory/'link.rsp', (t[1] for t in tasks)), '-o', str(library), '-lm', '-ldl', '-pthread']
        (directory / 'link-command.json').write_text(json.dumps(command, indent=2) + '\n', encoding='utf-8')
        result = subprocess.run(command, cwd=root, capture_output=True, text=True, encoding='utf-8', errors='replace')
        (directory / 'link.log').write_text(result.stdout + result.stderr, encoding='utf-8')
        if result.returncode:
            raise RuntimeError("Shader support link failed: " + str(directory / 'link.log') + "\n" + result.stderr[-10000:])
        proof = audit(build, library, require_state=True)
        stamp.write_text(json.dumps(dict(fingerprint=fingerprint, sha256=build.sha_file(library),
            bytes=library.stat().st_size, free_before_link=free, audit=proof), indent=2) + '\n', encoding='utf-8')
    return library


def prepare_host_link(build, abi, objects, library, jobs):
    if library is None:
        return objects, None
    import host_services
    host = host_services.build_library(build, abi, jobs, library)
    return host_services.prepare_objects(build, objects, host), host


def link_flags(library, host=None):
    return [str(library), *([str(host)] if host is not None else []), '-Wl,-rpath,${ORIGIN}']


def receipt(build, root_library, library, host=None):
    record = dict(format=1, root=root_library.name, root_sha256=build.sha_file(root_library), modules=[dict(
        name=NAME, path=str(Path(library).resolve()), sha256=build.sha_file(library), contract=CONTRACT)])
    if host is not None:
        import host_services
        record['modules'].append(dict(name=host_services.NAME, path=str(Path(host).resolve()),
            sha256=build.sha_file(host), contract=host_services.CONTRACT))
    root_library.with_name(root_library.name + '.dependencies.json').write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')
