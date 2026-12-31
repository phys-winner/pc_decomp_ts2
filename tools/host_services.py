"""First generic-host checkpoint: process-owned file caches and ZIP services.

No CPU state, guest entry, dispatch or Win32 shim table is owned here. Root
callbacks remain protected definitions, so their existing internal calls stay
non-preemptible. A root loads this DSO as part of its local dependency group.
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import subprocess

NAME = 'libsimshost.so'
CONTRACT = 'simshost-files-v1'
SOURCES = ('android/host/dircache.c', 'android/host/readcache.c',
           'android/host/zip_files.c', 'android/launcher/native/zipmount.c')
ROOT_IMPORTS = frozenset(('void_log', 'void_fatal', 'void_data_dir',
    's2_gallery_marker_name', 'void_blocking_begin', 'void_blocking_end',
    'void_stat_now', 'void_stat_add', 's2_host_edition_v1',
    'void_fs_fd_opened', 'void_fs_fd_closed'))
CALLBACK_STEMS = frozenset(('core', 'threads', 'files', 'iostat', 'state_storage'))


def owns(source, build):
    source = Path(source).resolve()
    for relative in SOURCES:
        canonical = build.ROOT / relative
        if source.name == canonical.name:
            if source != canonical.resolve() and source.read_bytes() != canonical.read_bytes():
                raise ValueError('Shared host services require canonical source: ' + str(source))
            return True
    return False


def symbols(path):
    from elftools.elf.elffile import ELFFile
    with Path(path).open('rb') as stream:
        elf = ELFFile(stream)
        table = elf.get_section_by_name('.dynsym' if elf.header['e_type'] == 'ET_DYN' else '.symtab')
        return {s.name: (s['st_shndx'], s['st_info']['bind'], s['st_info']['type'])
                for s in table.iter_symbols() if s.name and s['st_info']['bind'] != 'STB_LOCAL'}


def audit(path):
    from elftools.elf.elffile import ELFFile
    table = symbols(path)
    exports = {n for n, (section, bind, kind) in table.items() if section != 'SHN_UNDEF'}
    imports = {n for n, (section, bind, kind) in table.items() if section == 'SHN_UNDEF'}
    assert ROOT_IMPORTS <= imports, ('Missing root callbacks', ROOT_IMPORTS - imports)
    unexpected = {n for n in imports if n.startswith(('void_', 's2_', 'zm_', 'dircache_'))} - ROOT_IMPORTS
    assert not unexpected, ('Unreviewed root callback', unexpected)
    assert not any(n.startswith(('g_', 'sub_', 'recomp_', '__emutls_')) for n in imports | exports), 'CPU/TLS/guest dependency'
    assert all(n == 'SIMS_HOST_FILES_1' or n.startswith(('dircache_', 'void_readcache_', 's2_zip_', 's2_read_file', 'zm_')) for n in exports), exports
    with Path(path).open('rb') as stream:
        elf = ELFFile(stream)
        assert not any(p['p_type'] == 'PT_TLS' for p in elf.iter_segments())
        assert not elf.get_section_by_name('void_shims'), 'Shim table moved out of root'
        tags = list(elf.get_section_by_name('.dynamic').iter_tags())
        assert not any(t.entry.d_tag in ('DT_TEXTREL', 'DT_INIT_ARRAY') for t in tags), 'Host DSO requires root-bound initialization'
        assert any(t.entry.d_tag == 'DT_SONAME' and t.soname == NAME for t in tags)
    return dict(exports=sorted(exports), imports=sorted(imports), root_imports=sorted(ROOT_IMPORTS))


def build_library(build, abi, jobs, support_library):
    from shader_support import check_disk, object_response
    directory = Path(support_library).parent / 'host'
    directory.mkdir(parents=True, exist_ok=True)
    triple = 'armv7a-linux-androideabi26' if abi == 'arm32' else 'aarch64-linux-android26'
    flags = [f for f in build.COMMON if not f.startswith(('--target=', '-flto', '-fvisibility='))]
    flags += ['--target=' + triple, '-O2', '-std=gnu11', '-fvisibility=default',
              '-D_FILE_OFFSET_BITS=64', '-DS2_COMMON_HOST=1', '-Iandroid/runtime', '-Iandroid/host']
    headers = sorted((build.ROOT / 'android/host').glob('*.h')) + sorted((build.ROOT / 'android/runtime').glob('*.h'))
    headers += [build.ROOT / 'android/launcher/native/zipmount.h']
    digest = build.header_digest(headers)
    cache_path = directory / 'objects.json'
    cache = json.loads(cache_path.read_bytes()) if cache_path.exists() else {}
    tasks = []
    for relative in SOURCES:
        source = build.ROOT / relative
        obj = directory / (source.stem + '.o')
        fingerprint = hashlib.sha256(json.dumps([build.sha_file(source), digest, flags, build.sha_file(build.CLANG)]).encode()).hexdigest()
        tasks.append((source, obj, flags, fingerprint))
    with ThreadPoolExecutor(max_workers=min(jobs, 4)) as pool:
        for key, status, elapsed, entry in pool.map(lambda task: build.compile_one(*task, cache), tasks):
            cache[key] = entry
    cache_path.write_text(json.dumps(cache, indent=1) + '\n', encoding='utf-8')
    exports = sorted({n for _, obj, _, _ in tasks for n, (section, bind, kind) in symbols(obj).items()
                      if section != 'SHN_UNDEF' and kind == 'STT_FUNC'})
    version = directory / 'host.map'
    version.write_text('SIMS_HOST_FILES_1 { global:\n' + ''.join('  ' + n + ';\n' for n in exports) + 'local: *; };\n', encoding='utf-8')
    output = directory / NAME
    fingerprint = hashlib.sha256(json.dumps([build.sha_file(t[1]) for t in tasks] + [build.sha_file(version)]).encode()).hexdigest()
    stamp = directory / 'library.json'
    old = json.loads(stamp.read_bytes()) if stamp.exists() else {}
    if not output.exists() or old.get('fingerprint') != fingerprint or old.get('sha256') != build.sha_file(output):
        check_disk(directory)
        command = [str(build.CLANG), '--target=' + triple, '-shared', '-fuse-ld=lld',
            '-Wl,--threads='+str(min(jobs,4)), '-Wl,--gc-sections', '-Wl,--exclude-libs,ALL', '-Wl,-z,max-page-size=16384',
            '-Wl,--pack-dyn-relocs=android', '-Wl,-soname,' + NAME, '-Wl,-rpath,${ORIGIN}',
            '-Wl,--version-script=' + str(version), object_response(directory/'link.rsp', (t[1] for t in tasks)),
            '-o', str(output), '-pthread']
        (directory / 'link-command.json').write_text(json.dumps(command, indent=2) + '\n', encoding='utf-8')
        result = subprocess.run(command, cwd=build.ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace')
        (directory / 'link.log').write_text(result.stdout + result.stderr, encoding='utf-8')
        if result.returncode:
            raise RuntimeError('Host services link failed: ' + result.stderr[-10000:])
        proof = audit(output)
        stamp.write_text(json.dumps(dict(fingerprint=fingerprint, sha256=build.sha_file(output), audit=proof), indent=2) + '\n', encoding='utf-8')
    else:
        audit(output)
    return output


def prepare_objects(build, objects, library):
    """Change only visibility of the witnessed root callback definitions.

    No section, symbol value, binding, relocation, dispatch or shim-table byte
    changes. Protected callbacks retain direct calls from inside their root.
    The private copies also work as inputs to the existing N3a transformation.
    """
    from share_elf import Object
    directory = Path(library).parent / 'roots'
    directory.mkdir(exist_ok=True)
    result = []
    found = set()
    for path in objects:
        path = Path(path)
        # Native objects are ELF; ThinLTO guest objects cannot define callbacks.
        with path.open('rb') as stream:
            magic = stream.read(4)
            if magic != b'\x7fELF':
                # The ON-only declaration header gives these definitions
                # protected visibility before ThinLTO. Do not materialize or
                # rewrite IR. The final ELF audit checks the retained exports.
                if re.sub(r'-[0-9a-f]{10}$', '', path.stem) in CALLBACK_STEMS:
                    if magic != b'BC\xc0\xde':
                        raise ValueError('Expected native ELF or ThinLTO callback object: ' + str(path))
                    output = subprocess.check_output([str(build.CLANG.with_name('llvm-nm.exe')),
                        '--defined-only', '--extern-only', '--format=posix', str(path)], text=True, encoding='utf-8')
                    found.update(line.split()[0] for line in output.splitlines() if line.split() and line.split()[0] in ROOT_IMPORTS)
                result.append(path)
                continue
        raw = path.read_bytes()
        elf = Object(raw)
        selected = [(index, elf.name(name)) for index, name, info, other, section, value, size in elf.symbols()
                    if section and info >> 4 and elf.name(name) in ROOT_IMPORTS]
        if not selected:
            result.append(path)
            continue
        data = bytearray(raw)
        for index, name in selected:
            pos = elf.symtab[4] + index * elf.symtab[9] + (13 if elf.bits == 32 else 5)
            data[pos] = (data[pos] & ~3) | 3  # STV_PROTECTED
            found.add(name)
        digest = hashlib.sha256(data).hexdigest()
        copy = directory / (digest[:20] + '.o')
        if not copy.exists():
            copy.write_bytes(data)
        elif hashlib.sha256(copy.read_bytes()).hexdigest() != digest:
            raise RuntimeError('Corrupt protected callback cache: ' + str(copy))
        result.append(copy)
    if found != ROOT_IMPORTS:
        raise ValueError('Missing root callbacks for shared host: ' + str(sorted(ROOT_IMPORTS - found)))
    return result
