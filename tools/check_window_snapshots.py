"""Extend the unchanged PE/lift/native differential fixture with snapshot replay.

No device. The VM token and host allocator are explicit fixture boundaries.
The original checker and completion check remain byte-for-byte unchanged.
"""
import io
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from unittest.mock import patch

if '--game' not in sys.argv:
    sys.argv += ['--game', 'both']
import check_window_search as W
from unicorn import UC_ARCH_ARM64
from unicorn import arm64_const as A
from unicorn import x86_const as X

EXTRA = r'''
unsigned snapshot_env, snapshot_mismatches, snapshot_announcements;
uint64_t fixture_generation = 1;
uint64_t void_vm_generation(void) { return fixture_generation; }
void *calloc(size_t n, size_t size) {
    if (n * size > 0xa00000) __builtin_trap();
    return (void *)0x60000000ull;
}
void *memcpy(void *dst, const void *src, size_t n) {
    unsigned char *d = dst; const unsigned char *s = src;
    for (size_t i = 0; i < n; ++i) d[i] = s[i];
    return dst;
}
'''
PROBE = r'''
unsigned snapshot_probe(unsigned plain) {
    unsigned nodes;
    return plain ? try_fast(&s2_FIXTURE_window_binding, &nodes) :
           try_fast_impl(&s2_FIXTURE_window_binding, &nodes, &s2_FIXTURE_window_state);
}
uint64_t snapshot_info(unsigned kind, unsigned index) {
    window_snapshots *pool = active_games[0].snapshots;
    if (kind < 4) return s2_FIXTURE_window_state.snapshot_counts[kind];
    if (!pool) return 0;
    window_snapshot *slot = NULL;
    for (unsigned i = 0; i < SNAPSHOT_SLOTS; ++i)
        if (pool->slots[i].binding && pool->slots[i].root == g_ecx &&
            pool->slots[i].key == MEM32(g_esp + 4) && pool->slots[i].esp == g_esp)
            slot = &pool->slots[i];
    if (kind == 4) {
        unsigned n = 0;
        for (unsigned i = 0; i < SNAPSHOT_SLOTS; ++i) n += !!pool->slots[i].binding;
        return n;
    }
    if (!slot) return 0;
    if (kind == 5) return slot->used;
    if (kind == 6) return slot->words[index].address;
    if (kind == 7) return slot->edges;
    if (kind == 8) { slot->result ^= 4; return 0; }
    return 0;
}
'''


def build(tmp):
    original_write = Path.write_text
    original_run = subprocess.run

    def write(path, text, *a, **kw):
        if path.name == 'reference.c' and 'uint64_t fixture_generation' not in text:
            text = text.replace('int void_vm_readable(uint32_t a, uint32_t size) {', '''
unsigned snapshot_denied;
int void_vm_readable(uint32_t a, uint32_t size) {
    if (snapshot_denied && a / 4096 == snapshot_denied) return 0;
''')
            text = text.replace('char *getenv(const char *key) {', EXTRA + '''
char *getenv(const char *key) {
    if (key[5] == 'W' && key[12] == 'S')
        return snapshot_env == 1 ? "off" : snapshot_env == 2 ? "verify" : NULL;
''')
            text = text.replace('void void_log(const char *fmt, ...) {', '''
void void_log(const char *fmt, ...) {
    if (fmt[12] == 'w' && fmt[19] == 's') {
        if (fmt[28] == 'M') ++snapshot_mismatches;
        else ++snapshot_announcements;
        return;
    }
''')
        elif path.name == 'probe.c':
            text += PROBE.replace('FIXTURE', W.EDITION)
        return original_write(path, text, *a, **kw)

    def compile_run(command, *a, **kw):
        command = list(command)
        if str(command[0]) == str(W.B.CLANG):
            command += ['-DS2_WINDOW_SNAPSHOT_VM',
                        '-Wl,-u,snapshot_probe,-u,snapshot_info']
        return original_run(command, *a, **kw)

    with patch.object(Path, 'write_text', write), patch.object(subprocess, 'run', compile_run):
        return W.build_harness(tmp)


