"""Check exact edge-review matching, mutation guards and pinned original evidence."""
import argparse
import copy
import json
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace

from control_flow_reviews import body_digest, reviewed_dead_edges

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'build/control-flow-reviews')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    cases = 0
    with tempfile.TemporaryDirectory(prefix='reviews-', dir=args.output) as temporary:
        directory = Path(temporary)
        path = directory / 'fixture_00400000.c'
        original = b'void sub_00400000(void) {\nL_00400000:\n    return;\n}\n'
        path.write_bytes(original)
        row = dict(source='00400001', target='00400002', owner='00400000', kind='direct')
        img = SimpleNamespace(module=dict(prefix='fixture', sha256='image'),
                              read=lambda pc, n: b'\x90' * n)
        rule = dict(module='fixture', source=row['source'], target=row['target'], kind='direct',
                    status='DEAD', source_sha256='image', reason='Fixture exits before the source.',
                    owners={'00400000': body_digest(original, '00400000')},
                    bytes=[dict(address='00400001', bytes='90')])
        reviews = dict(schema=1, edges=[rule])

        def verify(rows, expected, config=reviews):
            nonlocal cases
            pending, dead, errors = reviewed_dead_edges('fixture', img, directory, rows, reviews=config)
            assert (len(pending), len(dead), len(errors)) == expected, (pending, dead, errors)
            cases += 1

        verify([row], (0, 1, 0))
        for field, value in [('source', '00400003'), ('target', '00400004'),
                             ('kind', 'raw-call')]:
            verify([dict(row, **{field: value})], (1, 0, 0))
        verify([dict(row, owner='00400010')], (1, 0, 1))
        verify([row, dict(row, target='00400004')], (1, 1, 0))
        path.write_bytes(original.replace(b'return;', b'changed(); return;'))
        verify([row], (1, 0, 1))
        path.write_bytes(original.replace(b'\n', b'\r\n'))
        verify([row], (0, 1, 0))
        path.unlink()
        verify([row], (1, 0, 1))
        path.write_bytes(original)
        changed = copy.deepcopy(reviews)
        changed['edges'][0]['source_sha256'] = 'another-image'
        verify([row], (1, 0, 1), changed)
        changed = copy.deepcopy(reviews)
        changed['edges'][0]['bytes'][0]['bytes'] = 'cc'
        verify([row], (1, 0, 1), changed)
        changed = copy.deepcopy(reviews)
        changed['edges'][0]['supporting_functions'] = [dict(
            file=str(path), owner='00400000', sha256='altered')]
        verify([row], (1, 0, 1), changed)
        for edit in ('duplicate', 'empty reason', 'nondead'):
            changed = copy.deepcopy(reviews)
            if edit == 'duplicate': changed['edges'].append(copy.deepcopy(rule))
            if edit == 'empty reason': changed['edges'][0]['reason'] = ''
            if edit == 'nondead': changed['edges'][0]['status'] = 'UNKNOWN'
            try:
                reviewed_dead_edges('fixture', img, directory, [row], reviews=changed)
            except ValueError:
                cases += 1
            else:
                raise AssertionError(edit)

    # Validate the actual reviews against current original bytes and generated
    # bodies without doing the unrelated whole-image raw-candidate census.
    from check_control_flow_targets import EDITIONS, load_spec
    from check_castaway_continuations import Image
    config = json.loads((ROOT / 'config/control-flow-dead-edges.json').read_bytes())
    modules = {}
    arithmetic = 0
    for name in EDITIONS:
        img = Image(load_spec(name))
        _, gen, prefix = EDITIONS[name]
        rows = [dict(source=r['source'], target=r['target'], owner=owner, kind=r['kind'])
                for r in config['edges'] if r['module'] == name for owner in r['owners']]
        pending, dead, errors = reviewed_dead_edges(name, img, ROOT/gen/f'{prefix}-x86', rows)
        assert not pending and not errors, (name, pending, errors)
        modules[name] = len(dead)
        for rule in config['edges']:
            if rule['module'] != name or 'arithmetic' not in rule: continue
            proof = rule['arithmetic']
            initial, count = proof['initial'], proof['rotate']
            value = ((initial >> count) | (initial << ((-count) & 31))) & 0xffffffff
            for word, in struct.iter_unpack('<I', img.read(proof['start'], 4 * proof['count'])):
                value = ((value + word) if proof['operation'] == 'sum' else value ^ word) & 0xffffffff
            value = ((value & proof['mask']) | proof['orbits']) ^ proof['xorbits']
            assert value == proof['expected'], (name, rule['source'], value, proof['expected'])
            arithmetic += 1
    result = dict(result='PASS', mutation_and_matching_cases=cases,
                  reviewed_occurrences=modules, original_byte_arithmetic_proofs=arithmetic)
    (args.output / 'result.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print('PASS', cases, 'matching/mutation guards;', sum(modules.values()),
          'pinned occurrences;', arithmetic, 'original-byte arithmetic proofs')


if __name__ == '__main__':
    main()
