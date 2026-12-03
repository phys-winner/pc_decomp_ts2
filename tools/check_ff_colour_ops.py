"""Evaluate production MODULATECOLOR_ADDALPHA (19) and MODULATEINVCOLOR_ADDALPHA (21).

Reads android/render/shaders/ff.frag ff_op returns and the op_expr generator in
android/host/d3d9_ff.c. The C function is compiled and executed. Numbers are the
D3D9 formulas (RGB only; ALPHAOP stays separate, then clamp 0..1 as ff_stage).
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRAG = ROOT / "android/render/shaders/ff.frag"
FFC = ROOT / "android/host/d3d9_ff.c"
NDK = Path(str(Path(__import__("os").environ.get("LOCALAPPDATA", str(Path.home() / "AppData/Local"))) / "Android/Sdk/ndk/27.2.12479018"))
CLANG = NDK / "toolchains/llvm/prebuilt/windows-x86_64/bin/clang.exe"
GLSLC = NDK / "shader-tools/windows-x86_64/glslc.exe"

# Historical emitter: product in RGB, sum of alphas in the colour-op alpha.
LEGACY = {
    19: "vec4((a1 * a2).rgb, a1.a + a2.a)",
    21: "vec4(((vec4(1.0) - a1) * a2).rgb, a1.a + a2.a)",
}


def clamp01(x):
    return max(0.0, min(1.0, x))


def spec_rgb(op, a1, a2):
    """Microsoft D3DTEXTUREOP. Addition is Arg1 alpha into each RGB channel."""
    if op == 19:
        prod = [a1[i] * a2[i] for i in range(3)]
    elif op == 21:
        prod = [(1.0 - a1[i]) * a2[i] for i in range(3)]
    else:
        raise AssertionError(op)
    return [prod[i] + a1[3] for i in range(3)]


class Tok:
    def __init__(self, s):
        self.s = s
        self.i = 0

    def peek(self):
        return self.s[self.i] if self.i < len(self.s) else ""

    def eat(self, t):
        if not self.s.startswith(t, self.i):
            raise AssertionError(f"want {t!r} at {self.s[self.i:self.i+24]!r}")
        self.i += len(t)


def lex(src):
    out = []
    i = 0
    while i < len(src):
        if src[i].isspace():
            i += 1
            continue
        m = re.match(r"[0-9]*\.[0-9]+|[0-9]+", src[i:])
        if m:
            out.append(("n", float(m.group())))
            i += m.end()
            continue
        m = re.match(r"[A-Za-z_][A-Za-z0-9_]*", src[i:])
        if m:
            out.append(("id", m.group()))
            i += m.end()
            continue
        if src[i] in "+-*(),.":
            out.append((src[i], src[i]))
            i += 1
            continue
        raise AssertionError(f"lex {src[i:i+16]!r}")
    return out


class P:
    def __init__(self, toks, env):
        self.t = toks
        self.i = 0
        self.env = env

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else ("", "")

    def eat(self, kind):
        tok = self.peek()
        if tok[0] != kind:
            raise AssertionError(tok)
        self.i += 1
        return tok[1]

    def parse(self):
        v = self.expr(0)
        if self.i != len(self.t):
            raise AssertionError(self.t[self.i:])
        return v

    def expr(self, minp):
        left = self.unary()
        while True:
            op = self.peek()[0]
            prec = {"+": 1, "-": 1, "*": 2}.get(op, -1)
            if prec < minp:
                break
            self.i += 1
            right = self.expr(prec + 1)
            left = self.bin(op, left, right)
        return left

    def unary(self):
        if self.peek()[0] == "-":
            self.i += 1
            v = self.unary()
            return [-x for x in v]
        return self.swizzle(self.primary())

    def primary(self):
        k, v = self.peek()
        if k == "n":
            self.i += 1
            return [v]
        if k == "id":
            self.i += 1
            if v in ("vec3", "vec4") and self.peek()[0] == "(":
                self.eat("(")
                args = [self.expr(0)]
                while self.peek()[0] == ",":
                    self.i += 1
                    args.append(self.expr(0))
                self.eat(")")
                return self.construct(3 if v == "vec3" else 4, args)
            if v not in self.env:
                raise AssertionError(v)
            return list(self.env[v])
        if k == "(":
            self.i += 1
            e = self.expr(0)
            self.eat(")")
            return e
        raise AssertionError(self.peek())

    def swizzle(self, v):
        while self.peek()[0] == ".":
            self.i += 1
            name = self.eat("id")
            idx = {"r": 0, "g": 1, "b": 2, "a": 3, "x": 0, "y": 1, "z": 2, "w": 3}
            v = [v[idx[ch]] for ch in name]
        return v

    def construct(self, n, args):
        flat = []
        for a in args:
            if len(a) == 1 and n > 1 and len(args) == 1:
                return a * n
            flat.extend(a)
        if len(flat) != n:
            raise AssertionError((n, flat))
        return flat

    def bin(self, op, a, b):
        if len(a) == 1 and len(b) > 1:
            a = a * len(b)
        if len(b) == 1 and len(a) > 1:
            b = b * len(a)
        if len(a) != len(b):
            raise AssertionError((op, a, b))
        if op == "+":
            return [x + y for x, y in zip(a, b)]
        if op == "-":
            return [x - y for x, y in zip(a, b)]
        return [x * y for x, y in zip(a, b)]


def glsl_eval(expr, a1, a2):
    return P(lex(expr), {"a1": list(a1), "a2": list(a2)}).parse()


def frag_ops(text):
    found = {}
    for m in re.finditer(r"if \(op == (\d+)\) return ([^;]+);", text):
        found[int(m.group(1))] = m.group(2).strip()
    return found


def extract_op_expr(text):
    start = text.find("static void op_expr(")
    if start < 0:
        raise SystemExit("op_expr missing")
    brace = text.find("{", start)
    depth = 0
    for i in range(brace, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    raise SystemExit("op_expr extract failed")


def compile_emitter(body):
    src = r"""
