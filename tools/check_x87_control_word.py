"""Bit 6 of the x87 control word is always 1 (tools/build_android.py, x87_control_word), as in every x87.

The C runtime's _controlfp loads 023F. A processor reads that back as 027F, so (word & 7F) == 7F holds and
sin, cos, acos, floor... run their SSE2 code. Without the fix the lifted code reads 023F and takes the x87 fallback.
  builder  all modules: every load (fldcw, fldenv, frstor) is rewritten, nothing else
  code     the functions with that test in all four executables, lifted as the game build compiles them, after a load
           of 023F, against the original x86 code (Unicorn, 027F): EAX, ESP, ST(0) and XMM0 bit for bit;
           fnstcw, fnstenv and fnsave store 027F after a load by fldcw, fldenv and frstor
The second part needs --device SERIAL, an arm64 phone (the runtime header is ARM only)."""
from fractions import Fraction
from pathlib import Path
import argparse, math, random, re, struct, subprocess, sys
import pefile
from unicorn import Uc, UcError, UC_ARCH_X86, UC_MODE_32
from unicorn import x86_const as X

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_android as B
import difftest_batch as D
import probe_function as P
ROOT = B.ROOT
OUT = ROOT / 'build/tests/x87_control_word'
STACK, STOP = 0x30010000, 0x30100000
MODULES = {'sims2': ('sims2-x86', 'input/Sims2EP9.exe'), 'castaway': ('castaway-x86', 'input/SimsCS.exe'),
           'petstories': ('petstories/petstories-x86', 'petstories/input/SimsPS.exe'), 'lifestories': ('lifestories/lifestories-x86', 'lifestories/input/SimsLS.exe')}
LOADED = re.compile(rb'(_fpu_cw = MEM16\([^;\n]*\)) \| 0x40u; /\* 0x')
rnd = random.Random(20261227)
d64 = lambda v: struct.unpack('<Q', struct.pack('<d', v))[0]

# The loads and stores as the lifter writes them, after the builder's step.
WORDS = B.x87_control_word(b'''
static void load_word(uint32_t word) { MEM16(0x30000100u) = (uint16_t)word;
    _fpu_cw = MEM16(0x30000100u); /* 0x00000000: fldcw word ptr [0x30000100] */ }
static int stores(void)
{
    int bad = 0;
    g_fp_bias = 0; memset(&g_x87, 0, sizeof g_x87); g_stp = g_stbuf + X87_CENTRE; g_fpu_sw = 0; g_fpu_tw = 0xFFFF;
    double *l_stp = g_stp;
    load_word(0x023F);
    MEM16(0x30000200u) = _fpu_cw; bad |= MEM16(0x30000200u) != 0x027F;
    lift32_env(ADDR(0x30000200u), 0, 0, 0, 0x0u); /* 0x0: fnstenv [0x30000200] */
    bad |= MEM16(0x30000200u) != 0x027F; MEM16(0x30000200u) = 0x023F;
    lift32_env(ADDR(0x30000200u), 0, 1, 0, 0x0u); /* 0x0: fldenv [0x30000200] */
    MEM16(0x30000300u) = _fpu_cw; bad |= MEM16(0x30000300u) != 0x027F;
    lift32_env(ADDR(0x30000200u), 0, 0, 1, 0x0u); /* 0x0: fnsave [0x30000200] */
    bad |= MEM16(0x30000200u) != 0x027F; MEM16(0x30000200u) = 0x023F;
    lift32_env(ADDR(0x30000200u), 0, 1, 1, 0x0u); /* 0x0: frstor [0x30000200] */
    MEM16(0x30000300u) = _fpu_cw; bad |= MEM16(0x30000300u) != 0x027F;
    return bad;
}
''').decode()