def exercise(arm, syms, x86):
    G, SP, STOP, root = W.GUEST, W.SP, W.STOP, W.ARENA + 0x1000
    objects = [root + i * 0x100 for i in range(3)]
    arena = bytearray(0x3000)

    def put(at, value):
        struct.pack_into('<I', arena, at - W.ARENA, value)

    put(W.ARENA + 0x9c, W.ENTRY)
    put(W.ARENA + 0x138, W.GET)
    for i, obj in enumerate(objects):
        put(obj, W.ARENA)
        put(obj + 0x10, 10 + i)
        put(obj + 0x54, obj + 0x60)
        put(obj + 0x60, obj + 0x80)
        put(obj + 0x60 + W.READERS, 0)
        ring = [obj + 0x80, root + 0xa0, root + 0xb0] if i == 0 else [obj + 0x80]
        for j, link in enumerate(ring):
            put(link, ring[(j + 1) % len(ring)])
            put(link + 4, ring[j - 1])
        if i:
            put(root + 0x90 + i * 0x10 + 8, obj)
    initial = struct.pack('<8I', 111, root, 222, SP, 333, 444, 555, 666) + bytes(64)
    arm.mem_write(syms['reference_mode'], W.word(0))
    arm.mem_write(syms['defer_present'], W.word(1))
    arm.mem_write(syms['count_run'], W.word(1))
    arm.mem_write(G + W.ARENA, bytes(arena))
    arm.mem_write(G + SP, W.word(STOP) + W.word(12))

    def reset(root_value=root, esp=SP, key=12, edges=0):
        bank = bytearray(initial)
        struct.pack_into('<I', bank, 4, root_value)
        struct.pack_into('<I', bank, 12, esp)
        struct.pack_into('<I', bank, 52, edges)
        arm.mem_write(syms['g_m'], bytes(bank))
        arm.mem_write(G + esp, W.word(STOP) + W.word(key))

    def call(name, *values):
        arm.reg_write(A.UC_ARM64_REG_SP, 0x5000f000)
        arm.reg_write(A.UC_ARM64_REG_LR, STOP)
        for i, value in enumerate(values):
            arm.reg_write(getattr(A, 'UC_ARM64_REG_X' + str(i)), value)
        arm.emu_start(syms[name], STOP, count=12000000)
        assert arm.reg_read(A.UC_ARM64_REG_PC) == STOP, name
        return arm.reg_read(A.UC_ARM64_REG_X0)

    def info(kind, index=0):
        return call('snapshot_info', kind, index)

    def stats():
        return tuple(info(i) for i in range(4))

    def plain():
        status = call('snapshot_probe', 1)
        return status, bytes(arm.mem_read(syms['g_m'], 96))

    reset()
    assert call('snapshot_probe', 0) == 0
    reset()
    before = stats()
    assert call('snapshot_probe', 0) == 0
    replay_bank = bytes(arm.mem_read(syms['g_m'], 96))
    assert stats()[0] == before[0] + 1
    reset()
    assert plain() == (0, replay_bank)
    # Independent original PE and lift for the repeat hit, including flags/ABI.
    for reg, value in zip(W.REGS, struct.unpack('<8I', initial[:32])):
        x86.reg_write(reg, value)
    x86.mem_write(W.ARENA, bytes(arena))
    x86.mem_write(SP, W.word(STOP) + W.word(12))
    x86.emu_start(W.ENTRY, STOP, count=100000)
    assert tuple(x86.reg_read(r) for r in W.REGS) == struct.unpack('<8I', replay_bank[:32])
    reset()
    call('check', 1)
    assert arm.mem_read(syms['g_m'], 48) == replay_bank[:48]
    arm.mem_write(syms['reference_mode'], W.word(0))

    reset()
    count = info(5)
    addresses = sorted({info(6, i) for i in range(count)})
    assert {root, root + 0x54, objects[1] + 0x10, root + 0xa0,
            root + 0xa4, root + 0x60 + W.READERS, W.ARENA + 0x138} <= set(addresses)
    for address in addresses:
        # Refill the baseline after the preceding mutation (which may abort).
        arm.mem_write(G + W.ARENA, bytes(arena))
        reset()
        assert call('snapshot_probe', 0) == 0
        reset()
        old = bytes(arm.mem_read(G + address, 4))
        arm.mem_write(G + address, W.word(int.from_bytes(old, 'little') ^ 1))
        before = stats()
        actual = call('snapshot_probe', 0), bytes(arm.mem_read(syms['g_m'], 96))
        assert stats()[1] == before[1] + 1, hex(address)
        reset()
        assert plain() == actual, hex(address)
    arm.mem_write(G + W.ARENA, bytes(arena))
    reset()
    assert call('snapshot_probe', 0) == 0
    reset()
    before = stats()
    arm.mem_write(syms['fixture_generation'], struct.pack('<Q', 12345))
    assert call('snapshot_probe', 0) == 0
    assert stats()[2] == before[2] + 1
    # Revocation must bypass the word loads, including physically unmapped words.
    reset()
    before = stats()
    arm.mem_write(syms['fixture_generation'], struct.pack('<Q', 12346))
    arm.mem_write(syms['snapshot_denied'], W.word(root // 4096))
    arm.mem_unmap(G + root, 4096)
    assert call('snapshot_probe', 0) == 2  # FAST_MEMORY, no unmapped load
    assert stats()[2] == before[2] + 1
    arm.mem_map(G + root, 4096)
    arm.mem_write(syms['snapshot_denied'], W.word(0))
    arm.mem_write(G + W.ARENA, bytes(arena))
    reset()
    assert call('snapshot_probe', 0) == 0
    reset()
    edges = info(7)
    assert edges > 0
    reset(edges=65535 - edges + 1)
    before = stats()
    result = call('snapshot_probe', 0), bytes(arm.mem_read(syms['g_m'], 96))
    assert result[0] == 7 and stats()[2] == before[2] + 1
    reset(edges=65535 - edges + 1)
    assert plain() == result
    # The ordinary wrapper must keep its existing yield path after rejection.
    reset(edges=65535 - edges + 1)
    call('check', 0)
    yielded = bytes(arm.mem_read(syms['g_m'], 96))
    reset(edges=65535 - edges + 1)
    call('check', 1)
    assert arm.mem_read(syms['g_m'], 96) == yielded
    arm.mem_write(syms['reference_mode'], W.word(0))
    for params in ({}, {'esp': SP + 0x100}, {'key': 11}, {'root_value': objects[1]}):
        reset(**params)
        before = stats()
        assert call('snapshot_probe', 0) == 0
        assert stats()[3] == before[3] + 1
        reset(**params)
        before = stats()
        assert call('snapshot_probe', 0) == 0
        assert stats()[0] == before[0] + 1
    reset()
    # Change cached mode via public state layout; separately test getenv below.
    state = syms['s2_' + W.EDITION + '_window_state']
    arm.mem_write(state + 8, W.word(2))
    before = stats()
    assert call('snapshot_probe', 0) == 0
    assert stats()[0] == before[0] + 1 and stats()[3] == before[3] + 1
    reset()
    info(8)  # Deliberately corrupt only the recorded result: verification catches it.
    assert call('snapshot_probe', 0) == 0
    assert arm.mem_read(syms['g_m'], 4) == W.word(objects[2])
    assert arm.mem_read(syms['snapshot_mismatches'], 4) == W.word(1)
    for mode in (1, 2):
        arm.mem_write(syms['snapshot_env'], W.word(mode))
        arm.mem_write(state, W.word(0))
        reset()
        before = stats()
        call('check', 0)
        assert arm.mem_read(state + 8, 4) == W.word(0xffffffff if mode == 1 else 2)
        if mode == 1:
            assert stats() == before
    # Bounded eviction and reuse: 40 distinct keys in the 32-slot pool.
    for key in range(1000, 1040):
        reset(key=key)
        assert call('snapshot_probe', 0) == 0
    reset()
    assert info(4) == 32
    reset(key=1039)
    before = stats()
    assert call('snapshot_probe', 0) == 0 and stats()[0] == before[0] + 1
    reset(key=1000)
    before = stats()
    assert call('snapshot_probe', 0) == 0 and stats()[3] == before[3] + 1
    # A finite shared DAG visits 16383 windows: success, recording cap exceeded.
    large = bytearray(0x3000)
    saved = arena
    arena = large
    put(W.ARENA + 0x9c, W.ENTRY)
    put(W.ARENA + 0x138, W.GET)
    for level in range(14):
        obj = root + level * 0x100
        put(obj, W.ARENA)
        put(obj + 0x54, obj + 0x60)
        put(obj + 0x60, obj + 0x80)
        ring = [obj + 0x80] if level == 13 else [obj + 0x80, obj + 0xa0, obj + 0xb0]
        for i, link in enumerate(ring):
            put(link, ring[(i + 1) % len(ring)])
            put(link + 4, ring[i - 1])
            if i:
                put(link + 8, obj + 0x100)
    arm.mem_write(G + W.ARENA, bytes(large))
    arm.mem_write(syms['recomp_yield_hook'], bytes(8))
    reset(key=0xfedcba98)
    before = stats()
    assert call('snapshot_probe', 0) == 0
    assert stats()[3] == before[3]
    reset(key=0xfedcba98)
    assert info(5) == 0
    arena = saved
    print(f'PASS {W.GAME} snapshots: repeat PE/lift/native; {len(addresses)} single-word changes; '
          'generation+unmapped page, budget/yield, esp/key/root, verify+injected mismatch, '
          'off, 32-slot LRU, recording cap')


def main():
    if W.args.game == 'both':
        for game in ('base', 'castaway'):
            subprocess.run([sys.executable, '-X', 'utf8', '-B', __file__, '--game', game,
                            '--counts'], check=True)
        return
    original_uc = W.Uc
    machines = []

    def create(*a, **kw):
        uc = original_uc(*a, **kw)
        if a[0] == UC_ARCH_ARM64:
            uc.mem_map(0x60000000, 0xa00000)
        machines.append(uc)
        return uc

    original_limit = W.check_probe_limit
    observed = []

    def limit(arm, symbols):
        original_limit(arm, symbols)
        observed.append((arm, symbols))

    with tempfile.TemporaryDirectory() as tmp:
        elf = build(Path(tmp))
        with patch.object(W, 'Uc', create), patch.object(W, 'check_probe_limit', limit):
            W.run(elf)
        arm, symbols = observed[0]
        arm.mem_write(symbols['recomp_yield_hook'], struct.pack('<Q', symbols['yield']))
        exercise(arm, symbols, machines[1])


if __name__ == '__main__':
    main()
