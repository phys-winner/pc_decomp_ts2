"""A register-sync check or poison engine must never reach an APK: the mark survives the release's link and strip,
and tools/build_game_apk.py refuses the engine. Arguments: paths of real engines to classify (mode[,mode]=path)."""
import argparse
import contextlib
import io
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

import build_game_apk as apk
import register_sync as R
from check_register_sync import AVAILABLE, fixture

BIN = apk.NDK / 'toolchains/llvm/prebuilt/windows-x86_64/bin'
TARGETS = {'arm64': 'aarch64-linux-android26', 'arm32': 'armv7a-linux-androideabi26'}


def reason(path):
    return R.diagnostic_engine(path)


def refused(path):
    parser, errors = argparse.ArgumentParser(), io.StringIO()
    with contextlib.redirect_stderr(errors):
        try: apk.refuse_diagnostic_engine(parser, [path])
        except SystemExit: return errors.getvalue()
    return ''


def main():
    header = ('#undef RECOMP_CALLER_VA\n#define RECOMP_CALLER_VA 0x1u\n#define RECOMP_REGS_OUT() (g_eax = l_eax)\n').encode()
    body = fixture('RECOMP_CALL(foo);\nRECOMP_FLAGS_IN();\neax = 3;\nRECOMP_FLAGS_OUT(); RECOMP_REGS_OUT(); return;')
    text = header + body.encode()
    marks = {}
    for variant in ('1', 'check', 'poison'):
        rewritten, report = R.apply(text, {'sub_1'}, variant)
        assert report['bodies'] == 1, report
        before, found, _ = rewritten.partition(b'#ifndef RECOMP_SYNC_CALL')
        assert found and bool(before) == (variant != '1'), variant
        marks[variant] = before
        # Only the mark differs; an ordinary rewrite stays byte-identical.
        assert before == R.engine_mark(variant)
    assert R.apply(text, {'sub_1'}, '0')[0] == text
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        for abi, target in TARGETS.items():
            for variant, mark in marks.items():
                source = folder / f'{abi}-{variant}.c'
                # The header may be repeated in one unit, as in the merged groups.
                source.write_bytes(mark + mark + b'int engine(int x) { return x + 1; }\n')
                objects = []
                for flags in ('-O2',), ('-Os',):
                    objects.append(folder / f'{source.stem}{flags[0]}.o')
                    subprocess.run([str(BIN / 'clang.exe'), '--target=' + target, *flags, '-fPIC', '-Wall', '-Werror', '-ffunction-sections', '-fdata-sections',
                                    '-Dengine=engine' + flags[0][2:], '-c', str(source), '-o', str(objects[-1])], check=True)
                library, stripped = folder / f'{source.stem}.so', folder / f'{source.stem}.stripped.so'
                subprocess.run([str(BIN / 'clang.exe'), '--target=' + target, '-shared', '-nostdlib', '-Wl,--gc-sections', '-Wl,--icf=all',
                                *map(str, objects), '-o', str(library)], check=True)
                apk.strip_library(library, stripped)
                for path in (library, stripped):
                    expected = None if variant == '1' else 'RECOMP_REG_SYNC=' + variant
                    assert reason(path) == expected, (path.name, reason(path), expected)
                    assert bool(refused(path)) == (expected is not None) and (expected or '') in refused(path)
        # Engines from before the mark.
        def load(register, index): return struct.pack('<II', 0x52800000 | (0xBE00 + index) << 5 | register, 0x72A00000 | 0xDEAD << 5 | register)
        cases = {'none': (b'\x7fELF' + bytes(4096), None), 'message': (b'register-sync mismatch: %s:%u', 'RECOMP_REG_SYNC=check'),
                 'poison': (b''.join(load(i % 31, i % 20) for i in range(40)), 'RECOMP_REG_SYNC=poison'),
                 'few': (load(3, 5) * 2, None), 'other constant': (load(3, 0xEF) * 99, None), 'unaligned': (b'\0' + load(3, 5) * 99, None)}
        for label, (data, expected) in cases.items():
            path = folder / 'old.so'; path.write_bytes(data)
            assert reason(path) == expected, (label, reason(path))
    for row in sys.argv[1:]:
        mode, path = row.split('=', 1)
        assert reason(path) == (None if mode == 'normal' else 'RECOMP_REG_SYNC=' + mode), (path, reason(path))
        print('PASS', mode, Path(path).name, 'refused' if refused(path) else 'accepted')
    print('PASS: diagnostic engines carry a mark that survives link and strip (both ABIs) and are refused by the packager; ordinary ones are not')


if __name__ == '__main__':
    main()
