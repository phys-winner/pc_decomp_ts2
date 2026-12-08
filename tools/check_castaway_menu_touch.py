"""Exercise the Castaway menu picker and review-only camera owner barrier.

python -B tools/check_castaway_menu_touch.py --cc "zig cc"
Optionally pass --ndk <NDK root> for syntax checks of the native files
using the Android compiler, in both Castaway-enabled and Legacy-only modes.
"""
import argparse
import os
from pathlib import Path
import re
import shlex
import subprocess
import zig_build
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def production_sources():
    for name in ('android/host/sims2_touch.c', 'android/host/sims2_settings.c',
                 'android/host/sims2_settings.h', 'android/host/input.c',
                 'android/host/android_main.c', 'tools/build_android.py'):
        yield name, (ROOT / name).read_text(encoding='utf-8')


def fixture(source, input_source, user_source, temp, cc, env, review=False, grant=False, packet=False):
    def block(start, end):
        return source[source.index(start):source.index(end, source.index(start))]

    blocks = [block('#ifdef VOID_HAS_CASTAWAY\n/* CS state', 'static unsigned query_zero_logs'),
              block('#ifdef VOID_HAS_CASTAWAY\nstatic void cs_touch_transition', 'static _Atomic uint64_t shown_swipe;'),
              block('#ifdef VOID_HAS_CASTAWAY\n/* SimsCS.exe', 'void s2_touch_request_pick'),
              block('#ifdef VOID_HAS_CASTAWAY\n/* Caller holds pick_lock and the machine', 'void s2_touch_barrier(unsigned serial)')]
    test = (HERE / 'test_castaway_menu_touch.c').read_text(encoding='utf-8')
    flags = []
    if review:
        blocks += [block('static float touch_float(', 'int s2_touch_camera_projection('),
                   block('static int touch_camera_ground_delta(', 'static int touch_camera_translation(')]
        blocks.insert(2, 'static float touch_float(uint32_t);\n'
                         'static int touch_camera_ground_delta(const float *, float, float, float, float, uint64_t, float *);')
        flags += ['-DS2_CS_CAMERA_REVIEW']
    inserted = '\n'.join(blocks)
    # The text owner has its own state-machine fixture. Keep its production
    # scope layout when the optional CS text path is present in these blocks.
    settings = (ROOT / 'android/host/sims2_settings.h').read_text(encoding='utf-8')
    scope_end = settings.find('} s2_cs_text_scope;')
    if scope_end >= 0:
        scope_start = settings.rfind('typedef struct {', 0, scope_end)
        assert scope_start >= 0
        inserted = settings[scope_start:scope_end + len('} s2_cs_text_scope;')] + '\n' + inserted
    if packet:
        flags += ['-DFIXTURE_PACKET']
        fifo = input_source[input_source.index('static pthread_mutex_t input_lock'):]
        fifo = '#define void_input_touch_barrier fifo_touch_barrier\n' + fifo + '\n#undef void_input_touch_barrier\n'
        user = user_source[user_source.index('/* ------------------------------------------------------------- classes */'):
                           user_source.index('void void_window_client_size(')]
        user = user[:user.index('static wclass_t *find_class(')] + user[user.index('static window_t *find_window('):]
        user += user_source[user_source.index('typedef struct {\n    uint32_t hwnd, msg, wparam'):user_source.index('void s2_ui_scale_requested(')]
        user = user[:user.index('static uint32_t ui_scale_resize_size;')] + user[user.index('static __thread unsigned message_depth'):]
        user = user.replace('static void timers_post_due(void);\nstatic void timer_delivered(uint32_t hwnd, uint32_t id);', '')
        user += user_source[user_source.index('static int matches('):user_source.index('static void store_msg(')]
        a = user_source.index('WINAPI_EXPORT(U32, SetCursorPos, 2)')
        user += user_source[a:user_source.index('static int cursor_count;', a)]
        a = user_source.index('WINAPI_EXPORT(U32, GetKeyState, 1)')
        user += user_source[a:user_source.index('WINAPI_EXPORT(U32, LoadCursorA, 2)', a)]
        test = test.replace('/* INSERT POINT TRANSPORT HERE */', fifo + '\n' + user)
        flags += ['-Wno-unused-variable', '-Wno-unused-function'] # unrelated user32 declarations
    if grant:
        # Substitute the missing authorization, not the validation, queue or
        # transforms. Never build this as game code.
        tag = '\n}\n\nstatic int cs_camera_resolve'
        old = '    (void)a;\n    (void)cmd;\n    return 0;' + tag
        assert inserted.count(old) == 1
        inserted = inserted.replace(old, '    (void)cmd;\n    return fixture_route_grant(a->scope.scene);' + tag)
        flags += ['-DFIXTURE_GRANT']
        fifo = input_source[input_source.index('typedef struct { uint32_t msg, wparam, lparam, warp_hwnd; } pending_t;'):
                            input_source.index('void void_input_screen_size(')]
        fifo += '#define void_input_touch_barrier fifo_touch_barrier\n'
        start = input_source.index('static void pend(')
        fifo += input_source[start:input_source.index('#ifdef VOID_HAS_CASTAWAY', start)]
        fifo += input_source[input_source.index('int void_input_touch_barrier('):input_source.index('/* The game\'s character handler')]
        fifo = fifo.replace('static uint64_t pointer_generation = 1;', '')
        fifo += '#undef void_input_touch_barrier\n'
        fifo += input_source[input_source.index('void void_input_pump(void)'):]
        test = test.replace('/* INSERT INPUT FIFO HERE */', fifo)
    src = temp / 'fixture.c'
    src.write_text(test.replace('/* INSERT PROPOSED CODE HERE */', inserted), encoding='utf-8')
    exe = temp / ('fixture.exe' if os.name == 'nt' else 'fixture')
    zig_build.run([*cc, '-std=c11', '-Wall', '-Wextra', '-Werror', *flags,
                    '-I' + str(HERE), '-I' + str(ROOT / 'android/host'), str(src), '-o', str(exe), *(['-lm'] if os.name != 'nt' else [])],
                   cwd=temp, env=env, check=True)
    subprocess.run([str(exe)], cwd=temp, env=env, check=True)


