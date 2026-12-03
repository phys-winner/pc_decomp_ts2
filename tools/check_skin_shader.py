"""nrm against the translator that ships.

Compiles tools/shaderlib/s2_shaderc.c (MojoShader plus android/render/s2r_translate.c)
from the current sources, translates the captured CAS shader fixtures/cas_skin.ps
and small ps_2_0 masks, compiles those GLSL texts with glslc, and runs the
generated nrm statements in a host C program. The old vec4 normalize is
evaluated there too and must miss the spec.
"""
from pathlib import Path
import hashlib
import math
import re
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import build_shaderlib as shaderlib  # noqa: E402

PS = ROOT / "tools/fixtures/cas_skin.ps"
WORK = ROOT / "build/tests/skin_shader"
GLSLC = shaderlib.GLSLC
FLT_MAX = struct.unpack('<f', bytes.fromhex('ffff7f7f'))[0]


def ps_nrm(dst_mask, src_swizzle=(0, 1, 2, 3), negate=0, src_reg=1, dst_reg=0):
    """ps_2_0: nrm then mov oC0, so the shader has an output glslc accepts."""
    sw = 0
    for i, ch in enumerate(src_swizzle):
        sw |= (ch & 3) << (16 + 2 * i)
    # Bit 31 is the D3D "reserved, must be one" flag on every source and dest token.
    src = 0x80000000 | (src_reg & 0x7FF) | sw | ((negate & 0xF) << 24)
    dst = 0x80000000 | (dst_reg & 0x7FF) | ((dst_mask & 0xF) << 16)
    # COLOROUT is register type 8: type bits 3-4 live in token bits 11-12.
    oc0 = 0x80000000 | 0x000F0000 | 0x00000800
    r0 = 0x80000000 | 0x00E40000 | (dst_reg & 0x7FF)
    # Write the source temp from c0 first. Constants are inputs; temps are not.
    r_src = 0x80000000 | 0x000F0000 | (src_reg & 0x7FF)
    c0 = 0x80000000 | (2 << 28) | 0x00E40000
    words = [
        0xFFFF0200,
        0x02000001, r_src, c0,
        0x02000024, dst, src,
        0x02000001, oc0, r0,
        0x0000FFFF,
    ]
    return struct.pack("<11I", *words)


CASES = [
    ("xyzw", ps_nrm(0xF), (0.0, 0.0, 1.0, 4.0), "xyzw", (0.0, 0.0, 1.0, 4.0)),
    ("xyz", ps_nrm(0x7), (0.0, 3.0, 4.0, 9.0), "xyz", (0.0, 0.6, 0.8)),
    ("x", ps_nrm(0x1), (3.0, 0.0, 4.0, 8.0), "x", (0.6,)),
    ("xy", ps_nrm(0x3), (0.0, 5.0, 12.0, 7.0), "xy", (0.0, 5.0 / 13.0)),
    ("w", ps_nrm(0x8), (0.0, 0.0, 2.0, 6.0), "w", (3.0,)),
    ("zero-w", ps_nrm(0x8), (0.0, 0.0, 0.0, 0.5), "w", (0.5 * FLT_MAX,)),
    ("zero", ps_nrm(0xF), (0.0, 0.0, 0.0, 0.0), "xyzw", (0.0, 0.0, 0.0, 0.0)),
    ("swizzle", ps_nrm(0xF, (1, 2, 0, 3)), (3.0, 0.0, 4.0, 2.0), "xyzw", (0.0, 0.8, 0.6, 0.4)),
    ("negate", ps_nrm(0xF, negate=1), (0.0, 0.0, 1.0, 4.0), "xyzw", (0.0, 0.0, -1.0, -4.0)),
]


def nrm_lines(glsl):
    return [ln.strip() for ln in glsl.splitlines() if "nrmlen" in ln.strip()]


def dot_c(arg):
    """C for dot(arg, arg) where arg is the emitter's vec3 text."""
    neg = arg.startswith("-")
    core = arg[1:] if neg else arg
    if core.startswith("(") and core.endswith(")"):
        core = core[1:-1]
    base, dot, chans = core.partition(".")
    if not dot:
        chans = "xyz"
    chans = chans[:3]
    terms = ["(%s.%s)*(%s.%s)" % (base, c, base, c) for c in chans]
    return "(" + "+".join(terms) + ")"


