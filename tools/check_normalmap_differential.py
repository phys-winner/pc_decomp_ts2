"""Full-row differential: original Sims2EP9.exe x86 vs production s2_normal_map_*.

Oracle is Unicorn executing the original bytes, not a reimplementation of the C.
Height span 0xA001DD0E-0xA001DD5E (channel selector 0xA001D839). Pixel span
0xA001DD67-0xA001E0F7, normalize tail-call through [0xA105012C] patched to the
SSE2 body 0xA00BA930. Guest x87 is Windows' 53-bit control word. The C probe
calls the production functions; it does not restate their arithmetic.
"""
import json
import os
import struct
import subprocess
import sys
from pathlib import Path

import pefile
from unicorn import Uc, UC_ARCH_X86, UC_MODE_32, UcError
from unicorn import x86_const as X

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audio_probe import CLANG
from build_android import ROOT

EXE = ROOT / "original" / "Sims2EP9.exe"
BASE = 0xA0000000
HEIGHT_ENTRY, HEIGHT_STOP = 0xA001DD0E, 0xA001DD5E
ROW_ENTRY, ROW_STOP = 0xA001DD67, 0xA001E0F7
NORMALIZE_SLOT, NORMALIZE_SSE2 = 0xA105012C, 0xA00BA930
BP = 0x20080000
SP = BP - 0x1F0
PREV, CUR, NXT = 0x20100000, 0x20200000, 0x20300000
OUT, CODEC, SRC = 0x20400000, 0x20500000, 0x20600000
STUB, FCW_ADDR, MXCSR_ADDR, Q0, Q1 = 0x4000, 0x4200, 0x4204, 0x4210, 0x4220
LIVE0, LIVE1 = 1.25, -2.5
CONST_EXPECT = {
    0xA0DA03E8: 0xBF800000, 0xA0D9E82C: 0, 0xA0DA74F4: 0x3E000000,
    0xA0D9C698: 0x3F800000, 0xA0D9C694: 0x3F000000, 0xA0E2E710: 0x40400000,
    0xA0E2E720: 0x3F000000, 0xA0E2E730: 0x28800000,
}
ENTRY_BYTES = {
    HEIGHT_ENTRY: bytes.fromhex("8b45b4"),
    HEIGHT_STOP: bytes.fromhex("395db4"),
    ROW_ENTRY: bytes.fromhex("d905e803daa0"),
    ROW_STOP: bytes.fromhex("ff75e0"),
    0xA0029C61: bytes.fromhex("ff252c0105a1"),
    NORMALIZE_SSE2: bytes.fromhex("8bff55"),
}
CS = "--castaway" in sys.argv
WEIGHTS = (0xA0E19BB4, 0xA0E19BB0, 0xA0E19BAC)
if CS:
    EXE = ROOT / "generated/input/SimsCS.exe"
    BASE = 0x400000
    HEIGHT_ENTRY, HEIGHT_STOP = 0xD3D838, 0xD3D888
    ROW_ENTRY, ROW_STOP = 0xD3D891, 0xD3DC21
    alternate = "--alternate" in sys.argv
    NORMALIZE_SLOT, NORMALIZE_SSE2 = 0x13FEC34, 0xDCFFC7 if alternate else 0xDCCD30
    triplet = 0x12461B0 if alternate else 0x1246180
    CONST_EXPECT = dict(zip((0x1199500, 0x1228A84, 0x11E2F5C, 0x11993CC, 0x11989B8,
                             triplet, triplet + 16, triplet + 32), CONST_EXPECT.values()))
    WEIGHTS = (0x1234C14, 0x1234C10, 0x1234C0C)
    ENTRY_BYTES = {HEIGHT_ENTRY: bytes.fromhex("8b45b4"), HEIGHT_STOP: bytes.fromhex("395db4"),
                   ROW_ENTRY: bytes.fromhex("d90500951901"), ROW_STOP: bytes.fromhex("ff75e0"),
                   0xD3F32F: bytes.fromhex("ff2534ec3f01"), NORMALIZE_SSE2: bytes.fromhex("8bff55")}

