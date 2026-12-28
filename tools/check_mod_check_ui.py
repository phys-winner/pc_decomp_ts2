"""Compile the launcher and exercise the mod-check UI texts, ignore list and state storage.

Compiles against build/gen153/f2/stub/ModConflicts.java while the real ModConflicts.java is not
in the source tree yet; the stub is never copied into it. With the real file present it is used.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import re
import xml.etree.ElementTree as ET

from check_launcher_mount import ROOT, load

STUB = ROOT / 'build/gen153/f2/stub/ModConflicts.java'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--before-controller', type=Path, help='verify controller regressions reject this older source')
    args = parser.parse_args()
    launcher = ROOT / 'android/launcher'
    os.environ['PORT_LAUNCHER'] = str(launcher)
    build = load('mod_check_apk_build', ROOT / 'tools/build_game_apk.py')
    renderer = load('mod_check_renderer', launcher / 'tools/launcher.py')
    config = json.loads((ROOT / 'android/port.json').read_text(encoding='utf-8'))
    manifest = (ROOT / 'android/app/AndroidManifest.xml').read_text(encoding='utf-8')
    package = renderer.java_package(config, manifest)
    fixture = launcher / 'android/test/port/launcher/CheckModCheckUi.java'
    sources_dir = launcher / 'android/src/port/launcher'
    real = sources_dir / 'ModConflicts.java'
    with tempfile.TemporaryDirectory(prefix='mod-check-ui-check-') as directory:
        work = Path(directory)
        sources = renderer.render_sources(package, work / 'src')
        test = work / fixture.name
        test.write_text(fixture.read_text(encoding='utf-8').replace('port.launcher', package), encoding='utf-8')
        stub = []
        if real.exists():
            print('using the real ModConflicts.java from the source tree')
        else:
            assert STUB.exists(), 'missing build/gen153/f2/stub/ModConflicts.java'
            stub = [work / 'ModConflicts.java']
            stub[0].write_text(STUB.read_text(encoding='utf-8')
                               .replace('package port.launcher;', f'package {package};'), encoding='utf-8')
        classes = work / 'classes'
        classes.mkdir()
        subprocess.run([str(build.JAVA_HOME / 'bin/javac.exe'), '-J-Xmx512m', '--release', '8', '-nowarn', '-encoding', 'UTF-8',
                        '-cp', str(build.ANDROID_JAR), '-d', str(classes),
                        *map(str, sources), *map(str, stub), str(test)], check=True)
        subprocess.run([str(build.JAVA_HOME / 'bin/java.exe'), '-ea', '-Xmx192m', '-cp', str(classes) + os.pathsep + str(build.ANDROID_JAR),
                        package + '.CheckModCheckUi'], check=True)
        runtime_checks(build, launcher, package, work, classes, args.before_controller)
    danish = ET.parse(ROOT / 'android/app/res/values-da/strings.xml').getroot()
    assert danish.find("string[@name='build_upper_level']").text == 'Etagen ovenover'
    # The existing listener must refresh the main notice when a pair is hidden.
    activity = (sources_dir / 'LauncherActivity.java').read_text(encoding='utf-8')
    assert re.search(r'handler\.post\(this::modCheckChanged\)', activity)
    assert 'modCheckLine();' in activity[activity.index('private void modCheckChanged()'):]
    engine = real.read_text(encoding='utf-8')
    assert re.search(r'static Report load\(File file\)\s*\{\s*try \(DataInputStream', engine), 'report stream must close'

    print('PASS all launcher sources compile and mod-check UI scenarios hold', flush=True)


def runtime_checks(build, launcher, package, work, classes, before=None):
    # Compile Android boundary stand-ins after the full real-android.jar compile.
    # They run on a plain JVM and never create a desktop window or access a phone.
    runtime = work / 'runtime'
    runtime.mkdir()
    stubs = {
        'android/content/Context.java': 'package android.content; public class Context { final java.io.File files; public Context(java.io.File files){this.files=files;files.mkdirs();} public Context getApplicationContext(){return this;} public java.io.File getFilesDir(){return files;} }',
        'android/os/Looper.java': 'package android.os; public class Looper { public static Looper getMainLooper(){return new Looper();} }',
        'android/os/Handler.java': 'package android.os; public class Handler { public Handler(Looper looper){} public boolean post(Runnable call){call.run();return true;} }',
        'android/os/Process.java': 'package android.os; public class Process { public static final int THREAD_PRIORITY_BACKGROUND=10; public static void setThreadPriority(int priority){} }',
        'android/os/Environment.java': 'package android.os; public class Environment { public static java.io.File root; public static java.io.File getExternalStorageDirectory(){return root;} }',
    }
    paths = []
    for name, text in stubs.items():
        path = work / 'runtime-src' / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        paths.append(path)
    test = work / 'CheckModCheckRuntime.java'
    test.write_text((launcher / 'android/test/port/launcher/CheckModCheckRuntime.java').read_text(encoding='utf-8')
                    .replace('port.launcher', package), encoding='utf-8')
    engine = (launcher / 'android/src/port/launcher/ModConflicts.java').read_text(encoding='utf-8').replace('port.launcher', package)
    engine = engine.replace('static Report load(File file) {', 'static Report load(File file) { CheckModCheckRuntime.beforeLoad();')
    engine = engine.replace('long start = System.currentTimeMillis();', 'CheckModCheckRuntime.beforeScan(); long start = System.currentTimeMillis();', 1)
    engine = engine.replace('r.fingerprint = fingerprintOf(files, p);', 'r.fingerprint = fingerprintOf(files, p); CheckModCheckRuntime.afterScanSnapshot();', 1)
    engine = engine.replace('return fingerprintOf(files, p);', 'String result = fingerprintOf(files, p); CheckModCheckRuntime.afterFingerprint(); return result;', 1)
    instrumented = work / 'ModConflicts.java'
    instrumented.write_text(engine, encoding='utf-8')
    subprocess.run([str(build.JAVA_HOME / 'bin/javac.exe'), '-J-Xmx512m', '--release', '8', '-nowarn', '-encoding', 'UTF-8',
                    '-cp', str(classes), '-d', str(runtime), *map(str, paths), str(test), str(instrumented)], check=True)
    if before is not None:
        old = work / 'ModCheck.java'
        old.write_text(before.read_text(encoding='utf-8').replace('port.launcher', package), encoding='utf-8')
        subprocess.run([str(build.JAVA_HOME / 'bin/javac.exe'), '-J-Xmx512m', '--release', '8', '-nowarn', '-encoding', 'UTF-8',
                        '-cp', os.pathsep.join(map(str, [runtime, classes])), '-d', str(runtime), str(old)], check=True)
    cp = os.pathsep.join(map(str, [runtime, classes, build.ANDROID_JAR]))
    for case in ('seed', 'restart', 'generation', 'cancel-show', 'scan-generation', 'scan-fingerprint', 'load-latency', 'hide-latency', 'hide-notice'):
        root = work / ('case-seed' if case == 'restart' else 'case-' + case)
        result = subprocess.run([str(build.JAVA_HOME / 'bin/java.exe'), '-ea', '-Xmx192m', '-cp', cp,
                        package + '.CheckModCheckRuntime', str(root), case], check=before is None, timeout=40,
                        capture_output=before is not None, text=True)
        if before is not None:
            assert result.returncode != 0, 'old controller unexpectedly passed ' + case
            assert 'AssertionError' in result.stderr, result.stderr
            print('PASS older controller rejected: ' + case + ': ' + result.stderr.splitlines()[0])


if __name__ == '__main__':
    main()
