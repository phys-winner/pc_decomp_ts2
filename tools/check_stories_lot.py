"""Execute the Stories' lot geometry hook (UI scale change) on fake lot objects: which are kept, which rebuilt, and why."""
from pathlib import Path
import audio_probe
root = Path(__file__).resolve().parents[1]
text = (root / 'android/host/stories_features.c').read_text(encoding='utf-8')


def part(start, end):
    first = text.index(start)
    return text[first:text.index(end, first)]


code = part('enum { LOT_KEPT', 'static int adaptive_on;') + part('static void lot_survives(', 'static uint32_t adaptive_setter(') + \
    part('void s2_ui_resized(void)', 'static int adaptive_hook(')
source = (root / 'tools/fixtures/stories_lot.c').read_text(encoding='utf-8').replace('/* PRODUCTION */', code)
audio_probe.ROOT = root / 'build/gen114/parityport/out/host-fixtures'
audio_probe.compile_probe('stories-lot', source, {}, compiler_override=audio_probe.CLANG,
                          extra_flags=['/clang:--target=x86_64-pc-windows-msvc', '/clang:-Wno-unused-function'])
print('Stories lot geometry: PASS')