def scalar_sources(text):
    """Component expressions for an emitter source (r1, -r1, r1.yzxw, r1.xyz)."""
    neg = text.startswith("-")
    core = text[1:] if neg else text
    if core.startswith("(") and core.endswith(")"):
        core = core[1:-1]
    base, dot, chans = core.partition(".")
    if not dot:
        chans = "xyzw"
    sign = "-" if neg else ""
    return [sign + base + "." + c for c in chans]


def c_statements(lines):
    out = []
    for line in lines:
        s = line.strip().rstrip(";").replace("ps_", "")
        if s.startswith("float nrmlen"):
            name, _, rest = s.partition("=")
            rest = rest.strip()
            match = re.fullmatch(r"dot\((.+), (.+)\)", rest)
            if not match or match.group(1) != match.group(2):
                raise SystemExit("bad length line: " + line)
            out.append("float %s = %s;" % (name.replace("float ", "").strip(), dot_c(match.group(1))))
            continue
        match = re.fullmatch(
            r"(r\d+)(\.[xyzw]+)? = \((.+) \* \(\((nrmlen\d+) == 0\.0\) \? (3\.402823466e38) : inversesqrt\(\4\)\)\)",
            s)
        if not match:
            raise SystemExit("bad nrm assign: " + line)
        dest, mask, src, length = match.group(1), match.group(2) or ".xyzw", match.group(3), match.group(4)
        mask = mask[1:]
        comps = scalar_sources(src)
        if len(comps) != len(mask):
            raise SystemExit("mask %s vs %s in %s" % (mask, comps, line))
        out.append("float s_%s = (%s == 0.0f) ? %sf : invsqrt(%s);" % (length, length, match.group(5), length))
        for ch, expr in zip(mask, comps):
            out.append("%s.%s = (%s) * s_%s;" % (dest, ch, expr, length))
    return out


def legacy_z():
    return 1.0 / math.sqrt(2.0)


def compile_oracle(items):
    """items: (name, statements, src_reg, src_value, dest_reg, mask, expected)."""
    lines = [
        "#include <math.h>",
        "#include <stdio.h>",
        "static float invsqrt(float x) { return 1.0f / sqrtf(x); }",
        "static int near(float a, float b) {",
        "  float m = fabsf(a) > fabsf(b) ? fabsf(a) : fabsf(b);",
        "  if (m < 1.f) m = 1.f;",
        "  float d = a - b; return d <= 2e-4f * m && d >= -2e-4f * m;",
        "}",
        "int main(void) {",
        "  int bad = 0;",
        "  { float z = 1.0f / sqrtf(2.0f);",
        "    if (near(z, 1.f)) { printf(\"legacy matches spec\\n\"); return 1; }",
        "    printf(\"PASS legacy normalize(vec4(0,0,1,1)).z %g\\n\", z); }",
    ]
    for name, stmts, src_reg, src, dest, mask, expected in items:
        lines.append("  {")
        lines.append("    struct { float x, y, z, w; } %s = {%sf, %sf, %sf, %sf};" % ((src_reg,) + src))
        lines.append("    struct { float x, y, z, w; } %s = {99.f, 99.f, 99.f, 99.f};" % dest)
        for stmt in stmts:
            lines.append("    " + stmt)
        for comp, exp in zip(mask, expected):
            lines.append(
                '    if (!near(%s.%s, %sf)) { printf("FAIL %s .%s got %%g\\n", %s.%s); bad++; }'
                % (dest, comp, exp, name, comp, dest, comp))
        for comp in "xyzw":
            if comp in mask:
                continue
            lines.append(
                '    if (!near(%s.%s, 99.f)) { printf("FAIL %s wrote .%s\\n"); bad++; }'
                % (dest, comp, name, comp))
        lines.append('    if (!bad) printf("PASS %s\\n");' % name)
        lines.append("  }")
    lines += ["  return bad ? 1 : 0;", "}"]
    WORK.mkdir(parents=True, exist_ok=True)
    path = WORK / "nrm_oracle.c"
    exe = WORK / "nrm_oracle.exe"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    env, linker = shaderlib.host_environment()
    obj = WORK / 'nrm_oracle.obj'
    cmd = [str(shaderlib.CLANG_CL), "/nologo", "/O2", "/std:c11", "/clang:--target=x86_64-pc-windows-msvc",
           '/c', str(path), "/Fo" + str(obj)]
    built = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if built.returncode:
        raise SystemExit("oracle compile failed\n%s%s" % (built.stdout, built.stderr))
    subprocess.run([str(linker), '/nologo', str(obj), '/OUT:' + str(exe)], env=env, check=True, capture_output=True)
    ran = subprocess.run([str(exe)], capture_output=True, text=True)
    print(ran.stdout)
    if ran.returncode:
        print(ran.stderr)
        raise SystemExit("oracle failed")


