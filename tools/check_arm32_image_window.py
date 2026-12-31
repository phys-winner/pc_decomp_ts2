"""Compile the production ARM32 translation, window selector and VM bookkeeping.

Host OS mappings are mocked; no phone or full native build is needed. Tests
the actual ADDR/GVA macros, maps adoption/fallback, allocation aliases, faults,
and the host address passed to image commits/VirtualProtect.
"""
import argparse
from pathlib import Path
import re
import shlex
import subprocess
import tempfile

import zig_build

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cc', default='zig cc')
    parser.add_argument('--out', type=Path, default=ROOT / 'build/test/arm32-image-window')
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    memory = (ROOT / 'android/host/memory.c').read_text(encoding='utf-8')
    vm = memory[memory.index('#define PAGES'):memory.index('/* ---------------------------------------------------------------- heaps */')]
    top = re.search(r'^#define GUEST_USER_TOP (\S+)',
                    (ROOT / 'android/host/host.h').read_text(encoding='utf-8'), re.M)[1]
    fixture = (ROOT / 'tools/fixtures/arm32_image_window.c').read_text(encoding='utf-8')
    with tempfile.TemporaryDirectory(prefix='sims2-arm32-window-', dir=args.out) as name:
        scratch = Path(name)
        (scratch / 'sys').mkdir()
        for header in ('mman.h', 'prctl.h'):
            (scratch / 'sys' / header).write_text('/* OS calls supplied by fixture. */\n')
        (scratch / 'vm.inc').write_text('#define GUEST_USER_TOP ' + top + '\n' + vm,
                                      encoding='utf-8')
        source = scratch / 'check.c'
        source.write_text(fixture, encoding='utf-8')
        exe = scratch / 'check.exe'
        zig_build.run([*shlex.split(args.cc), '-std=c11', '-O2', '-fno-strict-aliasing',
                       '-Wall', '-Werror', '-Wno-unused-function',
                       '-Wno-pointer-to-int-cast', '-Wno-void-pointer-to-int-cast', '-I', str(scratch),
                       '-I', str(ROOT / 'android/runtime'), '-I', str(ROOT / 'android/host'),
                       str(source), '-o', str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == '__main__':
    main()
