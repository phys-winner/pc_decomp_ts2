"""Actual native copy body + CPS continuation, compared with original x86."""
import ctypes as ct
import json
from pathlib import Path
import re
import struct
import tempfile

import check_castaway_resolver as c
import build_android as build

ROOT = c.ROOT
DEST, SOURCE = 0x03000000, 0x03800000
SLOT, SLOT_TARGET = 0x01D8E904, 0x0044C6F4
COUNTER, COUNTER_INIT = 0x01E09047, 0x40000000
# bodies[] entries/sites select one loop; flat sites remain the old-metadata fallback.
CASES = (
    {
        'entry': 0x0052F947, 'cont': 0x0052F975, 'copy': 0x00E12170,
        'thunk': None, 'stride': 16,
        'units': (
            ('generated/castaway-x86/castaway_00528000.c', (0x0052F947, 0x0052F975)),
            ('generated/castaway-x86/castaway_00E10000.c', (0x00E12170,)),
        ),
    },
    {
        'entry': 0x005079EB, 'cont': 0x00507A0D, 'copy': 0x0044C6F4,
        'thunk': 0x0040E9A4, 'stride': 8,
        'units': (
            ('generated/castaway-x86/castaway_00500000.c', (0x005079EB, 0x00507A0D)),
            ('generated/castaway-x86/castaway_00448000.c', (0x0044C6F4,)),
            ('generated/castaway-x86/castaway_00408000.c', (0x0040E9A4,)),
        ),
    },
)


def wanted_sites(graph, cont):
    cov = graph['static_native_tail_loop_coverage']
    for body in cov.get('bodies') or ():
        if cont in set(body['entries']) or cont in set(body['sites']):
            return set(body['sites'])
    if cov.get('bodies'):
        raise AssertionError(f'no coverage body owns {cont:#010x}')
    return set(cov['sites'])


def native_body(path, pc):
    data = (ROOT/path).read_bytes()
    return re.search(rb'\nvoid sub_%08X\(void\) \{.*?\n\}' % pc, data, re.S)[0]


def fixture(out, graph, blocks, case):
    runtime = (ROOT/'android/host/castaway_resolver.c').read_text()
    runtime = runtime.replace('../../generated/castaway-resolver/', out.as_posix()+'/')
    (out/'castaway_runtime.inc').write_text(runtime)
    ranges = ''.join(f'#define CASTAWAY_{name}_{end} 0x{va:08X}u\n'
                     for name, bounds in (('IMAGE',(0x00400000,0x0239C000)),
                                          ('TEXT',(0x00401000,0x01195000)))
                     for end, va in zip(('LO','HI'),bounds))
    emitted = c.resolver.emit_blocks(blocks, set(graph['static_native_tail_loop_coverage']['sites']))
    assert emitted.count('RECOMP_BACKEDGE();') == 1
    (out/'blocks.inc').write_text(ranges+emitted)
    (out/'entries.inc').write_text(''.join(f'CASTAWAY_ENTRY({pc:08X})\n' for pc in blocks))
    (out/'native_routes.inc').write_text(c.resolver.emit_native_routes(graph, blocks))
    source = (ROOT/'tools/fixtures/castaway_resolver.c').read_text()
    assert source.count('#define CASTAWAY_BLOCK_BUDGET 250010u') == 1
    source = source.replace('#define CASTAWAY_BLOCK_BUDGET 250010u', '#define CASTAWAY_BLOCK_BUDGET 30000u')
    source = source.replace('../../android/host/castaway_resolver.c', 'castaway_runtime.inc')
    cont, copy = case['cont'], case['copy']
    native = b''.join(native_body(path, pc)
                      for path, pcs in case['units'] for pc in pcs)
    # Test the actual production body transform; preserve the original helper.
    native = build.castaway_protection_entries(native).decode()
    assert f'void_castaway_enter_static(0x{cont:08X}u)' in native
    assert f'void_castaway_enter_static(0x{copy:08X}u)' not in native
    if case['thunk'] is not None:
        assert f'void_castaway_enter_static(0x{case["thunk"]:08X}u)' not in native
    enter = f'    RECOMP_ENTER(0x{copy:08X}u);'
    native = native.replace(enter, enter + '\n    native_stack_probe();')
    aliases = '\n'.join(f'#define {reg} l_{reg}' for reg in ('eax','ecx','edx','ebx','esp','ebp','esi','edi'))
    undef = '\n'.join(f'#undef {reg}' for reg in ('eax','ecx','edx','ebx','esp','ebp','esi','edi'))
    probe = '''
static unsigned native_yields;
static void native_yield_probe(void) { ++native_yields; }
__declspec(dllexport) void enable_native_yield(void)
{
    native_yields = 0; g_backedges = 0; recomp_yield_hook = native_yield_probe;
}
__declspec(dllexport) unsigned native_yield_stats(uint32_t *remaining)
{
    *remaining = g_backedges; return native_yields;
}
static void __attribute__((noinline)) native_stack_probe(void)
{
    volatile char mark;
    uintptr_t here = (uintptr_t)&mark;
    if (here < stack_min) stack_min = here;
    if (here > stack_max) stack_max = here;
    if (stack_max-stack_min > 4096) void_lift_trap(0x0BAD2000u, "native stack grew");
    ++loop_calls;
}
'''
    at = '__declspec(dllexport) uint32_t init(void)'
    source = source.replace(at, probe+'\n'+aliases+'\n'+native+'\n'+undef+'\n'+at)
    anchor = '    void_dispatch_image(CASTAWAY_IMAGE_LO, CASTAWAY_IMAGE_HI);'
    pcs = [case['entry'], cont, copy]
    if case['thunk'] is not None:
        pcs.append(case['thunk'])
    hook = '\n'.join(f'    void_dispatch_add(0x{pc:08X}u, sub_{pc:08X});' for pc in pcs)
    source = source.replace(anchor, anchor+'\n'+hook+'\n')
    source += f'''
__declspec(dllexport) int native_cache_test(void)
{{
    return void_resolve(0x{cont:08X}u) == void_castaway_resolve(0x{cont:08X}u) &&
           void_resolve(0x{copy:08X}u) == sub_{copy:08X} &&
           void_resolve(0x{cont:08X}u) == void_castaway_resolve(0x{cont:08X}u);
}}
'''
    path = out/'fixture.c'
    path.write_text(source)
    return c.compile_fixture(out, path)


