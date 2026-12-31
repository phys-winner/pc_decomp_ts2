"""Check per-edition Downloads discovery, spec filtering, and launcher/app Java compilation."""
import copy
import json
import os
from pathlib import Path
import subprocess
import tempfile

from check_launcher_mount import ROOT, load


def main():
    launcher = ROOT / 'android/launcher'
    os.environ['PORT_LAUNCHER'] = str(launcher)
    build = load('download_discovery_build', ROOT / 'tools/build_game_apk.py')
    renderer = load('download_discovery_renderer', launcher / 'tools/launcher.py')
    stories = load('download_discovery_stories', ROOT / 'tools/stories_editions.py')
    spec = json.loads((ROOT / 'android/port.json').read_text(encoding='utf-8'))
    manifest = (ROOT / 'android/app/AndroidManifest.xml').read_text(encoding='utf-8')
    expected = {'legacy': 'ts2_game_data_md5_', 'castaway': 'ts2_cs_game_data_md5_',
                'petstories': 'ts2_ps_game_data_md5_', 'lifestories': 'ts2_ls_game_data_md5_'}
    assert spec['app']['downloadArchivePrefixes'] == expected
    # The descriptor deliberately names optional Stories audio editions (parity2).
    # The packager filters them before passing the spec to the shared launcher.
    def validate_base(value):
        prepared, _ = stories.filter_configuration(copy.deepcopy(value), manifest, [])
        renderer.validate(prepared)

    validate_base(spec)
    for selected in ([], ['petstories'], ['lifestories'], ['petstories', 'lifestories']):
        filtered, _ = stories.filter_configuration(copy.deepcopy(spec), manifest, selected)
        assert set(filtered['app']['downloadArchivePrefixes']) == {'legacy', 'castaway'} | set(selected)
        renderer.validate(filtered)
        audio = next(option for option in filtered['options'] if option['key'] == 'audio_cubic')
        assert set(audio['only']) == {'legacy', 'castaway'} | set(selected)
        filtered['distributions'] = [d for d in filtered['distributions'] if d['id'] != 'castaway']
        filtered['app']['downloadArchivePrefixes'].pop('castaway')
        filtered['options'] = [o for o in filtered['options'] if o.get('only') != ['castaway']]
        for option in filtered['options']:
            if 'only' in option:
                option['only'] = [item for item in option['only'] if item != 'castaway']
        renderer.validate(filtered)
    for bad in ({'legacy': '../bad'}, {'legacy': ''}, {'legacy': 123}, {'ghost': 'prefix_'},
                {'legacy': 'same', 'castaway': 'SAME_more'}, []):
        broken = copy.deepcopy(spec)
        broken['app']['downloadArchivePrefixes'] = bad
        try:
            validate_base(broken)
            raise AssertionError(f'accepted invalid prefixes: {bad!r}')
        except renderer.SpecError:
            pass
    old = copy.deepcopy(spec)
    del old['app']['downloadArchivePrefixes']
    validate_base(old)
    new_only = copy.deepcopy(spec)
    del new_only['app']['downloadArchivePrefix']
    validate_base(new_only)
    activity = (launcher / 'android/src/port/launcher/LauncherActivity.java').read_text(encoding='utf-8')
    assert 'ArchiveDiscovery.find(downloadsFolder(), prefixes, ready)' in activity
    assert 'ArchiveDiscovery.forEdition(installed.downloads, d.id)' in activity
    assert '() -> chooseGameArchive(d)' in activity
    assert 'readArchive(null, archives.get(which))' in activity
    build_source = (ROOT / 'tools/build_game_apk.py').read_text(encoding='utf-8')
    assert 'prefixes.pop("castaway", None)' in build_source
    print('PASS archive-prefix validation, legacy compatibility, edition filtering and UI wiring', flush=True)
    package = renderer.java_package(spec, manifest)
    fixture = launcher / 'android/test/port/launcher/CheckArchiveDiscovery.java'
    with tempfile.TemporaryDirectory(prefix='download-discovery-check-') as directory:
        work = Path(directory)
        sources = renderer.render_sources(package, work / 'src')
        sources += sorted((ROOT / 'android/app/src').rglob('*.java'))
        # Generate symbols from current resources; an older APK's R.java may omit new strings.
        import xml.etree.ElementTree as ET
        generated_r = work / 'R.java'
        resource_root = ROOT / 'android/app/res'
        groups = {}
        for path in (resource_root / 'values').glob('*.xml'):
            for row in ET.parse(path).getroot():
                if row.get('name') and row.tag not in ('item', 'declare-styleable'):
                    groups.setdefault(row.tag.replace('-', '_'), set()).add(row.get('name'))
        for kind in ('drawable', 'mipmap', 'xml'):
            groups[kind] = {p.stem for folder in resource_root.glob(kind + '*') for p in folder.iterdir() if p.is_file()}
        generated_r.write_text('package org.sims2.port; public final class R {' + ''.join(
            'public static final class ' + kind + '{' + ''.join('public static final int ' + name + '=' + str(i+1) + ';' for i,name in enumerate(sorted(names))) + '}'
            for kind,names in groups.items()) + '}', encoding='utf-8')
        assert generated_r.is_file(), 'existing generated R.java required for this no-APK check'
        sources.append(generated_r)
        test = work / fixture.name
        test.write_text(fixture.read_text(encoding='utf-8').replace('port.launcher', package), encoding='utf-8')
        classes = work / 'classes'
        classes.mkdir()
        subprocess.run([str(build.JAVA_HOME / 'bin/javac.exe'), '--release', '8', '-encoding', 'UTF-8',
                        '-cp', str(build.ANDROID_JAR), '-d', str(classes), *map(str, sources), str(test)], check=True)
        subprocess.run([str(build.JAVA_HOME / 'bin/java.exe'), '-ea', '-cp', str(classes) + os.pathsep + str(build.ANDROID_JAR),
                        package + '.CheckArchiveDiscovery', str(work / 'cases')], check=True)
    print('PASS rendered launcher + all app Java compile against android.jar', flush=True)


if __name__ == '__main__':
    main()