HOST = r'''
#ifndef NM_PROBE_HOST_H
#define NM_PROBE_HOST_H
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <math.h>
#include <stdarg.h>
typedef union { float f32[4]; double f64[2]; uint64_t u64[2]; uint32_t u32[4]; } xmm_t;
typedef struct {
    uint32_t m_eax, m_ecx, m_edx, m_esp, m_ebx, m_esi, m_edi, m_ebp;
    uint32_t m_flag_k, m_flag_a, m_flag_b, m_flag_cf;
    double *m_stp;
    xmm_t m_xmm[8];
    uint32_t m_backedges;
} recomp_machine_t;
static recomp_machine_t g_m;
static double g_stbuf_store[64];
static int64_t g_shadow[64];
#define g_eax (g_m.m_eax)
#define g_ecx (g_m.m_ecx)
#define g_edx (g_m.m_edx)
#define g_esp (g_m.m_esp)
#define g_ebx (g_m.m_ebx)
#define g_esi (g_m.m_esi)
#define g_edi (g_m.m_edi)
#define g_ebp (g_m.m_ebp)
#define g_flag_k (g_m.m_flag_k)
#define g_flag_a (g_m.m_flag_a)
#define g_flag_b (g_m.m_flag_b)
#define g_flag_cf (g_m.m_flag_cf)
#define g_stp (g_m.m_stp)
#define g_xmm (g_m.m_xmm)
#define g_backedges (g_m.m_backedges)
#define g_stbuf (g_stbuf_store)
#define X87_WINDOW 64
#define X87_SHADOW(sp) (g_shadow + ((sp) - g_stbuf))
enum { FK_TEST = 1, FK_CMP = 2, FK_EFLAGS = 3 };
#define RECOMP_RETADDR 0xDEAD0000u
#define RECOMP_YIELD_EVERY 0x10000u
static void (*recomp_yield_hook)(void);
static uint8_t *pages[1 << 20];
static uint8_t *addr_of(uint32_t a) {
    uint32_t i = a >> 12;
    if (!pages[i]) pages[i] = (uint8_t *)calloc(1, 4096);
    return pages[i] + (a & 4095u);
}
#define ADDR(a) addr_of((uint32_t)(a))
#define GPTR(a) ((void *)ADDR(a))
#define MEM32(a) (*(uint32_t *)ADDR(a))
#define MEM8(a) (*(uint8_t *)ADDR(a))
static int void_vm_readable(uint32_t a, uint32_t n) { (void)a; (void)n; return 1; }
static int void_vm_writable(uint32_t a, uint32_t n) { (void)a; (void)n; return 1; }
static void void_log(const char *fmt, ...) { (void)fmt; }
static uint64_t void_monotonic_ns(void) { return 0; }
#define __atomic_load_n(p, o) (*(p))
#endif
'''
PROBE = r'''
#include "host.h"
#include "sims2_normalmap.c"

static void memput(uint32_t a, const uint8_t *s, uint32_t n) {
    while (n) {
        uint32_t room = 4096u - (a & 4095u);
        uint32_t k = n < room ? n : room;
        memcpy(ADDR(a), s, k);
        a += k; s += k; n -= k;
    }
}
static void memget(uint32_t a, uint8_t *d, uint32_t n) {
    while (n) {
        uint32_t room = 4096u - (a & 4095u);
        uint32_t k = n < room ? n : room;
        memcpy(d, ADDR(a), k);
        a += k; d += k; n -= k;
    }
}
static uint32_t ru32(FILE *f) { uint32_t v; if (fread(&v, 4, 1, f) != 1) exit(2); return v; }
static uint64_t ru64(FILE *f) { uint64_t v; if (fread(&v, 8, 1, f) != 1) exit(2); return v; }

int main(int argc, char **argv) {
    if (argc != 3) return 2;
    FILE *in = fopen(argv[1], "rb");
    FILE *out = fopen(argv[2], "wb");
    if (!in || !out) return 2;
    if (ru32(in) != 0x4E4D4446u) return 2;
    uint32_t nconst = ru32(in);
    for (uint32_t i = 0; i < nconst; i++) {
        uint32_t a = ru32(in), v = ru32(in);
        MEM32(a) = v;
    }
    uint32_t ncases = ru32(in);
    for (uint32_t c = 0; c < ncases; c++) {
        uint32_t kind = ru32(in), fpu_n = ru32(in);
        double live0, live1;
        if (fread(&live0, 8, 1, in) != 1 || fread(&live1, 8, 1, in) != 1) return 2;
        uint32_t gpr[8], xmm_bits[32];
        if (fread(gpr, 4, 8, in) != 8 || fread(xmm_bits, 4, 32, in) != 32) return 2;
        uint32_t nwrites = ru32(in);
        for (uint32_t w = 0; w < nwrites; w++) {
            uint32_t a = ru32(in), n = ru32(in);
            uint8_t *buf = (uint8_t *)malloc(n ? n : 1);
            if (!buf || fread(buf, 1, n, in) != n) return 2;
            memput(a, buf, n);
            free(buf);
        }
        uint32_t out_addr = ru32(in), out_len = ru32(in);
        memset(&g_m, 0, sizeof g_m);
        memset(g_stbuf, 0, sizeof g_stbuf);
        memset(g_shadow, 0, sizeof g_shadow);
        g_stp = g_stbuf + 32;
        if (fpu_n >= 1) g_stp[0] = live0;
        if (fpu_n >= 2) g_stp[1] = live1;
        g_eax = gpr[0]; g_ecx = gpr[1]; g_edx = gpr[2]; g_ebx = gpr[3];
        g_esp = gpr[4]; g_ebp = gpr[5]; g_esi = gpr[6]; g_edi = gpr[7];
        for (int i = 0; i < 8; i++)
            for (int k = 0; k < 4; k++) g_xmm[i].u32[k] = xmm_bits[i * 4 + k];
        int ret = kind == 1 ? s2_normal_map_heights() : s2_normal_map_row();
        uint32_t got[8] = { g_eax, g_ecx, g_edx, g_ebx, g_esp, g_ebp, g_esi, g_edi };
        uint32_t flags[4] = { g_flag_k, g_flag_a, g_flag_b, g_flag_cf };
        uint64_t slots[4], live[2];
        memcpy(slots, &g_stp[-1], 8); memcpy(slots + 1, &g_stp[-2], 8);
        memcpy(slots + 2, &g_stp[-3], 8); memcpy(slots + 3, &g_stp[-4], 8);
        memcpy(live, &g_stp[0], 8); memcpy(live + 1, &g_stp[1], 8);
        int32_t r = ret;
        fwrite(&r, 4, 1, out);
        fwrite(got, 4, 8, out);
        fwrite(flags, 4, 4, out);
        fwrite(&g_backedges, 4, 1, out);
        fwrite(slots, 8, 4, out);
        fwrite(live, 8, 2, out);
        for (int i = 0; i < 8; i++) fwrite(g_xmm[i].u32, 4, 4, out);
        fwrite(&out_len, 4, 1, out);
        uint8_t *dump = (uint8_t *)malloc(out_len ? out_len : 1);
        memget(out_addr, dump, out_len);
        fwrite(dump, 1, out_len, out);
        free(dump);
        (void)ru64;
    }
    fclose(in); fclose(out);
    return 0;
}
'''