def write32(mem, addr, value):
    ct.memmove(ct.addressof(mem)+addr, struct.pack('<I', value), 4)


def check_case(graph, sites, image, seed, case):
    entry, cont, stride = case['entry'], case['cont'], case['stride']
    wanted = wanted_sites(graph, cont)
    if case['thunk'] is not None:
        # The production CPS loop sees this already-covered gateway before
        # falling back to its native leaf. Include it here to test the budget
        # and return protocol used by an actual large island load.
        wanted.add(case['thunk'])
    sites = {pc:sites[pc] for pc in wanted}
    edges = [e for e in graph['edges'] if e[0] in wanted and e[1] in wanted]
    blocks = c.resolver.make_blocks(sites, [cont]+([case['thunk']] if case['thunk'] is not None else []), edges)
    with tempfile.TemporaryDirectory(prefix='castaway-native-loop-') as tmp:
        lib = fixture(Path(tmp), graph, blocks, case)
        try:
            mem = ct.create_string_buffer(0x04000000)
            ct.memmove(ct.addressof(mem)+c.BASE, image, len(image))
            ct.memmove(ct.addressof(mem)+SOURCE, seed, len(seed))
            lib.init()
            for count in (0,1,2,17,65535,65536,65537,100000):
                flags = 0x240AD7
                stack = struct.pack('<4I', c.DEAD, DEST, count, SOURCE)
                ct.memmove(ct.addressof(mem)+c.SP, stack, len(stack))
                ct.memset(ct.addressof(mem)+DEST, 0xA5, count*stride+16)
                write32(mem, SLOT, SLOT_TARGET)
                write32(mem, COUNTER, COUNTER_INIT)
                lib.setup(mem, (ct.c_uint32*9)(*c.VALUES,0), flags)
                lib.enable_native_yield()
                result = ct.c_int()
                stopped = lib.run(entry,1,ct.byref(result))
                assert (result.value, stopped) == (0,0), (f'{cont:08X}', count, result.value, f'{stopped:08X}')
                lib.native_cache_test.restype = ct.c_int
                assert lib.native_cache_test() == 1
                snapshot = (ct.c_uint32*9)()
                lib.snapshot(snapshot)
                span = ct.c_uint32()
                assert lib.loop_stats(ct.byref(span)) == count and span.value <= 4096
                remaining = ct.c_uint32()
                assert lib.native_yield_stats(ct.byref(remaining)) == count // 65536
                assert remaining.value == count % 65536

                uc = c.Uc(c.UC_ARCH_X86,c.UC_MODE_32)
                uc.mem_map(0,0x04000000)
                uc.mem_write(c.BASE,image)
                uc.mem_write(SOURCE,seed)
                uc.mem_write(c.SP,stack)
                uc.mem_write(DEST,b'\xa5'*(count*stride+16))
                uc.mem_write(SLOT, struct.pack('<I', SLOT_TARGET))
                uc.mem_write(COUNTER, struct.pack('<I', COUNTER_INIT))
                for reg,value in zip(c.REGS,c.VALUES): uc.reg_write(reg,value)
                uc.reg_write(c.X.UC_X86_REG_EFLAGS,flags)
                uc.emu_start(entry,c.DEAD,count=count*40+200)
                assert uc.reg_read(c.X.UC_X86_REG_EIP) == c.DEAD
                assert tuple(snapshot[:8]) == tuple(uc.reg_read(reg) for reg in c.REGS)
                assert (snapshot[8] ^ uc.reg_read(c.X.UC_X86_REG_EFLAGS)) & c.FLAG_TEST == 0
                assert mem.raw[DEST:DEST+count*stride+16] == bytes(uc.mem_read(DEST,count*stride+16))
                assert mem.raw[c.SP-24:c.SP+16] == bytes(uc.mem_read(c.SP-24,40))
                assert mem.raw[COUNTER:COUNTER+4] == bytes(uc.mem_read(COUNTER, 4))
                print(f'CONT {cont:08X} PASS original x86/native+CPS: count={count}, yields={count//65536}, '
                      f'backedges={remaining.value}, native C stack span={span.value} bytes',flush=True)
        finally:
            c._ctypes.FreeLibrary(lib._handle)


def main():
    mod = json.loads(c.resolver.CONFIG.read_bytes())
    image_path = ROOT/mod['file']
    graph, sites, _, _ = c.resolver.read_graph(mod, image_path)
    image = c.pefile.PE(str(image_path)).get_memory_mapped_image()
    seed = bytes.fromhex('12345678aabbccdddeadbeef00112233')
    cov = graph['static_native_tail_loop_coverage']
    flat = set(cov['sites'])
    for case in CASES:
        if not cov.get('bodies') and case['cont'] not in flat:
            continue
        check_case(graph, sites, image, seed, case)


if __name__ == '__main__':
    main()
