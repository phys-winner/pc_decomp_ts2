"""Render production Canvas paths and particles through a small Java2D host adapter."""
import json
from pathlib import Path
import subprocess
import tempfile

from build_game_apk import ROOT, JAVA_HOME
from check_renderer_failure import block


def main():
    source = ROOT / 'android/launcher/android/src/port/launcher'
    ui = (source / 'Ui.java').read_text(encoding='utf-8')
    methods = '\n'.join(block(ui, marker).replace('@Override ', '') for marker in (
        'private void motifPath(', 'private Drawable motifBackground(', 'private void drawPaw(',
        'private void drawMotifs(', 'private void drawWater(', 'private void drawPlumbob(',
        'private void drawStars(', 'static float waterLevel('))
    methods = methods.replace('android.graphics.ColorFilter', 'Object').replace('android.graphics.PixelFormat.TRANSLUCENT', '0')
    fixture = ROOT / 'android/launcher/android/test/port/launcher/CheckPlayArt.java'
    output = ROOT / 'build/gen178/w/launch2/play-buttons'
    spec = json.loads((ROOT / 'android/port.json').read_text(encoding='utf-8'))
    themes = [spec['theme'], spec['distributions'][1]['theme'],
              spec['storiesEditions']['petstories']['distribution']['theme'],
              spec['storiesEditions']['lifestories']['distribution']['theme']]
    colors = ['FF' + theme[key].lstrip('#') for theme in themes for key in ('primaryFill', 'accentDark', 'playParticles')]
    with tempfile.TemporaryDirectory(prefix='play-art-') as directory:
        out = Path(directory)
        java = out / 'CheckPlayArt.java'
        java.write_text(fixture.read_text(encoding='utf-8').replace('/* PRODUCTION_METHODS */', methods), encoding='utf-8')
        subprocess.run([str(JAVA_HOME / 'bin/javac.exe'), '--release', '8', '-encoding', 'UTF-8', '-d', str(out),
                        str(source / 'PlayParticles.java'), str(java)], check=True)
        subprocess.run([str(JAVA_HOME / 'bin/java.exe'), '-Djava.awt.headless=true', '-ea', '-cp', str(out),
                        'port.launcher.CheckPlayArt', str(output), *colors], check=True)
    print(output.relative_to(ROOT))


if __name__ == '__main__':
    main()
