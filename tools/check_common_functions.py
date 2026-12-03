"""Check cold cross-edition outlining, failed-build reuse and real runtime state."""
import ctypes as ct
from _ctypes import FreeLibrary
import json
from pathlib import Path
import subprocess
import zig_build
import tempfile

import build_android as build
import common_functions as common

ROOT = build.ROOT
FLAGS = ['-O2', '-DRECOMP_LOCAL_REGS', '-DRECOMP_PLAIN_MEMORY']
HEADER = (ROOT / 'android/runtime/recomp_types.h').read_bytes()
ENTRIES = (0xA0100000, 0x00401000)
BODY = '''
    uint32_t _cf = 0, _flag_k = FK_NONE, _flag_a = 0, _flag_b = 0, _itail_tgt = 0;
    int _df = 1;
    RECOMP_REGS_LOCALS
    RECOMP_ENTER(0x{entry:08X}u);
L_{entry:08X}:
    _df = MEM8(ecx + 0x30u) & 1u ? -1 : 1;
    _flag_a = ecx; _flag_b = 0x10u; _cf = CMP_B(_flag_a, _flag_b);
    ecx -= 0x10u; _flag_k = FK_CMP;
    RECOMP_BACKEDGE();
    eax = MEM32(ecx);
    MEM32(esp - 4) = recomp_eflags(_flag_k, _flag_a, _flag_b, _cf, _df);
    _itail_tgt = MEM32(eax + 0x1Cu);
    goto _ljump;
  _ljump:
    RECOMP_ITAIL(_itail_tgt);
    RECOMP_REGS_OUT();
'''


def source(entry, body=BODY, prefix=b'', newline=b'\n'):
    code = ('void sub_%08X(void) {\n' % entry + body.format(entry=entry) + '}\n').encode()
    raw = (b'#define RECOMP_GENERATED_CODE\n#include "recomp_types.h"\n' + prefix +
           build.register_macros(*build.body_registers(code), ('0x%08Xu' % entry).encode()) + code)
    return raw.replace(b'\n', newline)


def files(a=None, b=None):
    return [dict(module=module, source=str(ROOT / 'build' / ('fixture-' + module + '.c')),
                 text=raw, flags=FLAGS)
            for module, raw in zip(('sims2', 'castaway'),
                                   (source(ENTRIES[0]) if a is None else a,
                                    source(ENTRIES[1]) if b is None else b))]


def plan(rows=None, **kw):
    return common.plan(files() if rows is None else rows, header_text=HEADER,
                       flags=FLAGS, strict=True, **kw)


def selector_checks():
    result = plan()
    assert result.stats['eligible_groups'] == 1 and result.stats['eligible_members'] == 2
    assert b'void recomp_common_' in result.common
    assert b'RECOMP_ENTER(entry_parameter)' in result.common
    assert b'#define RECOMP_CALLER_VA entry_parameter' in result.common
    assert plan(files(b=source(ENTRIES[1], newline=b'\r\n'))).stats['eligible_groups'] == 1
    assert plan(files(b=source(ENTRIES[1], body=BODY + '    /* harmless */\n'))).stats['eligible_groups'] == 1
    for changed in (
        source(ENTRIES[1], body=BODY.replace('0x1Cu', '0x20u')),
        source(ENTRIES[1], prefix=b'#undef MEM32\n#define MEM32(a) 0u\n'),
        source(ENTRIES[1], prefix=b'#include "edition.h"\n'),
        source(ENTRIES[1], body=BODY.replace('RECOMP_ITAIL(_itail_tgt);', 'RECOMP_RET_JUMP(_itail_tgt);')),
        source(ENTRIES[1], body=BODY.replace('RECOMP_BACKEDGE();', 'sub_A0001000();')),
        source(ENTRIES[1], body=BODY.replace('RECOMP_BACKEDGE();', 'static int state; ++state;')),
        source(ENTRIES[1], body=BODY.replace('RECOMP_BACKEDGE();', 's2_hook();')),
        source(ENTRIES[1], body=BODY.replace('RECOMP_BACKEDGE();', 'const char *s = "literal";')),
        source(ENTRIES[1]).replace(b'uint32_t l_ecx = g_ecx;', b'\nuint32_t l_ecx = 0;'),
    ):
        assert plan(files(b=changed)).stats['eligible_groups'] == 0
    changed = files(); changed[1]['flags'] = FLAGS + ['-fno-builtin']
    assert plan(changed).stats['eligible_groups'] == 0
    for row in changed:
        row['flags'] = FLAGS + ['-fno-builtin']
    assert plan(changed).stats['eligible_groups'] == 0
    assert plan(files()[:1]).stats['eligible_groups'] == 0
    assert plan(native_overrides=('sub_A0100000',)).stats['eligible_groups'] == 0
    assert plan(covered={'sub_A0100000'}).stats['eligible_groups'] == 0
    assert plan(hot={'sub_00401000'}).stats['eligible_groups'] == 0
    assert plan(hot={'file.c;sub_00401000.llvm.9'}).stats['eligible_groups'] == 0
    for raw in (source(ENTRIES[1])[:-3], source(ENTRIES[1]) + source(ENTRIES[1])):
        try:
            plan(files(b=raw))
        except common.UnsafeInput:
            pass
        else:
            raise AssertionError('unsafe input accepted')
    assert common.disabled_reason(pgo_generate=True)
    assert common.disabled_reason(lto=True)
    assert common.disabled_reason(release=True)
    assert common.disabled_reason(global_regs=True)
    assert common.disabled_reason() is None
    print('PASS: selector positives, CRLF/comments, VA/immediates/returns/flags/context/exclusion negatives')
    return result