def u32(image, addr):
    return struct.unpack_from("<I", image, addr - BASE)[0]


def f32bits(value):
    return struct.unpack("<I", struct.pack("<f", value))[0]


def bits_f64(value):
    return struct.unpack("<Q", struct.pack("<d", value))[0]


def ext_to_f64(man, exp):
    man &= (1 << 64) - 1
    exp &= 0xFFFF
    sign = (exp >> 15) & 1
    exponent = exp & 0x7FFF
    if exponent == 0:
        return sign << 63
    if exponent == 0x7FFF:
        frac = (man >> 11) & ((1 << 52) - 1)
        if man == (1 << 63):
            frac = 0
        elif frac == 0:
            frac = 1 << 51
        return (sign << 63) | (0x7FF << 52) | frac
    biased = exponent - 16383 + 1023
    if biased <= 0:
        return sign << 63
    if biased >= 0x7FF:
        return (sign << 63) | (0x7FF << 52)
    frac = (man >> 11) & ((1 << 52) - 1)
    return (sign << 63) | (biased << 52) | frac


def sample(index, salt):
    table = (-1.5, -0.25, 0.0, 0.1, 0.5, 1.0, 2.0, -0.1, 0.75, 3.5, -2.0)
    return table[(index * 3 + salt) % len(table)]


def initial_xmm():
    raw = bytearray()
    for i in range(8):
        if i < 6:
            raw += bytes([0xA5]) * 16
        elif i == 6:
            raw += bytes.fromhex("112233445566778899aabbccddeeff00")
        else:
            raw += bytes([0x77]) * 16
    return bytes(raw)


