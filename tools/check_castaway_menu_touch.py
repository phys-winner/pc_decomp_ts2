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
        blocks += [block('static float touch_float(', 'int s2_touch_camera_projection(')]
        blocks.insert(2, 'static float touch_float(uint32_t);')
        flags += ['-DS2_CS_CAMERA_REVIEW']
    from check_virtual_query import function
    blocks.insert(0, ''.join(function(source, 'static uint32_t touch_' + name) for name in ('guest_pick(', 'under_description(')))
    # Back closes the "..." drawer: the shared walk, the button centre and the Legacy half.
    pie = (ROOT / 'android/host/pie_hit.c').read_text(encoding='utf-8')
    blocks[0:0] = [next(line for line in source.splitlines() if line.startswith('enum { TOUCH_DRAWER_EXIT')),
                   function(pie, 'void s2_pie_center('),
                   next(line for line in source.splitlines() if line.startswith('static int touch_drawer_query(')),
                   *(function(source, 'static uint32_t touch_' + name) for name in ('visible_window(', 'drawer_exit('))]
    if not review:
        blocks.insert(0, function(source, 'static unsigned cs_camera_mode('))
    inserted = '\n'.join(blocks)
    ui_header=(ROOT/'android/host/ui_targets.h').read_text(encoding='utf-8')
    ui_body=(ROOT/'android/host/ui_targets.c').read_text(encoding='utf-8')
    ui_body='\n'.join(line for line in ui_body.splitlines() if not line.startswith('#include "'))
    inserted=ui_header+'\n'+ui_body+'\n'+inserted
    camera_header=(ROOT/'android/host/camera_motion.h').read_text(encoding='utf-8')
    camera_header=camera_header.replace('#include <pthread.h>','typedef int pthread_mutex_t; /* fixture lock */')
    camera_body=(ROOT/'android/host/camera_motion.c').read_text(encoding='utf-8')
    camera_body=camera_body.replace('#include "host.h"','').replace('#include "camera_motion.h"','')
    binding_headers=['#define VOID_CASTAWAY_ONLY 1']
    for name in ('edition_binding.h','stories_widgets.h','stories_tools.h','stories_catalog.h','stories_text.h','stories_caf.h','controls_binding.h'):
        data=(ROOT/'android/host'/name).read_text(encoding='utf-8')
        binding_headers.append('\n'.join(line for line in data.splitlines() if not line.startswith('#include "')))
    bindings=(ROOT/'android/host/controls_binding.c').read_text(encoding='utf-8')
    bindings='\n'.join(line for line in bindings.splitlines() if not line.startswith('#include "'))
    caf_body=(ROOT/'android/host/stories_caf.c').read_text(encoding='utf-8')
    caf_body='\n'.join(line for line in caf_body.splitlines() if not line.startswith('#include "'))
    inserted=camera_header+'\n'+'\n'.join(binding_headers)+'\n'+bindings+'\n'+caf_body+'\n'+inserted+'\n'+camera_body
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
        inserted += ('\n#define touch_query(x,y,r,p,k,t) cs_touch_query_radius(x,y,r,p)\n'
                     + function(source, 'int s2_touch_ui_pick(') + '#undef touch_query\n')
        # The packet probe predates the ordinary hover queued before a click.
        # Keep checking the protected pair after consuming that hover.
        packet_fixture = (HERE / 'fixtures/castaway_point_packets.h').read_text()
        packet_fixture = packet_fixture.replace(
            '    assert(!queue_read(packet_queue, 0, 0, 0, 0, &skip));',
            '    assert(queue_read(packet_queue, 0, 0, 0, 0, &skip) && skip.msg == 0x200 && !skip.point_serial);\n'
            '    assert(take_packet(0x200).lparam == (19u << 16 | 11u));\n'
            '    assert(!queue_read(packet_queue, 0, 0, 0, 0, &skip));', 1)
        # A cancelled point can leave its ordinary hover, never its click.
        packet_fixture = packet_fixture.replace(
            '    assert(!queue_read(packet_queue, 0, 0, 0, 1, &m));',
            '    if (queue_read(packet_queue, 0, 0, 0, 1, &m)) {\n'
            '        assert(m.msg == 0x200 && !m.point_serial && !m.drag_serial);\n'
            '        assert(m.lparam == (19u << 16 | 11u));\n'
            '        assert(!queue_read(packet_queue, 0, 0, 0, 1, &m));\n'
            '    }', 1)
        packet_fixture = packet_fixture.replace('ns += 250000000; point_barrier();',
                                                'ns += 1000000000; point_barrier();')
        test = test.replace('#include "fixtures/castaway_point_packets.h"', packet_fixture)
        fifo = input_source[input_source.index('static pthread_mutex_t input_lock'):]
        fifo = '#define void_input_touch_barrier fifo_touch_barrier\n' + fifo + '\n#undef void_input_touch_barrier\n'
        user = user_source[user_source.index('/* ------------------------------------------------------------- classes */'):
                           user_source.index('void void_window_client_size(')]
        user = user[:user.index('static wclass_t *find_class(')] + user[user.index('static window_t *find_window('):]
        user += user_source[user_source.index('typedef struct {\n    uint32_t hwnd, msg, wparam'):user_source.index('/* Check/queue geometry before')]
        user = user[:user.index('static uint32_t ui_scale_resize_size;')] + user[user.index('static __thread unsigned message_depth'):]
        user = user.replace('static void timers_post_due(void);\nstatic void timer_delivered(uint32_t hwnd, uint32_t id);', '')
        user += user_source[user_source.index('static int matches('):user_source.index('static void store_msg(')]
        a = user_source.index('WINAPI_EXPORT(U32, SetCursorPos, 2)')
        user += function(user_source, 'WINAPI_EXPORT(U32, SetCursorPos, 2)')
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
    # Catalog-card offer validation is covered by check_catalog_cs_hold.py.
    # This fixture extracts the picker without the tooltip translation unit.
    inserted = ('#include "fixtures/family_name_none.h"\nstatic void s2_cs_card_track(uint32_t b,uint32_t m,uint32_t r,unsigned e)'
                '{(void)b;(void)m;(void)r;(void)e;}\n' + inserted)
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
    parser.add_argument('--cc', default='zig cc', help='native compiler command')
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
    # The window flag getter of a lesson row, a plate, a label and both buttons reads +D8, never +E8.
    for table in (0x0121E030, 0x011CC370, 0x011CC628, 0x011CA9E8, 0x011CB600):
        assert pe.get_data(table - 0x400000 + 0x148, 4) == struct.pack('<I', 0x006C889D)
    assert pe.get_data(0x006C889D - 0x400000, 6) == bytes.fromhex('8b81d8000000')
    print('PASS: pinned original window flag getter (+D8)')
    sources = dict(production_sources())
    compile(sources['tools/build_android.py'], 'tools/build_android.py', 'exec')
    with TemporaryDirectory(prefix='menu-touch-check-', dir=Path(os.environ.get('S2_CHECK_TMP', str(ROOT / 'build/gen114/parityport/out'))), ignore_cleanup_errors=True) as scratch:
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