def must_refuse(call):
    try:
        call()
    except SystemExit:
        return
    raise AssertionError('stale compilation accepted')


def fake_objects(stage, records, root):
    jobs, cache = [], {}
    rows = records + ([dict(source=stage.common_source, obj=stage.common_object)]
                      if stage.common_source is not None else [])
    for i, row in enumerate(rows):
        row['obj'].parent.mkdir(parents=True, exist_ok=True); row['obj'].write_bytes(('object %d' % i).encode())
        key = common.relposix(row['source'], root); fp = 'compiled-fingerprint-%d' % i
        cache[key] = dict(fingerprint=fp, object_sha256=common.sha_file(row['obj']))
        jobs.append((row['source'], row['obj'], FLAGS, fp))
    common.commit_objects(stage.receipt, jobs, cache, root)
    return jobs, cache


def receipt_checks(folder):
    root = folder / 'receipt'; out = root / 'build/arm64'
    (root / 'tools').mkdir(parents=True)
    (root / 'tools/build_android.py').write_text('fixture builder\n')
    routing = root / 'config/Castaway.json'
    routing.parent.mkdir()
    routing.write_text('{"resolver_native_entries": []}')
    context = common.generation_context(root, 'compiler', {}, (), ())
    records = []
    for module, entry in zip(('sims2', 'castaway'), ENTRIES):
        original = root / 'generated' / (module + '-x86') / 'part.c'
        original.parent.mkdir(parents=True); original.write_bytes(source(entry))
        records.append(dict(module=module, source=original, generated=original,
                            obj=out / 'obj' / (module + '-x86') / 'part.o', flags=list(FLAGS)))
    stage = common.outline_staged(records, out_dir=out, generated_flags=FLAGS,
        runtime_headers=[ROOT / 'android/runtime/recomp_types.h'], root=root, context=context, hot=())
    assert stage.common_source is not None
    assert all('recomp_common_' not in row['generated'].read_text() for row in records)
    common.write_receipt(out / common.RECEIPT_NAME, stage.receipt)
    inputs = dict(root=root, flags=FLAGS, runtime_headers=[ROOT / 'android/runtime/recomp_types.h'],
                  profile=None, generated_paths=[row['generated'] for row in records],
                  hot=(), context=context)
    must_refuse(lambda: common.require_host_only(out, **inputs))
    jobs, cache = fake_objects(stage, records, root)
    common.write_receipt(out / common.RECEIPT_NAME, stage.receipt)
    assert common.require_host_only(out, cache=cache, **inputs) == stage.common_object
    routing.write_text('{"resolver_native_entries": ["0x0052F975"]}')
    changed_context = common.generation_context(root, 'compiler', {}, (), ())
    assert changed_context != context
    must_refuse(lambda: common.require_host_only(out, cache=cache,
        **dict(inputs, context=changed_context)))
    print('PASS: config-only native/CPS routing change refuses stale host-only reuse')
    routing.write_text('{"resolver_native_entries": []}')
    modified = dict(inputs, context='changed transform/header/compiler')
    must_refuse(lambda: common.require_host_only(out, cache=cache, **modified))
    modified = dict(inputs, generated_paths=inputs['generated_paths'][:-1])
    must_refuse(lambda: common.require_host_only(out, cache=cache, **modified))
    original = stage.common_object.read_bytes(); stage.common_object.write_bytes(b'stale helper')
    must_refuse(lambda: common.require_host_only(out, cache=cache, **inputs))
    stage.common_object.write_bytes(original)
    records[0]['obj'].write_bytes(b'stale outlined chunk')
    must_refuse(lambda: common.require_host_only(out, cache=cache, **inputs))
    objects = common.build_link_objects(jobs, [], False, stage.common_object)
    assert objects.count(str(stage.common_object)) == 1
    must_refuse(lambda: common.assert_link_inputs(objects + [str(stage.common_object)], stage.common_object))
    print('PASS: missing/partial compilation, stale helper/chunk/context/membership, single common link input')

    # Off modes still have a valid normal-build receipt and can reuse their full bodies.
    order = root / 'build/pgo/order.txt'; order.parent.mkdir(parents=True, exist_ok=True)
    order.write_text('sub_A0100000\n')
    for row in records:
        row['source'] = row['generated']
    disabled = common.outline_staged(records, out_dir=out, generated_flags=FLAGS,
        runtime_headers=[ROOT / 'android/runtime/recomp_types.h'], root=root,
        disabled_reason='instrumentation', context=context)
    _jobs, cache = fake_objects(disabled, records, root)
    common.write_receipt(out / common.RECEIPT_NAME, disabled.receipt)
    assert common.require_host_only(out, cache=cache, **dict(inputs, hot=None)) is None
    print('PASS: disabled outlining keeps a reusable full-body normal build')


