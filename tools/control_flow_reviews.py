"""Exact, fail-closed reviews of rejected emitted control-flow edges.

A review covers one source/target pair in explicitly inspected owners. Pin
both the original image and each generated body: an altered owner, new owner,
new pair, or byte mismatch requires another review. Raw candidates never pass
through this filter. The prose proof is kept in config alongside its pins.
"""
import hashlib
import json
from pathlib import Path
import re

FUNCTION = re.compile(rb'^void sub_([0-9A-F]{8})\(void\) \{', re.M)


def body_digest(data, owner):
    matches = list(FUNCTION.finditer(data))
    for index, match in enumerate(matches):
        if match[1].decode('ascii') == owner:
            end = matches[index + 1].start() if index + 1 < len(matches) else len(data)
            body = data[match.start():end].replace(b'\r\n', b'\n').strip()
            return hashlib.sha256(body).hexdigest()
    return None


def reviewed_dead_edges(name, img, directory, rows, *, root=None, reviews=None):
    root = Path(root) if root is not None else Path(__file__).resolve().parents[1]
    if reviews is None:
        reviews = json.loads((root / 'config/control-flow-dead-edges.json').read_bytes())
    if reviews.get('schema') != 1:
        raise ValueError('unsupported control-flow review schema')
    rules = {}
    for rule in reviews['edges']:
        key = (rule['module'], rule['source'], rule['target'], rule['kind'])
        if key in rules or rule['status'] != 'DEAD' or not rule['reason'].strip() or not rule['owners']:
            raise ValueError('invalid or duplicate control-flow edge review')
        rules[key] = rule
    contents, digests = {}, {}

    def digest(path, owner):
        key = (path, owner)
        if key not in digests:
            if path not in contents:
                contents[path] = path.read_bytes() if path.is_file() else b''
            digests[key] = body_digest(contents[path], owner)
        return digests[key]

    pending, reviewed, errors = [], [], []
    for row in rows:
        rule = rules.get((name, row['source'], row['target'], row['kind']))
        if rule is None:
            pending.append(row)
            continue
        owner = row.get('owner')
        issue = None
        if owner not in rule['owners']:
            issue = 'owner was not reviewed'
        elif rule['source_sha256'] != img.module['sha256']:
            issue = 'original image hash changed'
        elif any(img.read(int(pin['address'], 16), len(bytes.fromhex(pin['bytes']))) !=
                 bytes.fromhex(pin['bytes']) for pin in rule['bytes']):
            issue = 'reviewed original bytes changed'
        else:
            path = directory / f"{img.module['prefix']}_{int(owner, 16) & ~32767:08X}.c"
            if digest(path, owner) != rule['owners'][owner]:
                issue = 'reviewed generated body changed or is absent'
            elif any(digest(root / pin['file'], pin['owner']) != pin['sha256']
                     for pin in rule.get('supporting_functions', [])):
                issue = 'reviewed supporting function changed or is absent'
        if issue:
            pending.append(row)
            errors.append(dict(source=row['source'], target=row['target'], owner=owner, reason=issue))
        else:
            reviewed.append(dict(row, review_reason=rule['reason']))
    return pending, reviewed, errors