HARNESS = r'''
typedef struct { uint32_t fn, mode; double x, y; } probe_case;
static void run_case(FILE *out, const probe_case *c)
{
    struct { uint32_t skip, eax, esp, depth; uint64_t st0, xmm0; } r = {0};
    memset((void *)ADDR(0x30000000u), 0, 0x20000);
    g_eax = g_ebx = g_ecx = g_edx = g_esi = g_edi = g_ebp = 0;
    g_fp_bias = 0; memset(&g_x87, 0, sizeof g_x87); g_stp = g_stbuf + X87_CENTRE; memset(g_xmm, 0, sizeof g_xmm);
    g_fpu_sw = 0; g_fpu_tw = 0xFFFF; g_fpu_top_bias = 0; load_word(0x023F); g_mxcsr = 0x1F80; g_esp = 0x30010000u;
    memcpy((void *)ADDR(g_esp + 4), &c->x, 8); memcpy((void *)ADDR(g_esp + 12), &c->y, 8); MEM32(g_esp) = RECOMP_RETADDR;
    if (c->mode == 1) { float x = (float)c->x, y = (float)c->y; memcpy(&g_xmm[0], &x, 4); memcpy(&g_xmm[1], &y, 4); memcpy((void *)ADDR(g_esp + 4), &x, 4); }
    else { memcpy(&g_xmm[0], &c->x, 8); memcpy(&g_xmm[1], &c->y, 8); }
    { double *l_stp = g_stp; fp_push(c->y); fp_push(c->x); g_stp = l_stp; }
    int why = setjmp(probe_jb);
    if (why) { probe_active = 0; r.skip = (uint32_t)why; }
    else { probe_active = 1; probe_table[c->fn].fn(); probe_active = 0;
        r.eax = g_eax; r.esp = g_esp - 0x30010000u; r.depth = (uint32_t)X87_DEPTH(g_stp);
        if (r.depth) memcpy(&r.st0, g_stp, 8);
        memcpy(&r.xmm0, &g_xmm[0], 8); }
    fwrite(&r, sizeof r, 1, out);
}
int main(int argc, char **argv)
{
    void *want = (void *)(uintptr_t)VOID_GUEST_BASE;
    FILE *in, *out; probe_case c;
    if (mmap(want, 0x100000000ull, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE | MAP_FIXED, -1, 0) != want) return 2;
    if (argc != 4 || !(in = fopen(argv[2], "rb")) || !(out = fopen(argv[3], "wb"))) return 3;
    load_image(argv[1]); SSE2_FLAGS
    if (stores()) return 5;
    while (fread(&c, sizeof c, 1, in) == 1) run_case(out, &c);
    return fclose(out) ? 4 : 0;
}
'''


def functions():
    """Per module: the lifted functions with the test. Checks the rewriting of every source on the way."""
    found = {}
    for module, folder in [*((m, f) for m, (f, _) in MODULES.items()), ('ijl15', 'ijl15-x86'), ('ijl15 of Life Stories', 'lifestories/ijl15-x86')]:
        n, env, tests, names = 0, 0, 0, set()
        for path in sorted((B.GENERATED / folder).glob('*.c')):
            text = path.read_bytes(); words, states = text.count(b': fldcw '), len(re.findall(rb': (?:fldenv|frstor) ', text))
            fixed = B.x87_control_word(text); n += words; env += states; tests += text.count(b': fnstcw ')
            assert len(LOADED.findall(fixed)) == words and len(re.findall(rb'lift32_env\([^;]*; _fpu_cw \|= 0x40u; /\* 0x\w+: (?:fldenv|frstor) ', fixed)) == states, path.name
            assert LOADED.sub(rb'\1; /* 0x', fixed).replace(b' _fpu_cw |= 0x40u;', b'') == text, path.name
            assert len(re.findall(rb'_fpu_cw = ', text)) == words, (path.name, 'another way to load the word')
            if b': fnstcw' not in text: continue
            name = None; lines = text.decode('utf-8', 'replace').splitlines()
            for i, line in enumerate(lines):
                m = re.match(r'void (sub_\w{8})\(void\) \{', line)
                if m: name = m[1]
                if ': fnstcw' in line and '& 0x7Fu' in (near := '\n'.join(lines[i:i + 14])) and ', 0x7Fu */' in near: names.add(name)
        assert n and tests and (module.startswith('ijl15') or len(names) >= 10 and env), module
        print(f'PASS builder {module}: {n} loads of the control word, {env} of the whole state, {tests} stores, {len(names)} functions test it'); found[module] = sorted(names)
    for tool in ('build_android.py', 'build_petstories_module.py', 'build_lifestories_module.py', 'probe_function.py'):
        assert len(re.findall(r'= (?:build\.|build_android\.)?x87_control_word\(', (ROOT / 'tools' / tool).read_text(encoding='utf-8'))) == 1, tool
    return found


def bodies_of(module):
    """probe_function.extract for one module: the body as the game build compiles it."""
    folder, exe = MODULES[module]; image = B.Image(B.GENERATED / exe); seen = {}
    def extract(name):
        path = B.GENERATED / folder / f'{module}_{int(name[4:], 16) & ~0x7FFF:08X}.c'
        if path not in seen: seen[path] = path.read_bytes().replace(b'\r\n', b'\n') if path.is_file() else b''
        m = re.search(rb'^void ' + name.encode() + rb'\(void\) \{\n.*?^\}$', seen[path], re.S | re.M)
        if not m: raise SystemExit(name)
        return B.localize_registers(B.x87_control_word(B.direct_jump_tables(m[0] + b'\n', image))).decode(errors='replace'), None
    return extract


