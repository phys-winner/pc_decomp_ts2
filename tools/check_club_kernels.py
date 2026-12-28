"""The scans that a busy lot repeats thousands of times per frame: the native versions against the original code.

android/host/sims2_lights.c, sims2_walls.c and sims2_ground.c replace two light loops, two scans over the lot's
walls and two height queries of Sims2EP9.exe. Unicorn runs the original bytes on random scenes, a host program
runs the production sources on the same memory:
  lights   both loops: the two lists of the best lights, bit for bit
  walls    the original answer; the walls are asked in the original order and up to the same one, none that is hit is left out
  ground   the height (x87 double) and the level under a point, bit for bit
The host program takes the scalar path of the light loop; `--device SERIAL` runs the same cases on an arm64 phone, with
the NEON path. In the running game `setprop debug.s2.lights check` compares every list (also debug.s2.walls and
debug.s2.ground), log lines [lights], [walls], [ground].
Fixed cases hold what the original also accepts, or what has to stay with the original: points that are not mapped with an
empty list, an opposite corner that is not mapped on another level, unusual addresses, a full or a missing list, and a loop
in which the machine has to be handed over to another thread.
Then the builder: the replaced functions, the two loop hooks, and that a changed loop stops the build."""
from pathlib import Path
import argparse, math, random, struct, subprocess, sys
import pefile
from unicorn import Uc, UC_ARCH_X86, UC_MODE_32
from unicorn import x86_const as X

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_android as B
import zig_build
ROOT = B.ROOT
HOST = ROOT / 'android/host'
EXE = ROOT / 'original/Sims2EP9.exe'
SCENE, SCENE_SIZE, STACK, STOP = 0x20000000, 0x100000, 0x20080000, 0x20090000
WALL_VT, EDGE_VT, GROUND_VT, SPOT_VT, POINT_VT = 0xA0E05300, 0xA0E053F4, 0xA0EBB520, 0xA0E6A868, 0xA0E6A6AC
GROUND_OBJECT = 0xA10CC45C
rnd = random.Random(20261227)
f32 = lambda *v: struct.pack('<%df' % len(v), *v)
u32 = lambda *v: struct.pack('<%dI' % len(v), *[x & 0xFFFFFFFF for x in v])

pe = pefile.PE(str(EXE), fast_load=True)
image = bytearray(pe.get_memory_mapped_image(ImageBase=0xA0000000))
image += bytes(-len(image) % 4096)
BASE = pe.OPTIONAL_HEADER.ImageBase
assert BASE == 0xA0000000
corner_vt = image.index(u32(0xA0142840)) + BASE - 0x14

uc = Uc(UC_ARCH_X86, UC_MODE_32)
uc.mem_map(BASE, len(image)); uc.mem_write(BASE, bytes(image))
uc.mem_map(SCENE, SCENE_SIZE)
uc.mem_map(0, 0x1000)                         # fs:[0], the exception chain of the original code


