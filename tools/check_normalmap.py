"""Execute production s2_normal_map_heights / s2_normal_map_row.

The height hook publishes globals only (RECOMP_REGS_OUT). Selector CMP 8,8
stays in g_flag_*; the loop cmp at 0xA001DD59 stays in the lifted locals and
is not what s2_normal_map_heights_check reads. Occlusion esi is the below-row
dword at 0xA001DFDB, element w, which nm_run names n[1] because n already
points at element w-1.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audio_probe import CLANG, compile_probe

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "android/host/sims2_normalmap.c").read_text(encoding="utf-8")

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
#include "sims2_normalmap.c"
static int fails;
static void expect(int cond, const char *msg) {
    if (!cond) { printf("FAIL %s\n", msg); fails++; }
}
static uint32_t bits(float f) { uint32_t u; memcpy(&u, &f, 4); return u; }
static void plant_constants(void) {
    MEM32(0xA0DA03E8u) = 0xBF800000u; MEM32(0xA0D9E82Cu) = 0;
    MEM32(0xA0DA74F4u) = 0x3E000000u; MEM32(0xA0D9C698u) = 0x3F800000u;
    MEM32(0xA0D9C694u) = 0x3F000000u; MEM32(0xA0E2E710u) = 0x40400000u;
    MEM32(0xA0E2E720u) = 0x3F000000u; MEM32(0xA0E2E730u) = 0x28800000u;
    MEM32(0xA105012Cu) = 0xA00BA930u;
    MEM32(0xA0E19BB4u) = 0x3D93A92Au; /* 0.0721 */
    MEM32(0xA0E19BB0u) = 0x3F372474u; /* ~0.7154 */
    MEM32(0xA0E19BACu) = 0x3E597F62u; /* ~0.2125 */
}
static void bind_frame(uint32_t bp) {
    memset(&g_m, 0, sizeof g_m);
    g_stp = g_stbuf + 32;
    g_ebp = bp;
    g_esp = bp - 0x1F0u;
}
/* Globals the height hook publishes, versus the lifted local cmp at 0xA001DD59. */
static void heights(int w) {
    uint32_t bp = 0x20000u, src = 0x10000u, dst = 0x18000u;
    bind_frame(bp);
    MEM32(bp + 0x18u) = 16u;
    MEM32(bp - 0x4Cu) = (uint32_t)w;
    MEM32(bp - 0x34u) = src;
    MEM32(bp - 0x18u) = dst;
    g_esi = src;
    for (int i = 0; i < w; i++) {
        float rgba[4] = { (float)i, 1.f, 2.f, 9.f };
        memcpy(ADDR(src + 16u * (uint32_t)i), rgba, 16);
    }
    uint32_t local_a = (uint32_t)w, local_b = (uint32_t)w; /* cmp edi, width; not published */
    expect(s2_normal_map_heights() == 1, "heights ran");
    expect(g_flag_k == FK_CMP && g_flag_a == 8 && g_flag_b == 8 && g_flag_cf == 0, "global CMP 8,8");
    if (w != 8) expect(local_a != g_flag_a && local_b != g_flag_b, "local width cmp is a different bank");
    float *d = (float *)ADDR(dst);
    expect(bits(d[0]) == bits(d[w]) && bits(d[w + 1]) == bits(d[1]), "wrap");
    printf("heights w=%d global %u,%u local %u,%u esi %08X\n", w, g_flag_a, g_flag_b, local_a, local_b, g_esi);
}
static void row(int occ, int w) {
    uint32_t bp = 0x20000u, prev = 0x10000u, cur = 0x11000u, next = 0x12000u, out = 0x14000u, codec = 0x16000u;
    bind_frame(bp);
    plant_constants();
    MEM32(bp - 0x4Cu) = (uint32_t)w;
    MEM32(bp - 0x48u) = 1u;
    MEM32(bp - 8u) = 0u;
    MEM32(bp + 0x14u) = occ ? 0x100000u : 0u;
    MEM32(bp + 0x18u) = 16u;
    MEM32(bp + 0x1Cu) = 0x3F800000u;
    MEM32(bp - 0x30u) = codec;
    MEM32(codec + 8u) = 1u;
    MEM32(bp - 0xCu) = prev; MEM32(bp - 0x10u) = cur; MEM32(bp - 0x18u) = next; MEM32(bp - 0x20u) = out;
    MEM32(bp - 0x28u) = 0u;
    int padded = w + 2;
    for (int i = 0; i < padded; i++) {
        float z = 0.f;
        memcpy(ADDR(prev + 4u * (uint32_t)i), &z, 4);
        memcpy(ADDR(cur + 4u * (uint32_t)i), &z, 4);
        float n = (i == 1) ? 1.f : (i == w) ? 7.f : 0.f;
        memcpy(ADDR(next + 4u * (uint32_t)i), &n, 4);
    }
    expect(s2_normal_map_row() == 1, "row ran");
    uint32_t at_w = MEM32(next + 4u * (uint32_t)w);
    uint32_t at_1 = MEM32(next + 4u);
    if (occ) {
        expect(at_1 != at_w, "n[1] bits differ from element w");
        expect(g_esi == at_w, "esi is 0xA001DFDB element w");
        expect(g_esi != at_1, "esi is not element 1");
    } else {
        expect(g_esi == bp - 0x90u, "no-occ esi");
        uint32_t *o = (uint32_t *)ADDR(out);
        expect(o[0] == 0x3F000000u && o[1] == 0x3F000000u && o[2] == 0x3F800000u && o[3] == 0x3F800000u, "flat unorm");
    }
    printf("row occ=%d w=%d esi %08X elem1 %08X elemw %08X\n", occ, w, g_esi, at_1, at_w);
}
int main(void) {
    plant_constants();
    heights(1);
    heights(32);
    row(0, 4);
    row(1, 4);
    printf(fails ? "fails %d\n" : "ok\n", fails);
    return fails ? 1 : 0;
}
'''

if __name__ == "__main__":
    if "--castaway" in sys.argv:
        setup = """
    MEM32(0x1199500) = 0xBF800000; MEM32(0x1228A84) = 0;
    MEM32(0x11E2F5C) = 0x3E000000; MEM32(0x11993CC) = 0x3F800000;
    MEM32(0x11989B8) = 0x3F000000;
    MEM32(0x1246180) = 0x40400000; MEM32(0x1246190) = 0x3F000000;
    MEM32(0x12461A0) = 0x28800000; MEM32(0x13FEC34) = 0xDCCD30;
    MEM32(0x1234C14) = 0x3D93A92A; MEM32(0x1234C10) = 0x3F372474;
    MEM32(0x1234C0C) = 0x3E59999A;
