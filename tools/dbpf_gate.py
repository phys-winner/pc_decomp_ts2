"""Packaging gate: read every DBPF package the port ships with a host model of the game's rule.

The game decides per resource whether a stored blob is QFS-compressed (see the docstring of
dbpf.py): the compression directory lists the key AND its uncompressed size exceeds the stored
size. A package that stores a QFS stream the rule does not decompress hands the raw stream to
the resource's consumer (P5 -6/-7/-8: the shadow config became "Unknown command" and PS/LS
worlds were gray/black). This module fails the build instead.

    check_package(path_or_bytes, name, original=None, expected_changes=None, max_changed=None)
    check_archive(runtime_zip, require_originals=False)       # what build_game_apk.py runs

Rules, per package:
  1. every resource reads under the game's rule (Package.read raises where the game would fail);
  2. no resource is stored plain while being a complete valid QFS stream (the -8 defect signature);
  3. with an original: the same key set; unchanged resources decode to the original bytes, the keys
     in `expected_changes` ({key: bytes}) decode to exactly those bytes, and any other difference
     fails (or, with expected_changes=None, is allowed up to max_changed keys, each passing 1 and 2).
"""
import struct
import zipfile
import zlib
from pathlib import Path

import dbpf

DELTA_MAGIC = b'S2DPF001'
DELTA_HEADER = '<8sQIQII'


class GateError(Exception):
    pass


def looks_like_qfs(raw):
    """True for a complete, self-consistent QFS stream (header size = stream size, decodes exactly)."""
    if len(raw) < 10 or raw[4:6] != b'\x10\xfb' or struct.unpack_from('<I', raw)[0] != len(raw):
        return False
    try:
        dbpf.qfs_decompress(raw)
    except ValueError:
        return False
    return True


def _label(key):
    return '/'.join(f'{part:08X}' for part in key)


def check_package(source, name, original=None, expected_changes=None, max_changed=None, exact_unchanged=False,
                  added=None):
    """Return a report dict; raise GateError on the first rule violation.

    exact_unchanged: every resource not in expected_changes must also keep its original stored blob and
    directory size byte for byte (the writer's contract for unchanged resources).
    added: {key: bytes} resources that must exist in addition to the original's."""
    data = source if isinstance(source, (bytes, bytearray)) else Path(source).read_bytes()
    try:
        package = dbpf.Package.from_bytes(bytes(data), name)
    except (ValueError, struct.error) as error:
        raise GateError(f'{name}: unreadable DBPF package: {error}')
    base = None
    if original is not None:
        base = original if isinstance(original, dbpf.Package) else dbpf.Package.from_bytes(bytes(original), name + ' (original)')
    originals = {base.key(e): e for e in base.entries if e['type'] != dbpf.DIR_TYPE} if base else {}
    changes, added = expected_changes or {}, added or {}
    decoded, identical = {}, set()
    for entry in package.entries:
        if entry['type'] == dbpf.DIR_TYPE:
            continue
        key = package.key(entry)
        if key in decoded:
            raise GateError(f'{name}: duplicate resource {_label(key)}')
        old = originals.get(key)
        if (exact_unchanged and old is not None and key not in changes and key not in added
                and base.raw(old) == package.raw(entry) and base.compressed.get(key) == package.compressed.get(key)):
            # Same stored blob and directory size as the original: the game decodes it exactly as before.
            identical.add(key)
            decoded[key] = None
            continue
        try:
            decoded[key] = package.read(entry)
        except ValueError as error:
            raise GateError(f'{name}: the game cannot decode {_label(key)}: {error}')
        if not package.is_compressed(entry) and looks_like_qfs(package.raw(entry)):
            raise GateError(
                f'{name}: {_label(key)} is stored as a complete QFS stream of {entry["size"]} bytes but the game '
                f'will not decompress it (directory size {package.compressed.get(key)}, stored {entry["size"]}); '
                'it would receive the raw stream')
    report = {'name': name, 'resources': len(decoded), 'unchanged_identical': len(identical),
              'compressed': sum(package.is_compressed(e) for e in package.entries if e['type'] != dbpf.DIR_TYPE),
              'changed': 0, 'original': base is not None}
    if base is not None:
        if exact_unchanged and expected_changes is not None:
            sizes = {package.key(e): e['size'] for e in package.entries}
            for key in sorted(set(originals) & set(decoded)):
                if key in changes or key in added or key in identical:
                    continue
                raise GateError(f'{name}: unchanged resource {_label(key)} does not keep its original stored bytes '
                                f'and directory size ({originals[key]["size"]}/{base.compressed.get(key)} -> '
                                f'{sizes[key]}/{package.compressed.get(key)})')
        for key, want in added.items():
            if key in originals or decoded.get(key) != want:
                raise GateError(f'{name}: added resource {_label(key)} is missing, not new or has other bytes')
        expected_keys = set(originals) | set(added)
        extra = set(decoded) - expected_keys
        if expected_changes is None and extra and len(extra) <= 4 and not (expected_keys - set(decoded)):
            report['added'] = len(extra)      # generic mode: a few port-added resources (e.g. the port string table)
            expected_keys |= extra
        if expected_keys != set(decoded):
            raise GateError(f'{name}: resource keys differ from the original: '
                            f'missing {[_label(k) for k in sorted(expected_keys - set(decoded))][:3]}, '
                            f'extra {[_label(k) for k in sorted(set(decoded) - expected_keys)][:3]}')
        for key in sorted(set(originals) - identical):
            want = changes.get(key)
            before = base.read(originals[key])
            if want is None:
                want = before
            if decoded[key] == want:
                if key in changes and want != before:
                    report['changed'] += 1
                continue
            if expected_changes is not None:
                raise GateError(f'{name}: {_label(key)} decodes to {len(decoded[key])} bytes that differ from the '
                                f'{"corrected" if key in changes else "original"} {len(want)} bytes')
            report['changed'] += 1
        for key in changes:
            if key not in decoded:
                raise GateError(f'{name}: expected change {_label(key)} is missing')
        if expected_changes is None and max_changed is not None and report['changed'] > max_changed:
            raise GateError(f'{name}: {report["changed"]} resources differ from the original (limit {max_changed})')
    return report


