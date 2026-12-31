"""Root-contract regression for void_files_init: run on Linux, build on Windows.

    python -X utf8 -B tools/check_files_root_init.py
    python tools/check_files_root_init.py --host   (run the Linux build via WSL)

The fixture (tools/test_files_root_init.c) links the production files.c with
the same single-thread guest context as check_downloads_guard. A missing or
invalid game root must fail before the file layer creates anything, a valid
read-only root loads, a launcher-mounted archive provides the root, and the
writable userdata layout is unchanged for all four editions.
"""
import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASES = ('missing', 'file', 'readonly', 'archive', 'fds', 'base', 'castaway', 'petstories', 'lifestories')


def linux_run():
    out = ROOT / 'build/test/files-root-init'
    out.mkdir(parents=True, exist_ok=True)
    binary = out / 'fixture'
    command = ['clang', '-D_GNU_SOURCE', '-DVOID_DESKTOP_TEST', '-O1', '-g', '-ffunction-sections', '-fdata-sections',
               '-Wno-macro-redefined', '-Iandroid/host', '-Iandroid/runtime',
               'tools/test_files_root_init.c', 'android/host/dircache.c', 'android/host/readcache.c',
               'android/host/strings.c', 'android/host/iostat.c', 'android/host/zip_files.c',
               'android/launcher/native/zipmount.c',
               '-Wl,--gc-sections', '-Wl,--wrap=void_module_exe_base', '-pthread', '-ldl',
               '-o', str(binary)]
    subprocess.run(command, cwd=ROOT, check=True)
    failures = []
    for case in CASES:
        result = subprocess.run([str(binary), case], cwd=ROOT, text=True, capture_output=True)
        print(result.stdout, end='')
        if result.returncode or 'PASS' not in result.stdout:
            print(result.stderr, file=sys.stderr, end='')
            failures.append(case)
    if failures:
        raise SystemExit(f'FAILED cases: {", ".join(failures)}')
    print(f'PASS root-init contract: {len(CASES)} cases')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', action='store_true', help='run the Linux regression via WSL on Windows')
    args = parser.parse_args()
    import platform
    if platform.system() == 'Windows':
        command = ['wsl', '--cd', str(ROOT), '--', 'python3', '-B', 'tools/check_files_root_init.py']
        subprocess.run(command, cwd=ROOT, check=True)
        return
    linux_run()


if __name__ == '__main__':
    main()