HARNESS = r'''
#include <stdint.h>
#include <stddef.h>
#include <string.h>
static uint8_t memory[4096] __attribute__((aligned(16)));
#define VOID_GUEST_BASE ((uintptr_t)memory - 0x20000u)
#define __aarch64__ 1
#define RECOMP_GENERATED_CODE
#define RECOMP_LOCAL_REGS
#include "recomp_types.h"
#undef __aarch64__
recomp_machine_t g_m;
uint32_t g_icall_trace[ICALL_TRACE_SIZE], g_icall_from[ICALL_TRACE_SIZE];
uint32_t g_icall_trace_idx, g_icall_count;
#ifdef RECOMP_TRACE
uint32_t g_enter_trace[RECOMP_ENTER_SIZE], g_enter_idx;
#endif
static unsigned registry;
static void target_a(void) { g_eax ^= 0xAABBCCDDu; g_edx += 7; g_esp += 4; g_cur_func = 0x70001000u; }
static void target_b(void) { g_eax += 0x11223344u; g_edx ^= 0x1234u; g_esp += 8; g_cur_func = 0x70002000u; }
recomp_func_t void_resolve(uint32_t target) { (void)target; return registry ? target_b : target_a; }
static void yield(void) { g_ecx += 0x20u; recomp_restore_ac_id((g_edx & 1 ? 0x40000u : 0) | (g_edx & 2 ? 0x200000u : 0)); }
void (*recomp_yield_hook)(void) = yield;
void void_lift_trap(uint32_t pc, const char *why) { (void)pc; (void)why; __builtin_trap(); }
#include "original.c"
#include "wrappers.c"
#include "common.c"
__declspec(dllexport) unsigned snapshot_size(void) {
    return sizeof(g_m) + sizeof(memory) + sizeof(g_icall_trace) + sizeof(g_icall_from) + 16;
}
__declspec(dllexport) void snapshot(unsigned shared, unsigned which, unsigned seed, uint8_t *out) {
    memset(&g_m, 0, sizeof g_m); memset(memory, 0xA5, sizeof memory);
    memset(g_icall_trace, 0, sizeof g_icall_trace); memset(g_icall_from, 0, sizeof g_icall_from);
    g_icall_trace_idx = g_icall_count = 0;
#ifdef RECOMP_TRACE
    memset(g_enter_trace, 0, sizeof g_enter_trace); g_enter_idx = 0;
#endif
    g_eax = seed; g_ecx = 0x20110u; g_edx = seed ^ 0x13579u;
    g_ebx = seed + 17; g_ebp = 0x55667788u; g_esp = 0x20E00u;
    g_esi = seed * 31u; g_edi = ~seed;
    g_flag_k = FK_EFLAGS; g_flag_a = seed & 0x8D7u; g_flag_cf = seed & 1u;
    recomp_restore_ac_id(seed); MEM8(0x20140u) = seed & 1u;
    MEM32(0x20100u) = 0x20180u; MEM32(0x20120u) = 0x201A0u;
    for (unsigned phase = 0; phase < 4; ++phase) {
        registry = phase / 2; g_dispatch_gen = phase / 2 + 1;
        g_backedges = RECOMP_YIELD_EVERY - 1; g_ecx = 0x20110u;
        MEM32(0x201BCu) = phase == 1 ? RECOMP_RETADDR : 0x70001000u;
        if (shared) { if (which) sub_00401000(); else sub_A0100000(); }
        else { if (which) original_sub_00401000(); else original_sub_A0100000(); }
    }
    memcpy(out, &g_m, sizeof g_m); out += sizeof g_m;
    memcpy(out, memory, sizeof memory); out += sizeof memory;
    memcpy(out, g_icall_trace, sizeof g_icall_trace); out += sizeof g_icall_trace;
    memcpy(out, g_icall_from, sizeof g_icall_from); out += sizeof g_icall_from;
    uint32_t extra[4] = {g_icall_trace_idx, 0, 0, 0};
#ifdef RECOMP_TRACE
    extra[1] = g_enter_idx; extra[2] = g_enter_trace[0]; extra[3] = g_enter_trace[3];
#endif
    memcpy(out, extra, sizeof extra);
}
'''