def value(edge):
    k = rnd.random()
    if edge: return rnd.choice((0.0, -0.0, 1.0, -1.0, .5, 2.0, math.pi, -math.pi / 2, 1e-300, 1e15, 5e-324, math.inf, -math.inf, math.nan, 2.0 ** 52, -2.0 ** 31))
    if k < .35: return rnd.uniform(-1, 1)
    if k < .7: return rnd.uniform(-20, 20)
    if k < .8: return rnd.randrange(-40, 40) * math.pi / 4 + rnd.uniform(-1e-9, 1e-9)
    if k < .9: return float(rnd.randrange(-5000, 5000)) / 2
    return rnd.choice((-1, 1)) * 2.0 ** rnd.uniform(-30, 30)


def to_double(bits):
    mantissa, top = bits; sign = -1 if top & 0x8000 else 1; e = top & 0x7FFF
    if e == 0x7FFF: return math.nan if mantissa << 1 & (1 << 64) - 1 else sign * math.inf
    if not mantissa: return -0.0 if sign < 0 else 0.0
    return sign * float(Fraction(mantissa) * Fraction(2) ** (e - 16383 - 63))


def f80(v):
    if v != v: return 0xC000000000000000, 0x7FFF
    s = 0x8000 if math.copysign(1, v) < 0 else 0
    if math.isinf(v): return 1 << 63, s | 0x7FFF
    if v == 0: return 0, s
    m, e = math.frexp(abs(v))
    return int(m * 2 ** 64), s | e - 1 + 16383