typedef unsigned int uint32_t;
typedef unsigned long long size_t;
typedef __builtin_va_list va_list;
#define va_start __builtin_va_start
#define va_arg __builtin_va_arg
#define va_end __builtin_va_end
int snprintf(char *out, size_t cap, const char *fmt, ...) {
    va_list ap; va_start(ap, fmt); size_t n = 0;
    for (const char *p = fmt; *p && n + 1 < cap; ++p) {
        if (*p == '%' && p[1] == 's') { ++p; const char *s = va_arg(ap, const char *); while (*s && n + 1 < cap) out[n++] = *s++; }
        else out[n++] = *p;
    }
    if (cap) out[n < cap ? n : cap - 1] = 0; va_end(ap); return (int)n;
}
""" + body + r"""
__declspec(dllimport) void *__stdcall GetStdHandle(unsigned);
__declspec(dllimport) int __stdcall WriteFile(void *, const void *, unsigned, unsigned *, void *);
__declspec(dllimport) void __stdcall ExitProcess(unsigned);
static void line(void *h, const char *tag, const char *s) {
    char b[600];
    int n = snprintf(b, sizeof b, "%s %s\n", tag, s);
    unsigned w = 0; WriteFile(h, b, (unsigned)n, &w, 0);
}
void mainCRTStartup(void) {
    char b[512];
    void *h = GetStdHandle((unsigned)-11);
    op_expr(b, sizeof b, 19, "a1", "a2", 0); line(h, "19", b);
    op_expr(b, sizeof b, 21, "a1", "a2", 0); line(h, "21", b);
    ExitProcess(0);
}
"""
    work = ROOT / "build/qa-20261130"
    work.mkdir(parents=True, exist_ok=True)
    cpath = work / "ff_op_expr_spy.c"
    obj = work / "ff_op_expr_spy.obj"
    exe = work / "ff_op_expr_spy.exe"
    cpath.write_text(src, encoding="utf-8", newline="\n")
    if not CLANG.is_file():
        raise SystemExit(f"clang missing: {CLANG}")
    lld = CLANG.with_name("ld.lld.exe")
    kit = Path(r"C:\Program Files (x86)\Windows Kits\10\Lib\10.0.26100.0\um\x64")
    run = subprocess.run([str(CLANG), "-c", "--target=x86_64-pc-windows-msvc", "-O0", "-o", str(obj), str(cpath)],
                         capture_output=True, text=True)
    if run.returncode:
        raise SystemExit(run.stderr or run.stdout)
    run = subprocess.run([str(lld), "-m", "i386pep", "--entry", "mainCRTStartup", "-o", str(exe), str(obj),
                          "-L", str(kit), "-lkernel32"], capture_output=True, text=True)
    if run.returncode:
        raise SystemExit(run.stderr or run.stdout)
    out = subprocess.run([str(exe)], capture_output=True, text=True, check=True)
    emitted = {}
    for line in out.stdout.splitlines():
        op, expr = line.split(" ", 1)
        emitted[int(op)] = expr.strip()
    return emitted


def close(got, exp):
    if len(got) < 3:
        return False
    return all(abs(got[i] - exp[i]) < 1e-5 for i in range(3))


CASES = [
    ((0, 0, 0, 0.5), (0.2, 0.4, 0.6, 0.9)),
    ((0.2, 0.4, 0.8, 0.0), (1, 0.5, 0.25, 1)),
    ((0.1, 0.2, 0.3, 0.25), (0.4, 0.5, 0.6, 0.7)),
    ((0.2, 0.0, 1.0, 1.0), (0.5, 0.5, 0.5, 0.0)),
    ((1, 0.5, 0.0, 0.8), (1, 1, 1, 0.2)),
]


def check_exprs(label, exprs):
    fails = []
    for op in (19, 21):
        for a1, a2 in CASES:
            raw = glsl_eval(exprs[op], a1, a2)
            rgb = raw[:3]
            expect = spec_rgb(op, a1, a2)
            if not close(rgb, expect):
                fails.append(f"{label} op{op} raw {rgb} != {expect} a1 {a1}")
            sat = [clamp01(x) for x in rgb]
            if not close(sat, [clamp01(x) for x in expect]):
                fails.append(f"{label} op{op} sat")
            # Colour-op alpha is discarded. ALPHAOP select-arg1 keeps a1.a.
            alpha_op = glsl_eval("a1", a1, a2)
            staged = rgb + [alpha_op[3] if len(alpha_op) == 4 else alpha_op[0]]
            staged = [clamp01(x) for x in staged]
            if abs(staged[3] - clamp01(a1[3])) > 1e-5:
                fails.append(f"{label} alpha changed {staged[3]}")
            if any(abs(staged[i] - clamp01(expect[i])) > 1e-5 for i in range(3)):
                fails.append(f"{label} staged rgb")
    # Counterexample the old RGB path got wrong.
    a1, a2 = (0, 0, 0, 0.5), (1, 1, 1, 0)
    got = glsl_eval(exprs[19], a1, a2)[:3]
    if not close(got, [0.5, 0.5, 0.5]):
        fails.append(f"{label} black*tex+0.5 -> {got}")
    return fails


def legacy_must_fail():
    a1, a2 = (0, 0, 0, 0.5), (1, 1, 1, 0)
    old = glsl_eval(LEGACY[19], a1, a2)
    if close(old[:3], [0.5, 0.5, 0.5]):
        raise SystemExit("legacy expression unexpectedly matches the spec")
    if not close(old[:3], [0, 0, 0]):
        raise SystemExit(f"legacy rgb {old}")


def glsl_sources(frag):
    body = frag.replace("\r\n", "\n")
    names = [
        "FF_STAGES", "FF_ADD_SPECULAR", "FF_FOG", "FF_ALPHA_FUNC",
    ]
    for s in range(8):
        names += [f"FF_COP_{s}", f"FF_CA1_{s}", f"FF_CA2_{s}", f"FF_AOP_{s}", f"FF_AA1_{s}", f"FF_AA2_{s}",
                  f"FF_KIND_{s}", f"FF_PROJ_{s}", f"FF_TEX_{s}", f"FF_TEMP_{s}"]
    gles = []
    for cop in (19, 21):
        defines = ["#version 450", "#define FF_STAGES 1", "#define FF_ADD_SPECULAR 0", "#define FF_FOG 0",
                   "#define FF_ALPHA_FUNC 0", f"#define FF_COP_0 {cop}", "#define FF_CA1_0 0", "#define FF_CA2_0 2",
                   "#define FF_AOP_0 2", "#define FF_AA1_0 0", "#define FF_AA2_0 0"]
        for n in names:
            if not any(d.split()[1] == n for d in defines if d.startswith("#define")):
                defines.append(f"#define {n} 0")
        text = "\n".join(defines) + "\n" + re.sub(r"#pragma s2r_spec \w+\n", "", body)
        gles.append((f"gles-cop{cop}", text))
    ids = [(32, "FF_STAGES"), (33, "FF_ADD_SPECULAR"), (34, "FF_FOG"), (35, "FF_ALPHA_FUNC")]
    fields = ("FF_COP", "FF_CA1", "FF_CA2", "FF_AOP", "FF_AA1", "FF_AA2", "FF_KIND", "FF_PROJ", "FF_TEX", "FF_TEMP")
    for s in range(8):
        base = 40 + 10 * s
        for k, field in enumerate(fields):
            ids.append((base + k, f"{field}_{s}"))
    decl = "\n".join(f"layout(constant_id = {n}) const int {name} = 0;" for n, name in ids)
    # glslc's Vulkan target already defines VULKAN. A second define is a compile error.
    vulkan = "#version 450\n" + re.sub(r"#pragma s2r_spec \w+\n", decl + "\n", body)
    return gles, vulkan


def compile_glsl(gles_variants, vulkan):
    notes = []
    if not GLSLC.is_file():
        return ["glslc missing"]
    work = ROOT / "build/qa-20261130"
    work.mkdir(parents=True, exist_ok=True)
    for name, text in gles_variants:
        path = work / f"{name}.frag"
        spv = work / f"{name}.spv"
        path.write_text(text, encoding="utf-8", newline="\n")
        run = subprocess.run([str(GLSLC), "-fshader-stage=fragment", "--target-env=vulkan1.0",
                              "-o", str(spv), str(path)], capture_output=True, text=True)
        notes.append(f"{name}: {'PASS' if run.returncode == 0 else 'FAIL ' + (run.stderr or run.stdout)[-400:]}")
    path = work / "ff-vulkan.frag"
    spv = work / "ff-vulkan.spv"
    path.write_text(vulkan, encoding="utf-8", newline="\n")
    run = subprocess.run([str(GLSLC), "-fshader-stage=fragment", "--target-env=vulkan1.0",
                          "-o", str(spv), str(path)], capture_output=True, text=True)
    err = (run.stderr or run.stdout).strip().replace("\n", " ")
    notes.append(f"vulkan-full: {'PASS' if run.returncode == 0 else 'FAIL ' + err[-500:]}")
    return notes


def main():
    frag = FRAG.read_text(encoding="utf-8")
    ops = frag_ops(frag)
    for op in (19, 21):
        if op not in ops:
            raise SystemExit(f"ff.frag missing op {op}")
    legacy_must_fail()
    fails = check_exprs("frag", ops)
    emitted = compile_emitter(extract_op_expr(FFC.read_text(encoding="utf-8")))
    fails += check_exprs("c-emitter", emitted)
    # Same expressions, not a second hand-written formula.
    for op in (19, 21):
        if glsl_eval(ops[op], (0.2, 0.4, 0.6, 0.25), (0.5, 0.5, 0.5, 0.5)) != glsl_eval(
                emitted[op], (0.2, 0.4, 0.6, 0.25), (0.5, 0.5, 0.5, 0.5)):
            fails.append(f"frag/c differ on op {op}: {ops[op]} vs {emitted[op]}")
    notes = compile_glsl(*glsl_sources(frag))
    print("frag19", ops[19])
    print("frag21", ops[21])
    print("c19", emitted[19])
    print("c21", emitted[21])
    for n in notes:
        print("glsl", n)
    if fails:
        print("FAIL")
        print("\n".join(fails))
        return 1
    if any(n.startswith("gles") and "PASS" not in n for n in notes):
        print("FAIL glsl")
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
