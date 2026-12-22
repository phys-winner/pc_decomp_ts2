"""Compile launcher and exercise save export, ZIP64 and import round trips on the JVM."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

from check_launcher_mount import ROOT, load


def main():
    launcher = ROOT / 'android/launcher'
    os.environ['PORT_LAUNCHER'] = str(launcher)
    build = load('save_export_build', ROOT / 'tools/build_game_apk.py')
    renderer = load('save_export_renderer', launcher / 'tools/launcher.py')
    config = json.loads((ROOT / 'android/port.json').read_text(encoding='utf-8'))
    manifest = (ROOT / 'android/app/AndroidManifest.xml').read_text(encoding='utf-8')
    package = renderer.java_package(config, manifest)
    fixture = launcher / 'android/test/port/launcher/CheckSaveExport.java'
    with tempfile.TemporaryDirectory(prefix='save-export-check-') as directory:
        work = Path(directory)
        sources = renderer.render_sources(package, work / 'src')
        test = work / fixture.name
        test.write_text(fixture.read_text(encoding='utf-8').replace('port.launcher', package), encoding='utf-8')
        classes = work / 'classes'
        classes.mkdir()
        subprocess.run([str(build.JAVA_HOME / 'bin/javac.exe'), '--release', '8', '-encoding', 'UTF-8',
                        '-cp', str(build.ANDROID_JAR), '-d', str(classes), *map(str, sources), str(test)], check=True)
        subprocess.run([str(build.JAVA_HOME / 'bin/java.exe'), '-ea', '-cp', str(classes) + os.pathsep + str(build.ANDROID_JAR),
                        package + '.CheckSaveExport', str(work / 'cases')], check=True)
    print('PASS all launcher sources compile and save-export JVM scenarios', flush=True)


if __name__ == '__main__':
    main()
