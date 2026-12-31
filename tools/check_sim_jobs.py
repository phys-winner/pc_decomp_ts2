"""Run the actual Legacy EH dispatcher and lifted Jobs vector and reset bodies on Linux/WSL."""
import os
from pathlib import Path
import subprocess
import tempfile

import pefile
from check_virtual_query import function

ROOT = Path(__file__).resolve().parents[1]


def main():
    addresses = (0xA0577951, 0xA0514FB6, 0xA05799B0, 0xA05798A0, 0xA047B780, 0xA0530610, 0xA0141357)
    code = ['#define RECOMP_GENERATED_CODE', '#include "recomp_types.h"',
            'void void_lift_trap(uint32_t,const char *);',
            'void sub_A01443B0(void),sub_A0194BE0(void),sub_A0197100(void);']
    code.extend('void sub_%08X(void);' % a for a in addresses)
    for a in addresses:
        file = ROOT / ('generated/sims2-x86/sims2_%08X.c' % (a & ~32767))
        code.append(function(file.read_text(encoding='utf-8'), 'void sub_%08X(void) {' % a))
    pe = pefile.PE(str(ROOT / 'original/Sims2EP9.exe'), fast_load=True)
    scratch = Path(os.environ.get('S2_CHECK_TMP', ROOT/'build')).resolve()
    with tempfile.TemporaryDirectory(prefix='sim-jobs-', dir=scratch) as name:
        out = Path(name)
        (out/'lift.c').write_text('\n'.join(code), encoding='utf-8')
        (out/'image.bin').write_bytes(pe.get_memory_mapped_image())
        here = out.relative_to(ROOT).as_posix()
        command = '''set -e
export TMPDIR="$PWD/$1"
clang -O2 -DVOID_DESKTOP_TEST -DRECOMP_LOCAL_REGS -ffunction-sections -fdata-sections -fno-strict-aliasing \
-Iandroid/runtime -Iandroid/host tools/fixtures/sim_jobs.c "$1/lift.c" -Wl,--gc-sections -lm -o "$1/probe"
"$1/probe" "$1/image.bin"'''
        subprocess.run((['wsl.exe', '--exec'] if os.name == 'nt' else []) + ['bash', '-c', command, 'sim-jobs', here],
                       cwd=ROOT, check=True)


if __name__ == '__main__':
    main()