def apply_delta(original, payload):
    """Rebuild the package described by build_overlay.write_package_delta (CRC checked)."""
    size = struct.calcsize(DELTA_HEADER)
    magic, original_size, original_crc, result_size, result_crc, count = struct.unpack_from(DELTA_HEADER, payload)
    if magic != DELTA_MAGIC or original_size != len(original) or original_crc != zlib.crc32(original):
        raise GateError('package delta does not match its original')
    out, at = bytearray(), size
    for _ in range(count):
        offset, length = struct.unpack_from('<QI', payload, at)
        at += 12
        if offset == 0xFFFFFFFFFFFFFFFF:
            out += payload[at:at + length]
            at += length
        else:
            out += original[offset:offset + length]
    if len(out) != result_size or zlib.crc32(out) != result_crc:
        raise GateError('package delta does not rebuild its recorded result')
    return bytes(out)


def _original_for(member, game, castaway_game):
    """The original game file a shipped archive member was built from, or None."""
    parts = member.split('/')
    if parts[0] == 'overlay' and len(parts) > 2:
        return game / '/'.join(parts[1:])
    if parts[0] == 'castaway' and len(parts) > 1:
        return castaway_game / '/'.join(parts[1:])
    return None


def check_archive(archive, require_originals=False, game=None, castaway_game=None, log=print):
    """Gate every .package / .ui.package.delta in a runtime.zip (or any zip with the same layout)."""
    from build_shadow_fix import SHADOW_KEY, shadow_material
    if game is None or castaway_game is None:
        import build_overlay
        game, castaway_game = game or build_overlay.GAME, castaway_game or build_overlay.CASTAWAY_GAME
    reports = []
    with zipfile.ZipFile(archive) as zf:
        names = set(zf.namelist())
        for member in sorted(names):
            leaf = member.rsplit('/', 1)[-1]
            is_delta = leaf.lower().endswith('.package.delta')
            if not (leaf.lower().endswith('.package') or is_delta) or leaf == '.Materials.package.source':
                continue
            if leaf.lower() == 'materials.package' and member.rsplit('/', 1)[0] + '/.Materials.package.source' in names:
                guard = zf.read(member.rsplit('/', 1)[0] + '/.Materials.package.source')
                stock = dbpf.Package.from_bytes(guard, member + ' (source)')
                key_data = stock.read_all()
                if SHADOW_KEY not in key_data:
                    raise GateError(f'{member}: the source package has no ShadowShader resource')
                reports.append(check_package(zf.read(member), member, original=stock,
                                             expected_changes={SHADOW_KEY: shadow_material(key_data[SHADOW_KEY])},
                                             exact_unchanged=True))
                continue
            data = zf.read(member)
            original_path = _original_for(member, game, castaway_game)
            if is_delta:
                original_path = original_path.with_name(leaf[1:-len('.delta')]) if original_path else None
            if original_path is None or not original_path.is_file():
                if require_originals:
                    raise GateError(f'{member}: original game file {original_path} is required for the gate')
                log(f'  note: {member}: original {original_path} not available, structural checks only')
                if is_delta:
                    continue
                reports.append(check_package(data, member))
                continue
            original = original_path.read_bytes()
            if is_delta:
                data = apply_delta(original, data)
            reports.append(check_package(data, member, original=original, max_changed=16, exact_unchanged=True))
    return reports