def build_cases():
    cases = []

    def add_row(w, h, y, flags, unorm, amp, pattern, tag):
        n = w + 2
        if pattern == "flat":
            rows = [[0.0] * n for _ in range(3)]
        elif pattern == "spike":
            rows = [[0.0] * n for _ in range(3)]
            rows[1][w // 2 + 1] = 1.0
            rows[2][1] = -0.5
            rows[0][w] = 0.25
        else:
            rows = [[sample(i, 1 + r * 5) for i in range(n)] for r in range(3)]
        blob = b"".join(struct.pack("<" + "f" * n, *row) for row in rows)
        cases.append({
            "kind": 2, "tag": tag, "w": w, "h": h, "y": y, "flags": flags,
            "channel": 16, "unorm": unorm, "amp": amp, "pattern": pattern,
            "rows": rows, "src": None, "blob": blob,
        })

    def add_heights(w, channel, pattern, tag):
        src = []
        for i in range(w):
            if pattern == "flat":
                src.append((0.2, 0.4, 0.6, 0.8))
            else:
                src.append((sample(i, 2), sample(i, 5), sample(i, 8), sample(i, 1)))
        cases.append({
            "kind": 1, "tag": tag, "w": w, "h": 4, "y": 0, "flags": 0,
            "channel": channel, "unorm": 1, "amp": 1.0, "pattern": pattern,
            "rows": None, "src": src,
            "blob": b"".join(struct.pack("<4f", *texel) for texel in src),
        })

    add_row(4, 4, 1, 0, 1, 1.0, "flat", "canary-flat-unorm")
    add_row(4, 4, 1, 0x100000, 1, 1.0, "flat", "canary-flat-occ")
    flags = (0, 0x10000, 0x20000, 0x30000, 0x80000, 0x100000, 0x180000, 0x110000, 0x280000)
    small_geom = ((4, 0), (4, 1), (4, 3), (1, 0))
    for w in (1, 2, 3):
        for h, y in small_geom:
            for flag in flags:
                for unorm in (1, 0):
                    for amp in (0.0, 0.1, 1.0, -0.5):
                        add_row(w, h, y, flag, unorm, amp, "mixed", f"w{w}")
    for w in (8, 32):
        for h, y in ((4, 0), (4, 3), (1, 0)):
            for flag in flags:
                for unorm in (1, 0):
                    for amp in (0.1, 1.0, -0.5):
                        add_row(w, h, y, flag, unorm, amp, "mixed", f"w{w}")
    add_row(8, 4, 2, 0, 1, 1.0, "spike", "spike")
    add_row(8, 4, 2, 0x100000 | 0x80000, 0, -0.5, "spike", "spike-signed-occ-inv")
    for w in (1, 2, 3, 8, 32):
        add_heights(w, 16, "mixed", f"lum-w{w}")
    add_heights(8, 16, "flat", "lum-flat")
    for channel in (1, 2, 4, 8, 0, 3):
        add_heights(8, channel, "mixed", f"ch{channel}")
    return cases


def case_memory(case):
    writes = []

    def put(addr, data):
        writes.append((addr, data))

    def put_u32(addr, value):
        put(addr, struct.pack("<I", value & 0xFFFFFFFF))

    frame = bytearray(0x140)
    base = BP - 0x100

    def frame_u32(ebp_off, value):
        struct.pack_into("<I", frame, ebp_off + 0x100, value & 0xFFFFFFFF)

    def frame_f32(ebp_off, value):
        struct.pack_into("<f", frame, ebp_off + 0x100, value)

    frame_u32(-0x4C, case["w"])
    frame_u32(-0x48, case["h"])
    frame_u32(-8, case["y"])
    frame_u32(0x14, case["flags"])
    frame_u32(0x18, case["channel"])
    frame_f32(0x1C, case["amp"])
    frame_u32(-0x30, CODEC)
    frame_u32(-0xC, PREV)
    frame_u32(-0x10, CUR)
    frame_u32(-0x18, NXT)
    frame_u32(-0x20, OUT)
    frame_u32(-0x34, SRC)
    frame_u32(-0x28, 0)
    put(base, bytes(frame))
    put(CODEC, struct.pack("<III", 0, 0, 1 if case["unorm"] else 0))
    if case["kind"] == 1:
        put(SRC, case["blob"])
        put(NXT, bytes((case["w"] + 2) * 4))
        out_addr, out_len = NXT, (case["w"] + 2) * 4
    else:
        n = case["w"] + 2
        put(PREV, case["blob"][: n * 4])
        put(CUR, case["blob"][n * 4: n * 8])
        put(NXT, case["blob"][n * 8:])
        put(OUT, bytes(case["w"] * 16))
        out_addr, out_len = OUT, case["w"] * 16
    return writes, out_addr, out_len


def case_gprs(case):
    esi = SRC if case["kind"] == 1 else 0x55555555
    ebx = 0x44444444 if case["kind"] == 1 else 0
    return [0x11111111, 0x22222222, 0x33333333, ebx, SP, BP, esi, 0x66666666]


def compile_native():
    out = ROOT / "build" / "tests" / ("normalmap_differential_cs" if CS else "normalmap_differential")
    out.mkdir(parents=True, exist_ok=True)
    source = (ROOT / "android" / "host" / "sims2_normalmap.c").read_text(encoding="utf-8")
    (out / "host.h").write_text(HOST, encoding="utf-8")
    (out / "sims2_normalmap.c").write_text(source, encoding="utf-8")
    (out / "edition_va.h").write_text((ROOT / "android" / "host" / "edition_va.h").read_text(encoding="utf-8"), encoding="utf-8")
    (out / "probe.c").write_text(PROBE.replace("s2_normal_map_heights()", "normal_map_heights(1)").replace("s2_normal_map_row()", "normal_map_row(1)") if CS else PROBE, encoding="utf-8")
    vswhere = Path(r"C:\Program Files (x86)\Microsoft Visual Studio\Installer\vswhere.exe")
    installation = Path(subprocess.check_output(
        [str(vswhere), "-latest", "-products", "*", "-property", "installationPath"], text=True).strip())
    msvc = sorted((installation / "VC/Tools/MSVC").iterdir())[-1]
    sdk = Path(r"C:\Program Files (x86)\Windows Kits\10")
    version = sorted((sdk / "Lib").iterdir())[-1].name
    compiler = msvc / "bin/Hostx64/x64/cl.exe"
    env = os.environ.copy()
    env["PATH"] = str(compiler.parent) + os.pathsep + env["PATH"]
    env["INCLUDE"] = ";".join(map(str, [
        msvc / "include", sdk / f"Include/{version}/ucrt",
        sdk / f"Include/{version}/shared", sdk / f"Include/{version}/um"]))
    env["LIB"] = ";".join(map(str, [
        msvc / "lib/x64", sdk / f"Lib/{version}/ucrt/x64", sdk / f"Lib/{version}/um/x64"]))
    compiled = subprocess.run(
        [str(CLANG), "/nologo", "/W4", "/WX", "/std:c11", "/D_CRT_SECURE_NO_WARNINGS", "/c", "/Foprobe.obj", "probe.c"],
        cwd=out, env=env, text=True, capture_output=True)
    if compiled.returncode != 0:
        raise SystemExit(compiled.stdout + compiled.stderr)
    linked = subprocess.run(
        [str(compiler), "/nologo", "probe.obj", "/Fe:probe.exe"],
        cwd=out, env=env, text=True, capture_output=True)
    if linked.returncode != 0:
        raise SystemExit(linked.stdout + linked.stderr)
    return out / "probe.exe"


def write_fixture(path, cases, constants):
    blob = bytearray()
    blob += struct.pack("<II", 0x4E4D4446, len(constants))
    for addr, value in constants:
        blob += struct.pack("<II", addr, value)
    blob += struct.pack("<I", len(cases))
    xmm = initial_xmm()
    for case in cases:
        writes, out_addr, out_len = case_memory(case)
        gprs = case_gprs(case)
        blob += struct.pack("<II", case["kind"], 2)
        blob += struct.pack("<dd", LIVE0, LIVE1)
        blob += struct.pack("<8I", *gprs)
        blob += xmm
        blob += struct.pack("<I", len(writes))
        for addr, data in writes:
            blob += struct.pack("<II", addr, len(data))
            blob += data
        blob += struct.pack("<II", out_addr, out_len)
        case["out_addr"] = out_addr
        case["out_len"] = out_len
    path.write_bytes(blob)


def run_native(probe, fixture, result_path):
    ran = subprocess.run([str(probe), str(fixture), str(result_path)], text=True, capture_output=True, timeout=120)
    if ran.returncode != 0:
        raise SystemExit(f"native probe exit {ran.returncode}\n{ran.stdout}\n{ran.stderr}")
    data = result_path.read_bytes()
    return data


def parse_native(data, cases):
    off = 0
    parsed = []
    for case in cases:
        ret, = struct.unpack_from("<i", data, off); off += 4
        gpr = struct.unpack_from("<8I", data, off); off += 32
        flags = struct.unpack_from("<4I", data, off); off += 16
        edges, = struct.unpack_from("<I", data, off); off += 4
        slots = struct.unpack_from("<4Q", data, off); off += 32
        live = struct.unpack_from("<2Q", data, off); off += 16
        xmm = data[off:off + 128]; off += 128
        out_len, = struct.unpack_from("<I", data, off); off += 4
        raw = data[off:off + out_len]; off += out_len
        if out_len != case["out_len"]:
            raise SystemExit("native dump length mismatch")
        parsed.append({"ret": ret, "gpr": gpr, "flags": flags, "edges": edges,
                       "slots": slots, "live": live, "xmm": xmm, "out": raw})
    if off != len(data):
        raise SystemExit("native result trailing bytes")
    return parsed


class Original:
    def __init__(self, image):
        size = (len(image) + 0xFFF) & ~0xFFF
        self.uc = Uc(UC_ARCH_X86, UC_MODE_32)
        self.uc.mem_map(BASE, size)
        self.uc.mem_write(BASE, image)
        self.uc.mem_write(NORMALIZE_SLOT, struct.pack("<I", NORMALIZE_SSE2))
        self.uc.mem_map(0x20000000, 0x800000)
        self.uc.mem_map(STUB, 0x1000)
        self.uc.mem_write(FCW_ADDR, struct.pack("<I", 0x027F))
        self.uc.mem_write(MXCSR_ADDR, struct.pack("<I", 0x1F80))
        self.faults = []

        def unmapped(uc, access, address, size, value, user):
            self.faults.append((access, address, size, uc.reg_read(X.UC_X86_REG_EIP)))
            return False

        self.uc.hook_add(0x10 | 0x20 | 0x40, unmapped)  # unmapped read/write/fetch

    def fpu_regs(self):
        regs = []
        for name in ("FP0", "FP1", "FP2", "FP3", "FP4", "FP5", "FP6", "FP7"):
            man, exp = self.uc.reg_read(getattr(X, "UC_X86_REG_" + name))
            regs.append(ext_to_f64(man, exp))
        top = (self.uc.reg_read(X.UC_X86_REG_FPSW) >> 11) & 7
        return top, regs

    def prepare_fpu(self):
        code = bytearray.fromhex("dbe3")
        code += bytes.fromhex("d92d") + struct.pack("<I", FCW_ADDR)
        code += bytes.fromhex("0fae15") + struct.pack("<I", MXCSR_ADDR)
        code += bytes.fromhex("dd05") + struct.pack("<I", Q1)
        code += bytes.fromhex("dd05") + struct.pack("<I", Q0)
        self.uc.mem_write(Q0, struct.pack("<d", LIVE0))
        self.uc.mem_write(Q1, struct.pack("<d", LIVE1))
        self.uc.mem_write(STUB, bytes(code))
        self.uc.emu_start(STUB, STUB + len(code))

    def run(self, case):
        self.faults.clear()
        writes, out_addr, out_len = case_memory(case)
        for addr, data in writes:
            self.uc.mem_write(addr, data)
        self.prepare_fpu()
        gprs = case_gprs(case)
        names = (X.UC_X86_REG_EAX, X.UC_X86_REG_ECX, X.UC_X86_REG_EDX, X.UC_X86_REG_EBX,
                 X.UC_X86_REG_ESP, X.UC_X86_REG_EBP, X.UC_X86_REG_ESI, X.UC_X86_REG_EDI)
        for reg, value in zip(names, gprs):
            self.uc.reg_write(reg, value)
        self.uc.reg_write(X.UC_X86_REG_EFLAGS, 0x202)
        xmm = initial_xmm()
        for i in range(8):
            self.uc.reg_write(getattr(X, f"UC_X86_REG_XMM{i}"), int.from_bytes(xmm[i * 16:(i + 1) * 16], "little"))
        entry, stop = (HEIGHT_ENTRY, HEIGHT_STOP) if case["kind"] == 1 else (ROW_ENTRY, ROW_STOP)
        error = None
        try:
            self.uc.emu_start(entry, stop, count=2_000_000)
        except UcError as exc:
            error = str(exc)
        eip = self.uc.reg_read(X.UC_X86_REG_EIP)
        gpr = [self.uc.reg_read(reg) & 0xFFFFFFFF for reg in names]
        top, fpregs = self.fpu_regs()
        live = (fpregs[top], fpregs[(top + 1) & 7])
        slots = tuple(fpregs[(top - 1 - i) & 7] for i in range(4))
        xmm_out = b"".join(self.uc.reg_read(getattr(X, f"UC_X86_REG_XMM{i}")).to_bytes(16, "little") for i in range(8))
        return {
            "eip": eip, "error": error, "faults": list(self.faults), "gpr": gpr,
            "top": top, "live": live, "slots": slots, "xmm": xmm_out,
            "out": bytes(self.uc.mem_read(out_addr, out_len)),
            "eflags": self.uc.reg_read(X.UC_X86_REG_EFLAGS),
        }


def slot_count(case, native):
    if case["kind"] == 1:
        return 2
    return 4 if case["flags"] & 0x100000 else 3


def channel_component(case):
    # Original selector: 1 red, 2 blue, 4 green, 8 alpha. Harness check only.
    return {1: 0, 2: 2, 4: 1, 8: 3}.get(case["channel"])


def compare(cases, native, original):
    required = []
    notes = []
    harness = []
    for index, case in enumerate(cases):
        nat, orig = native[index], original[index]
        label = f"{case['tag']} {case['pattern']} {case['w']}x{case['h']} y{case['y']} fl{case['flags']:X} unorm{case['unorm']} amp{case['amp']} ch{case['channel']}"
        if orig["error"] or orig["eip"] != (HEIGHT_STOP if case["kind"] == 1 else ROW_STOP):
            required.append({"label": label, "class": "stop", "case": case, "native": nat, "original": orig})
            continue
        expect_ret = 1 if case["kind"] == 2 or case["channel"] == 16 else 0
        if nat["ret"] != expect_ret:
            required.append({"label": label, "class": "ret", "case": case, "native": nat, "original": orig,
                             "detail": f"native ret {nat['ret']} expected {expect_ret}"})
            continue
        if case["kind"] == 1 and case["channel"] != 16:
            comp = channel_component(case)
            if comp is not None:
                words = struct.unpack("<" + "I" * (case["out_len"] // 4), orig["out"])
                reds = [f32bits(texel[comp]) for texel in case["src"]]
                got = list(words[1:1 + case["w"]])
                if got != reds or words[0] != reds[-1] or words[case["w"] + 1] != reds[0]:
                    harness.append(label)
            continue
        if CS:
            # At the two checkpoints x86 has just compared equal loop bounds.
            # The pixel hook reinstates CMP ebx,ebx in local flags. At the
            # height exit the lifted continuation immediately compares width.
            assert (orig["eflags"] & 0x8D5) == 0x44, label
            if case["kind"] == 2:
                assert nat["gpr"][3] == case["w"], label
            else:
                assert nat["flags"] == (2, 8, 8, 0), label
        if nat["out"] != orig["out"]:
            required.append({"label": label, "class": "output", "case": case, "native": nat, "original": orig})
        visible = [4, 5] if case["kind"] == 2 else [3, 4, 5]  # ebx, esp, ebp for heights; esp, ebp for rows
        # ebx is continuation-visible only for the height span (cmp at the stop).
        names = ("eax", "ecx", "edx", "ebx", "esp", "ebp", "esi", "edi")
        for reg in range(8):
            if nat["gpr"][reg] != orig["gpr"][reg]:
                item = {"label": label, "class": "gpr", "reg": names[reg], "native": nat["gpr"][reg], "original": orig["gpr"][reg]}
                if reg in visible:
                    item["case"] = case
                    item["native_full"] = nat
                    item["original_full"] = orig
                    required.append(item)
                else:
                    notes.append(item)
        if nat["live"] != orig["live"]:
            required.append({"label": label, "class": "fpu-live", "case": case, "native": nat, "original": orig})
        nslots = slot_count(case, nat)
        if nat["slots"][:nslots] != orig["slots"][:nslots]:
            required.append({"label": label, "class": "fpu-slot", "case": case, "native": nat, "original": orig, "nslots": nslots})
        if case["kind"] == 2 and nat["xmm"] != orig["xmm"]:
            required.append({"label": label, "class": "xmm", "case": case, "native": nat, "original": orig})
        if case["kind"] == 1 and nat["xmm"] != orig["xmm"]:
            notes.append({"label": label, "class": "xmm-heights"})
        if case["tag"] == "canary-flat-unorm":
            expect = struct.pack("<4I", 0x3F000000, 0x3F000000, 0x3F800000, 0x3F800000) * 4
            if orig["out"] != expect or nat["out"] != expect:
                harness.append("flat unorm is not 0.5,0.5,1,1 on both sides")
    return required, notes, harness


def hex_words(raw, limit=16):
    words = struct.unpack("<" + "I" * (len(raw) // 4), raw[: (len(raw) // 4) * 4])
    shown = " ".join(f"{word:08X}" for word in words[:limit])
    if len(words) > limit:
        shown += f" ... ({len(words)} dwords)"
    return shown


def first_diff(a, b):
    for index, (left, right) in enumerate(zip(a, b)):
        if left != right:
            return index, left, right
    if len(a) != len(b):
        return min(len(a), len(b)), None, None
    return None, None, None


def write_report(required, notes, harness, cases):
    path = ROOT / "build" / "qa-20261130" / "normalmap-diff-report.md"
    state_path = ROOT / "build" / "qa-20261130" / "normalmap-diff-state.json"
    classes = {}
    for item in required:
        classes.setdefault(item["class"], []).append(item)
    lines = [
        "# Normal-map original vs native differential",
        "",
        "Oracle: Unicorn on original Sims2EP9.exe (image base 0xA0000000), x87 control word 0x027F.",
        "Native: production `s2_normal_map_heights` / `s2_normal_map_row`.",
        f"Cases: {len(cases)}. Required mismatches: {len(required)}. Dead-register notes: {len(notes)}. Harness: {len(harness)}.",
        "",
        "## Classes",
        "",
    ]
    for name, items in classes.items():
        lines.append(f"- {name}: {len(items)}. First: {items[0]['label']}")
    lines.append("")
    saved = []
    for item in required[:8]:
        if "case" not in item:
            continue
        case, nat, orig = item["case"], item.get("native_full", item.get("native")), item.get("original_full", item.get("original"))
        if not isinstance(nat, dict):
            continue
        diff_at, left, right = first_diff(nat["out"], orig["out"])
        lines.append(f"## {item['label']} ({item['class']})")
        lines.append("")
        if diff_at is not None and nat["out"] != orig["out"]:
            lines.append(f"First output dword {diff_at}: original {orig['out'][diff_at * 4:diff_at * 4 + 4].hex()} native {nat['out'][diff_at * 4:diff_at * 4 + 4].hex()}.")
        lines.append(f"Original out: {hex_words(orig['out'])}")
        lines.append(f"Native out: {hex_words(nat['out'])}")
        lines.append("")
        saved.append({
            "label": item["label"], "class": item["class"],
            "input": {k: case[k] for k in ("kind", "w", "h", "y", "flags", "channel", "unorm", "amp", "pattern")},
            "rows": case["rows"], "src": case["src"],
            "original_out": orig["out"].hex(), "native_out": nat["out"].hex(),
            "original_gpr": orig["gpr"], "native_gpr": list(nat["gpr"]),
            "original_slots": [f"{s:016X}" for s in orig["slots"]],
            "native_slots": [f"{s:016X}" for s in nat["slots"]],
            "original_live": [f"{s:016X}" for s in orig["live"]],
            "native_live": [f"{s:016X}" for s in nat["live"]],
            "original_xmm": orig["xmm"].hex(), "native_xmm": nat["xmm"].hex(),
            "stop_error": orig.get("error"), "faults": orig.get("faults"),
            "eip": orig.get("eip"),
        })
    if saved:
        # Cause is filled by the caller when a single mechanism explains the set.
        lines.append("## Cause")
        lines.append("")
        lines.append(required[0].get("cause", "See the first saved state. Cause not reduced to one mechanism yet."))
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")
    state_path.write_text(json.dumps(saved, indent=2), encoding="utf-8")
    return path, state_path


def rsqrt_diag(cpu):
    # One original rsqrtss plus the SSE2 Newton step is inside the row. This only prints Unicorn's rsqrtss.
    code = bytes.fromhex("0f57c0f30f10c1f30f52c0")  # xorps xmm0,xmm0; movss xmm0,xmm1; rsqrtss xmm0,xmm0
    cpu.uc.mem_write(STUB, code)
    cpu.uc.reg_write(X.UC_X86_REG_XMM1, int.from_bytes(struct.pack("<f", 2.0) + bytes(12), "little"))
    cpu.uc.emu_start(STUB, STUB + len(code))
    raw = cpu.uc.reg_read(X.UC_X86_REG_XMM0).to_bytes(16, "little")
    got = struct.unpack("<f", raw[:4])[0]
    exact = 2.0 ** -0.5
    return got, exact


def main():
    image = pefile.PE(str(EXE)).get_memory_mapped_image()
    for addr, expect in CONST_EXPECT.items():
        got = u32(image, addr)
        if got != expect:
            raise SystemExit(f"constant {addr:08X} is {got:08X}, native guard expects {expect:08X}")
    for addr, sig in ENTRY_BYTES.items():
        got = image[addr - BASE:addr - BASE + len(sig)]
        if got != sig:
            raise SystemExit(f"bytes at {addr:08X}: {got.hex()} != {sig.hex()}")
    constants = [(addr, u32(image, addr)) for addr in (*CONST_EXPECT, *WEIGHTS)]
    constants.append((NORMALIZE_SLOT, NORMALIZE_SSE2))
    print("luminance weights", " ".join(f"{addr:08X}={value:08X}" for addr, value in constants[-4:]))
    cases = build_cases()
    print(f"cases {len(cases)}")
    probe = compile_native()
    fixture = ROOT / "build" / "tests" / ("normalmap_differential_cs" if CS else "normalmap_differential") / "cases.bin"
    result_path = fixture.with_name("native.bin")
    write_fixture(fixture, cases, constants)
    native = parse_native(run_native(probe, fixture, result_path), cases)
    cpu = Original(image)
    # Encoder check: fld of the planted live values.
    cpu.prepare_fpu()
    top, regs = cpu.fpu_regs()
    if regs[top] != bits_f64(LIVE0) or regs[(top + 1) & 7] != bits_f64(LIVE1):
        raise SystemExit(f"x87 decode failed top {top} {[hex(r) for r in regs]}")
    approx, exact = rsqrt_diag(cpu)
    print(f"unicorn rsqrtss(2) {approx!r} exact {exact!r}")
    original = []
    for index, case in enumerate(cases):
        original.append(cpu.run(case))
        if index == 0 or (index + 1) % 400 == 0 or index + 1 == len(cases):
            print(f"original {index + 1}/{len(cases)}", flush=True)
    required, notes, harness = compare(cases, native, original)
    print(f"required {len(required)} notes {len(notes)} harness {len(harness)}")
    if harness:
        print("HARNESS", harness[:8])
    if CS and (required or notes or harness):
        raise AssertionError((required[:2], notes[:2], harness[:2]))
    if required:
        # Attach a cause only when every output miss is the masked x87 0/0 on an empty sample set.
        cause = summarize(required)
        if cause:
            required[0]["cause"] = cause
        report, state = write_report(required, notes, harness, cases)
        print(f"report {report}")
        print(f"state {state}")
        print(required[0]["class"], required[0]["label"])
        if "detail" in required[0]:
            print(required[0]["detail"])
        raise SystemExit(1)
    if notes:
        print(f"note {notes[0]['class']} {notes[0].get('reg', '')} {notes[0]['label']}")
    print("match")
    print(f"heights {sum(c['kind']==1 for c in cases)} rows {sum(c['kind']==2 for c in cases)}")


def summarize(required):
    output = [item for item in required if item["class"] == "output"]
    if not output or len(output) != len([item for item in required if item["class"] in ("output", "fpu-slot", "xmm", "fpu-live", "gpr")]):
        if output and all(empty_divisor(item) for item in output):
            return ("Every output mismatch is a width-1 mirror-U or height-1 mirror-V texel. "
                    "The original fdivp divides by a zero sample count (masked 0/0 -> NaN). "
                    "nm_average keeps the dividend, which is 0. Other flag and width combinations matched.")
        return ""
    if output and all(empty_divisor(item) for item in output):
        return ("Output mismatches are only the empty sample-count division. "
                "Original fdivp of count 0 is a masked 0/0 (NaN). Native nm_average returns the dividend 0, matching the lifter rule in the comment, not the x87 result.")
    return ""


def empty_divisor(item):
    case = item["case"]
    if case["kind"] != 2:
        return False
    w, h, y, flags = case["w"], case["h"], case["y"], case["flags"]
    mirror_u = flags & 0x10000
    mirror_v = flags & 0x20000
    return (w == 1 and mirror_u) or (h == 1 and y == 0 and mirror_v)


if __name__ == "__main__":
    main()
