"""Exercise production EH calls through the real native/CPS resolver and RETs."""
import _ctypes
import argparse
import ctypes as ct
import json
from pathlib import Path
import tempfile

import check_castaway_resolver as harness
import lift_castaway_resolver as resolver

ROOT = resolver.ROOT
NATIVE, UNKNOWN = 0x00401080, 0x00401081
FRAME = 0x002FFE00
FLAGS = 0xAD7

EXTRA = r'''
#include "eh_funclet.inc"
static void eh_native(void)
{
    uint32_t rt = MEM32(g_esp);
    g_esp += 4;
    g_eax = g_ebp ^ 0x12345678u;
    g_ecx = 0x11112222u; g_edx = 0x33334444u;
    g_ebp = 0x55556666u; g_ebx = 0x77778888u;
    g_esi = 0x9999AAAAu; g_edi = 0xBBBBCCCCu; g_cur_func = 0x12345678u;
    if (rt != RECOMP_RETADDR) void_resolve(rt)();
}
static void eh_poison(void) { void_lift_trap(0xBAD00001u, "wrong native priority"); }
__declspec(dllexport) void eh_prepare(uint32_t collision)
{
    void_dispatch_image(CASTAWAY_IMAGE_LO, CASTAWAY_IMAGE_HI);
    void_dispatch_add(0x00401080u, eh_native);
    void_dispatch_add(collision, eh_poison);
}
__declspec(dllexport) uint32_t eh_run(uint32_t pc, uint32_t frame, int castaway,
                                    int *result, uint32_t *value)
{
    /* Product distributions have separate processes. Reset only this test's
     * resolver cache when simulating a different process in the same DLL. */
    static int previous = -1;
    if (previous != castaway) {
        memset(resolve_cache, 0, sizeof resolve_cache);
        previous = castaway;
    }
    if (_putenv(castaway ? "PORT_DISTRIBUTION=castaway" : "PORT_DISTRIBUTION=legacy")) abort();
    stopped = 0; budget_trap = 0;
    if (!setjmp(trap)) { *value = call_funclet(pc, frame); *result = 0; }
    else *result = 1;
    assert(!active_call && !g_eh_frames);
    return stopped;
}
__declspec(dllexport) uint32_t eh_current(void) { return g_cur_func; }
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--opt', type=int, choices=(0, 2), default=2)
    args = parser.parse_args()
    cfg = json.loads(resolver.CONFIG.read_text())
    _, sites, _, text = resolver.read_graph(cfg, ROOT/cfg['file'])
    catalog = set(json.loads((ROOT/'generated/castaway-x86/functions.json').read_text()))
    # A verified ordinary-text RET with no native registration reproduces the
    # actual CBA215 lookup gap. A protected RET checks the priority rule.
    plain = next(i for pc, i in sorted(sites.items()) if text[0] <= pc < text[1]
                 and pc >= 0x00800000 and pc not in catalog and i.bytes == b'\xC3')
    protected = sites[harness.RET]
    assert protected.bytes == b'\xC3'
    selected = {i.address: [i] for i in (plain, protected)}
    with tempfile.TemporaryDirectory(prefix='castaway-eh-') as directory:
        out = Path(directory)
        current = (ROOT/'generated/castaway-resolver/blocks.inc').read_text()
        prefix = current[:current.index('static uint32_t block_')]
        (out/'blocks.inc').write_text(prefix+resolver.emit_blocks(selected), encoding='utf-8')
        (out/'entries.inc').write_text(''.join(f'CASTAWAY_ENTRY({pc:08X})\n' for pc in sorted(selected)))
        (out/'native_routes.inc').write_text('/* No selected native loop in this fixture. */\n')
        runtime = (ROOT/'android/host/castaway_resolver.c').read_text()
        for name in ('blocks.inc', 'entries.inc', 'native_routes.inc'):
            runtime = runtime.replace('../../generated/castaway-resolver/'+name, (out/name).as_posix())
        (out/'resolver.c').write_text(runtime, encoding='utf-8')
        eh = (ROOT/'android/host/eh.c').read_text()
        begin = eh.index('static uint32_t call_funclet(')
        end = eh.index('/* Destroy a C++ frame', begin)
        (out/'eh_funclet.inc').write_text(eh[begin:end], encoding='utf-8')
        fixture = (ROOT/'tools/fixtures/castaway_resolver.c').read_text().replace(
            '#include "../../android/host/castaway_resolver.c"',
            '#include "'+(out/'resolver.c').as_posix()+'"')
        path = out/'fixture.c'
        path.write_text(fixture+EXTRA, encoding='utf-8')
        lib = harness.compile_fixture(out, fixture=path, opt=args.opt)
        try:
            lib.eh_prepare.argtypes = (ct.c_uint32,)
            lib.eh_prepare.restype = None
            lib.eh_run.argtypes = (ct.c_uint32, ct.c_uint32, ct.c_int,
                                   ct.POINTER(ct.c_int), ct.POINTER(ct.c_uint32))
            lib.eh_run.restype = ct.c_uint32
            lib.eh_current.restype = ct.c_uint32
            lib.eh_prepare(protected.address)
            memory = ct.create_string_buffer(0x03000000)
            address = ct.addressof(memory)
            regs = (ct.c_uint32*8)(*harness.VALUES)
            sp = harness.SP
            def setup():
                lib.setup(address, regs, FLAGS)
                ct.memset(address+sp-16, 0xA5, 80)
            def snapshot():
                result = (ct.c_uint32*9)()
                lib.snapshot(result)
                return list(result)
            def run(pc, castaway):
                status, value = ct.c_int(), ct.c_uint32()
                stopped = lib.eh_run(pc, FRAME, castaway, ct.byref(status), ct.byref(value))
                return status.value, stopped, value.value
            for castaway in (False, True):
                setup()
                current = lib.eh_current()
                assert run(NATIVE, castaway) == (0, 0, FRAME^0x12345678)
                assert lib.eh_current() == current
                actual = snapshot()
                assert actual[3:8] == list(regs)[3:8]
                assert actual[1:3] == [0x11112222, 0x33334444]
                assert ct.c_uint32.from_address(address+sp-4).value == harness.DEAD
                assert ct.string_at(address+sp, 64) == b'\xA5'*64
            print('PASS: native funclet marker, frame binding, nonvolatile registers and caller stack in Legacy/CS')
            for pc in (plain.address, protected.address):
                setup()
                current = lib.eh_current()
                assert run(pc, True) == (0, 0, regs[0])
                assert lib.eh_current() == current
                assert snapshot()[:8] == list(regs)
                assert ct.c_uint32.from_address(address+sp-4).value == harness.DEAD
                assert ct.string_at(address+sp, 64) == b'\xA5'*64
            print('PASS: original ordinary-text/protected CPS RETs through real core resolver; native collision bypassed')
            for pc, castaway in ((plain.address, False), (UNKNOWN, True)):
                setup()
                assert run(pc, castaway)[:2] == (1, pc)
                assert snapshot()[:8] == list(regs)
                assert ct.string_at(address+sp-16, 80) == b'\xA5'*80
            print('PASS: Legacy rejects foreign CPS; unknown target traps before changing the caller frame')
        finally:
            _ctypes.FreeLibrary(lib._handle)


if __name__ == '__main__':
    main()