def syntax(sources, temp, ndk, env):
    prebuilt = next((ndk / 'toolchains/llvm/prebuilt').iterdir())
    clang = prebuilt / 'bin' / ('clang.exe' if os.name == 'nt' else 'clang')
    header = temp / 'sims2_settings.h'
    header.write_text(sources['android/host/sims2_settings.h'], encoding='utf-8')
    for target in ('aarch64-linux-android26', 'armv7a-linux-androideabi26'):
        for castaway in ([], ['-DVOID_HAS_CASTAWAY'], ['-DVOID_HAS_CASTAWAY', '-DS2_CS_CAMERA_REVIEW']):
            for path, source in sources.items():
                if not path.endswith('.c'):
                    continue
                subprocess.run([str(clang), '--target=' + target, '--sysroot=' + str(prebuilt / 'sysroot'),
                                '-std=gnu11', '-fsyntax-only', '-DVOID_ANDROID_APP', *castaway,
                                '-I' + str(ROOT / 'android/runtime'), '-I' + str(ROOT / 'android/host'),
                                '-include', str(header), '-x', 'c', '-'], cwd=temp, env=env,
                               input=source.encode(), check=True)
    print('Android syntax checks passed (armv7a / aarch64; Legacy, Castaway, and camera review).')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cc', default='cc', help='native compiler command')
    parser.add_argument('--ndk', type=Path)
    args = parser.parse_args()
    # The concrete main-menu root is an original derived window, with the
    # same inherited methods used by the owner picker and ancestry guards.
    import hashlib
    import struct
    import pefile
    raw = (ROOT / 'original/SimsCS.exe').read_bytes()
    assert hashlib.sha256(raw).hexdigest() == 'cf3a34df999fc50e73ca9b67ae1269702b903ab0cff3b5a9b64486c9adc10081'
    pe = pefile.PE(data=raw, fast_load=True)
    for offset in (0x2C, 0x30, 0x40, 0xC0):
        assert pe.get_data(0x011CC088 - 0x400000 + offset, 4) == pe.get_data(0x011CA0D0 - 0x400000 + offset, 4)
    call = pe.get_data(0x006D6A2B - 0x400000, 5)
    assert call[0] == 0xE8 and 0x006D6A30 + struct.unpack('<i', call[1:])[0] == 0x006CA32C
    assert pe.get_data(0x006D6A3E - 0x400000, 6) == bytes.fromhex('c70688c01c01')
    print('PASS: pinned original concrete-root constructor, base call and inherited picker/window slots')
    call = pe.get_data(0x006D3928 - 0x400000, 5)
    assert call[0] == 0xE8 and 0x006D392D + struct.unpack('<i', call[1:])[0] == 0x006CA32C
    assert pe.get_data(0x006D393B - 0x400000, 6) == bytes.fromhex('c70700b61c01')
    for offset in (0x2C, 0x30, 0x40, 0xC0, 0x134, 0x148):
        assert pe.get_data(0x011CB600 - 0x400000 + offset, 4) == pe.get_data(0x011CA9E8 - 0x400000 + offset, 4)
    print('PASS: pinned original island-menu button constructor, base call and inherited window slots')
    assert pe.get_data(0x005873D2 - 0x400000, 10) == bytes.fromhex('8bf18975ece8502f1400')
    assert pe.get_data(0x00587403 - 0x400000, 6) == bytes.fromhex('c706104a1b01')
    for offset in (0x2C, 0xC0):
        assert pe.get_data(0x011B4A10 - 0x400000 + offset, 4) == pe.get_data(0x011CA0D0 - 0x400000 + offset, 4)
    print('PASS: pinned original pie constructor/base call and inherited parent/picker slots')
    sources = dict(production_sources())
    compile(sources['tools/build_android.py'], 'tools/build_android.py', 'exec')
    with TemporaryDirectory(prefix='menu-touch-check-', dir=ROOT / 'build') as scratch:
        temp = Path(scratch)
        env = dict(os.environ, TMP=scratch, TEMP=scratch, TMPDIR=scratch,
                   ZIG_GLOBAL_CACHE_DIR=str(temp / 'zig-global-cache'), ZIG_LOCAL_CACHE_DIR=str(temp / 'zig-cache'))
        user = (ROOT / 'android/host/user32.c').read_text(encoding='utf-8')
        for review, grant, packet in ((False, False, False), (True, False, False), (True, True, False), (False, False, True)):
            fixture(sources['android/host/sims2_touch.c'], sources['android/host/input.c'], user,
                    temp, shlex.split(args.cc), env, review, grant, packet)
        sources['android/host/user32.c'] = user
        if args.ndk:
            syntax(sources, temp, args.ndk.resolve(), env)


if __name__ == '__main__':
    main()
