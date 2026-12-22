"""Exercise save-import archive discovery, publication, recovery and launcher wiring."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

from check_launcher_mount import ROOT, load


def main():
    launcher = ROOT / 'android/launcher'
    os.environ['PORT_LAUNCHER'] = str(launcher)
    build = load('save_import_build', ROOT / 'tools/build_game_apk.py')
    renderer = load('save_import_renderer', launcher / 'tools/launcher.py')
    config = json.loads((ROOT / 'android/port.json').read_text(encoding='utf-8'))
    manifest = (ROOT / 'android/app/AndroidManifest.xml').read_text(encoding='utf-8')
    package = renderer.java_package(config, manifest)
    fixture = launcher / 'android/test/port/launcher/CheckSaveImport.java'
    with tempfile.TemporaryDirectory(prefix='save-import-check-') as directory:
        work = Path(directory)
        sources = renderer.render_sources(package, work / 'src')
        test = work / fixture.name
        test.write_text(fixture.read_text(encoding='utf-8').replace('port.launcher', package), encoding='utf-8')
        classes = work / 'classes'
        classes.mkdir()
        subprocess.run([str(build.JAVA_HOME / 'bin/javac.exe'), '--release', '8', '-encoding', 'UTF-8',
                        '-cp', str(build.ANDROID_JAR), '-d', str(classes), *map(str, sources), str(test)], check=True)
        subprocess.run([str(build.JAVA_HOME / 'bin/java.exe'), '-ea', '-cp', str(classes) + os.pathsep + str(build.ANDROID_JAR),
                        package + '.CheckSaveImport', str(work / 'cases')], check=True)
    print('PASS all launcher sources compile and save-import JVM scenarios', flush=True)
    source = launcher / 'android/src/port/launcher/LauncherActivity.java'
    activity = source.read_text(encoding='utf-8')
    game = (ROOT / 'android/app/src/org/sims2/port/GameActivity.java').read_text(encoding='utf-8')
    stories = (ROOT / 'android/app/src/org/sims2/port/StoriesEngine.java').read_text(encoding='utf-8')
    assert 'SaveImport.find(' in activity, 'archive picker must discover profiles'
    assert 'plan.isEmpty() && saves.isEmpty()' in activity, 'saves-only ZIP must not be rejected'
    assert 'if (plan.isEmpty()) askSaveImports(); else askImport();' in activity
    assert 'ASK_SAVE_ZIP' in activity and 'Texts.SAVE_IMPORT' in activity, 'Space card picker missing'
    assert 'Texts.SAVE_NO_BACKUP' in activity, 'no-backup import hint missing'
    assert 'importingSaves' in activity and 'job instanceof MountJob && importedWithSaves' in activity
    assert 'SaveImport.apply(' in activity, 'launcher must publish imported profiles'
    job = activity.split('private final class SaveJob', 1)[1].split('private String importTitle', 1)[0]
    assert 'NeighborhoodBackup.tryLock(getFilesDir())' in job and 'gameProcessAlive()' in job
    assert 'SaveImport.profile(root, edition, requested)' in activity and 'userdata-qa-[A-Za-z0-9_-]{1,64}' in activity
    assert 'SaveImport.recover(' in activity and 'recoverSaveImports()' in activity, 'launcher startup recovery missing'
    assert game.index('SaveImport.recover(data)') < game.index('Files.createDirectories(data.toPath())')
    assert stories.index('SaveImport.recover(profile)') < stories.index('!profile.isDirectory() && !profile.mkdirs()')
    assert 'NeighborhoodBackup.tryLock(getFilesDir())' in game
    assert 'NeighborhoodBackup.tryLock(context.getFilesDir())' in stories
    assert 'Import saves from archive' in (launcher / 'android/src/port/launcher/SaveImportTexts.java').read_text(encoding='utf-8'), 'English import text missing'
    print('PASS save-import launcher and game startup wiring')


if __name__ == '__main__':
    main()