def glsl_compile(name, glsl):
    if not GLSLC.is_file():
        raise SystemExit("glslc missing: " + str(GLSLC))
    notes = []
    for kind, version, target in (("gles", "#version 310 es\n#define S2R_FOG 0\n#define S2R_ALPHA_FUNC 0\n", 'opengl'), ("vulkan", "#version 450\n", 'vulkan1.0')):
        path = WORK / ("%s-%s.glsl" % (name, kind))
        spv = WORK / ("%s-%s.spv" % (name, kind))
        path.write_text(version + glsl, encoding="utf-8", newline="\n")
        result = subprocess.run([str(GLSLC), "-fshader-stage=frag", "--target-env=" + target,
                                 "-o", str(spv), str(path)], capture_output=True, text=True)
        if result.returncode:
            raise SystemExit("%s %s\n%s%s" % (name, kind, result.stdout, result.stderr))
        notes.append("%s %s PASS" % (name, kind))
    return notes


def main():
    if not PS.is_file():
        raise SystemExit("missing " + str(PS))
    profile = (ROOT / "reference/mojoshader/profiles/mojoshader_profile_glsl.c").read_bytes().replace(b"\r\n", b"\n")
    digest = hashlib.sha256(profile).hexdigest()
    pinned = (ROOT / "dependencies.json").read_text(encoding="utf-8")
    if digest not in pinned:
        raise SystemExit("dependencies.json does not pin the current glsl profile")
    tool = shaderlib.build_tool()
    WORK.mkdir(parents=True, exist_ok=True)
    jobs = [(1, 0, PS)]
    meta = []
    for name, blob, src, mask, expected in CASES:
        path = WORK / (name + ".ps")
        path.write_bytes(blob)
        jobs.append((1, 0, path))
        meta.append((name, src, mask, expected))
    records = shaderlib.translate(tool, jobs, "nrm")
    skin = records[0]
    if "error" in skin:
        raise SystemExit(skin["error"])
    glsl = skin["glsl"]
    if "normalize(" in glsl:
        raise SystemExit("translated skin shader still calls normalize()")
    skin_lines = nrm_lines(glsl)
    if len(skin_lines) != 2 or "dot(ps_r9.xyz, ps_r9.xyz)" not in skin_lines[0]:
        raise SystemExit("skin nrm lines: %s" % skin_lines)
    if not skin_lines[1].startswith("ps_r11 = (ps_r9 * ") or "inversesqrt" not in skin_lines[1]:
        raise SystemExit("skin assign: " + skin_lines[1])
    print("PASS a8d77142de1c0470 nrm")
    for line in skin_lines:
        print(" ", line)
    if abs(legacy_z() - 1.0) < 1e-3:
        raise SystemExit("legacy scale accidentally 1")
    print("PASS legacy z %.6f is not the spec value 1" % legacy_z())

    notes = glsl_compile("a8d", glsl)
    items = [(
        "skin",
        c_statements(skin_lines),
        "r9", (0.0, 0.0, 1.0, 1.0), "r11", "xyzw", (0.0, 0.0, 1.0, 1.0),
    )]
    for (name, src, mask, expected), rec in zip(meta, records[1:]):
        if "error" in rec:
            raise SystemExit("%s: %s" % (name, rec["error"]))
        if "normalize(" in rec["glsl"]:
            raise SystemExit(name + " still uses normalize()")
        lines = nrm_lines(rec["glsl"])
        items.append((name, c_statements(lines), "r1", src, "r0", mask, expected))
        notes += glsl_compile(name, rec["glsl"])
    for note in notes:
        print(note)
    compile_oracle(items)
    print("translator", tool)
    return 0


if __name__ == "__main__":
    sys.exit(main())
