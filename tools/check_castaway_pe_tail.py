"""Run the production PE mapper fixture and resolver read_graph checks (no codegen).

Example: python -B tools/check_castaway_pe_tail.py --cc "zig cc"
Without the optional original/SimsCS.exe, run the synthetic loader tests only.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import struct
import subprocess
import zig_build
from tempfile import TemporaryDirectory
import zlib

ROOT = Path(__file__).resolve().parents[1]
BASE, IMAGE, FILE_END, PAGE_END, HELPER = 0x400000, 0x1F9BABA, 0x1F9BB20, 0x1F9C000, 0x0239BB0D
SOURCE_SHA = 'cf3a34df999fc50e73ca9b67ae1269702b903ab0cff3b5a9b64486c9adc10081'


def check_mapper(scratch, cc, image_path):
    source = (ROOT / 'android/host/pe.c').read_text(encoding='utf-8')

    def section(start, end):
        i = source.index(start)
        return source[i:source.index(end, i)]

    # Compile the actual production mapping body and pin table as-is, with
    # only the surrounding loader services stubbed in the C fixture.
    (scratch / 'pe_mapping.inc').write_text(''.join((
        section('enum { ST_UNMAPPED', '#define MAX_MODULES'),
        section('/* Lifted images,', 'static const char *pseudo_names'),
        section('static uint32_t nt_header', 'static int name_matches'),
        section('static uint8_t *read_file', 'static int bind_imports'),
    )), encoding='utf-8')
    env = dict(os.environ, ZIG_GLOBAL_CACHE_DIR=str(scratch / 'zig-global'),
               ZIG_LOCAL_CACHE_DIR=str(scratch / 'zig-local'))
    for castaway in (False, True):
        exe = scratch / (('castaway' if castaway else 'legacy') + ('.exe' if os.name == 'nt' else ''))
        flags = ['-DVOID_HAS_CASTAWAY'] if castaway else []
        zig_build.run([*cc, '-std=c11', '-Wall', '-Werror', *flags, '-I', str(scratch),
                        str(ROOT / 'tools/fixtures/castaway_pe_tail.c'), '-o', str(exe)],
                       cwd=scratch, env=env, check=True)
        inputs = [str(image_path)] if castaway and image_path.is_file() else []
        subprocess.run([str(exe), *inputs], cwd=scratch, check=True)
    print('PASS: production map_image with and without Castaway; tail, zero slack, pins, bounds, and unopted overlays')


def check_graph(scratch, image_path, module):
    import lift_castaway_resolver as resolver

    raw = image_path.read_bytes()
    assert len(raw) == FILE_END and zlib.crc32(raw) == 0x8936277B
    assert hashlib.sha256(raw).hexdigest() == module['sha256'] == SOURCE_SHA
    assert module['mapped_file_tail_bytes'] == FILE_END - IMAGE == 102
    graph = json.loads((ROOT / module['resolver_graph']).read_text(encoding='utf-8'))
    graph_path, bad_image = scratch / 'graph.json', scratch / 'image.exe'
    module = dict(module, resolver_graph=graph_path)
    helper = {}
    pc = HELPER
    for encoded in '55 8bec 51 53 b8d6060000 3e334508 5b c9 c20400'.split():
        helper[str(pc)] = encoded
        pc += len(encoded) // 2
    assert pc == BASE + FILE_END
    bridge = BASE + IMAGE - 4
    graph['sites'][str(bridge)] = 'b824060000'  # MOV EAX,624 spans SizeOfImage.
    graph['sites'].update(helper)
    graph['entries'] = sorted(set(graph['entries']) | {HELPER})

    def write_graph():
        graph['coverage'].update(instruction_sites=len(graph['sites']), thunk_entries=len(graph['entries']))
        graph_path.write_text(json.dumps(graph), encoding='utf-8')

    def reject(reason, spec=module, path=image_path):
        try:
            resolver.read_graph(spec, path)
        except ValueError as exc:
            assert reason in str(exc), str(exc)
        else:
            raise AssertionError(f'read_graph accepted input expected to fail: {reason}')

    write_graph()
    _, sites, image, text = resolver.read_graph(module, image_path)
    assert image == (BASE, BASE + PAGE_END) and text == (BASE + 0x1000, BASE + 0xD95000)
    assert b''.join(sites[int(pc)].bytes for pc in helper) == raw[HELPER - BASE:FILE_END]
    assert sites[bridge].bytes == raw[IMAGE - 4:IMAGE + 1]
    assert sites[bridge].end_address == BASE + IMAGE + 1
    reject('Site outside file-backed resolver code', dict(module, mapped_file_tail_bytes=0))
    reject('Invalid pinned mapped file tail bounds', dict(module, mapped_file_tail_bytes=101))

    graph['sites'][str(HELPER)] = '90'
    write_graph()
    reject(f'Original PE bytes differ at {HELPER:08X}')
    graph['sites'].update(helper)
    for at, encoded in [(BASE + FILE_END - 1, '0000'), (BASE + FILE_END, '90'), (BASE + PAGE_END, '90')]:
        graph['sites'][str(at)] = encoded
        write_graph()
        reject(f'Site outside file-backed resolver code: {at:08X}')
        del graph['sites'][str(at)]
    graph['observed_native_exits'].append(HELPER)
    write_graph()
    reject('Observed native exits must be unique, sorted and in original .text')
    graph['observed_native_exits'].pop()
    write_graph()

    bad_image.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
    reject('resolver source SHA-256 mismatch', path=bad_image)

    def reject_repinned(data, why, **settings):
        sha = hashlib.sha256(data).hexdigest()
        graph['source_sha256'] = sha
        bad_image.write_bytes(data)
        write_graph()
        reject(why, dict(module, sha256=sha, **settings), bad_image)

    nt, = struct.unpack_from('<I', raw, 0x3C)
    count, = struct.unpack_from('<H', raw, nt + 6)
    optional, = struct.unpack_from('<H', raw, nt + 0x14)
    last = nt + 0x18 + optional + 40 * (count - 1)
    wrong_layout = bytearray(raw)
    struct.pack_into('<I', wrong_layout, last + 20, 0x194D000)
    reject_repinned(wrong_layout, 'Invalid pinned mapped file tail layout')
    reject_repinned(raw + bytes(PAGE_END + 1 - FILE_END), 'Invalid pinned mapped file tail bounds',
                    mapped_file_tail_bytes=PAGE_END + 1 - IMAGE)
    print('PASS: read_graph verifies helper and boundary-spanning MOV, exact file-backed range, SHA-256, layout, and native .text exits')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cc', default='cc', help='native compiler command')
    args = parser.parse_args()
    module = json.loads((ROOT / 'config/Castaway.json').read_text(encoding='utf-8'))
    image_path = ROOT / module['file']
    with TemporaryDirectory(prefix='castaway-pe-tail-') as name:
        scratch = Path(name)
        check_mapper(scratch, shlex.split(args.cc), image_path)
        if image_path.is_file():
            check_graph(scratch, image_path, module)
        else:
            print('SKIP: original-image checks require the optional original/SimsCS.exe')


if __name__ == '__main__':
    main()
