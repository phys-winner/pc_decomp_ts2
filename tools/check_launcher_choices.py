"""Host checks for shared edition choices, DBPF language detection and complete renderer rows."""
import copy
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile

from build_game_apk import ROOT, JAVA_HOME, ANDROID_JAR
from check_launcher_mount import load
import dbpf
import stories_editions


def main():
    launcher = ROOT / 'android/launcher'
    package = load('shared_choices_launcher', launcher / 'tools/launcher.py')
    spec = json.loads((ROOT / 'android/port.json').read_text(encoding='utf-8'))
    manifest = (ROOT / 'android/app/AndroidManifest.xml').read_text(encoding='utf-8')
    selected, rendered_manifest = stories_editions.filter_configuration(
        copy.deepcopy(spec), manifest, {'petstories': {}, 'lifestories': {}})
    package.validate(selected)
    ids = [m['id'] for m in spec['renderers']['modes']]
    assert ids == ['gles', 'vulkan', 'vulkan-turnip', 'vulkan-panvk']
    assert selected['app']['sharedEditionSettings'] is True
    languages = [o for o in selected['options'] if o['key'].endswith('_language')]
    assert len(languages) == 4
    assert {o['sharedKey'] for o in languages} == {'global_game_language'}
    assert all(o['choices'] == languages[0]['choices'] for o in languages)
    for d in selected['distributions']:
        assert d.get('renderers', ids) == ids, d['id']
        assert d['languageResource'].endswith('TSData/Res/Text/Options.package')
    assert selected['distributions'][2]['theme']['playParticleStyle'] == 'paws'
    assert selected['distributions'][3]['theme']['playParticleStyle'] == 'stories'
    source = (launcher / 'android/src/port/launcher/Launch.java').read_text(encoding='utf-8')
    assert 'EditionChoices.migrate(values, Spec.get(context))' in source
    assert 'return gameLanguage(value)' in source
    assert source.count('option(o.key)') == 2  # Activity and Stories NativeActivity handoffs.
    assert 'return resolvedRenderer = Renderers.effective' in source  # Direct activity starts.
    activity = (launcher / 'android/src/port/launcher/LauncherActivity.java').read_text(encoding='utf-8')
    assert 'explicit != null && !spec.sharedEditionSettings' in activity  # Never rewrite global choice for one edition.
    assert 'EditionChoices.optionKey(option), value' in activity
    port_options = (ROOT / 'android/app/src/org/sims2/port/launcher/PortOptions.java').read_text(encoding='utf-8')
    assert 'EditionChoices.optionKey(option), value' in port_options
    assert 'android:process=":probe"' in package.expand_manifest(rendered_manifest, selected, package.java_package(selected, rendered_manifest))
    with tempfile.TemporaryDirectory(prefix='launcher-choices-') as directory:
        out = Path(directory)
        package.write_assets(selected, rendered_manifest, out / 'assets', ROOT)
        packed = json.loads((out / 'assets/launcher/port.json').read_text(encoding='utf-8'))
        assert all(d.get('renderers', ids) == ids for d in packed['distributions'])
        rows = b''.join(bytes([lang]) + text + b'\0\0' for lang, text in
                        [(1, b'English'), (4, b'Deutsch'), (13, b'Russian')])
        strings = bytes(64) + struct.pack('<HH', 0xFFFD, 3) + rows
        files = []
        for compressed in (False, True):
            path = out / f'fixture-{compressed}.package'
            dbpf.write_package(path, [((0x53545223, 0xFFFFFFFF, 1, 0), strings, compressed)])
            files.append(path)
        for n, data in enumerate((b'', b'DBPF', bytes(96), files[0].read_bytes()[:-2])):
            path = out / f'malformed-{n}.package'; path.write_bytes(data); files.append(path)
        for game, relative in (
            (os.environ.get('S2_GAME_DATA', 'C:/Games/The Sims 2 Legacy'), 'EP9/TSData/Res/Text/Options.package'),
            (os.environ.get('S2_CASTAWAY_DATA', 'C:/Games/The Sims 2/Castaway Stories'), 'TSData/Res/Text/Options.package'),
            (os.environ.get('S2_PETSTORIES_DATA', 'C:/Games/The Sims 2/Pet Stories'), 'TSData/Res/Text/Options.package'),
            (os.environ.get('S2_LIFESTORIES_DATA', 'C:/Games/The Sims 2/Life Stories'), 'TSData/Res/Text/Options.package')):
            path = Path(game) / relative
            if path.is_file(): files.append(path)
        sources = sorted((launcher / 'android/src/port/launcher').glob('*.java'))
        sources.append(launcher / 'android/test/port/launcher/CheckEditionChoices.java')
        subprocess.run([str(JAVA_HOME / 'bin/javac.exe'), '--release', '8', '-encoding', 'UTF-8',
                        '-cp', str(ANDROID_JAR), '-d', str(out), *map(str, sources)], check=True)
        subprocess.run([str(JAVA_HOME / 'bin/java.exe'), '-ea', '-cp', str(out) + os.pathsep + str(ANDROID_JAR),
                        'port.launcher.CheckEditionChoices', *map(str, files)], check=True)
    print('PASS four-edition packed config, shared in-game editor, direct starts and isolated probe manifest')


if __name__ == '__main__':
    main()
