"""Adaptive interface of the Stories: which windows of the original RunModal leave the enlarged HUD layout.

The wall-view flyout of the HUD wheel is modal too. It must keep the layout (0.6.1-dev dropped it while the flyout was open).
The fixture runs the production hook and layout code; with the original executables present, the flyout's way to RunModal
is proved as well.
"""
from pathlib import Path
import re, struct
import audio_probe
root = Path(__file__).resolve().parents[1]


def part(name, start, end):
    text = (root / 'android/host' / name).read_text(encoding='utf-8')
    first = text.index(start)
    return text[first:text.index(end, first)]


source = (root / 'tools/fixtures/stories_modal.c').read_text(encoding='utf-8')
features = part('stories_features.c', 'static uint32_t adaptive_setter(', '/* CS ui_bounded_factor') + \
    part('stories_features.c', '/* Before RunModal', '/* The game laid its root out')
if 'int s2_stories_modal_panel(' in (root / 'android/host/stories_features.c').read_text(encoding='utf-8'):
    features += part('stories_features.c', 'int s2_stories_modal_panel(', '/* Before RunModal')
    features = 'int s2_stories_modal_panel(uint32_t,uint32_t,uint32_t);\n' + features
panels_h = root / 'android/host/ui_panels.h'
if panels_h.exists(): features = part('ui_panels.h', 'static int s2_ui_flyout(', '#endif') + features
source = source.replace('/* FEATURES */', features)
hook = part('stories_controls.c', 'static void modal_hook(void)', 'static void root_hook(void)')
panels = re.search(r'^static unsigned modal_panels;.*$', (root / 'android/host/stories_controls.c').read_text(encoding='utf-8'), re.M)
source = source.replace('/* CONTROLS */', (panels.group(0) + '\n' if panels else '') + hook)
audio_probe.compile_probe('stories-modal', source, {}, compiler_override=audio_probe.CLANG,
                          extra_flags=['/clang:--target=x86_64-pc-windows-msvc', '/clang:-Wno-unused-function', '/UNDEBUG'])

# Flyout opener: child buttons 4, 1, 3, 2 of the window at +4 are set, then manager->RunModal(window) (slot +A8).
SITES = {'PS': (0x4CA8AC, 0x4CA97F, 0x4CBEE9), 'LS': (0x4BDD15, 0x4BDDE6, 0x4BEEFF),
         'CS': (0x4D52BA, 0x4D538D, 0x4D6A28)}  # Castaway: the rule runs in check_castaway_menu_touch.py
binding = (root / 'android/host/controls_binding.c').read_text(encoding='utf-8')
for name, (opener, call, lookup) in SITES.items():
    path = root / f'original/Sims{name}.exe'
    if not path.exists():
        print(name, 'original executable not here: addresses not checked'); continue
    b = path.read_bytes(); pe = struct.unpack_from('<I', b, 0x3C)[0]; s = pe + 24 + struct.unpack_from('<H', b, pe + 20)[0]
    sections = [struct.unpack_from('<IIII', b, s + 40 * i + 8) for i in range(struct.unpack_from('<H', b, pe + 6)[0])]
    off = lambda a: next(ro + a - 0x400000 - v for _, v, rs, ro in sections if v <= a - 0x400000 < v + rs)
    row = '.manager_vt=0x11D2300u .manager_run_modal=0x709813u' if name == 'CS' else binding[binding.index(f'.edition=S2_EDITION_{name},'):]
    vt, run = (int(re.search(rf'\.{k}=0x([0-9A-F]+)u', row).group(1), 16) for k in ('manager_vt', 'manager_run_modal'))
    assert struct.unpack_from('<I', b, off(vt + 0xA8))[0] == run, name
    assert b[off(call) - 1:off(call) + 6] == bytes.fromhex('50ff92a8000000'), name
    body = b[off(opener):off(call)]
    assert re.findall(rb'\x50\x6a([\x01-\x04])[\x50-\x57]\xe8', body) == [b'\x04', b'\x01', b'\x03', b'\x02'], name
    assert b[off(lookup):off(lookup) + 5] == bytes.fromhex('6800400000'), name
    print(f'{name}: wall-view flyout 4000 opens through RunModal {run:#x} at {call:#x}')
print('Stories modal layout: PASS')
