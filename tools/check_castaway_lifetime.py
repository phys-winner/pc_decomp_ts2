"""Exercise the production Castaway service-lifetime wrappers with real pthread TLS."""
import argparse
import platform
import shutil
import subprocess

from build_android import CLANG, ROOT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', action='store_true', help='compile and run on Linux/WSL without adb')
    args = parser.parse_args()
    if args.host and platform.system() != 'Linux':
        parser.error('--host requires Linux/WSL')
    native = (ROOT / 'android/host/sims2_castaway_lifetime.c').read_text(encoding='utf-8')
    assert native.count('#include "host.h"') == 1
    native = native.replace('#include "host.h"', '')
    fixture = (ROOT / 'tools/fixtures/castaway_lifetime.c').read_text(encoding='utf-8')
    assert fixture.count('/* PRODUCTION */') == 1
    output = ROOT / ('build/test/castaway-lifetime-host' if args.host else 'build/test/castaway-lifetime')
    output.mkdir(parents=True, exist_ok=True)
    source, binary = output / 'probe.c', output / 'check-castaway-lifetime'
    source.write_text(fixture.replace('/* PRODUCTION */', native), encoding='utf-8')
    command = [shutil.which('clang') or shutil.which('clang-18') or 'clang', '-pthread'] if args.host else \
              [str(CLANG), '--target=aarch64-linux-android30', '-Wl,-z,max-page-size=16384']
    subprocess.run(command + ['-std=gnu11', '-O2', '-Wall', '-Wextra', '-Werror',
                             str(source), '-o', str(binary)], check=True)
    if args.host:
        subprocess.run([str(binary)], check=True, timeout=20)
    print(binary)


if __name__ == '__main__':
    main()
