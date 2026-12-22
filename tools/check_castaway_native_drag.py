"""Run the production CS drag adapter and selected *lifted* native routines.

No game/codegen. Fixture substitutes the window/event-bus and unrelated UI /
view-service boundaries. gpt-native-drag-probe.py separately runs the pinned
original WndProc/manager/scene bytes through those routing cases.
"""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shlex
import subprocess
import zig_build
from tempfile import TemporaryDirectory

import build_android
from castaway_drag_sites import apply

ROOT = Path(__file__).resolve().parents[1]
HOST = ROOT / 'android/host'
GEN = ROOT / 'generated/castaway-x86'
LIFT = {
    '004B8000': '004BFE90',
    '005D8000': '005DC6D8 005DC876',
    '004C0000': '004C7274 004C6B63 004C6928 004C6518 004C6B53 004C6FA1 004C6761',
    '00608000': '0060A6FF 0060A36F 0060B11E 0060AF23 00609E40 00609E2C 0060A07C 00609D30 0060B452 0060B48F 0060B176 0060A25C',
    '00438000': '0043E22A',
    '00CF8000': '00CFFC6C',
    '00D00000': '00D01E22',
}
OVERRIDE = {'004C7274', '004C6B63', '004C6518', '004C62B4'}


def cut(s, start, end):
    return s[s.index(start):s.index(end, s.index(start))]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--cc', default='zig cc')
    p.add_argument('--ndk', type=Path)
    p.add_argument('--root', type=Path, default=ROOT)
    p.add_argument('--adapter', type=Path)
    p.add_argument('--fixture', type=Path)
    p.add_argument('--tmp-dir', type=Path)
    a = p.parse_args()
    global HOST, GEN
    root = a.root.resolve()
    HOST = root / 'android/host'
    GEN = root / 'generated/castaway-x86'
    image = root / 'original/SimsCS.exe'
    assert hashlib.sha256(image.read_bytes()).hexdigest() == 'cf3a34df999fc50e73ca9b67ae1269702b903ab0cff3b5a9b64486c9adc10081'
    bodies = {}
    for stem, funcs in LIFT.items():
        path = GEN / f'castaway_{stem}.c'
        text = apply(path.read_bytes(), path.name).decode()
        for addr in funcs.split():
            start = text.index(f'void sub_{addr}(void) {{')
            body = text[start:text.index('\n}', start)+2]
            if addr in OVERRIDE:
                suffix = 'fixture_body' if addr == '004C6B63' else 'lifted'
                body = body.replace(f'void sub_{addr}(', f'void sub_{addr}_{suffix}(', 1)
            bodies[addr] = body
    calls = sorted(set(re.findall(r'\bsub_([0-9A-F]{8})\b', '\n'.join(bodies.values()))))
    fixture = (a.fixture or root / 'tools/fixtures/castaway_native_drag.c').read_text(encoding='utf-8')
    stubs = '\n'.join(f'void sub_{pc}(void) {{ unexpected(0x{pc}); }}' for pc in calls
                      if pc not in bodies and f'void sub_{pc}(' not in fixture)
    decls = '\n'.join(f'void sub_{pc}(void);' for pc in calls)
    adapter = (a.adapter or HOST / 'sims2_cs_drag.c').read_text(encoding='utf-8').replace('#include "host.h"', '')
    user = (HOST / 'user32.c').read_text()
    transport = cut(user, '/* ------------------------------------------------------------- classes */', 'void void_window_client_size(')
    transport = transport[:transport.index('static wclass_t *find_class(')] + transport[transport.index('static window_t *find_window('):]
    transport += cut(user, 'typedef struct {\n    uint32_t hwnd, msg, wparam', '/* Check/queue geometry before')
    transport = transport[:transport.index('static uint32_t ui_scale_resize_size;')] + transport[transport.index('static __thread unsigned message_depth'):]
    transport = transport.replace('static void timers_post_due(void);\nstatic void timer_delivered(uint32_t hwnd, uint32_t id);', '')
    transport += cut(user, 'static int matches(', '/* The Android layer\'s input reaches')
    transport += cut(user, 'static void message_returned(', 'WINAPI_EXPORT(U32, TranslateMessage, 1)')
    transport += cut(user, 'WINAPI_EXPORT(U32, SetCursorPos, 2)', '/* ---------------------------------------------------------- resources */')
    transport += cut(user, 'WINAPI_EXPORT(U32, SetCapture, 1)', 'WINAPI_EXPORT(U32, GetCapture, 0)')
    inp = (HOST / 'input.c').read_text()
    transport = inp[inp.index('static pthread_mutex_t input_lock'):]+ '\n' + transport
    fixture = fixture.replace('/* ADAPTER */', adapter).replace('/* TRANSPORT */', transport).replace('/* DECLS */', decls)
    # Keep actual localized register transfer, sentinel and flags macros.
    lifted = build_android.localize_registers(('\n'.join(bodies.values())+'\n').encode()).decode()
    fixture = fixture.replace('/* LIFTED */', lifted).replace('/* COLD STUBS */', stubs)
    with TemporaryDirectory(prefix='native-drag-', dir=a.tmp_dir or root / 'build', ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        src, exe = tmp / 'drag.c', tmp / ('drag.exe' if os.name == 'nt' else 'drag')
        src.write_text(fixture)
        env = dict(os.environ, ZIG_GLOBAL_CACHE_DIR=str(tmp / 'global'), ZIG_LOCAL_CACHE_DIR=str(tmp / 'local'))
        zig_build.run(shlex.split(a.cc) + ['-std=gnu11', '-I'+str(HOST), '-I'+str(root/'android/runtime'),
                       str(src), '-o', str(exe), *(['-lm'] if os.name != 'nt' else [])], env=env, check=True)
        subprocess.run([str(exe)], check=True)
        if a.ndk:
            pre = next((a.ndk.resolve() / 'toolchains/llvm/prebuilt').iterdir())
            clang = pre / 'bin' / ('clang.exe' if os.name == 'nt' else 'clang')
            for t in ('aarch64-linux-android26', 'armv7a-linux-androideabi26'):
                args = [str(clang), '--target='+t, '--sysroot='+str(pre/'sysroot'), '-std=gnu11', '-fsyntax-only',
                        '-I'+str(HOST), '-I'+str(root/'android/runtime')]
                for defines in ([], ['-DVOID_HAS_CASTAWAY'], ['-DVOID_HAS_CASTAWAY', '-DS2_CS_CAMERA_REVIEW']):
                    subprocess.run(args+defines+['-DVOID_ANDROID_APP'] + [str(HOST / f) for f in
                       ('sims2_cs_drag.c', 'sims2_touch.c', 'android_main.c', 'user32.c', 'input.c')], check=True)
                for stem in ('004C0000', '00590000', '00608000', '00658000', '00668000', '00700000', '00708000'):
                    f = GEN / f'castaway_{stem}.c'
                    text = f.read_bytes()
                    for addr in OVERRIDE:
                        text = text.replace(f'void sub_{addr}(void) {{'.encode(), f'void sub_{addr}_lifted(void) {{'.encode())
                    subprocess.run(args+['-I'+str(GEN), '-x', 'c', '-'], input=build_android.localize_registers(apply(text, f.name)), check=True)
            print('Focused host and seven patched lifted chunks: syntax PASS on armv7a and aarch64')


if __name__ == '__main__':
    main()
