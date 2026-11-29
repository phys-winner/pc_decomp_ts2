"""Exercise APK input preflight without building, deleting files or using adb."""
from contextlib import redirect_stderr
import io
from pathlib import Path
import struct
import sys
import tempfile
from unittest.mock import patch

import build_game_apk as apk


class ReachedCleanup(Exception):
    pass


def main():
    with tempfile.TemporaryDirectory(prefix='sims2-apk-inputs-') as temporary:
        root = Path(temporary)
        key = root / 'build/android/debug.keystore'
        key.parent.mkdir(parents=True)
        key.write_bytes(b'test signing key must be preserved')
        libraries = {}
        for abi, elf_class, machine in [('arm64', 2, 183), ('arm32', 1, 40)]:
            library = root / f'build/engines/{abi}.so'
            library.parent.mkdir(exist_ok=True)
            header = bytearray(20)
            header[:6] = b'\x7fELF' + bytes([elf_class, 1])
            struct.pack_into('<HH', header, 16, 3, machine)
            library.write_bytes(header)
            libraries[abi] = library
        output = root / 'build/apk'
        output.mkdir()
        internal = output / 'input.so'
        internal.write_bytes(libraries['arm64'].read_bytes())
        both = ['--abi', 'both', '--library-arm64', str(libraries['arm64']),
                '--library-arm32', str(libraries['arm32'])]
        cases = [
            ('input inside output', output,
             ['--abi', 'arm64', '--library', str(internal)], 'would remove input'),
            ('signing key inside output', key.parent,
             ['--abi', 'arm64', '--java-only'], 'would remove input'),
            ('incomplete ABI set', output,
             ['--abi', 'both', '--library-arm64', str(libraries['arm64'])], 'one path for every'),
            ('wrong ELF architecture', output,
             ['--abi', 'arm32', '--library', str(libraries['arm64'])], 'arm32 ELF'),
            ('mixed library options', output,
             ['--abi', 'arm64', '--library', str(libraries['arm64']),
              '--library-arm64', str(libraries['arm64'])], 'cannot be mixed'),
            ('build root as output', root / 'build', both, 'strict subdirectory'),
            ('outside build as output', root / 'outside', both, 'strict subdirectory'),
            ('valid dual inputs', output, both, None),
        ]
        for name, destination, args, expected in cases:
            destination.mkdir(parents=True, exist_ok=True)
            sentinel = destination / 'keep.txt'
            sentinel.write_bytes(b'preserve existing output')
            errors = io.StringIO()
            with patch.object(apk, 'ROOT', root), patch.object(apk, 'OUT', destination), \
                    patch.object(sys, 'argv', ['build_game_apk.py', '--skip-native', *args]), \
                    patch.object(apk.shutil, 'rmtree', side_effect=ReachedCleanup), \
                    redirect_stderr(errors):
                try:
                    apk.main()
                except SystemExit as error:
                    assert expected and error.code == 2, (name, error.code, errors.getvalue())
                    assert expected in errors.getvalue(), (name, errors.getvalue())
                except ReachedCleanup:
                    assert expected is None, f'{name}: unsafe preflight reached output cleanup'
                else:
                    raise AssertionError(f'{name}: preflight unexpectedly returned')
            assert sentinel.read_bytes() == b'preserve existing output'
            assert key.read_bytes() == b'test signing key must be preserved'
            assert internal.read_bytes() == libraries['arm64'].read_bytes()
            print('PASS:', name)
        print('APK preflight PASS:', len(cases), 'cases; no build, cleanup or adb')


if __name__ == '__main__':
    main()
