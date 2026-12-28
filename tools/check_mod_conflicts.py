"""Host check for the launcher's mod conflict engine: compiles ModConflicts and its test with
javac from JAVA_HOME into a temp folder under build/ and runs every rule of the engine brief
(load order, key rules, GUID rule, QFS decode, severity, cache, fingerprint, save/load, cancel,
3000-package speed). Exit code 0 means pass."""

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path

from build_game_apk import ROOT, JAVA_HOME


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--scale', action='store_true', help='also scan 36000 packages with 64 resources in a 192 MiB heap')
    args = parser.parse_args()
    launcher = ROOT / 'android/launcher'
    sources = [launcher / 'android/src/port/launcher/ModConflicts.java',
               launcher / 'android/test/port/launcher/CheckModConflicts.java']
    out = Path(tempfile.mkdtemp(prefix='mod-conflicts-', dir=ROOT / 'build'))
    try:
        subprocess.run([str(JAVA_HOME / 'bin/javac.exe'), '-J-Xmx512m', '--release', '8', '-encoding', 'UTF-8',
                        '-d', str(out), *map(str, sources)], check=True)
        (out / 'scratch').mkdir()
        subprocess.run([str(JAVA_HOME / 'bin/java.exe'), '-ea', '-Xmx192m', '-cp', str(out),
                        'port.launcher.CheckModConflicts', str(out / 'scratch')], check=True)
        if args.scale:
            for case in ('scale', 'scale-mixed'):
                subprocess.run([str(JAVA_HOME / 'bin/java.exe'), '-ea', '-Xmx192m', '-cp', str(out),
                                'port.launcher.CheckModConflicts', str(out / case), case], check=True)
    finally:
        shutil.rmtree(out, ignore_errors=True)
    print('PASS mod conflict engine: load order, keys and STR exceptions, GUID rule, severity and duplicates,'
          ' names, QFS decode, broken packages, depth and hidden names, Cyrillic names, cache reuse,'
          ' fingerprint, save/load, cancel and 3000-package speed')


if __name__ == '__main__':
    main()
