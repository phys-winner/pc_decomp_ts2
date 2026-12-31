"""Verify the three _ftol2 entries and run the shared kernel on the host.

Run python -B tools/check_ftol2_kernel.py after lifting PS, LS and CS.
Uses the same Windows clang-cl fixture as the SND checks.
"""
import hashlib
import re

import pefile

import audio_probe
import build_android
import map_stories_kernels as kernels

ROOT = kernels.ROOT
ORIGIN = "sub_00CFFD48"
# Complete identical x86 functions, from push ebp through leave / ret. Also
# check the lift, with branch targets normalized as in the kernel mapper.
BODY_SHA256 = "5333b186c02836974c6f792303aeb2c00d856316b93ccbbe65f51def6ae661b4"
LIFT_SHA256 = "f0dfa2521a10583cbd5f1169b84949fc7f53ad04eb90aa5c84fc9e3e727101fb"


def check_mapping(edition):
    name = ORIGIN
    if edition == "CS":
        if name not in build_android.NATIVE_OVERRIDES:
            raise SystemExit("CS _ftol2 override missing")
    else:
        section = kernels.section(edition)
        names = re.findall(rf"^#define {ORIGIN} (sub_[0-9A-F]{{8}})$", section, re.M)
        if len(names) != 1 or ORIGIN not in kernels.KERNELS:
            raise SystemExit(f"{edition} _ftol2 mapping missing or ambiguous")
        name = names[0]
        lifted = re.findall(rf"^#define {ORIGIN}_lifted (\w+)", section, re.M)
        if lifted != [name + "_lifted"] or name[4:] not in kernels.overrides(edition):
            raise SystemExit(f"{edition} _ftol2 override and fallback disagree")

    va = int(name[4:], 16)
    with pefile.PE(str(ROOT / "original" / f"Sims{edition}.exe"), fast_load=True) as pe:
        code = pe.get_data(va - pe.OPTIONAL_HEADER.ImageBase, 117)
    if hashlib.sha256(code).hexdigest() != BODY_SHA256:
        raise SystemExit(f"{edition} {name} is not the _ftol2 body")
    directory = ROOT / kernels.GENERATED[edition]
    bodies = [body for path in directory.glob(f"*_{va & ~0x7fff:08X}.c")
              for symbol, body in kernels.bodies(path) if symbol == name]
    if len(bodies) != 1:
        raise SystemExit(f"{edition} expected one lifted definition of {name}")
    asm = kernels.ADDRESS.sub("A", "\n".join(kernels.instructions(bodies[0])))
    if hashlib.sha256(asm.encode()).hexdigest() != LIFT_SHA256:
        raise SystemExit(f"{edition} {name} lifted instructions do not match _ftol2")
    print(f"PASS {edition} {name} _ftol2 mapping")


def probe():
    # Keep the ARM runtime's actual x87 window, pop, FILD shadow and rounding
    # code. The host fixture supplies registers, one return slot and logging.
    runtime = (ROOT / "android/runtime/recomp_types.h").read_text(encoding="utf-8")
    crt = (ROOT / "android/host/crt_native.c").read_text(encoding="utf-8")

    def part(text, start, end="\n}"):
        pos = text.index(start)
        return text[pos:text.index(end, pos) + len(end)] + "\n"

    return r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#define VOID_HIDDEN
#define RECOMP_RETADDR 0x12345678u
#define MEM32(p) ((p) == 128 ? RECOMP_RETADDR : 0u)
static double *g_stp;
static uint32_t g_esp, g_eax, g_edx, g_ecx;
static uint16_t g_fpu_cw;
static void cs_native_active(unsigned *p, const char *name) { (void)name; *p = 1; }
static void sub_00CFFD48_lifted(void) { abort(); }
''' + part(runtime, "#define X87_WINDOW ", "#define g_st_i64 X87_SHADOW(g_st)") + r'''
x87_window_t g_x87;
int g_fp_bias;
unsigned g_fpu_top_bias;
uint16_t g_fpu_tw;
''' + part(runtime, "static __attribute__((noinline, cold)) ptrdiff_t fp_recentre_by") + \
        part(runtime, "#define fp_pop()", "_fp_popped; })") + \
        part(runtime, "static inline double fp_round_cw(") + \
        part(runtime, "static inline int64_t fp_st0_to_i64(") + \
        part(crt, f"void {ORIGIN}(void)\n{{") + r'''
int main(void) {
    static const struct { double v; int64_t expected, shadow; } cases[] = {
        {0, 0, 0}, {-0.0, 0, 0}, {0x1p-1074, 0, 0}, {-0x1p-1074, 0, 0},
        {0.99999999999999989, 0, 0}, {-0.99999999999999989, 0, 0},
        {1.5, 1, 0}, {-1.5, -1, 0}, {2.5, 2, 0}, {-2.5, -2, 0},
        {2147483647.75, INT32_MAX, 0}, {-2147483648.75, INT32_MIN, 0},
        {4294967295.75, 4294967295LL, 0}, {-4294967295.75, -4294967295LL, 0},
        {4294967296.5, 4294967296LL, 0}, {-4294967296.5, -4294967296LL, 0},
        {0x1.fffffffffffffp62, INT64_MAX - 1023, 0},
        {-0x1.fffffffffffffp62, INT64_MIN + 1024, 0},
        {0x1p63, INT64_MIN, 0}, {-0x1p63, INT64_MIN, 0},
        {1e300, INT64_MIN, 0}, {-1e300, INT64_MIN, 0},
        {INFINITY, INT64_MIN, 0}, {-INFINITY, INT64_MIN, 0}, {NAN, INT64_MIN, 0},
        {0x1p63, INT64_MAX, INT64_MAX}, {-0x1p63, INT64_MIN + 1, INT64_MIN + 1},
        {0x1p53, 9007199254740993LL, 9007199254740993LL}
    };
    unsigned n = 0;
    for (unsigned i = 0; i < sizeof cases / sizeof *cases; ++i) {
        for (unsigned rc = 0; rc < 4; ++rc) {
            g_stp = g_stbuf + X87_CENTRE - 2;
            g_fpu_tw = 0x0fff; /* physical slots 6 and 7 occupied */
            g_st[0] = cases[i].v; g_st_i64[0] = cases[i].shadow;
            g_st[1] = 7; g_st_i64[1] = 7;
            g_fpu_cw = (uint16_t)(0x027f | (rc << 10));
            g_esp = 128; g_eax = 1; g_edx = 2;
            sub_00CFFD48();
            uint64_t expected = (uint64_t)cases[i].expected;
            if (g_eax != (uint32_t)expected || g_edx != expected >> 32 ||
                g_stp != g_stbuf + X87_CENTRE - 1 || g_fpu_tw != 0x3fff ||
                g_st[0] != 7 || g_st_i64[0] != 7 || g_esp != 132) {
                fprintf(stderr, "case %u RC %u expected %016llx got %08x:%08x depth %d TW %x ESP %u\n",
                        i, rc, (unsigned long long)expected, g_edx, g_eax,
                        X87_DEPTH(g_st), g_fpu_tw, g_esp);
                return 1;
            }
            ++n;
        }
    }
    printf("PASS _ftol2 %u conversions and pops\n", n);
    return 0;
}
'''


if __name__ == "__main__":
    for edition in ("PS", "LS", "CS"):
        check_mapping(edition)
    audio_probe.compile_probe("ftol2", probe(), {}, compiler_override=audio_probe.CLANG,
                              extra_flags=("/clang:--target=x86_64-pc-windows-msvc", "/O2"))
