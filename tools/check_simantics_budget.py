"""Run the lifted normal-mode node budget path with TS2 Extender off and on."""
import tempfile
from pathlib import Path

import build_android as build
import pgo_profile
from audio_probe import compile_probe
from build_android import ROOT
from ts2_extender_patches import apply

ENTRY = "sub_A05762D0"   # runs every node of every behaviour


def check_profile():
    """The patched interpreter still matches its record of the training run."""
    profile = ROOT / "build/pgo/legacy.profdata"
    if not profile.is_file():
        print("SKIP the profile of the node interpreter: build/pgo/legacy.profdata is not here")
        return
    kept = build.OUT
    with tempfile.TemporaryDirectory() as folder:
        build.OUT = Path(folder)   # not the staged sources of a real build
        try:
            source, flags = build.override_source(ROOT / "generated/sims2-x86/sims2_A0570000.c", local_xmm=True)
            found = pgo_profile.counted(build.CLANG, source, build.production_flags("arm64", profile) + flags, ROOT)
        finally:
            build.OUT = kept
    if ENTRY not in found:
        raise SystemExit("FAIL the patch changes the control flow of " + ENTRY + ": Clang drops its profile")
    print("PASS the node interpreter keeps its profile")


def check(apply_patch=apply):
    source = ROOT / "generated/sims2-x86/sims2_A0570000.c"
    text = apply_patch(source.read_bytes(), source.name).decode()
    inc = next(line for line in text.splitlines() if "/* 0xA05764E6:" in line)
    path = text.split("L_A0576519:", 1)[1].split("/* 0xA057653E:", 1)[0]
    compile_probe("simantics-budget", r"""
#include <stdint.h>
#include <stdio.h>
#define CMP_B(a,b) ((a)<(b))
#define CMP_LE(a,b) ((int32_t)(a)<=(int32_t)(b))
#define CMP_GE(a,b) ((int32_t)(a)>=(int32_t)(b))
#define FK_CMP 1
#define S2_EXTENDER_SIMANTICS (1u<<10)
#define MEM32(a) cells[(uint32_t)(a)==0xA1016914u ? 0u : (uint32_t)(a)/4u]
static uint32_t cells[5];
static int step(uint32_t s2_extender_flags) {
    uint32_t eax, ebx=0, _flag_a, _flag_b, _cf, _flag_k;
    /* The game increments before checking flag 0x33. Exercise its bit-clear path. */
""" + inc + path.replace("L_A0576525:", "") + r"""
    (void)_cf; (void)_flag_k;
    return 0;
L_A0576DC5:
    return 1;
}
int main(void) {
    cells[0]=300000; cells[3]=37; cells[4]=23;
    if (step(0) || cells[0]!=100000 || cells[3]!=23) return 1;
    cells[3]=99999;
    if (!step(0)) return 2;
    cells[0]=500000; cells[3]=499998;
    if (step(S2_EXTENDER_SIMANTICS) || cells[3]!=499999 ||
        !step(S2_EXTENDER_SIMANTICS) || cells[3]!=500000 || cells[0]!=500000) {
        printf("FAIL extended budget, limit=%u count=%u saved=%u\n",cells[0],cells[3],cells[4]);
        return 3;
    }
    puts("PASS stock restore and both SimAntics limits");
    return 0;
}
""", {})


if __name__ == "__main__":
    check()
    check_profile()