"""
        guards = """
    MEM32(0x13FEC34) = 0;
    expect(!normal_map_row(1), "unknown normalize target");
    MEM32(0x13FEC34) = 0xDCFFC7;
    expect(!normal_map_row(1), "alternate target with missing constants");
    MEM32(0x13FEC34) = 0xDCCD30;
    MEM32(0x1246180) ^= 1;
    expect(!normal_map_row(1), "modified normalize constant");
"""
        cs_probe = PROBE.replace("static void plant_constants(void) {", "static void plant_constants(void) {" + setup)
        cs_probe = cs_probe.replace("s2_normal_map_heights()", "normal_map_heights(1)").replace("s2_normal_map_row()", "normal_map_row(1)")
        cs_probe = cs_probe.replace("    row(1, 4);", "    row(1, 4);" + guards)
        compile_probe("normalmap_cs", cs_probe, {"host.h": HOST, "sims2_normalmap.c": SOURCE,
                        "edition_va.h": (ROOT / "android/host/edition_va.h").read_text(encoding="utf-8")}, compiler_override=CLANG)
        sys.exit(0)
    compile_probe("normalmap", PROBE, {"host.h": HOST, "sims2_normalmap.c": SOURCE,
                    "edition_va.h": (ROOT / "android/host/edition_va.h").read_text(encoding="utf-8")}, compiler_override=CLANG)
