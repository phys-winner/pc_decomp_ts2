"""Adaptive interface: a catalogue that was laid out for the wide root is laid out again when the root gets narrower.

Closing the options rebuilds the Build/Buy catalogue while the root is still wide, so its right end was off the screen
(Castaway, Life Stories and Pet Stories). The fixture runs the production code; with the original executables present the
addresses, slots and offsets of the panel classes are checked too.
"""
from pathlib import Path
import re, struct
import audio_probe
root = Path(__file__).resolve().parents[1]
host = root / 'android/host'
read = lambda name: (host / name).read_text(encoding='utf-8') if (host / name).exists() else ''


def part(text, start, end):
    if start not in text: return ''
    first = text.index(start)
    return text[first:text.index(end, first)]


header, stories, castaway = read('ui_panels.h'), read('stories_features.c'), read('sims2_settings.c')
fixture = (root / 'tools/fixtures/panel_fit.c').read_text(encoding='utf-8')
number = r'(0x[0-9A-Fa-f]+)u?'
# name: (free-width method, slot, window, resize flag), catalogue table, layout method
EXPECT = {'PS': ((0x596D80, 0x84, 0x54, 0xA0), 0x1148030, 0x598E8A), 'LS': ((0x576BD1, 0x7C, 0xE4, 0x56), 0x1098E88, 0x5786DD),
          'CS': ((0x5A2CA4, 0x84, 0x54, 0xA0), 0x11BEB68, 0x5A4DB6)}
for name, (site, table, layout) in EXPECT.items():
    ours = [tuple(int(v, 16) for v in m) for m in
            re.findall(r'\{\s*' + r',\s*'.join([number] * 4) + r'\s*\}', castaway if name == 'CS' else stories)]
    if name == 'CS':
        code = 'static void cs_panel_width_hook(void)'
        code = 'static const s2_panel_sites cs_panels' + part(castaway, 'static const s2_panel_sites cs_panels', '/* A HUD flyout')[37:] if code in castaway else ''
        code = code.replace('int s2_touch_cs_layout_begin(uint32_t manager, uint32_t root);\nvoid s2_touch_cs_layout_end(void);\n', '')
    else:
        code = f'#define VOID_{"PET" if name == "PS" else "LIFE"}STORIES\n' + part(stories, '#if defined(VOID_PETSTORIES)\nstatic const s2_panel_sites', '/* Owner thread') if header else ''
        code += '\n' + part(stories, 'int s2_stories_fit_tick(', '\n}\n') + '\n}\n'
    body = (header + '\n' + code).replace('#include <stdint.h>', '')
    defines = f'#define WIDTH {site[0]:#x}u\n#define SLOT {site[1]:#x}\n#define WINDOW_AT {site[2]:#x}\n#define RESIZE_AT {site[3]:#x}\n'
    defines += ('' if name == 'CS' else '#define STORIES\n') + ('#define FIXED\n' if header else '')
    audio_probe.compile_probe(f'panel-fit-{name}', defines + fixture.replace('/* PRODUCTION */', body), {}, compiler_override=audio_probe.CLANG,
                              extra_flags=['/clang:--target=x86_64-pc-windows-msvc', '/clang:-Wno-unused-function', '/UNDEBUG'])
    assert site in ours, f'{name}: {site} not in the sources'
    path = root / f'original/Sims{name}.exe'
    if not path.exists():
        print(name, 'original executable not here: addresses not checked'); continue
    b = path.read_bytes(); pe = struct.unpack_from('<I', b, 0x3C)[0]; s = pe + 24 + struct.unpack_from('<H', b, pe + 20)[0]
    sections = [struct.unpack_from('<IIII', b, s + 40 * i + 8) for i in range(struct.unpack_from('<H', b, pe + 6)[0])]
    off = lambda a: next(ro + a - 0x400000 - v for _, v, rs, ro in sections if v <= a - 0x400000 < v + rs)
    assert struct.unpack_from('<I', b, off(table + site[1]))[0] == site[0], name
    method = b[off(site[0]):off(site[0]) + 0x60]
    assert re.search(rb'[\x8b\x39\x83][\x40-\xbf]' + (struct.pack('<I', site[2]) if site[2] > 0x7f else bytes([site[2]])), method), f'{name}: window offset'
    print(f'{name}: free width {site[0]:#x} is slot {site[1]:#x} of the catalogue table {table:#x}')
assert 'adaptive_hook(panels.width,panel_width_hook,&panel_width)' in part(stories, 'void s2_stories_adaptive_init(void)', '\n}')
assert 'cs_fit_panels(manager, root);' in part(castaway, 'void s2_fit_tick(void)', '\n}')
print('panel layout: PASS')