def runtime_checks(folder, result):
    original = b'\n'.join(row['text'].replace(('sub_%08X' % entry).encode(),
                                             ('original_sub_%08X' % entry).encode())
                          for row, entry in zip(files(), ENTRIES))
    (folder / 'original.c').write_bytes(original)
    (folder / 'wrappers.c').write_bytes(b'\n'.join(result.rewritten.values()))
    (folder / 'common.c').write_bytes(result.common)
    (folder / 'fixture.c').write_text(HARNESS)
    cases = 0
    for trace in (False, True):
        dll = folder / ('trace.dll' if trace else 'plain.dll')
        zig_build.run(['zig', 'cc', '-target', 'x86_64-windows-gnu', '-shared', '-O2',
                        '-fno-strict-aliasing', '-I' + str(ROOT / 'android/runtime'),
                        *(['-DRECOMP_TRACE'] if trace else []), str(folder / 'fixture.c'), '-o', str(dll)],
                       cwd=ROOT, check=True, capture_output=True)
        lib = ct.CDLL(str(dll)); lib.snapshot_size.restype = ct.c_uint
        lib.snapshot.argtypes = [ct.c_uint, ct.c_uint, ct.c_uint, ct.POINTER(ct.c_ubyte)]
        n = lib.snapshot_size(); a = (ct.c_ubyte * n)(); b = (ct.c_ubyte * n)()
        try:
            for which in (0, 1):
                for seed in [0x246, 0xAD7, 0x240AD7, 0xFFFFFFFF] + [i * 0x1020401 for i in range(128)]:
                    lib.snapshot(0, which, seed, a); lib.snapshot(1, which, seed, b)
                    assert bytes(a) == bytes(b), (trace, which, seed)
                    cases += 1
        finally:
            FreeLibrary(lib._handle)
    for target in ('aarch64-linux-android29', 'armv7a-linux-androideabi29'):
        subprocess.run([str(build.CLANG), '--target=' + target, '-fsyntax-only',
                        '-DRECOMP_LOCAL_REGS', '-DRECOMP_PLAIN_MEMORY', '-DRECOMP_TRACE',
                        '-I' + str(ROOT / 'android/runtime'), str(folder / 'common.c'),
                        str(folder / 'wrappers.c')], cwd=ROOT, check=True, capture_output=True)
    print(f'PASS: {cases} real-runtime original/outlined snapshots, trace on/off, AC/ID/DF, '
          'registers/stack/memory/caller, yield, sentinel and re-registered target; both-ABI syntax')


def main():
    result = selector_checks()
    with tempfile.TemporaryDirectory(prefix='s2-common-') as tmp:
        folder = Path(tmp).resolve()
        assert folder.parent == Path(tempfile.gettempdir()).resolve() and folder.name.startswith("s2-common-")
        receipt_checks(folder)
        runtime_checks(folder, result)


if __name__ == '__main__':
    try:
        main()
    except subprocess.CalledProcessError as error:
        print(error.stderr or error.stdout or str(error))
        raise