class Original:
    def __init__(self, exe, sse2):
        pe = pefile.PE(str(exe), fast_load=True); image = pe.get_memory_mapped_image()
        self.uc = uc = Uc(UC_ARCH_X86, UC_MODE_32); base = pe.OPTIONAL_HEADER.ImageBase
        uc.mem_map(base, -(-len(image) // 4096) * 4096 + 4096); uc.mem_write(base, image)
        for flag in sse2: uc.mem_write(flag, b'\1\0\0\0')
        uc.mem_map(STACK - 0x10000, 0x20000); uc.mem_map(STOP, 0x1000); uc.mem_map(0, 0x1000)

    def __call__(self, va, mode, x, y):
        uc = self.uc; uc.mem_write(STACK - 0x10000, bytes(0x20000))
        for r in 'EAX EBX ECX EDX ESI EDI EBP'.split(): uc.reg_write(getattr(X, 'UC_X86_REG_' + r), 0)
        uc.reg_write(X.UC_X86_REG_MXCSR, 0x1F80); uc.reg_write(X.UC_X86_REG_FPCW, 0x27F)
        f = struct.pack('<f', to_float(x)), struct.pack('<f', to_float(y)); d = struct.pack('<d', x), struct.pack('<d', y)
        uc.mem_write(STACK, struct.pack('<I', STOP) + d[0] + d[1])
        if mode == 1: uc.mem_write(STACK + 4, f[0])
        for r, v in ((X.UC_X86_REG_XMM0, f[0] if mode == 1 else d[0]), (X.UC_X86_REG_XMM1, f[1] if mode == 1 else d[1])): uc.reg_write(r, int.from_bytes(v, 'little'))
        uc.reg_write(X.UC_X86_REG_FPSW, 6 << 11); uc.reg_write(X.UC_X86_REG_FPTAG, 0x0FFF)
        uc.reg_write(X.UC_X86_REG_FP6, f80(x)); uc.reg_write(X.UC_X86_REG_FP7, f80(y))
        uc.reg_write(X.UC_X86_REG_ESP, STACK)
        try: uc.emu_start(va, STOP, count=200000)
        except UcError: return None
        if uc.reg_read(X.UC_X86_REG_EIP) != STOP: return None
        top = uc.reg_read(X.UC_X86_REG_FPSW) >> 11 & 7; depth = -top & 7
        return (uc.reg_read(X.UC_X86_REG_EAX), uc.reg_read(X.UC_X86_REG_ESP) - STACK, depth,
                d64(to_double(uc.reg_read(X.UC_X86_REG_FP0 + top))) if depth else 0, uc.reg_read(X.UC_X86_REG_XMM0) & (1 << 64) - 1)


def to_float(v):
    try: return struct.unpack('<f', struct.pack('<f', v))[0]
    except OverflowError: return math.copysign(math.inf, v)


def same(a, b, x):
    """Bit for bit. Beyond the reach of the SSE2 code both sides use fsin/fcos; those are libm here: one unit in the last place."""
    fa, fb = (struct.unpack('<d', struct.pack('<Q', v))[0] for v in (a, b))
    return a == b or fa != fa and fb != fb or abs(x) > 65536 and abs(a - b) <= 1


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--cases', type=int, default=300, help='of each function and way of passing arguments')
    p.add_argument('--device', metavar='SERIAL')
    p.add_argument('-v', action='store_true', help='what did not run')
    a = p.parse_args(); found = functions(); OUT.mkdir(parents=True, exist_ok=True)
    if not a.device: return print('NOT RUN: the comparison with the original code needs --device')
    for module in MODULES: compare(module, found[module], a)


def compare(module, names, a):
    P.extract = bodies_of(module); image = B.GENERATED / MODULES[module][1]
    first = ''.join(P.extract(n)[0].split('stmxcsr')[0] for n in names)
    sse2 = sorted({int(v, 16) for v in re.findall(r': cmp dword ptr \[0x(\w+)\], 0 \*/', first)})
    jumps = {'sub_' + v.upper().zfill(8) for n in names for v in re.findall(r': jmp 0x([0-9a-f]+) \*/', P.extract(n)[0])}
    runtime, stubs, bodies, _ = D.build_probe([*names, *sorted(jumps - set(names))], 4)
    table = ', '.join(f'{{0x{n[4:]}u, {n}}}' for n in [*names, *sorted(set(bodies) - set(names))])
    source = OUT / 'probe.c'
    source.write_text('#define RECOMP_GENERATED_CODE\n#include "recomp_types.h"\n' + D.HARNESS_HEAD + runtime + stubs + '\n' + '\n'.join(bodies.values()) +
                      f'\nconst probe_entry probe_table[] = {{ {table}, {{0, 0}} }};\n#define SSE2_FLAGS {" ".join(f"MEM32(0x{v:08X}u) = 1;" for v in sse2)}\n' + WORDS + HARNESS, encoding='utf-8')
    flags = ['-O2', '-w', '-fno-strict-aliasing', '-fwrapv', '-ffp-contract=off', '-fno-math-errno', '-DRECOMP_GENERATED_CODE', '-DRECOMP_TRACE',
             '-DRECOMP_LOCAL_REGS', '-DRECOMP_PLAIN_MEMORY', '-I' + str(ROOT / 'android/runtime'), str(source), '-lm', '-o']
    cases, want, oracle = b'', [], Original(image, sse2)
    for i, name in enumerate(names):
        for mode in range(2):                    # the arguments in XMM and on the stack: doubles, floats; always in x87 registers
            for k in range(a.cases):
                x, y = value(k < 30), value(k % 5 == 0 and k < 30)
                if mode == 1: x, y = to_float(x), to_float(y)
                cases += struct.pack('<IIdd', i, mode, x, y); want.append((name, mode, x, y, oracle(int(name[4:], 16), mode, x, y)))
    (OUT / 'cases.bin').write_bytes(cases)
    subprocess.run([str(P.CLANG), '--target=aarch64-linux-android30', *flags, str(OUT / 'probe')], check=True)
    there = '/data/local/tmp/sims2-x87-word'; adb = ['adb', '-s', a.device]
    subprocess.run([*adb, 'shell', 'mkdir', '-p', there], check=True)
    subprocess.run([*adb, 'push', str(OUT / 'probe'), str(OUT / 'cases.bin'), str(image), there + '/'], check=True, capture_output=True)
    got = subprocess.run([*adb, 'exec-out', f'cd {there} && chmod 700 probe && ./probe {image.name} cases.bin out.bin && cat out.bin; rm -r {there}'],
                         check=True, capture_output=True).stdout
    assert len(got) == 32 * len(want), (len(got), len(want))
    done, skipped, bad = {}, {}, {}
    for i, (name, mode, x, y, ref) in enumerate(want):
        skip, eax, esp, depth, st0, xmm0 = struct.unpack_from('<IIIIQQ', got, 32 * i)
        if skip or ref is None: skipped.setdefault(name, []).append((mode, x, skip, ref is None)); continue
        done[name] = done.get(name, 0) + 1
        if not (eax == ref[0] and esp == ref[1] and depth == ref[2] and same(st0, ref[3], x) and same(xmm0, ref[4], x)):
            bad.setdefault((name, mode), []).append((x, y, [hex(v) for v in (eax, esp, depth, st0, xmm0)], [hex(v) for v in ref]))
    for k, v in bad.items(): print('DIFF', *k, len(v), v[0])
    print(f"{module}: {len(names)} functions, {sum(done.values())} results compared, {sum(map(len, skipped.values()))} not runnable alone, functions without a result: {[n for n in names if n not in done]}")
    if a.v:
        for k, v in skipped.items(): print('SKIP', k, len(v), v[:3])
    assert not bad and len(done) >= len(names) - 1
    print(f'PASS {module}: the original SSE2 paths, bit for bit')


if __name__ == '__main__':
    main()