class Scene:
    """Guest memory of one case, given to both sides."""
    def __init__(self): self.data = bytearray(SCENE_SIZE // 2); self.top = 0x100
    def put(self, blob, align=16):
        at = self.top = -(-self.top // align) * align
        self.data[at:at + len(blob)] = blob; self.top += len(blob)
        return SCENE + at


def run(scene, entry, stop, regs, stack):
    uc.mem_write(SCENE, bytes(scene.data)); uc.mem_write(STACK, stack)
    uc.mem_write(GROUND_OBJECT, u32(getattr(scene, 'ground', 0)))
    uc.reg_write(X.UC_X86_REG_FPCW, 0x27F); uc.reg_write(X.UC_X86_REG_MXCSR, 0x1F80)
    uc.reg_write(X.UC_X86_REG_FPTAG, 0xFFFF)
    uc.reg_write(X.UC_X86_REG_ESP, STACK)
    for r, v in regs.items(): uc.reg_write(getattr(X, 'UC_X86_REG_' + r.upper()), v)
    uc.emu_start(entry, stop, count=20_000_000)
    assert uc.reg_read(X.UC_X86_REG_EIP) == stop


def call(scene, entry, args, ecx=0):
    run(scene, entry, STOP, {'ecx': ecx}, u32(STOP, *args))
    return uc.reg_read(X.UC_X86_REG_EAX)


# ---------------------------------------------------------------- scenes
ODD = (math.nan, math.inf, -math.inf, 1e30, -1e30, 1e-45, -0.0, 0.0, -1.0)    # never in a game file, but the originals accept them


def wall(s, x0, y0, x1, y1, level):
    a, b = (s.put(u32(corner_vt, 0) + f32(x, y) + u32(level)) for x, y in ((x0, y0), (x1, y1)))
    return s.put(u32(WALL_VT, 0) + b''.join(u32(EDGE_VT, 0, i, 0, c, 0) for i, c in enumerate((a, a, b, b))))


def walls_case():
    s, W, size = Scene(), [], rnd.choice((8, 30, 60))
    for _ in range(rnd.choice((3, 25))):
        x, y, n = rnd.randrange(size), rnd.randrange(size), rnd.choice((1, 1, 1, 2, 5))
        dx, dy = rnd.choice(((1, 0), (0, 1), (-1, 0), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1), (2, 1)))
        xy = [x, y, x + dx * n, y + dy * n]
        if rnd.random() < .04: xy[rnd.randrange(4)] = rnd.choice(ODD)
        W.append(wall(s, *xy, rnd.choice((0, 0, 1))))
    vector = s.put(u32(*W)); owner = s.put(u32(0xA0E047E8) + bytes(0x18) + u32(vector, vector + 4 * len(W)))
    def spot():
        if rnd.random() < .5: return rnd.uniform(-1, size + 1), rnd.uniform(-1, size + 1)
        return rnd.randrange(size) + rnd.choice((0, .5, 1e-4, -1e-4)), rnd.randrange(size) + rnd.choice((0, .5, 1e-4))
    p, q = spot(), spot()
    if rnd.random() < .6: q = p[0] + rnd.uniform(-1.5, 1.5), p[1] + rnd.uniform(-1.5, 1.5)
    level = rnd.choice((0, 0, 1)); out = [s.put(bytes(16)) for _ in range(3)]
    first = s.put(f32(*p) + u32(level))
    if rnd.random() < .5: kind, second = 0, s.put(f32(*q) + u32(level))
    else: kind, second = 1, struct.unpack('<I', f32(rnd.choice((0.0, .05, .3, 1.0, 2.5))))[0]
    args = [first, second, *out]
    test = 0xA08081A0 if kind else 0xA08084D0
    hits = []
    for w in W:                                 # a miss leaves no trace: neither results nor the points change
        hits.append(call(s, test, [w, *args]) & 0xFF)
        if not hits[-1]: assert bytes(uc.mem_read(SCENE, s.top)) == bytes(s.data[:s.top]), 'a missed wall wrote something'
    want = call(s, 0xA0809E60 if kind else 0xA0806C00, args, owner) & 0xFF
    assert want == int(any(hits)), 'the original scan is the "any" of its tests'
    return s, [kind, owner, *args], (W, hits, want)


def ground_case():
    s = Scene(); nx, ny, z0, z1 = rnd.randrange(3, 40), rnd.randrange(3, 40), rnd.choice((0, -1)), rnd.randrange(1, 4)
    flat = rnd.random() < .3
    H = [rnd.uniform(-2, 2) + 3 * k if not flat else 3.0 * k for k in range(z1 - z0 + 1) for _ in range((nx + 1) * (ny + 1))]
    data = s.put(f32(*H)); table = s.put(u32(0, 0, nx + 1, ny + 1, 0, data))
    s.ground = s.put(u32(GROUND_VT, 0, 0, 0, z0, nx, ny, z1) + bytes(0x88 - 32) + u32(table))
    def along(n):
        v = rnd.uniform(0, n)
        k = rnd.random()
        if k < .3: v = float(int(v))
        elif k < .5: v = struct.unpack('<f', struct.pack('<I', struct.unpack('<I', f32(float(int(v) or 1)))[0] + rnd.randrange(-40, 40)))[0]
        return max(0.0, min(v, n - .001))
    x, y, kind = along(nx), along(ny), rnd.choice((2, 3))
    point = s.put(f32(x, y) + (u32(rnd.randint(z0, z1)) if kind == 2 else f32(rnd.uniform(-4, 12))))
    eax = call(s, 0xA07E4680 if kind == 2 else 0xA07E28D0, [point])
    if kind == 3: return s, [kind, point, 0, 0, 0, 0], eax
    run(s, 0xA07E4680, STOP, {}, u32(STOP, point))
    uc.mem_write(STOP - 16, bytes.fromhex('dd1d') + u32(STOP - 8)); uc.emu_start(STOP - 16, STOP - 10)
    return s, [kind, point, 0, 0, 0, 0], bytes(uc.mem_read(STOP - 8, 8))


def turn(origin):
    a, b, c = (rnd.uniform(-math.pi, math.pi) for _ in range(3))
    ca, sa, cb, sb, cc, sc = math.cos(a), math.sin(a), math.cos(b), math.sin(b), math.cos(c), math.sin(c)
    m = (ca * cb, ca * sb * sc - sa * cc, ca * sb * cc + sa * sc, sa * cb, sa * sb * sc + ca * cc, sa * sb * cc - ca * sc,
         -sb, cb * sc, cb * cc)
    return u32(0) + f32(*m, *origin)


def lights_case():
    s, n = Scene(), rnd.choice((1, 6, 24)); far = rnd.choice((2, 10))
    E = b''; odd = rnd.choice(('light', 'light', 'box')) if rnd.random() < .15 else ''; s.odd = odd == 'light'
    for i in range(n):
        spot = rnd.random() < .5; reach = rnd.uniform(1, 14); inner, outer = sorted((rnd.uniform(0, 1), rnd.uniform(0, 1)))
        v = [rnd.uniform(0, 1), reach, rnd.uniform(.05, 3), 0, rnd.uniform(.05, 3), inner, outer]
        if s.odd and rnd.random() < .5: v[rnd.choice((0, 1, 2, 2, 4, 4, 5, 6))] = rnd.choice(ODD + ODD[:1] * 4)
        light = s.put(u32(SPOT_VT if spot else POINT_VT) + bytes(0x34) + f32(*v))
        e = u32(light, rnd.randrange(1000), rnd.choice((0, 1, 4, 7)), rnd.choice((1, 2, 3)), rnd.choice((0, 0, 1))) + bytes((rnd.choice((0, 1, 2)), 0, 0, 0))
        E += (e + bytes(0x4C - len(e)) + turn([rnd.uniform(-far, far) for _ in range(3)])).ljust(128, b'\0')
    base = s.put(E); lo = [rnd.uniform(-2, 1) for _ in range(3)]
    corners = [*lo, *(v + rnd.uniform(.1, 3) for v in lo)]
    if odd == 'box': corners[rnd.randrange(6)] = rnd.choice(ODD)
    box = s.put(f32(*corners)); me = s.put(turn([rnd.uniform(-3, 3) for _ in range(3)]))
    select = s.put(u32(rnd.choice((1, 3)), rnd.choice((0, 1))))
    table = s.put(u32(*[base + 128 * rnd.randrange(n) for _ in range(n)])) if rnd.random() < .5 else 0
    items = [s.put(bytes(64)), s.put(bytes(64))]; frame = bytearray(0x200)
    if table:                                   # 0xA0AA2F40: esp frame, a list of changed lights
        owner = s.put(bytes(0x64) + u32(n, table)); at = STACK + 0x40
        struct.pack_into('<I', frame, 0x1C, owner + 0x64)
        struct.pack_into('<6I', frame, 0x30, items[0], 8, 0, items[1], 4, 0)
        struct.pack_into('<3I', frame, 0x128, box, me, select)
        regs = {'esp': at, 'edi': owner, 'esi': 0, 'ecx': 0}; entry, stop, lists = 0xA0AA3262, 0xA0AA3378, (at + 0x30, at + 0x3C)
        stack = bytes(0x40) + bytes(frame)
    else:                                       # 0xA0AA0130: ebp frame, all lights
        owner = s.put(bytes(0x54) + u32(n, base)); at = STACK + 0x40; bp = at + 0x150
        struct.pack_into('<6I', frame, 0x150 - 0x50, items[0], 8, 0, items[1], 4, 0)
        struct.pack_into('<3I', frame, 0x150 + 0x10, box, me, select)
        regs = {'esp': at, 'ebp': bp, 'esi': owner, 'ecx': 0}; entry, stop, lists = 0xA0AA02A6, 0xA0AA039C, (bp - 0x50, bp - 0x44)
        stack = bytes(0x40) + bytes(frame)
    s.stack = stack
    run(s, entry, stop, regs, stack)
    out = b''
    for l, i in zip(lists, items):
        c = struct.unpack('<I', uc.mem_read(l + 8, 4))[0]; out += u32(c) + bytes(uc.mem_read(i, 8 * c)).ljust(64, b'\0')
    if table: out += u32(uc.reg_read(X.UC_X86_REG_ECX) & 0xFF)
    else: out += u32(0)
    return s, [4 if table else 5, owner, at, lists[0], lists[1], 0], out


# ---------------------------------------------------------------- the host program
STUB = r'''
#ifndef CLUB_HOST_H
#define CLUB_HOST_H
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
extern uint8_t *guest;
extern uint32_t g_eax, g_ecx, g_ebx, g_ebp, g_esi, g_edi, g_esp;
extern double g_st[8];
extern uint32_t g_backedges;
extern void (*recomp_yield_hook)(void);
#define RECOMP_YIELD_EVERY 0x10000u
#define ADDR(a) (guest + (uint32_t)(a))
#define MEM32(a) (*(uint32_t *)ADDR(a))
#define MEM8(a) (*(uint8_t *)ADDR(a))
#define PUSH32(sp, v) do { (sp) -= 4; MEM32(sp) = (v); } while (0)
#define RECOMP_RETADDR 0xDEAD0000u
static inline void fp_push(double v) { g_st[0] = v; }
static inline void void_log(const char *t, ...) { (void)t; }
#endif
'''
PROBE = r'''
#include "host.h"
#ifdef _WIN32
#include <windows.h>
#define RESERVE() VirtualAlloc(NULL, 0x100000000ull, MEM_RESERVE, PAGE_NOACCESS)
#define COMMIT(a, n) VirtualAlloc(ADDR(a), n, MEM_COMMIT, PAGE_READWRITE)
#else
#include <sys/mman.h>
#define RESERVE() mmap(NULL, 0x100000000ull, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0)
#define COMMIT(a, n) (!mprotect(ADDR(a), n, PROT_READ | PROT_WRITE))
#endif
uint8_t *guest;
uint32_t g_eax, g_ecx, g_ebx, g_ebp, g_esi, g_edi, g_esp;
double g_st[8];
uint32_t g_backedges;
static void hand_over(void) { exit(6); }                                /* a native loop must never do it itself */
void (*recomp_yield_hook)(void) = hand_over;
void sub_A0806C00(void); void sub_A0809E60(void); void sub_A07E4680(void); void sub_A07E28D0(void);
int s2_lights_changed(void); int s2_lights_all(void);
static uint32_t asked[256], asked_n, lifted, hits[2][256], hits_n;       /* the walls that the original test hits */
static void ask(void)
{
    const uint32_t w = asked[asked_n++ & 255] = MEM32(g_esp + 4);
    g_eax = 0x5A5A5A00u; for (uint32_t i = 0; i < hits_n; i++) if (hits[0][i] == w) g_eax |= hits[1][i];
    g_ebx = g_ebp = g_esi = g_edi = 77; g_esp += 4;
}
void sub_A08084D0(void) { ask(); }
void sub_A08081A0(void) { ask(); }
void sub_A0806C00_lifted(void) { lifted++; }
void sub_A0809E60_lifted(void) { lifted++; }
void sub_A07E4680_lifted(void) { lifted++; g_esp += 4; }
void sub_A07E28D0_lifted(void) { lifted++; g_esp += 4; }
static void get(FILE *f, void *p, size_t n) { if (fread(p, 1, n, f) != n) exit(3); }
int main(int argc, char **argv)
{
    uint32_t h[4], c[8]; FILE *in = fopen(argv[1], "rb"), *out = fopen(argv[2], "wb");
    if (argc != 3 || !in || !out) return 2;
    guest = RESERVE();
    get(in, h, 16);                                                     /* image base, size, scene base, size */
    if (!guest || !COMMIT(h[0], h[1]) || !COMMIT(h[2], h[3])) return 2;
    get(in, ADDR(h[0]), h[1]);
    while (fread(c, 4, 8, in) == 8) {                                   /* c[6], c[7]: return address, jumps counted so far */
        uint32_t n[3], ok = 1; get(in, n, 12);                          /* terrain object, scene bytes, stack bytes */
        MEM32(0xA10CC45Cu) = n[0]; get(in, ADDR(h[2]), n[1]); get(in, ADDR(0x20080000u), n[2]);
        asked_n = lifted = hits_n = 0; g_backedges = c[7]; g_eax = 0; g_esp = 0x20088000u; g_ebx = 1; g_ebp = 2; g_esi = 3; g_edi = 4;
        uint8_t r[140] = {0};
        if (c[0] < 2) {
            g_esp = 0x20088000u - 24; MEM32(g_esp) = c[6];
            uint32_t first[5]; get(in, first, 20); get(in, &hits_n, 4); if (hits_n > 256) return 4;
            get(in, hits[0], 4 * hits_n); get(in, hits[1], 4 * hits_n);
            for (int i = 0; i < 5; i++) MEM32(g_esp + 4 + 4 * i) = first[i];
            g_ecx = c[1]; if (c[0]) sub_A0809E60(); else sub_A0806C00();
            ok = lifted || (g_esp == 0x20088000u && g_ebx == 1 && g_ebp == 2 && g_esi == 3 && g_edi == 4);
            uint32_t al = g_eax & 0xFF; fwrite(&al, 4, 1, out); fwrite(&asked_n, 4, 1, out); fwrite(asked, 4, asked_n, out);
        } else if (c[0] < 4) {
            g_esp -= 8; MEM32(g_esp) = c[6]; MEM32(g_esp + 4) = c[1];
            if (c[0] == 2) { sub_A07E4680(); memcpy(r, g_st, 8); } else { sub_A07E28D0(); memcpy(r, &g_eax, 4); }
            ok = g_esp == 0x20088000u - 4; fwrite(r, 8, 1, out);
        } else {
            g_esp = c[2]; g_ebp = c[2] + 0x150; g_edi = g_esi = c[1]; g_ecx = 0;
            lifted = !(c[0] == 4 ? s2_lights_changed() : s2_lights_all());
            for (int k = 0; k < 2; k++) {
                uint32_t l = c[3 + k], m = MEM32(l + 8); memcpy(r + 68 * k, &m, 4); if (m > 8) return 4;
                memcpy(r + 68 * k + 4, ADDR(MEM32(l)), 8 * m);
            }
            r[136] = c[0] == 4 ? (uint8_t)g_ecx : 0; fwrite(r, 140, 1, out);
        }
        if (!lifted && g_backedges <= c[7] && c[0] != 2) ok = 0;         /* a loop ran without counting its jumps */
        if (g_backedges >= RECOMP_YIELD_EVERY + 64u) ok = 0;
        fwrite(&ok, 4, 1, out); fwrite(&lifted, 4, 1, out);
    }
    return fclose(out) ? 5 : 0;
}
'''


def build_probe(device):
    out = ROOT / 'build/tests/club_kernels'; out.mkdir(parents=True, exist_ok=True)
    (out / 'host.h').write_text(STUB, encoding='utf-8'); (out / 'probe.c').write_text(PROBE, encoding='utf-8')
    names = ['sims2_lights.c', 'sims2_walls.c', 'sims2_ground.c']
    (out / 'recomp_types.h').write_text('#include "host.h"\n', encoding='utf-8')
    for n in [*names, 'backedge.h']: (out / n).write_bytes((HOST / n).read_bytes())
    flags = ['-O2', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-fno-strict-aliasing', '-ffp-contract=off', '-D_CRT_SECURE_NO_WARNINGS',
             'probe.c', *names, '-o']
    zig_build.run(['zig', 'cc', *flags, 'probe.exe'], cwd=out, check=True)
    if device: subprocess.run([str(B.CLANG), '--target=aarch64-linux-android28', *flags, 'probe', '-lm'], cwd=out, check=True)
    return out


def run_probe(out, device):
    r = subprocess.run([str(out / 'probe.exe'), 'cases.bin', 'result.bin'], cwd=out, timeout=300)
    assert r.returncode == 0, r.returncode
    yield 'this PC, scalar', (out / 'result.bin').read_bytes()
    if device:
        there = '/data/local/tmp/sims2-club-kernels'; adb = ['adb', '-s', device]
        subprocess.run([*adb, 'shell', 'mkdir', '-p', there], check=True)
        subprocess.run([*adb, 'push', str(out / 'probe'), str(out / 'cases.bin'), there + '/'], check=True, capture_output=True)
        r = subprocess.run([*adb, 'exec-out', f'cd {there} && chmod 700 probe && ./probe cases.bin result.bin && cat result.bin; rm -r {there}'],
                           check=True, capture_output=True)
        yield 'arm64 phone, NEON', r.stdout


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--cases', type=int, default=3000, help='of each kind')
    p.add_argument('--device', metavar='SERIAL')
    a = p.parse_args()
    cases = [f() for f in (walls_case, ground_case, lights_case) for _ in range(a.cases)] + fixed_cases()
    out = build_probe(a.device)
    with open(out / 'cases.bin', 'wb') as f:
        f.write(u32(BASE, len(image), SCENE, SCENE_SIZE) + bytes(image))
        for s, head, want in cases:
            used = bytes(s.data[:s.top]); stack = getattr(s, 'stack', b'')
            f.write(u32(*(head + [0])[:6], getattr(s, 'back', 0xDEAD0000), getattr(s, 'jumps', 0)) + u32(getattr(s, 'ground', 0), len(used), len(stack)) + used + stack)
            if head[0] < 2: f.write(u32(*head[2:7]) + u32(len(want[0]), *want[0], *want[1]))
    for where, data in run_probe(out, a.device): compare(where, data, cases)
    builder()


def fixed_cases():
    """The inputs of the review: what the original accepts in spite of its look, and what must stay with the original."""
    out, nowhere = [], 0x31000000
    def add(name, case, original, **more):
        s = case[0]; s.name, s.original = name, original
        for k, v in more.items(): setattr(s, k, v)
        out.append(case)
    def scan(walls, kind=0, level=0, first=None):
        s = Scene(); W = [w(s) for w in walls]; vector = s.put(u32(*W, 0)); owner = s.put(u32(0xA0E047E8) + bytes(0x18) + u32(vector, vector + 4 * len(W)))
        a = first or s.put(f32(1.5, .1 if kind else -1) + u32(level)); b = struct.unpack('<I', f32(.3))[0] if kind else (first or s.put(f32(1.5, 1) + u32(level)))
        args = [a, b, *(s.put(bytes(16)) for _ in range(3))]; hits = [call(s, 0xA08081A0 if kind else 0xA08084D0, [w, *args]) & 0xFF for w in W]
        want = call(s, 0xA0809E60 if kind else 0xA0806C00, args, owner) & 0xFF; assert want == int(any(hits))
        return s, [kind, owner, *args], (W, hits, want)
    def cut(s, level):                          # the opposite corner is not mapped; the original asks for the level first
        a = s.put(u32(corner_vt, 0) + f32(0, 0) + u32(level)); return s.put(u32(WALL_VT, 0) + b''.join(u32(EDGE_VT, 0, i, 0, c, 0) for i, c in enumerate((a, a, nowhere, nowhere))))
    near, far = (lambda s: wall(s, 1, 0, 2, 0, 0)), (lambda s: wall(s, 40, 40, 41, 40, 0))
    for k in (0, 1):
        add('an empty list, points not mapped', scan([], k, first=nowhere), 1)
        add('an opposite corner not mapped on another level', scan([lambda s: cut(s, 1), near], k), 0)
        assert out[-1][2][2] == 1, 'the wall behind it is hit'
        add('a hit behind far walls', scan([far] * 30 + [near, far, near], k), 0)
        add('an unusual return address', scan([far, near], k), 1, back=0xA0123456)
        add('the machine is due within the scan', scan([far] * 10 + [near], k), 1, jumps=0x10000 - 11)
        add('the machine is due behind the scan', scan([far] * 10 + [near], k), 0, jumps=0x10000 - 12)
    for kind in (2, 3):
        def ground():
            while True:
                c = ground_case()
                if c[1][0] == kind: return c
        add('an unusual return address', ground(), 1, back=0xA0123456)
        add('the machine is due within the levels', ground(), int(kind == 3), jumps=0xFFFF)
    def lights(kind, change):
        while True:
            s, head, want = lights_case()
            if head[0] == kind and not s.odd and want[0]: break
        n = struct.unpack_from('<I', s.data, head[1] - SCENE + (0x64 if kind == 4 else 0x54))[0]; stack = bytearray(s.stack); change(s, head, stack); s.stack = bytes(stack)
        lists = b''                             # what the program reads back when nothing was done: the stack's own lists
        for l in head[3:5]:
            items, room, count = struct.unpack_from('<3I', stack, l - STACK); assert not count; lists += u32(0) + bytes(64)
        s.untouched = lists + u32(0); return (s, head, want), n
    def nothing(s, head, stack): pass
    def no_room(s, head, stack): struct.pack_into('<I', stack, head[3] - STACK + 4, 0)
    def crooked(s, head, stack): struct.pack_into('<I', stack, head[3] - STACK, struct.unpack_from('<I', stack, head[3] - STACK)[0] + 2)
    for kind in (4, 5):
        add('a list without room', lights(kind, no_room)[0], 1); add('a list at an odd address', lights(kind, crooked)[0], 1)
        case, n = lights(kind, nothing); add('the machine is due within the lights', case, 1, jumps=0x10000 - n)
        case, n = lights(kind, nothing); add('the machine is due behind the lights', case, 0, jumps=0x10000 - n - 1)
    return out


def compare(where, data, cases):
    at = kept = dropped = hit = listed = odd = left_alone = 0
    for i, (s, head, want) in enumerate(cases):
        kind = head[0]
        if kind < 2:
            al, n = struct.unpack_from('<II', data, at); asked = struct.unpack_from('<%dI' % n, data, at + 8); at += 8 + 4 * n
            W, hits, total = want
            if not struct.unpack_from('<I', data, at + 4)[0]:
                W = W[:hits.index(1) + 1] if total else W; left = set(asked)     # the original stops at the first hit
                assert list(asked) == [w for w in W if w in left], f'case {i}: another order, or walls behind the hit'
                assert al == total, f'case {i}: the scan gives {al}, the original {total}'
                kept += n; dropped += len(W) - n; hit += total
        elif kind < 4:
            got = data[at:at + 8]; at += 8
            assert struct.unpack_from('<I', data, at + 4)[0] or got == (want if kind == 2 else u32(want, 0)), f'case {i} kind {kind}: {got.hex()} {want}'
        else:
            got = data[at:at + 140]; at += 140; listed += got[0]; odd += s.odd
            if struct.unpack_from('<I', data, at + 4)[0]:              # handed to the original loop, nothing written
                assert got == getattr(s, 'untouched', bytes(140)), f'case {i} kind {kind}: a list was touched'
                left_alone += s.odd
            else: assert got == want, f'case {i} kind {kind}: the lists differ'
        ok, ran = struct.unpack_from('<II', data, at); at += 8; name = getattr(s, 'name', '')
        assert ok, f'case {i} kind {kind} {name}: registers are lost, or jumps are not counted'
        assert ran == s.original if hasattr(s, 'original') else not ran or getattr(s, 'odd', False), f'case {i} kind {kind} {name}: the original {"ran" if ran else "did not run"}'
    assert at == len(data) and hit and listed and dropped > kept
    fixed = sum(hasattr(c[0], 'name') for c in cases)
    print(f'PASS {where}: {len(cases)} cases, {fixed} of them fixed; walls {dropped} dropped, {kept} asked, {hit} scans with a hit; {listed} entries in the light lists; '
          f'{left_alone} of {odd} scenes with unusual lights left to the original loop')


def builder():
    for name in ('sub_A0806C00', 'sub_A0809E60', 'sub_A07E28D0', 'sub_A07E4680', 'sub_A07DDC40'): assert name in B.NATIVE_OVERRIDES, name
    text = (B.GENERATED / 'sims2-x86/sims2_A0AA0000.c').read_bytes(); done = B.native_light_loops(text)
    assert done.count(b'if (s2_lights_changed())') == 1 and done.count(b'if (s2_lights_all())') == 1 and done.count(b's2_lights_check();') == 2
    assert B.native_light_loops(b'int other;') == b'int other;'
    for broken in (text.replace(b'L_A0AA3262:', b'L_A0AA3263:'), text.replace(b'L_A0AA039C:', b'L_A0AA039D:')):
        try: B.native_light_loops(broken)
        except ValueError: continue
        raise AssertionError('a changed light loop was accepted')
    print('PASS builder: five replaced functions, both light loops hooked, a changed loop stops the build')


if __name__ == '__main__':
    main()
