"""Check save-transfer localization, selections, wiring and full Java compilation."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

from check_launcher_mount import ROOT, load
import save_transfer_job_fixtures as job_fixtures


def main():
    launcher = ROOT / 'android/launcher'
    os.environ['PORT_LAUNCHER'] = str(launcher)
    build = load('save_transfer_ui_build', ROOT / 'tools/build_game_apk.py')
    renderer = load('save_transfer_ui_renderer', launcher / 'tools/launcher.py')
    config = json.loads((ROOT / 'android/port.json').read_text(encoding='utf-8'))
    manifest = (ROOT / 'android/app/AndroidManifest.xml').read_text(encoding='utf-8')
    package = renderer.java_package(config, manifest)
    fixture = launcher / 'android/test/port/launcher/CheckSaveTransferUi.java'
    with tempfile.TemporaryDirectory(prefix='save-transfer-ui-check-') as directory:
        work = Path(directory)
        sources = renderer.render_sources(package, work / 'src')
        sources += sorted((ROOT / 'android/app/src').rglob('*.java'))
        # Generate the resource symbols from this source tree; a previous APK's R.java
        # can silently be stale when another track adds settings labels.
        generated = work / 'generated'
        resource_manifest = work / 'AndroidManifest.xml'
        resource_manifest.write_text(renderer.expand_manifest(manifest, config, package), encoding='utf-8')
        resources = work / 'resources.zip'
        subprocess.run([str(build.TOOLS / 'aapt2.exe'), 'compile', '--dir', str(ROOT / 'android/app/res'),
                        '-o', str(resources)], check=True)
        subprocess.run([str(build.TOOLS / 'aapt2.exe'), 'link', '-I', str(build.ANDROID_JAR),
                        '--manifest', str(resource_manifest), '--java', str(generated),
                        '-o', str(work / 'resource-check.ap_'), str(resources)], check=True)
        sources += sorted(generated.rglob('*.java'))
        test = work / fixture.name
        test.write_text(fixture.read_text(encoding='utf-8').replace('port.launcher', package), encoding='utf-8')
        classes = work / 'classes'
        classes.mkdir()
        subprocess.run([str(build.JAVA_HOME / 'bin/javac.exe'), '--release', '8', '-encoding', 'UTF-8',
                        '-cp', str(build.ANDROID_JAR), '-d', str(classes), *map(str, sources), str(test)], check=True)
        subprocess.run([str(build.JAVA_HOME / 'bin/java.exe'), '-ea', '-cp', str(classes) + os.pathsep + str(build.ANDROID_JAR),
                        package + '.CheckSaveTransferUi', str(work / 'cases')], check=True)
        activity = (launcher / 'android/src/port/launcher/LauncherActivity.java').read_text(encoding='utf-8')
        def class_body(marker):
            start = activity.index(marker)
            opening = activity.index('{', start)
            depth = 0
            for position in range(opening, len(activity)):
                if activity[position] == '{':
                    depth += 1
                elif activity[position] == '}':
                    depth -= 1
                    if depth == 0:
                        return activity[start:position + 1]
            raise AssertionError('unterminated class: ' + marker)
        actual = class_body('private static final class SaveChoice') + '\n' + class_body('private final class SaveJob')
        actual = actual.replace('LauncherActivity.this', 'CheckSaveTransferJob.this')
        template = job_fixtures.IMPORT_JOB
        harness = work / 'CheckSaveTransferJob.java'
        harness.write_text(template.replace('/* ACTUAL_CLASSES */', actual), encoding='utf-8')
        host_classes = work / 'host-classes'
        host_classes.mkdir()
        subprocess.run([str(build.JAVA_HOME / 'bin/javac.exe'), '--release', '8', '-encoding', 'UTF-8',
                        '-d', str(host_classes), str(launcher / 'android/src/port/launcher/SaveChoices.java'), str(harness)], check=True)
        subprocess.run([str(build.JAVA_HOME / 'bin/java.exe'), '-ea', '-cp', str(host_classes),
                        'port.launcher.CheckSaveTransferJob', str(work / 'job-cases')], check=True)
        export_actual = class_body('private final class SaveExportJob').replace('LauncherActivity.this', 'CheckSaveExportJob.this')
        export_template = job_fixtures.EXPORT_JOB
        export_harness = work / 'CheckSaveExportJob.java'
        export_harness.write_text(export_template.replace('/* ACTUAL_CLASS */', export_actual), encoding='utf-8')
        media = work / 'android/media/MediaScannerConnection.java'
        media.parent.mkdir(parents=True)
        media.write_text('package android.media; public class MediaScannerConnection { public static int scans; public static boolean fail; public static void scanFile(Object c,String[] p,String[] m,Object l){ scans++; if(fail) throw new RuntimeException(); } }', encoding='utf-8')
        log = work / 'android/util/Log.java'
        log.parent.mkdir(parents=True)
        log.write_text('package android.util; public class Log { public static int w(String t,String m,Throwable e){return 0;} }', encoding='utf-8')
        subprocess.run([str(build.JAVA_HOME / 'bin/javac.exe'), '--release', '8', '-encoding', 'UTF-8',
                        '-d', str(host_classes), str(launcher / 'android/src/port/launcher/SaveChoices.java'),
                        str(media), str(log), str(export_harness)], check=True)
        subprocess.run([str(build.JAVA_HOME / 'bin/java.exe'), '-ea', '-cp', str(host_classes),
                        'port.launcher.CheckSaveExportJob', str(work / 'export-job-cases')], check=True)
    activity = (launcher / 'android/src/port/launcher/LauncherActivity.java').read_text(encoding='utf-8')
    assert 'SaveChoices.selected(plans, checked)' in activity and 'SaveChoices.selected(sources, checked)' in activity
    assert 'SaveChoices.any(checked)' in activity and 'SAVE_NOT_INSTALLED' in activity
    assert 'distribution == null || !Launch.present(this, distribution) || !ready(distribution)' in activity
    assert 'saveImportAwaitingReady' in activity and 'if (saveImportAwaitingReady && pendingZip != null)' in activity
    assert 'saveDialogStage' in activity and 'saveArchiveUri' in activity and 'resumeSaveDialog()' in activity
    assert 'if (saveTransferDialog != null) saveTransferDialog.dismiss()' in activity
    assert 'if (pendingJob instanceof SaveJob) closeQuietly' in activity
    assert 'background(() -> SaveExport.scan(' in activity
    assert 'postFrameCallback' in activity and 'firstFrameObserved' in activity
    assert 'transferIdle && saveSourcesKnown && !saveSources.isEmpty()' in activity
    assert 'pendingZip == null && archiveReader == null && pendingJob == null' in activity
    gating = activity.split('if (!gameSettingsVisible && (section == Texts.RENDERER', 1)[1].split(')) {', 1)[0]
    assert 'Texts.SPACE' not in gating, 'save transfer must remain available with no edition installed'
    export = activity.split('private final class SaveExportJob', 1)[1].split('private void resumeSaveDialog', 1)[0]
    assert 'NeighborhoodBackup.tryLock(getFilesDir())' in export and 'gameProcessAlive()' in export
    assert 'getUsableSpace()' in export and 'SaveExport.export(' in export and 'MediaScannerConnection.scanFile' in export
    assert 'SAVE_PARTIAL' in activity and 'completed.add(choice.plan.edition)' in activity
    assert 'Files.exists(choice.target.toPath(), java.nio.file.LinkOption.NOFOLLOW_LINKS)' in activity
    assert 'MisplacedSaves.scan(root)' in activity and 'ui.dialogShowing()' in activity
    assert 'misplaced.seen.' in activity and 'misplaced.never' in activity and 'result.size() == 5' in activity
    assert 'getIntent().getStringExtra("userdata")' in activity
    print('PASS save-transfer UI wiring and rendered launcher + app Java compile', flush=True)


if __name__ == '__main__':
    main()
