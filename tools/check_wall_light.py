"""Compile the production wall-light wrappers against a checked guest-memory fixture."""
from pathlib import Path
import tempfile
from unittest.mock import patch

import build_android as build
from audio_probe import CLANG, compile_probe

ROOT = Path(__file__).resolve().parents[1]
SHIMS = (ROOT / "android/host/sims2_shims.c").read_text(encoding="utf-8")
START = SHIMS.index("/* WALL_LIGHT_BEGIN:")
END = SHIMS.index("/* WALL_LIGHT_END */", START) + len("/* WALL_LIGHT_END */")
SOURCE = SHIMS[START:END]

PROBE = r'''
#include <stdint.h>
#include <string.h>
#include <stdio.h>
#include <stdarg.h>
#include <math.h>
#include <stdlib.h>
static unsigned char memory[0x10000];
typedef struct {
    uint32_t eax, ecx, edx, ebx, esp, ebp, esi, edi, cur, flags;
    double fpu[8]; uint32_t xmm[32];
} void_regs;
static void_regs machine;
#define g_eax machine.eax
#define g_ecx machine.ecx
#define g_edi machine.edi
#define g_esp machine.esp
#define g_ebp machine.ebp
#define g_cur_func machine.cur
#define GPTR(a) (memory + (uint32_t)(a))
#define MEM32(a) (*(uint32_t *)GPTR(a))
static uint32_t denied;
static int void_vm_readable(uint32_t p, uint32_t n) {
    return p >= 0x1000 && p < sizeof memory && n <= sizeof memory - p &&
        (!denied || (p > denied || n <= denied - p));
}
static int void_vm_writable(uint32_t p, uint32_t n) { return void_vm_readable(p, n); }
static void void_regs_save(void_regs *r) { *r = machine; }
static void void_regs_load(const void_regs *r) { machine = *r; }
typedef void (*void_fn)(void);
static void unused_target(void) {}
static void_fn void_dispatch_find(uint32_t va) {
    return va == 0xE001 || va == 0xE002 || va == 0xE003 || va == 0xA0541850u ? unused_target : NULL;
}
static unsigned flags = 0x200, logs, classify_calls, room_calls;
static uint32_t resolved_owner = 0x4000;
static int fails, mode, nested, nested_ok;
static int passthrough_only;
static void_regs passthrough_entry;
static char last_log[1024];
static void expect(int condition, const char *why) {
    if (!condition) { printf("FAIL %s\n", why); ++fails; }
}
static uint32_t void_call_guest_this(uint32_t va, uint32_t self, int n, const uint32_t *args) {
    uint32_t result = 0;
    if (va == 0xE001) { expect(self == 0x2040 && n == 0, "IObjectV resolution"); result = resolved_owner; }
    else if (va == 0xE002) { expect(self == resolved_owner && n == 1 && args[0] == 0x52, "field ID getter"); result = flags; }
    else if (va == 0xE003) {
        expect(self == 0x5000 && n == 3 && !args[1] && !args[2], "partition room query");
        ++room_calls;
        result = MEM32(args[0] + 8) == 1 ? 7 : (uint32_t)-1;
    } else expect(0, "unexpected virtual call");
    machine.eax = result; machine.ecx = 0xDEAD; machine.edx = 0xBAD;
    machine.cur = va; machine.flags = 123; machine.fpu[0] = 45.; machine.xmm[0] = 678;
    return result;
}
static void void_log(const char *fmt, ...) {
    va_list ap; va_start(ap, fmt); vsnprintf(last_log, sizeof last_log, fmt, ap); va_end(ap); ++logs;
}
#include "wall_light.inc"

/* Model the exact A07DDD90 contract: cdecl ret, floor search, then x/y/floor.
 * Deliberately clobber volatile state and stack below SP to expose bad scratch. */
void sub_A07DDD90_lifted(void) {
    if (passthrough_only) {
        expect(!memcmp(&machine, &passthrough_entry, sizeof machine), "invalid query passed to original unchanged");
        ++classify_calls; g_esp += 4; return;
    }
    uint32_t sp = g_esp, out = MEM32(sp + 4), xyz = MEM32(sp + 8);
    float z; memcpy(&z, GPTR(xyz + 8), 4);
    memset(GPTR(sp - 0x100), 0xA5, 0x100);
    MEM32(out) = MEM32(xyz); MEM32(out + 4) = MEM32(xyz + 4);
    MEM32(out + 8) = z + 0.01f > 3.f ? 1 : 0;
    ++classify_calls;
    g_esp += 4; g_eax = out; machine.ecx = MEM32(xyz + 4); machine.edx = MEM32(out + 8);
    g_cur_func = 0xA07DDD90u; machine.flags = 99; machine.fpu[0] = 101.; machine.xmm[0] = 102;
}
void sub_A0265D0D_lifted(void) {
    if (mode == 20 && !nested) {
        walllight_scope before = walllight_active;
        void_regs saved = machine;
        nested = 1; g_ecx = 0; sub_A0265D0D(); nested = 0;
        nested_ok = walllight_active.owner == before.owner && walllight_active.height == before.height;
        machine = saved;
    }
    if (mode == 20 && nested) {
        expect(!walllight_active.owner, "nested invalid owner clears scope"); return;
    }
    g_cur_func = 0xA0265D0Du; g_ebp = 0x9000; g_esp = 0x8F00; g_edi = 0x5000;
    MEM32(g_ebp - 0x1C) = 0x2144;
    uint32_t xyz = g_ebp - 0x38, out = g_ebp - 0x50;
    float raw[] = {4.f, 5.f, 2.9f};
    float h; memcpy(&h, GPTR(0x4224), 4);
    if (isfinite(h)) raw[2] = 3.f + h;
    if (mode == 1) g_cur_func = 0xA026A0D8u; /* bbox policy must be untouched */
    if (mode == 2) xyz += 0x10;
    if (mode == 3) out -= 0x10;
    if (mode == 4) MEM32(g_ebp - 0x1C) += 4;
    if (mode == 5) raw[2] = NAN;
    if (xyz) memcpy(GPTR(xyz), raw, sizeof raw);
    MEM32(g_esp) = 0xDEAD0000; MEM32(g_esp + 4) = out; MEM32(g_esp + 8) = xyz;
    uint32_t sp = g_esp;
    sub_A07DDD90();
    expect(g_esp == sp + 4 && g_eax == out, "cdecl stack and return output");
    expect(MEM32(sp + 4) == out && MEM32(sp + 8) == xyz, "caller argument identities restored");
    expect(!memcmp(GPTR(xyz), raw, sizeof raw), "xyz/transform untouched");
    expect(!memcmp(GPTR(0x4224), &h, 4), "TSObject height untouched");
    expect(machine.flags == 99 && machine.fpu[0] == 101. && machine.xmm[0] == 102, "diagnostic restores flags/FPU/SSE");
}
static void setup(float h) {
    memset(memory, 0, sizeof memory); memset(&machine, 0, sizeof machine);
    denied = 0; mode = 0; flags = 0x200; resolved_owner = 0x4000;
    MEM32(0x2140) = 0; MEM32(0x2004) = 0x3000; MEM32(0x3008) = 0x3C;
    MEM32(0x2040) = 0x3200; MEM32(0x33E0) = 0xE001;
    MEM32(0x4000) = 0x3400; MEM32(0x3434) = 0xE002; MEM32(0x34B4) = 0xA0541850u;
    MEM32(0x5000) = 0x3600; MEM32(0x3740) = 0xE003;
    memcpy(GPTR(0x4224), &h, 4);
    g_ecx = 0x2144; g_esp = 0x9800;
}
static void reset_logs(void) {
    logs = 0; walllight_seen_count = 0; walllight_log_count = 0;
    memset(walllight_seen, 0, sizeof walllight_seen);
}
static void run(float h, int corrected) {
    setup(h); sub_A0265D0D();
    expect(MEM32(0x8FB8) == (uint32_t)corrected, "actual wrapper floor result");
    expect(!walllight_active.owner, "outer scope restored");
}
int main(void) {
    reset_logs();
    run(-0.1f, 1); run(-0.1f, 1);
    expect(logs == 1, "same object/height logged once");
    expect(strstr(last_log, "[walllight] owner=00004000") && strstr(last_log, "raw_floor=0") &&
           strstr(last_log, "raw_group=8000") && strstr(last_log, "floor=1 room=7 group=0007"), "paired diagnostic");
    run(-0.3f, 1); expect(logs == 2, "height change logged");
    run(0.f, 1); run(0.1f, 1); run(NAN, 0); run(-INFINITY, 0);
    setup(-0.1f); flags = 0; sub_A0265D0D(); expect(MEM32(0x8FB8) == 0, "height flag required");
    for (int i = 1; i <= 5; ++i) {
        setup(-0.1f); mode = i; sub_A0265D0D();
        expect(MEM32(i == 3 ? 0x8FA8 : 0x8FB8) == 0, "unrelated origin/bbox/nonfinite query unchanged");
    }
    setup(-0.3f); MEM32(0x2140) = 0x20;
    MEM32(0x1FE4) = 0x3000; MEM32(0x3008) = 0x5C;
    walllight_scope adjusted = walllight_resolve(0x2144);
    expect(adjusted.owner == 0x4000 && adjusted.interface == 0x2124, "nonzero thunk adjustment");
    for (int i = 0; i < 9; ++i) {
        setup(-0.1f);
        if (i == 0) g_ecx = 0;
        if (i == 1) MEM32(0x2140) = 0xFFFFFFFFu;
        if (i == 2) MEM32(0x2004) = 0xFFFFFFFFu;
        if (i == 3) MEM32(0x3008) = 0x7FFFFFFFu;
        if (i == 4) MEM32(0x33E0) = 0xBADu;
        if (i == 5) resolved_owner = 0;
        if (i == 6) resolved_owner = 0xFFFFFF00u;
        if (i == 7) MEM32(0x34B4) = 0xBADu;
        if (i == 8) MEM32(0x3434) = 0xBADu;
        sub_A0265D0D(); expect(MEM32(0x8FB8) == 0, "invalid owner chain falls back");
    }
    setup(-0.1f); mode = 20; sub_A0265D0D(); expect(nested_ok, "recursive scope restored");
    for (int i = 0; i < 6; ++i) {
        setup(-0.1f);
        walllight_active = (walllight_scope){0x4000, 0x2144, -0.1f};
        g_cur_func = 0xA0265D0Du; g_ebp = 0x9000; g_esp = 0x8F00;
        MEM32(0x8EE4) = 0x2144; /* unused guard against frame confusion */
        MEM32(0x8FE4) = 0x2144;
        float rawquery[] = {4, 5, 2.9f}; memcpy(GPTR(0x8FC8), rawquery, sizeof rawquery);
        MEM32(0x8F04) = 0x8FB0; MEM32(0x8F08) = 0x8FC8;
        if (i == 0) MEM32(0x8F04) = 0;
        if (i == 1) MEM32(0x8F08) = 0;
        if (i == 2) MEM32(0x8F08) = 0xFFFFFFF8u;
        if (i == 3) denied = 0x8FC8; /* unreadable source */
        if (i == 4) denied = 0x8FB0; /* unwritable output */
        if (i == 5) denied = 0x8EC0; /* unavailable scratch stack */
        unsigned before = classify_calls;
        passthrough_entry = machine; passthrough_only = 1;
        sub_A07DDD90(); passthrough_only = 0;
        expect(classify_calls == before + 1, "invalid query invokes original exactly once");
        walllight_active = (walllight_scope){0};
    }
    setup(-0.1f);
    walllight_active = (walllight_scope){0x4000, 0x2144, -0.1f};
    float raw[] = {1, 2, 3}, corrected[3];
    expect(!walllight_correct(0xA0265D0Du, 0x9000, 0, 0x8FC8, 0x2144, raw, corrected), "null output rejected");
    raw[0] = INFINITY;
    expect(!walllight_correct(0xA0265D0Du, 0x9000, 0x8FB0, 0x8FC8, 0x2144, raw, corrected), "nonfinite x rejected");
    raw[0] = 1; raw[2] = 3.402823466e38f; walllight_active.height = -3.402823466e38f;
    expect(!walllight_correct(0xA0265D0Du, 0x9000, 0x8FB0, 0x8FC8, 0x2144, raw, corrected), "overflow rejected");
    walllight_active = (walllight_scope){0};
    reset_logs();
    for (int i = 1; i <= 80; ++i) run(-0.1f * (float)i, 1);
    expect(logs == 64, "session log limit");
    reset_logs();
    for (unsigned i = 1; i <= 80; ++i) {
        walllight_active = (walllight_scope){i, 0x2144, -0.1f}; walllight_trace();
    }
    expect(walllight_log_count == 64 && walllight_seen_count == 64, "bounded object cache");
    printf("wall-light production wrappers: %s; classification calls=%u room calls=%u\n", fails ? "FAIL" : "PASS", classify_calls, room_calls);
    return fails ? 1 : 0;
}
'''


def main():
    for name in ("sub_A0265D0D", "sub_A07DDD90"):
        assert build.NATIVE_OVERRIDES.count(name) == 1, f"missing/duplicate native override: {name}"
        bucket = "sims2_A0260000.c" if name == "sub_A0265D0D" else "sims2_A07D8000.c"
        original = ROOT / "generated/sims2-x86" / bucket
        before = original.read_bytes()
        with tempfile.TemporaryDirectory(prefix="walllight-stage-") as temp:
            with patch.object(build, "OUT", Path(temp)):
                staged, _ = build.override_source(original, local_xmm=False)
                code = staged.read_text(encoding="utf-8")
                assert f"void {name}_lifted(void) {{" in code, f"original not retained: {name}"
                assert f"void {name}(void) {{" not in code, f"original still owns override: {name}"
                if name == "sub_A0265D0D":
                    assert "RECOMP_CALL(sub_A07DDD90)" in code, "origin call bypasses wrapper"
        assert original.read_bytes() == before, "generated source mutated"
    print("wall-light NATIVE_OVERRIDES and production staging: PASS")
    compile_probe("wall_light", PROBE, {"wall_light.inc": SOURCE}, compiler_override=CLANG)


if __name__ == "__main__":
    main()
