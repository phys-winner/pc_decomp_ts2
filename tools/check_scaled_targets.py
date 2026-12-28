"""A changed render scale (split screen, a resized window, the Render Scale option) keeps the pictures
the games hold in screen-sized targets. The Stories games paint their ground there once and copy it
afterwards, Legacy its mirrors while the game is paused: a lost target stays black until the camera moves."""
from pathlib import Path
import os, subprocess, tempfile
import zig_build

host = Path(__file__).resolve().parents[1] / 'android/host'
core = (host.parent / 'render/s2r_core.c').read_text(encoding='utf-8')
assert 'preserve_scaled_contents = scale != was && s2_edition()->preserve_scaled_targets;' in core
source = '''#include <stdio.h>
#include "edition_binding.h"
int main(void){printf("%u",s2_edition()->preserve_scaled_targets);return 0;}
'''
with tempfile.TemporaryDirectory() as folder:
    c, exe = Path(folder) / 'scaled.c', Path(folder) / 'scaled.exe'
    c.write_text(source, encoding='utf-8')
    zig_build.run(['zig', 'cc', '-w', '-I', str(host), str(c), '-o', str(exe)], check=True)
    for edition in ('legacy', 'castaway', 'petstories', 'lifestories'):
        kept = subprocess.run([str(exe)], env={**os.environ, 'PORT_DISTRIBUTION': edition}, check=True,
                              capture_output=True, text=True).stdout
        assert kept == '1', edition + ': the ground or the mirrors are black after a change of the render scale'
print('PASS scaled targets: all four editions keep their screen-sized pictures')
