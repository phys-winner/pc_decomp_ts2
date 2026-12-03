"""Run the production university CTSS hook against real English catalog bytes.

The string assign returns 0 and clobbers eax, ecx, flags and ST0. The hook must
still return the lifted success value and the other registers.
"""
import _ctypes
import ctypes
import json
import subprocess
import tempfile
from pathlib import Path

from build_android import CLANG, ROOT


def main():
    source = (ROOT / "android/host/sims2_shims.c").read_text(encoding="utf-8")
    table = source[source.index("static const struct { const char *name; uint32_t id; } game_languages[]"):]
    table = table[:table.index("static int game_language;") + len("static int game_language;")]
    hook = source[source.index("void sub_A01EC080_lifted(void);"):]
    hook = hook[:hook.index("\n}\n") + 3]
    # English bytes read from the canonical EP1 U001/U002/U003 CTSS (pair 1/2).
    rows = json.loads((ROOT / "tools/fixtures/university_catalog.json").read_text(encoding="utf-8"))
    names = [row["name"].encode("utf-8") for row in rows]
    descriptions = [row["description"].encode("utf-8") for row in rows]
    expected_names = ["Государственный университет", "Ла Фиеста Тек", "Академия Ле Тур"]
    prelude = r'''
typedef unsigned long long uint64_t;
typedef unsigned int uint32_t;
typedef unsigned char uint8_t;
typedef unsigned long long size_t;
#define NULL ((void *)0)
__declspec(dllimport) unsigned long long strlen(const char *);
__declspec(dllimport) void *memcpy(void *, const void *, unsigned long long);
static uint32_t g_eax, g_ecx, g_edx, g_esp, g_flag_k, g_flag_a, g_flag_b, g_flag_cf;
static double g_st0;
int _fltused;
static uint8_t guest[0x10000];
static uint32_t bump;
static int fail_dup, assign_calls;
#define MEM32(a) (*(uint32_t *)(guest + (a)))
#define MEM8(a) guest[(a)]
int void_vm_readable(uint32_t a, uint32_t n) { return a + n >= a && a + n <= sizeof guest; }
uint32_t void_gstrdup(const char *s) {
    uint32_t n, p;
    if (fail_dup || !s) return 0;
    n = (uint32_t)strlen(s) + 1;
    p = bump; bump += (n + 3u) & ~3u;
    memcpy(guest + p, s, n);
    return p;
}
void void_gfree(uint32_t p) { (void)p; }
uint32_t void_call_guest_this(uint32_t va, uint32_t self, int nargs, const uint32_t *args) {
    uint32_t src = args[0], n = args[1], dst = MEM32(self + 4);
    (void)va; (void)nargs;
    memcpy(guest + dst, guest + src, n);
    guest[dst + n] = 0;
    MEM32(self + 0x14) = n;
    assign_calls += 1;
    g_eax = 0; g_ecx = 0xDEADBEEF; g_esp = 0x9999; g_flag_k = 7; g_flag_cf = 0; g_st0 = 99.0;
    return 0;
}
typedef struct void_regs {
    uint32_t eax, ecx, edx, esp, flag_k, flag_a, flag_b, flag_cf; double st0;
} void_regs;
void void_regs_save(void_regs *r) {
    r->eax=g_eax; r->ecx=g_ecx; r->edx=g_edx; r->esp=g_esp;
    r->flag_k=g_flag_k; r->flag_a=g_flag_a; r->flag_b=g_flag_b; r->flag_cf=g_flag_cf; r->st0=g_st0;
}
void void_regs_load(const void_regs *r) {
    g_eax=r->eax; g_ecx=r->ecx; g_edx=r->edx; g_esp=r->esp;
    g_flag_k=r->flag_k; g_flag_a=r->flag_a; g_flag_b=r->flag_b; g_flag_cf=r->flag_cf; g_st0=r->st0;
}
void sub_A01EC080_lifted(void) {
    g_eax = 0xA5000001u; g_ecx = 0x51; g_edx = 0x52; g_esp = 0x4010;
    g_flag_k = 3; g_flag_a = 4; g_flag_b = 5; g_flag_cf = 1; g_st0 = 1.25;
}
'''
    wrappers = r'''
__declspec(dllexport) int run_case(int russian, unsigned index, unsigned language,
    const char *english, int dup_fail, char *out, unsigned out_cap, unsigned *calls) {
    uint32_t n = (uint32_t)strlen(english);
    fail_dup = dup_fail; assign_calls = 0; bump = 0x8000;
    memset(guest, 0, sizeof guest);
    game_language = russian ? 13 : 0;
    MEM32(0x300C) = 0x43545353u;
    MEM32(0x1000) = 0xA0D9B470u;
    MEM32(0x1004) = 0x2000;
    MEM32(0x1014) = n;
    MEM32(0x1018) = 400;
    memcpy(guest + 0x2000, english, n);
    g_esp = 0x4000;
    MEM32(0x4004) = 0x1000;
    MEM32(0x4008) = index;
    MEM32(0x400C) = language;
    g_ecx = 0x3000;
    sub_A01EC080();
    n = MEM32(0x1014);
    if (n >= out_cap) n = out_cap - 1;
    memcpy(out, guest + 0x2000, n);
    out[n] = 0;
    *calls = (unsigned)assign_calls;
    return g_eax == 0xA5000001u && g_ecx == 0x51 && g_edx == 0x52 && g_esp == 0x4010
        && g_flag_k == 3 && g_flag_cf == 1 && g_st0 == 1.25;
}
'''
    with tempfile.TemporaryDirectory(prefix="sims2-university-") as directory:
        base = Path(directory)
        definition, library = base / "crt.def", base / "crt.lib"
        definition.write_text("LIBRARY msvcrt.dll\nEXPORTS\nstrlen\nmemcpy\nmemset\n", encoding="utf-8")
        subprocess.run([str(CLANG.with_name("llvm-dlltool.exe")), "-m", "i386:x86-64",
                        "-d", str(definition), "-l", str(library)], check=True)
        c, obj, dll_path = base / "check.c", base / "check.obj", base / "check.dll"
        c.write_text(prelude + "\n__declspec(dllimport) void *memset(void *, int, unsigned long long);\n"
                     + table + "\n" + hook + wrappers, encoding="utf-8")
        subprocess.run([str(CLANG), "--target=x86_64-pc-windows-msvc", "-O2", "-fno-stack-protector",
                        "-I", str(ROOT / "android/host"), "-c", str(c), "-o", str(obj)], check=True)
        subprocess.run([str(CLANG.with_name("ld.lld.exe")), "-flavor", "link", "/dll", "/noentry",
                        "/out:" + str(dll_path), str(obj), str(library)], check=True)
        dll = ctypes.CDLL(str(dll_path))
        dll.run_case.argtypes = [ctypes.c_int, ctypes.c_uint, ctypes.c_uint, ctypes.c_char_p,
                                 ctypes.c_int, ctypes.c_char_p, ctypes.c_uint, ctypes.POINTER(ctypes.c_uint)]
        buf = ctypes.create_string_buffer(1024)
        calls = ctypes.c_uint()

        def run(russian, index, language, english, dup_fail=0):
            ok = dll.run_case(russian, index, language, english, dup_fail, buf, 1024, ctypes.byref(calls))
            return ok, buf.value, calls.value

        for english, russian_name in zip(names, expected_names):
            ok, text, ncalls = run(1, 1, 13, english)
            assert ok and text.decode("utf-8") == russian_name and ncalls == 1, (ok, text, ncalls)
            ok, text, ncalls = run(1, 1, 255, english)
            assert ok and text.decode("utf-8") == russian_name and ncalls == 1
        ok, text, ncalls = run(1, 2, 13, descriptions[0])
        assert ok and ncalls == 1 and text.startswith("Государственный университет основали".encode())
        ok, text, ncalls = run(1, 2, 13, descriptions[1])
        assert ok and ncalls == 1 and "Ла Фиеста Тек".encode() in text
        ok, text, ncalls = run(1, 1, 16, names[0])
        assert ok and ncalls == 0 and text == names[0]
        ok, text, ncalls = run(0, 1, 13, names[0])
        assert ok and ncalls == 0 and text == names[0]
        ok, text, ncalls = run(1, 1, 13, b"My Campus")
        assert ok and ncalls == 0 and text == b"My Campus"
        ok, text, ncalls = run(1, 3, 13, names[0])
        assert ok and ncalls == 0 and text == names[0]
        ok, text, ncalls = run(1, 1, 13, names[0], dup_fail=1)
        assert ok and ncalls == 0 and text == names[0]
        ok, text, ncalls = run(1, 2, 13, b"not a shipped description")
        assert ok and ncalls == 0 and text == b"not a shipped description"
        print("University hook: assign returns 0 and clobbers regs; AL/regs preserved; "
              "3 English names and U001/U002 descriptions translate; byte 16, other language, "
              "custom name, other index, alloc failure and unknown text do not")
        _ctypes.FreeLibrary(dll._handle)


if __name__ == "__main__":
    main()
