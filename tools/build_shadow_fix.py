"""Build a material-only override for the captured white indoor shadow defect.

The known legacy alpha workaround blends the healthy bluish RGB image onto
the floor. Use the existing alpha-only black definition instead. This changes
the requested material, never the meaning of D3D blend states in the renderer.
Only the exact observed resource is accepted; originals are read-only inputs.
The default output is a standalone Downloads package. --full-package builds
a complete Materials.package for an existing-file overlay, preserving every
other resource. Neither mode edits the original game data or builds an APK.
"""
import argparse
import hashlib
import os
import mmap
import struct
import tempfile
from pathlib import Path

import dbpf

SHADOW_KEY = (0xCD7FE87A, 0x1C0532FA, 0xFF03CFFC, 0xD2989BDE)
BAD_SHA256 = '46112b91c79a2287a484ca19a5354860400c37cfef0b5277ff4de64c04b5d757'
FIXED_SHA256 = '83b478218ca53889b08417de33627b10da8b3e09139d85f67100aa97330db2f3'


def shadow_material(data):
    """Return the recognized corrected resource; reject unrelated shaders."""
    digest = hashlib.sha256(data).hexdigest()
    if digest == FIXED_SHA256:
        return data
    if digest != BAD_SHA256:
        raise ValueError('unrecognized ShadowShader resource; refusing to alter it')
    replacements = (
        (b'alphaBlend srcFactor(srcAlpha) add dstFactor(invSrcAlpha)',
         b'alphaBlend srcFactor(one) add dstFactor(invSrcAlpha)'),
        (b'colorScalar (1, 1, 1, 0.4)', b'colorScalar (0, 0, 0, 0.4)'),
        (b'textureBlend select(texture) multiply(texture colorScalar)',
         b'textureBlend multiply(colorScalar texture:alphaReplicate) multiply(colorScalar texture)'),
    )
    for before, after in replacements:
        if data.count(before) != 1:
            raise ValueError('unexpected shadow material structure')
        data = data.replace(before, after, 1)
    assert hashlib.sha256(data).hexdigest() == FIXED_SHA256
    return data


def build(source, output, full_package=False):
    source, output = Path(source), Path(output)
    if source.resolve() == output.resolve():
        raise ValueError('output must differ from the original game package')
    if output.exists():
        raise FileExistsError('choose a new output package; existing files are preserved')
    package = dbpf.Package(source)
    entries = [e for e in package.entries if package.key(e) == SHADOW_KEY]
    if len(entries) != 1:
        raise ValueError('expected exactly one selected ShadowShader resource')
    fixed = shadow_material(package.read(entries[0]))
    resources = [(SHADOW_KEY, fixed, False)]
    if full_package:
        # Unchanged resources keep their original stored bytes and directory sizes exactly: the game
        # decompresses a blob only when its directory size exceeds the stored size (dbpf.py), so a
        # re-encoded stream that is not smaller is handed to the parser raw (the -6/-7/-8 defect).
        # The changed resource stays plain without a directory entry, as in the original package.
        resources = [(SHADOW_KEY, fixed, bool(package.is_compressed(e))) if package.key(e) == SHADOW_KEY else
                     (package.key(e), None, dbpf.Stored(package.raw(e), package.compressed.get(package.key(e))))
                     for e in package.entries if e['type'] != dbpf.DIR_TYPE]
        if len({key for key, _, _ in resources}) != len(resources):
            raise ValueError('duplicate resource keys; refusing an ambiguous full overlay')
    output.parent.mkdir(parents=True, exist_ok=True)
    dbpf.write_package(output, resources, package.index_minor if full_package else 2)
    # Read the result back the way the game does, against the original and the corrected line.
    import dbpf_gate
    try:
        if full_package:
            dbpf_gate.check_package(output, str(output), original=package, expected_changes={SHADOW_KEY: fixed},
                                   exact_unchanged=True)
        elif dbpf.Package(output).read_all() != {SHADOW_KEY: fixed}:
            raise dbpf_gate.GateError(f'{output}: standalone package does not read back to the corrected resource')
    except Exception:
        output.unlink()
        raise
    return output


def native_overlay_ready(path):
    """Require the actual read-only mapped guard, including shared graph hosts."""
    marker = b'[shadow-overlay] keeping edited, missing or unsupported original Materials.package\0'
    with Path(path).open('rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
        if data[:6] not in (b'\x7fELF\x01\x01', b'\x7fELF\x02\x01'):
            return False
        arm32 = data[4] == 1
        if len(data) < (52 if arm32 else 64):
            return False
        offset = struct.unpack_from('<I' if arm32 else '<Q', data, 28 if arm32 else 32)[0]
        width, count = struct.unpack_from('<HH', data, 42 if arm32 else 54)
        if width < (32 if arm32 else 56) or offset + width * count > len(data):
            return False
        for index in range(count):
            at = offset + index * width
            kind = struct.unpack_from('<I', data, at)[0]
            flags = struct.unpack_from('<I', data, at + (24 if arm32 else 4))[0]
            start = struct.unpack_from('<I' if arm32 else '<Q', data, at + (4 if arm32 else 8))[0]
            size = struct.unpack_from('<I' if arm32 else '<Q', data, at + (16 if arm32 else 32))[0]
            if kind == 1 and not flags & 2 and start <= len(data) and size <= len(data) - start:
                if data.find(marker, start, start + size) >= 0:
                    return True
    return False


def material_source(edition):
    names = {'castaway': 'Castaway Stories', 'petstories': 'Pet Stories', 'lifestories': 'Life Stories'}
    game = Path(os.environ.get('S2_' + edition.upper() + '_DATA',
                              'C:/Games/The Sims 2/' + names[edition]))
    return game / 'TSData/Res/Materials/Materials.package'


def write_overlay(source, output):
    """Refresh an APK-owned full overlay plus an exact original-file guard.

    Unknown/custom resources are retained. The host also compares the player's
    original package byte for byte before mounting this stock-file replacement;
    an edited game package and higher-priority Downloads mods keep their values.
    """
    source, output = Path(source), Path(output)
    if source.resolve() == output.resolve():
        raise ValueError('overlay output must differ from original game data')
    original = source.read_bytes()
    package = dbpf.Package(source)
    entries = [e for e in package.entries if package.key(e) == SHADOW_KEY]
    if len(entries) != 1:
        return None
    try:
        shadow_material(package.read(entries[0]))
    except ValueError:
        print('ShadowShader is custom or unrecognized; keeping original:', source)
        return None
    output.parent.mkdir(parents=True, exist_ok=True)
    guard = output.with_name('.Materials.package.source')
    with tempfile.TemporaryDirectory(prefix='.shadow-', dir=output.parent) as folder:
        staged = Path(folder) / 'Materials.package'
        build(source, staged, full_package=True)
        if source.read_bytes() != original:
            raise ValueError('original material package changed during build')
        saved = Path(folder) / '.Materials.package.source'
        saved.write_bytes(original)
        os.replace(staged, output)
        os.replace(saved, guard)
    return output, guard


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='read-only Materials.package input')
    parser.add_argument('output', type=Path, help='new output package; existing files are preserved')
    parser.add_argument('--full-package', action='store_true',
                        help='complete Materials.package overlay; preserve every unrelated resource')
    args = parser.parse_args()
    print(build(args.source, args.output, args.full_package))


if __name__ == '__main__':
    main()
