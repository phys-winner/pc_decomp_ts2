"""Host-only, bit-exact BC1 differential and paired timing benchmark.

Does not modify or invoke check_bc1_native.py. The frozen fixture is the
complete pre-optimization source. Compile its encoder and the current encoder
in separate translation units, with identical options and no FP contraction.
Only the guest wrapper is omitted; guest luminance reads use the actual EXE
constants. No device, APK, guest last-block cache, or Python call overhead.
"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import zig_build

import pefile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build/test/bc1-speed"

RUNNER = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <math.h>
int ref_encode(uint8_t *, const float (*)[4], int, int);
int new_encode(uint8_t *, const float (*)[4], int, int);
int32_t ref_chop(double), new_chop(double);
typedef struct { float px[16][4]; int key, dither; } block_t;
static uint32_t state = 0xA0084173u;
static uint32_t rnd(void) {
    state ^= state << 13; state ^= state >> 17; state ^= state << 5;
    return state;
}
static float unit(void) { return (float)(rnd() & 0xFFFFFFu) / 16777215.0f; }
static void generate(block_t *b, size_t n) {
    for (size_t j = 0; j < n; ++j) {
        unsigned kind = (unsigned)(j % 10);
        float a[3], z[3];
        for (int k = 0; k < 3; ++k) { a[k] = unit(); z[k] = unit(); }
        b[j].key = (int)((j / 10) & 1);
        b[j].dither = (int)((j / 20) & 1);
        for (int i = 0; i < 16; ++i) {
            for (int k = 0; k < 3; ++k) {
                float v = unit();
                if (kind == 1) v = a[k];                          /* solid */
                if (kind == 2) v = (rnd() & 1) ? a[k] : z[k];
                if (kind == 3) v = a[k] + (z[k]-a[k])*(float)i/15; /* gradient */
                if (kind == 4) v = a[k] + (v-.5f)*.00001f;
                if (kind == 5) v = v*2.2f-.6f;                    /* filters */
                if (kind == 6) v = (float)(rnd() % 256)/255;       /* RGBA8 */
                if (kind == 7) v = (float)(rnd() % (k == 1 ? 64 : 32))/(k == 1 ? 63 : 31);
                if (kind == 8) v = (rnd() & 1) ? 0.0f : 1.0f;
                if (kind == 9) v = a[k] + (v-.5f)*.008f;
                b[j].px[i][k] = v;
            }
            unsigned alpha = (unsigned)((j / 40) % 5);
            b[j].px[i][3] = alpha == 0 ? 1.0f : alpha == 1 ? 0.0f :
                alpha == 2 ? unit() : alpha == 3 ? (float)(rnd()%256)/255 :
                (i % 3 == 0 ? .49999997f : i % 3 == 1 ? .5f : .50000006f);
        }
        if (kind == 2) { /* exactly two complete RGB colors */
            for (int i = 0; i < 16; ++i)
                memcpy(b[j].px[i], (rnd() & 1) ? a : z, sizeof a);
        }
        if (j % 257 == 256) { /* arbitrary finite float bits, including subnormals */
            for (int i = 0; i < 16; ++i)
                for (int k = 0; k < 3; ++k) {
                    uint32_t bits = rnd();
                    if ((bits & 0x7F800000u) == 0x7F800000u) bits ^= 0x00800000u;
                    memcpy(&b[j].px[i][k], &bits, 4);
                }
        }
        if (j < 4) { /* exact black/white, opaque and punch-through */
            for (int i = 0; i < 16; ++i) {
                for (int k = 0; k < 3; ++k) b[j].px[i][k] = (float)(j & 1);
                b[j].px[i][3] = j < 2 ? 1.0f : (i & 1 ? .5f : 0.0f);
            }
            b[j].key = j >= 2;
        }
    }
}
static volatile uint64_t sink;
typedef int (*encoder_t)(uint8_t *, const float (*)[4], int, int);
static double timing(encoder_t f, const block_t *b, size_t n) {
    clock_t start = clock();
    uint64_t sum = 0;
    for (size_t j = 0; j < n; ++j) {
        uint8_t out[8] = {0};
        int rc = f(out, b[j].px, b[j].key, b[j].dither);
        sum += out[0] + out[7] + (unsigned)rc;
    }
    sink = sum;
    return (double)(clock()-start)/CLOCKS_PER_SEC;
}
static int cmp_double(const void *a, const void *b) {
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}
int main(int argc, char **argv) {
    size_t n = argc > 1 ? (size_t)strtoull(argv[1], NULL, 10) : 250000;
    if (n < 200000) return 2;
    block_t *b = (block_t *)malloc(n * sizeof *b);
    if (!b) return 2;
    generate(b, n);
    size_t fallback = 0;
    for (size_t j = 0; j < n; ++j) {
        uint8_t a[8] = {0}, z[8] = {0};
        int ra = ref_encode(a, b[j].px, b[j].key, b[j].dither);
        int rz = new_encode(z, b[j].px, b[j].key, b[j].dither);
        /* Compare even partial output on a fallback; the caller ignores it. */
        if (ra != rz || memcmp(a,z,8)) {
            fprintf(stderr,"FAIL block %zu kind %zu key %d dither %d rc %d/%d\n",
                j,j%10,b[j].key,b[j].dither,ra,rz); free(b); return 1;
        }
        fallback += ra != 0;
    }
    double edges[] = { NAN, INFINITY, -INFINITY, 0.0, -0.0, .5, -.5,
        -2147483649.0, -2147483648.9, -2147483648.0, -2147483647.9,
        2147483647.0, 2147483647.9, 2147483648.0 };
    for (size_t i = 0; i < sizeof edges/sizeof *edges; ++i)
        if (ref_chop(edges[i]) != new_chop(edges[i])) return 1;
    for (size_t i = 0; i < 1000000; ++i) {
        uint64_t bits = ((uint64_t)rnd() << 32) | rnd();
        double v; memcpy(&v,&bits,8);
        if (ref_chop(v) != new_chop(v)) { fprintf(stderr,"FAIL chop\n"); return 1; }
    }
    printf("PASS %zu blocks byte-identical; %zu matching fallbacks; all key/dither modes; 1000014 chop cases\n", n, fallback);
    double rt[7], nt[7];
    timing(ref_encode,b,n); timing(new_encode,b,n);
    for (int i = 0; i < 7; ++i) {
        if (i & 1) { nt[i]=timing(new_encode,b,n); rt[i]=timing(ref_encode,b,n); }
        else { rt[i]=timing(ref_encode,b,n); nt[i]=timing(new_encode,b,n); }
        printf("pair %d ref %.6f s new %.6f s ratio new/ref %.6f\n",i+1,rt[i],nt[i],nt[i]/rt[i]);
    }
    qsort(rt,7,sizeof *rt,cmp_double); qsort(nt,7,sizeof *nt,cmp_double);
    printf("MEDIAN ref %.6f s new %.6f s new/ref %.6f speedup %.3fx reduction %.2f%%\n",
        rt[3],nt[3],nt[3]/rt[3],rt[3]/nt[3],100*(1-nt[3]/rt[3]));
    free(b);
    return 0;
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blocks", type=int, default=250000)
    args = parser.parse_args()
    assert args.blocks >= 200000
    OUT.mkdir(parents=True, exist_ok=True)
    pe = pefile.PE(str(ROOT / "generated/input/Sims2EP9.exe"), fast_load=True)
    image = pe.get_memory_mapped_image()
    base = pe.OPTIONAL_HEADER.ImageBase
    constants = image[0xA10583C0-base:0xA10583C0-base+32]
    (OUT / "host.h").write_text(
        "#include <stdint.h>\n#include <string.h>\n"
        "static const unsigned char lum_data[32] = {" +
        ",".join(str(x) for x in constants) + "};\n"
        "#define ADDR(a) (lum_data + ((a) - 0xA10583C0u))\n", encoding="utf-8")
    for name, path in (("ref", ROOT / "tools/fixtures/bc1_ref.c"),
                       ("new", ROOT / "android/host/sims2_bc1.c")):
        source = path.read_text(encoding="utf-8").split("static uint64_t bc1_native", 1)[0]
        source += f"\nint {name}_encode(uint8_t *o, const float p[16][4], int k, int d) {{ return encode_bc1(o,p,k,d); }}\n"
        source += f"int32_t {name}_chop(double v) {{ return chop_i32(v); }}\n"
        (OUT / f"{name}.c").write_text(source, encoding="utf-8")
    (OUT / "runner.c").write_text(RUNNER, encoding="utf-8")
    compiler = shutil.which("clang") or shutil.which("gcc")
    if compiler:
        command = [compiler]
    else:
        zig = shutil.which("zig")
        assert zig, "Need host clang/gcc or zig cc (NDK target clang is not a host compiler)"
        command = [zig, "cc"]
    exe = OUT / ("check.exe" if os.name == "nt" else "check")
    command += ["-O2", "-std=c11", "-ffp-contract=off", "-fno-fast-math",
                "-I", str(ROOT / "android/host"), "ref.c", "new.c", "runner.c", "-o", str(exe)]
    if os.name != "nt":
        command += ["-lm"]
    print("Compiler:", command[0], "flags: -O2 -ffp-contract=off -fno-fast-math", flush=True)
    zig_build.run(command, cwd=OUT, check=True)
    subprocess.run([str(exe), str(args.blocks)], cwd=ROOT, check=True)


if __name__ == "__main__":
    main()
