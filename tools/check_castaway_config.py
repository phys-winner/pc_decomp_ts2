"""Exercise optional edition inputs, merged dispatch and low-address switch bounds."""
import json
from pathlib import Path
import struct
import tempfile
from unittest.mock import patch

import build_android as build
import lift_sims2 as lift
from liftlib import BoundedDisassembler, function_dispatch_targets
from tools.pe.pe_analyze import Section


def main():
    spec = lift.module_spec('SimsCS')
    assert spec['prefix'] == 'castaway' and build.MODULE_IMAGES['castaway'] == 'generated/input/SimsCS.exe'
    with tempfile.TemporaryDirectory(prefix='s2-castaway-') as folder:
        root = Path(folder)
        with patch.object(lift, 'ROOT', root):
            assert lift.module_available(lift.module_spec('Sims2EP9'))
            assert not lift.module_available(spec)
            image = root / spec['file']
            image.parent.mkdir(parents=True)
            image.touch()
            assert lift.module_available(spec)
            for module, address in zip(lift.CONFIG['modules'], [0xA0001000, 0x60001000, 0x00401000]):
                out = root / 'generated' / (module['prefix'] + '-x86')
                out.mkdir(parents=True)
                (out / 'report.json').write_text(json.dumps({'sources': ['body.c']}))
                (out / 'functions.json').write_text(json.dumps([address]))
            lift.finish()
        generated = root / 'generated'
        dispatch = (generated / 'dispatch/recomp_dispatch.c').read_text()
        assert all(f'0x{address:08X}u' in dispatch for address in [0xA0001000, 0x60001000, 0x00401000])
        with patch.object(build, 'GENERATED', generated), patch.object(build, 'MODULES', ('sims2', 'ijl15', 'castaway')):
            assert len(build.generated_sources()) == 4
            (generated / 'castaway-x86/report.json').unlink()
            assert build.available_modules() == ['sims2', 'ijl15']

    base = 0x01000000
    code = bytearray(0x200)
    table, indices = base + 0x100, base + 0x108
    struct.pack_into('<II', code, 0x100, base + 0x20, base + 0x30)
    code[0x108:0x10c] = bytes([0, 1, 0, 1])  # Also a valid code VA: 0x01000100.
    section = Section('.text', 0, len(code), 0, len(code), 0x60000020)
    sequences = [
        b'\x0f\xb6\x80' + struct.pack('<I', indices) + b'\xff\x24\x85' + struct.pack('<I', table),
        b'\x0f\xb6\x90' + struct.pack('<I', indices) + b'\x31\xdb\xff\x24\x95' + struct.pack('<I', table),
        b'\x83\xf8\x01\x77\x07\xff\x24\x85' + struct.pack('<I', table),
        b'\x83\xf8\x01\x89\x7c\x24\x04\x77\x07\xff\x24\x85' + struct.pack('<I', table),
    ]
    for sequence in sequences:
        code[:len(sequence)] = sequence
        decoder = BoundedDisassembler(bytes(code), base, [section])
        decoder._windows, decoder._start = 0, base
        jump = list(decoder.disassemble_at(base, len(sequence)))[-1]
        assert decoder.jump_table_targets(jump) == [base + 0x20, base + 0x30]
    # A partial-register write between the comparison and branch invalidates the bound.
    sequence = b'\x83\xf8\x01\xb0\x02\x77\x07\xff\x24\x85' + struct.pack('<I', table)
    code[:len(sequence)] = sequence
    decoder = BoundedDisassembler(bytes(code), base, [section])
    decoder._windows, decoder._start = 0, base
    jump = list(decoder.disassemble_at(base, len(sequence)))[-1]
    assert table in decoder.jump_table_targets(jump)

    code = b'\xeb\x0e' + b'\xcc' * 14 + b'\xc3'
    section = Section('.text', 0, len(code), 0, len(code), 0x60000020)
    decoder = BoundedDisassembler(code, base, [section], function_boundaries=[(base, base + 2), (base + 16, base + 17)])
    function = decoder.disassemble_function(base)
    assert set(function.blocks) == {base}
    assert base + 16 in function_dispatch_targets(function)
    original = (build.ROOT/'android/host/castaway_resolver.c').read_text(encoding='utf-8')
    with tempfile.TemporaryDirectory(prefix='s2-resolver-builds-') as folder:
        outputs = []
        for abi in ('arm64', 'arm32', 'desktop'):
            out = Path(folder)/abi
            includes = out/'castaway-resolver'
            includes.mkdir(parents=True)
            for name in ('blocks.inc', 'entries.inc', 'native_routes.inc'):
                (includes/name).write_text('/* '+abi+' snapshot */\n')
            with patch.object(build, 'OUT', out):
                source = build.castaway_resolver_source(build.ROOT/'android/host/castaway_resolver.c')
                text = source.read_text(encoding='utf-8')
                assert text.replace(includes.as_posix()+'/', '../../generated/castaway-resolver/') == original
                assert set(build.included_fragments(source)) == set(includes.glob('*.inc'))
                outputs.append((source, text))
        assert all(source.read_text(encoding='utf-8') == text for source, text in outputs)
        assert (build.ROOT/'android/host/castaway_resolver.c').read_text(encoding='utf-8') == original
    print('PASS: optional Castaway source, required Legacy inputs, three-module dispatch, switch indices, function tails and isolated resolver snapshots')


if __name__ == '__main__':
    main()
