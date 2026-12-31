"""Build the Android stage: generated x86 C for all lifted modules plus the
Win32 HLE host, compiled with the NDK clang and linked into either a
command-line executable (adb shell bring-up) or the shared library for the APK.
--abi arm32 builds Thumb-2 armeabi-v7a into build/arm32 (identity guest mappings).
The default remains arm64, build/arm64.

Objects are reused only when the source, every header the generated code can
see, the compiler and the options are byte-identical (SHA-256 fingerprint).
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import time

# Keep local imports available under python -I (isolated game-input tooling).
sys.path.insert(0, str(Path(__file__).resolve().parent))
import ts2_extender_patches
import castaway_drag_sites
import shader_support
import object_reuse
import register_sync

ROOT = Path(__file__).resolve().parents[1]
MODULES = ("sims2", "ijl15")
# Castaway (SimsCS) joins when its lifter report exists.
_CASTAWAY_REPORT = ROOT / "generated/castaway-x86/report.json"
if _CASTAWAY_REPORT.is_file() and "--no-castaway" not in sys.argv:
    MODULES = ("sims2", "ijl15", "castaway")
CASTAWAY_NATIVE_CPS = frozenset(int(pc, 0) for pc in json.loads(
    (ROOT / "config/Castaway.json").read_bytes()).get("resolver_native_entries", []))
def default_ndk() -> Path:
    # ANDROID_NDK wins; the Windows default must not raise when LOCALAPPDATA is unset
    # (tools import this module on hosts that have neither variable; the .exe toolchain
    # routing below is unchanged). Fallback order: ANDROID_NDK, %LOCALAPPDATA%, ~/AppData/Local.
    override = os.environ.get("ANDROID_NDK")
    if override:
        return Path(override)
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData/Local"))) / "Android/Sdk/ndk/27.2.12479018"


NDK = default_ndk()
TOOLCHAIN = NDK / "toolchains/llvm/prebuilt/windows-x86_64"
CLANG = TOOLCHAIN / "bin/clang.exe"
CLANGXX = TOOLCHAIN / "bin/clang++.exe"
API = 29
# The APK's minSdkVersion (Android 8.0). The generated objects keep the API 29 target (their
# fingerprints, hours of compilation; they use no thread-local storage and no libc symbol newer
# than API 26: the link below is checked). Host, renderer and glslang objects use emulated TLS,
# because bionic before API 29 refuses a library with a PT_TLS segment, and the library is
# linked against the API 26 system libraries with undefined symbols refused.
MIN_API = 26
EMULATED_TLS = ["-femulated-tls"]
# None: do not annotate. A frozenset is the loaded hot list (cold lifted
# functions are those absent from it). Set from main() before override_source.
HOT_FUNCTIONS = None
CASTAWAY_HOT = None
OLD_PROFILE = "legacy-20261022.profdata"  # stale since the lifter changed; until legacy.profdata exists
CASTAWAY_ONLY = False
REUSE_OBJECTS = None
_COLD_DEF = re.compile(rb"^void (sub_[0-9A-Fa-f]+)\(void\) \{\r?$", re.M)
TARGET = f"aarch64-linux-android{API}"
OUT = ROOT / "build/arm64"
# -ffunction-sections: the link packs the functions the device runs together
# (tools/make_symbol_order.py), which needs each in a section of its own.
COMMON = ["--target=" + TARGET, "-fno-strict-aliasing", "-fwrapv", "-fvisibility=hidden", "-fPIC",
          "-ffp-contract=off", "-fno-math-errno", "-g0", "-ffunction-sections"]
# The ring of the last function entries (RECOMP_TRACE: what a trap or fatal
# signal dumps) costs a load and two stores at every call; --trace builds it.
# One default-off switch for every edition/ABI; flags enter object fingerprints.
DENSITY_FLAGS = ["-DRECOMP_DENSITY=1"] if os.environ.get("RECOMP_DENSITY") == "1" else []

def register_sync_flags():
    """Modes 0/1 differ only in staged C; runtime diagnostics are modes 2/3."""
    return ["-DRECOMP_REG_SYNC=0"] if register_sync.mode() in ("0", "1") else register_sync.compile_flags()


def density_runtime_flags(abi):
    # Thumb identity mode needs its zero-delta startup contract. ARM64's
    # extra reservation belongs only to the experimental displacement mode.
    return (["-DRECOMP_DENSITY_RUNTIME=1"] if DENSITY_FLAGS and
            (abi == "arm32" or os.environ.get("RECOMP_DENSITY_DISP") == "1") else [])

GENERATED_FLAGS = COMMON + ["-O2", "-w", "-DRECOMP_GENERATED_CODE", "-Iandroid/runtime"] + DENSITY_FLAGS + register_sync_flags()
HOST_FLAGS = COMMON + ["-O2", "-std=gnu11", "-Wall", "-Wno-unused-function", "-Wno-unused-variable",
                       "-DRECOMP_TRACE", "-Iandroid/runtime", "-Iandroid/host"] + density_runtime_flags("arm64")
# MojoShader (zlib), pinned in dependencies.json; only the profiles the host uses.
MOJO_DIR = "reference/mojoshader"
MOJO_SOURCES = ["mojoshader.c", "mojoshader_common.c", "mojoshader_assembler.c", "mojoshader_preprocessor.c",
                "mojoshader_lexer.c", "profiles/mojoshader_profile_common.c", "profiles/mojoshader_profile_glsl.c",
                "profiles/mojoshader_profile_d3d.c", "profiles/mojoshader_profile_bytecode.c"]
MOJO_FLAGS = COMMON + ["-O2", "-w", "-DMOJOSHADER_FLIP_RENDERTARGET", "-DMOJOSHADER_DEPTH_CLIPPING",
                       "-DSUPPORT_PROFILE_HLSL=0", "-DSUPPORT_PROFILE_ARB1=0", "-DSUPPORT_PROFILE_ARB1_NV=0",
                       "-DSUPPORT_PROFILE_METAL=0", "-DSUPPORT_PROFILE_SPIRV=0", "-DSUPPORT_PROFILE_GLSPIRV=0",
                       "-DSUPPORT_PROFILE_GLSL120=0", "-I" + MOJO_DIR, "-Iandroid/runtime"]


# The native renderers (android/render, s2r_internal.h): the port's Direct3D 9
# front end draws through OpenGL ES 3.2 or Vulkan 1.1 instead of the old
# Direct3D 9 -> GLES translation (d3d9_gl.c) and DXVK. A game shader the
# build-time library lacks is translated on the device by the same translator
# (s2r_translate.c over MojoShader); Vulkan compiles its GLSL with glslang
# (s2r_glslang.cpp, glslang 11.11 from the pinned NDK's shaderc sources,
# without HLSL and the C interface). The builtin shaders (ff, present) are
# embedded as GLSL (render_builtins below) for a session without the library.
RENDER_DIR = ROOT / "android/render"
RENDER_GEN = OUT / "gen"
GLSLANG = NDK / "sources/third_party/shaderc/third_party/glslang"
GLSLANG_SOURCES = [
    "glslang/GenericCodeGen/CodeGen.cpp", "glslang/GenericCodeGen/Link.cpp",
    "glslang/MachineIndependent/attribute.cpp", "glslang/MachineIndependent/Constant.cpp",
    "glslang/MachineIndependent/glslang_tab.cpp", "glslang/MachineIndependent/InfoSink.cpp",
    "glslang/MachineIndependent/Initialize.cpp", "glslang/MachineIndependent/Intermediate.cpp",
    "glslang/MachineIndependent/intermOut.cpp", "glslang/MachineIndependent/IntermTraverse.cpp",
    "glslang/MachineIndependent/iomapper.cpp", "glslang/MachineIndependent/limits.cpp",
    "glslang/MachineIndependent/linkValidate.cpp", "glslang/MachineIndependent/parseConst.cpp",
    "glslang/MachineIndependent/ParseContextBase.cpp", "glslang/MachineIndependent/ParseHelper.cpp",
    "glslang/MachineIndependent/PoolAlloc.cpp", "glslang/MachineIndependent/propagateNoContraction.cpp",
    "glslang/MachineIndependent/reflection.cpp", "glslang/MachineIndependent/RemoveTree.cpp",
    "glslang/MachineIndependent/Scan.cpp", "glslang/MachineIndependent/ShaderLang.cpp",
    "glslang/MachineIndependent/SpirvIntrinsics.cpp", "glslang/MachineIndependent/SymbolTable.cpp",
    "glslang/MachineIndependent/Versions.cpp", "glslang/MachineIndependent/preprocessor/PpAtom.cpp",
    "glslang/MachineIndependent/preprocessor/PpContext.cpp", "glslang/MachineIndependent/preprocessor/Pp.cpp",
    "glslang/MachineIndependent/preprocessor/PpScanner.cpp", "glslang/MachineIndependent/preprocessor/PpTokens.cpp",
    "glslang/OSDependent/Unix/ossource.cpp", "OGLCompilersDLL/InitializeDll.cpp",
    "SPIRV/GlslangToSpv.cpp", "SPIRV/InReadableOrder.cpp", "SPIRV/Logger.cpp", "SPIRV/SpvBuilder.cpp",
    "SPIRV/SpvPostProcess.cpp", "SPIRV/SpvTools.cpp", "SPIRV/disassemble.cpp", "SPIRV/doc.cpp",
]
# The builtin shaders in s2r_shaderlib.h order: file, fragment stage.
RENDER_BUILTINS = (("ff.vert", 0), ("ff.frag", 1), ("present.vert", 0), ("present.frag", 1))


def spec_lists():
    """X(id, NAME) entries of s2r_spec.h by list (in, vs, ps, ff_vs, ff_ps), as tools/build_shaderlib.py reads them."""
    text = (RENDER_DIR / "s2r_spec.h").read_text(encoding="utf-8").replace("\\\n", " ")
    stage = re.search(r"#define S2R_FF_STAGE_SPEC\(X, s, b\)(.*)", text).group(1)
    lists = {}
    for key, macro in (("in", "S2R_SPEC_IN"), ("vs", "S2R_SPEC_VS"), ("ps", "S2R_SPEC_PS"),
                       ("ff_vs", "S2R_SPEC_FF_VS"), ("ff_ps", "S2R_SPEC_FF_PS")):
        body = re.search(rf"#define {macro}\(X\)(.*)", text).group(1)
        entries = [(int(n), name) for n, name in re.findall(r"X\((\d+), (\w+)\)", body)]
        for st, b in re.findall(r"S2R_FF_STAGE_SPEC\(X, (\d+), (\d+)\)", body):
            for k, name in re.findall(r"X\(b \+ (\d+), (\w+)##s\)", stage):
                entries.append((int(b) + int(k), name + st))
        lists[key] = entries
    return lists


def c_literal(text):
    out = []
    for line in text.split("\n"):
        out.append('"' + line.replace("\\", "\\\\").replace('"', '\\"') + '\\n"')
    return "\n    ".join(out)


def render_builtins():
    """build/arm64/gen/s2r_builtins.inc: each builtin as the OpenGL ES body (the #pragma s2r_spec
    lines dropped: the values come as #define lines) and the Vulkan source (#version 450, the
    lines become specialization constants), the same texts tools/build_shaderlib.py compiles."""
    lists = spec_lists()

    def vulkan(body):
        def declare(match):
            return "".join(f"layout(constant_id = {n}) const int {name} = 0;\n" for n, name in lists[match.group(1)])
        body = re.sub(r"#pragma s2r_spec (\w+)\n", declare, body)
        return body if body.startswith("#version") else "#version 450\n" + body

    gles, vk = [], []
    for name, _ in RENDER_BUILTINS:
        body = (RENDER_DIR / "shaders" / name).read_text(encoding="utf-8").replace("\r\n", "\n")
        gles.append(None if body.startswith("#version") else re.sub(r"#pragma s2r_spec \w+\n", "", body))
        vk.append(vulkan(body))
    text = ["/* Generated by tools/build_android.py from android/render/shaders: do not edit. */"]
    text.append("static const int s2r_builtin_pixel[] = { " + ", ".join(str(p) for _, p in RENDER_BUILTINS) + " };")
    text.append("static const char *const s2r_builtin_gles_text[] = {")
    text += [("    " + c_literal(g) + ",") if g is not None else "    0," for g in gles]
    text.append("};")
    text.append("static const char *const s2r_builtin_vulkan_text[] = {")
    text += ["    " + c_literal(v) + "," for v in vk]
    text.append("};")
    RENDER_GEN.mkdir(parents=True, exist_ok=True)
    out = RENDER_GEN / "s2r_builtins.inc"
    data = "\n".join(text) + "\n"
    if not out.is_file() or out.read_text(encoding="utf-8") != data:
        out.write_text(data, encoding="utf-8", newline="\n")
    return out


def glslang_build_info():
    """glslang/build_info.h from the template, as glslang's build_info.py writes it."""
    template = (GLSLANG / "build_info.h.tmpl").read_text(encoding="utf-8")
    header = RENDER_GEN / "glslang/build_info.h"
    text = (template.replace("@major@", "11").replace("@minor@", "11").replace("@patch@", "0")
            .replace("@flavor@", ""))
    header.parent.mkdir(parents=True, exist_ok=True)
    if not header.is_file() or header.read_text(encoding="utf-8") != text:
        header.write_text(text, encoding="utf-8")
    return header


# Lifted functions the host implements natively (android/host/*.c). Their
# generated definitions are compiled from a patched copy as <name>_lifted, so
# every call and the dispatch table bind to the native version while the host
# can still run the lifted body for differential checks.
NATIVE_OVERRIDES = (
    "sub_A0C3FD0A",  # copied shipped-data mask setter capture wrapper (copied_data_flag.c)
    "sub_A08248A3", "sub_A0CC3940", "sub_A0CC2E80", "sub_A0B035E0", "sub_A0B0DD40",  # sims2_userdata.c: startup inputs / original parser error recovery
    "sub_A0C0F2B2",   # explicit pack choices filter merged EP9 catalogue definitions (sims2_pack_catalog.c)
    "sub_A0614501",   # no startup "pack removed" modals for launcher-disabled packs (sims2_pack_catalog.c)
    "sub_A0265D0D", "sub_A07DDD90",  # lowered height-enabled objects: anchor room light group (sims2_shims.c)
    "sub_A01B8D75", "sub_A01EA190", "sub_A024FB30", "sub_A02E63A0", "sub_A0362A10",
    "sub_A05F982C", "sub_A05FA6E6", "sub_A05FB453", "sub_A06B1356", "sub_A0BC6360",  # TS2 Extender
    "sub_A06CF346", "sub_A06EFF84",  # TS2 Extender Open for Business uniform fix
    "sub_A0C78B10",  # TS2 Extender Lua libraries
    "sub_A0649404",   # original options radio binder: display-specific FPS choices
    "sub_A0680D8B",   # keep the selected object orientation through purchase

    "sub_A05C089B",   # launcher intro skip covers the EA clip and main movie
    "sub_A03582A0", "sub_A035A1B0", "sub_A035AB10",  # camera identity before the first touch
    "sub_A0B4C1B0",   # common camera update: refresh touch camera identity after Options reuse
    "sub_A0A656F0",   # viewer perspective: hor+ (sims2_aspect.c)
    "sub_A035EC70",   # observe CAS focus before the authored widescreen camera nudge
    "sub_A035EC55",   # actual notification-interface thunk (lifted handler is inlined)

    "sub_A0ACB780",   # UI-only Reset: remove duplicate material parse, retain GPU buffers and later scene rebind (sims2_patches.c)
    "sub_A0039752",   # guarded D3DX RGBX row quantizer; exact lifted fallback (sims2_fast.c)
    "sub_A003AA9F",   # guarded D3DX A8 row quantizer; exact lifted fallback (sims2_fast.c)
    "sub_A00390A6",   # guarded D3DX R8G8B8 row quantizer; exact lifted fallback (sims2_rgb24.c)
    "sub_A003F972", "sub_A003FA24",  # exact BGRA/BGRX expansion (sims2_pixels.c)
    "sub_A07445B1",  # exact fixed-point MMX convolution (sims2_pixels.c)
    "sub_A0084173",   # D3DX BC1 (DXT1) block encoder, bit-exact; lifted fallback (sims2_bc1.c)
    "sub_A06815D7",   # hold an owned object's position until explicit touch preview
    "sub_A067D8A4",   # initial object preview uses its undo record's exact WorldLocation
    "sub_A067D1BD",   # touch object rotation is explicit, never the original mouse-drag facing
    "sub_A09CC369",   # QFS/RefPack decoder: native forward byte copies (sims2_fast.c)
    "sub_A09AB1A0",   # guarded DBPF resource index; unknown layouts use the lifted query
    "sub_A08264A0",   # Sims2EP9.exe: CRT memcpy/memmove (android/host/crt_native.c)
    "sub_A08281E0",   # CRT memset
    "sub_A0831280",   # CRT strlen
    "sub_A0C52180",   # crashpad::CrashpadClient::StartHandler (android/host/sims2_patches.c)
    "sub_A01C906A",   # cRZTimer: publish the host's fixed QPC and TSC rates (kernel32.c)
    "sub_A0145325",   # cGZCOM unique ID: borrow the next second instead of sleeping for it (sims2_patches.c)
    "sub_A01453AB",   # cGZCOM unique IDs in bulk: the same (sims2_patches.c)
    "sub_A064B9C7",   # Graphics Options: allow shadow choices in every scene (sims2_patches.c)
    "sub_A064ADC6",   # Graphics Apply: report live shadow properties/backend state (sims2_patches.c)
    "sub_A01BF515",   # cGZPropertySetString::SetProperty: the port's settings (android/host/sims2_settings.c)
    "sub_A0156260",   # Android IME bytes use the original input handler's UTF-8 branch (sims2_shims.c)
    "sub_A064CB41",   # Graphics/Performance Options controller refresh: + its property bindings (sims2_settings.c)
    "sub_A08B8390",   # renderer UI scale: the port already scales the logical desktop (sims2_settings.c)
    "sub_A08B8600",   # original sprite sampler sees physical UI magnification without changing layout
    "sub_A08C2670", "sub_A08C2840", "sub_A08C27E0",   # original font Begin/Draw/End with a render-only high-resolution glyph cache
    "sub_A08BB970",   # map high-resolution glyph pixels into their original logical ink rectangle
    "sub_A090A94E",   # release weak-keyed glyph copies before original font destruction
    "sub_A090C0AF",   # opt-in tracing of the CPU font/cache path (sims2_ui_quality.c)
    "sub_A08C58C0",   # full-alpha atlas for high-density fonts (sims2_ui_quality.c)
    "sub_A09713BE",   # window-manager UI scale, including pointer coordinates (sims2_settings.c)
    "sub_A0B429B0",   # opt into regular interface layouts without changing the view size
    "sub_A05CA399",   # clamp the pie menu in logical coordinates (sims2_settings.c)
    "sub_A05E01E5",   # original CAS paint keeps the bounded native window pan before child painting
    "sub_A0972F48",   # modal dialogs: temporarily fit fixed layouts (sims2_settings.c)
    "sub_A07B4096",   # lot-card family bitmap: same idle admission as the family bin
    "sub_A05D8ED0", "sub_A05DBD1C",   # cancel thumbnail requests before window-procedure detach
    "sub_A072A65B",   # thumbnail manager request: log every render and its reason, peek at stored records
    "sub_A07588F7",   # CAS thumbnail queue: one counted item per submitted frame
    "sub_A0648ADF",   # options categories: temporarily fit fixed layouts (sims2_settings.c)
    "sub_A064785E",   # options resize: keep the fit through category reconstruction (sims2_settings.c)
    "sub_A06491B9",   # whole options panel visibility: balance the temporary fit (sims2_settings.c)
    "sub_A0647521",   # options destructor: release the temporary fit (sims2_settings.c)
    "sub_A06195A1",   # CAS constructor: fit the fixed editor layout (sims2_settings.c)
    "sub_A061A2F9",   # CAS destructor: restore the requested scale (sims2_settings.c)
    "sub_A0619442", "sub_A061A29D",   # Build UI mode lifetime: touch context
    "sub_A06194E1", "sub_A061A2CB",   # Buy UI mode lifetime: touch context
    "sub_A0619A89", "sub_A061A67F",   # Live UI mode lifetime: touch context
    "sub_A0619C09", "sub_A061A796",   # Neighborhood UI mode lifetime: touch context
    "sub_A0619E26", "sub_A061A919",   # Options UI mode lifetime: allow its category buttons on a lot
    "sub_A0619F86", "sub_A061A9F2",   # Rewards UI mode: same touch controls as Buy, original reward currency
    "sub_A060AFF1", "sub_A0609486",   # Bon Voyage framing window open/close for touchscreen shutter
    "sub_A0973692", "sub_A0973E55",   # Native UI manager lifetime: main-thread touch queries
    "sub_A05BDFD7", "sub_A05BE0F2",   # Actual scene viewport attach/detach: touch ownership
    "sub_A076C5EB", "sub_A076CABE",   # Native active tool handler lifetime: touch profile
    "sub_A07495DA",   # selected catalog details open only through a long hold (sims2_tooltip.c)
    "sub_A0B46E90",                  # Actual nTSSG camera clamp: read-only zoom diagnostics
    "sub_A0769278",   # neighborhood chooser attach: fit its fixed layout (sims2_settings.c)
    "sub_A0769B01",   # neighborhood chooser detach: restore the requested scale (sims2_settings.c)
    "sub_A076662A",   # chooser destructor: release any remaining fit (sims2_settings.c)
    "sub_A05C0B82",   # game loading window attach: fit its fixed layout (sims2_settings.c)
    "sub_A05C0C89",   # game loading window detach: restore the requested scale (sims2_settings.c)
    "sub_A05BE74D",   # cTSWinProcLotIntro: fit the visible loading window through detach (sims2_settings.c)
    "sub_A0C47EFC", "sub_A0C471DA", "sub_A0C46C58",   # asynchronous town-load fit through original completion/failure
    "sub_00E82C71",   # Castaway neighborhood step machine: same step-6 failure exit as sub_A0C471DA (sims2_settings.c)
    "sub_A0C44B8C", "sub_A0C42D84", "sub_A0C42483",   # asynchronous lot-load fit through original completion/failure
    "sub_A05BE5B5",   # cTSWinProcLotIntro steps: note how long a step waits for the animation (sims2_loading.c)
    "sub_A05C00B3",   # cTSWinProcLotIntro per frame: post a step held for a short slice of it (sims2_loading.c)
    "sub_A07B7B27",   # lot information card show: fit the fixed preview (sims2_settings.c)
    "sub_A07B6484",   # lot information card hide: restore the requested scale (sims2_settings.c)
    "sub_A07B6F59",   # lot information refresh: retain fit during hide/show (sims2_settings.c)
    "sub_A07B2A6F",   # lot information destructor: release any remaining fit (sims2_settings.c)
    "sub_A0931546",   # the window tree's search by ID, shared walk (android/host/sims2_base_window.c)
    "sub_A07253D0",   # UI name tree lookup, with lifted fallback (sims2_fast.c)
    "sub_A014189B",   # uint32 hash-table lookup, with native bucket traversal (sims2_fast.c)
    "sub_A0ADFAE0",   # material parameter name vector and MSVC small-string selection (sims2_fast.c)
    "sub_A052F900",   # object/person bounded word attributes (sims2_fast.c)
    "sub_A0144C35",   # uint32 red-black tree lookup, without guest iterators (sims2_fast.c)
    "sub_A015DC50",   # tree iterator successor, with native parent/child traversal (sims2_fast.c)
    "sub_A017FC00",   # unchanged pipeline application; exact dirty/changed-program fallback (sims2_fast.c)
    "sub_A01BEFFF",   # a name's offset in a packed name table (property sets), with libc strlen (sims2_fast.c)
    "sub_A01BF191",   # the same, adding an absent name (sims2_fast.c)
    "sub_A01D5B50",   # persistence filename buckets: per-lookup original locale snapshot (sims2_fast.c)
    "sub_A01EC080",   # Russian fallback for shipped University catalog descriptions (sims2_shims.c)
    "sub_A09187BE",   # guarded font-parser substring search with native first-byte skipping (sims2_fast.c)
    "sub_A0845760", "sub_A0896960",  # exact ASCII compare / compression prefix (sims2_load.c)
    "sub_A0845799",   # CRT _stricmp: ASCII folding, also under the game's locale (sims2_fast.c)
    "sub_A08287A0",   # CRT strchr (SSE2 form): libc strchr (sims2_fast.c)
    "sub_A08318B0", "sub_A0828340", "sub_A08413C0",   # CRT strncmp, memchr, strcspn (crt_native.c)
    "sub_A08212F0",   # std::find over bytes (__std_find_trivial_impl, SSE2/AVX2 forms) (crt_native.c)
    "sub_A001E89E",   # D3DXAssembleShader: repeat statistics around the lifted body (sims2_shaderasm.c)
    "sub_A0229E45",   # a job queue's pump: no spinning on an empty queue (sims2_fast.c)
    "sub_A0806C00", "sub_A0809E60",   # scans over the lot's walls: far ones are dropped natively (sims2_walls.c)
    "sub_A07E28D0", "sub_A07E4680", "sub_A07DDC40",   # level and height of the ground under a point (sims2_ground.c)
    # EA SND's PC output driver without DirectSound: the mixer renders into the
    # AAudio low-latency FIFO at the device rate (sims2_audio.c, audio.c).
    "sub_A00E9ACB",   # SND driver probe: stereo output
    "sub_A00E9C68",   # SND driver open: device rate, mixer, native output
    "sub_A00E98CB",   # SND driver close
    "sub_A00E9931",   # SND output latency: FIFO and device queue
    "sub_A00E9E0D",   # SND fill: render to the FIFO's high-water mark
    "sub_A00EA0DD",   # SND service thread: mixes on the output's demand
    "sub_A00EF830",   # SND four-point interpolation: shared scalar-compatible cubic
)
NATIVE_OVERRIDES += ("sub_A0931A81",)  # CAS containers: visible-child input shape for picking and message routing
if "castaway" in MODULES:
    NATIVE_OVERRIDES += ("sub_004CF42D", "sub_004CAA1E", "sub_004CD4F2")  # shared owned-preview guards: direct and virtual entry
    NATIVE_OVERRIDES += ("sub_00CFF4DA", "sub_01053B20", "sub_010538A0", "sub_00CB2E80", "sub_0105FA18")  # sims2_userdata.c
    NATIVE_OVERRIDES += ("sub_00E82673", "sub_00E825B0", "sub_00E83F41", "sub_00E83D44", "sub_00E84097")  # CS loading picture
    NATIVE_OVERRIDES += ("sub_00E87FF9",)  # copied shipped-data mask setter capture wrapper (copied_data_flag.c)
    NATIVE_OVERRIDES += ("sub_00E4FFE3", "sub_0050AF70", "sub_0050AC19")  # CS graphics bindings / persistence
    NATIVE_OVERRIDES += ("sub_01070E5C", "sub_01071024", "sub_01070C5C", "sub_01070CC2",
                         "sub_01071217", "sub_010714E7", "sub_01077650")
    NATIVE_OVERRIDES += ("sub_00708A93", "sub_00708B5B", "sub_00709813")  # CS manager lifetime / modal messages
    NATIVE_OVERRIDES += ("sub_006CA77E",)  # CS UI traversal and canvas flush
    NATIVE_OVERRIDES += ("sub_00593C11",)  # CS full-backbuffer scene/postprocessing inside UI traversal
    NATIVE_OVERRIDES += ("sub_006CA0FB",)  # CS action-icon painting respects original cinematic camera programs
    NATIVE_OVERRIDES += ("sub_006D6DCB",)  # CS bitmap paint: the menu backdrop covers the whole UI root
    NATIVE_OVERRIDES += ("sub_00DC36F2",)  # CS shares the exact native BC1 encoder (sims2_bc1.c)
    NATIVE_OVERRIDES += ("sub_0092C320", "sub_00708CC1", "sub_00592668")  # CS canvas and inverse mouse transform
    NATIVE_OVERRIDES += ("sub_005AF7F1",)  # CS product card opens on a hold, not on every catalog tap
    NATIVE_OVERRIDES += ("sub_005DC506", "sub_005D1482")  # CS Buy/Build and neighborhood tool points: screen pixels
    NATIVE_OVERRIDES += ("sub_00932F60", "sub_00932B30", "sub_00933420", "sub_009367D0", "sub_00E26408")  # CS font Begin/End/Draw/atlas/dtor
    NATIVE_OVERRIDES += ("sub_00E25114",)  # opt-in CPU font/cache path tracing
    NATIVE_OVERRIDES += ("sub_0092F290",)  # full-alpha atlas for high-density fonts
    NATIVE_OVERRIDES += ("sub_004C7274", "sub_004C6B63", "sub_004C6518", "sub_004C62B4")  # CS drag / attachment
    NATIVE_OVERRIDES += ("sub_00E53162", "sub_0040FB70", "sub_00E4AFF0")  # CS service lifetimes through CRT teardown
    NATIVE_OVERRIDES += ("sub_00E50A21", "sub_00779080", "sub_00692ED0", "sub_0062145A")
    NATIVE_OVERRIDES += ("sub_00D89BE1", "sub_00D8AF2E", "sub_00D89535")
    NATIVE_OVERRIDES += ("sub_00D069A6", "sub_00D00BFA")  # guarded hot CRT thread data / ASCII folding
    NATIVE_OVERRIDES += ("sub_00D148B0", "sub_00E50BFE")  # exact loading comparisons (sims2_load.c)
    NATIVE_OVERRIDES += ("sub_006CB7EF",)  # CS window tree lookup by ID
    NATIVE_OVERRIDES += ("sub_006CC0A6",)  # guarded pure timer lookup phase; original helper retained
    NATIVE_OVERRIDES += ("sub_00F402B0",)  # CS UI-only Reset: retain material definitions, recreate buffers
    NATIVE_OVERRIDES += ("sub_0058E1C0", "sub_0058E485", "sub_00614B31")  # CS movies / selected-island single tap
    NATIVE_OVERRIDES += ("sub_009DC970",)  # CS neighbourhood camera constructor
    NATIVE_OVERRIDES += ("sub_009DE1D0", "sub_009DD5F0")  # CS live and buy/build lot cameras
    NATIVE_OVERRIDES += ("sub_00CAF050", "sub_00CEC210")  # material command lookup and parsing
    NATIVE_OVERRIDES += ("sub_00CFF130", "sub_00D006B0", "sub_00CFFC90", "sub_00CFF0A0", "sub_00D03730",
                         "sub_00D04A80", "sub_00D05190", "sub_00CFFD48")
    NATIVE_OVERRIDES += ("sub_00F1A4D0", "sub_009D9640")  # projection and CAS focus observer (sims2_aspect.c)
    NATIVE_OVERRIDES += ("sub_00566BE1",)  # CAS post-layout child anchoring (sims2_cas_layout.c)
    NATIVE_OVERRIDES += ("sub_006C886B",)  # CAS containers: visible-child input shape for picking and message routing


# With RECOMP_LOCAL_REGS a lifted body works on local copies of the
# registers, which go back to the globals around every call, tail, yield and
# exit (recomp_types.h RECOMP_REGS_OUT/IN). Each body copies only the
# registers its code names: one that never touches ebx leaves it in g_ebx, and
# one that uses xmm0-xmm2 keeps three SSE registers in a local copy instead of
# the whole file (generated code indexes it only by constants); a register it
# does not name cannot change under it, so the global stays exact. Comments
# (each line's x86 text) do not count; PUSHAD/POPAD name all eight and the
# call macros esp. A body that uses the x87 stack keeps its window pointer
# (recomp_types.h g_stp) in a local the same way. The generated sources stay
# shared with the Windows build; these definitions go before each body in the
# Android copy.
FUNCTION_START = re.compile(rb"^void sub_\w+\(void\) \{\r?$", re.M)   # generated files use CRLF
FUNCTION_END = re.compile(rb"\n\}\r?\n")
FUNCTION_ENTER = re.compile(rb"\bRECOMP_ENTER\((0x[0-9A-Fa-f]+u?)\)")
COMMENT = re.compile(rb"/\*.*?\*/", re.S)
GPR_NAME = re.compile(rb"\b(eax|ecx|edx|ebx|esp|esi|edi|ebp)\b")
XMM_NAME = re.compile(rb"\b_xmm\b")
XMM_INDEX = re.compile(rb"\b_xmm\[([0-7])\]")
X87_NAME = re.compile(rb"\b(_st|g_st|g_st_i64|_fp_top|fp_push|fp_pop|fp_xch|fp_push_i64|void_fpu_remainder)\b")
GPRS = (b"eax", b"ecx", b"edx", b"ebx", b"esp", b"esi", b"edi", b"ebp")


def register_macros(gprs, xmm, x87, caller):
    """The register transfer definitions for a body naming `gprs` and `xmm`
    (and the x87 stack if `x87`)."""
    xmm_out = b", ".join(b"g_xmm[%d] = l_xmm[%d]" % (i, i) for i in xmm) or b"(void)0"
    xmm_in = b", ".join(b"l_xmm[%d] = g_xmm[%d]" % (i, i) for i in xmm) or b"(void)0"
    locals_ = b" ".join(b"uint32_t l_%s = g_%s;" % (r, r) for r in gprs)
    out = b", ".join([b"g_%s = l_%s" % (r, r) for r in gprs] + [b"RECOMP_XMM_OUT()", b"RECOMP_X87_OUT()"])
    in_ = b", ".join([b"l_%s = g_%s" % (r, r) for r in gprs] + [b"RECOMP_XMM_IN()", b"RECOMP_X87_IN()"])
    return (b"#undef RECOMP_CALLER_VA\n#define RECOMP_CALLER_VA " + caller + b"\n"
            b"#undef _xmm\n#undef RECOMP_XMM_OUT\n#undef RECOMP_XMM_IN\n#undef RECOMP_REGS_LOCALS\n"
            b"#undef RECOMP_REGS_OUT\n#undef RECOMP_REGS_IN\n#undef g_st\n#undef RECOMP_X87_OUT\n#undef RECOMP_X87_IN\n" +
            (b"#define g_st l_stp\n#define RECOMP_X87_OUT() (g_stp = l_stp)\n#define RECOMP_X87_IN() (l_stp = g_stp)\n"
             if x87 else b"#define g_st g_stp\n#define RECOMP_X87_OUT() ((void)0)\n#define RECOMP_X87_IN() ((void)0)\n") +
            (b"#define _xmm l_xmm\n" if xmm else b"#define _xmm g_xmm\n") +
            b"#define RECOMP_XMM_OUT() (" + xmm_out + b")\n#define RECOMP_XMM_IN() (" + xmm_in + b")\n"
            b"#define RECOMP_REGS_LOCALS " + locals_ + b"\n"
            b"#define RECOMP_REGS_OUT() (" + out + b")\n#define RECOMP_REGS_IN() (" + in_ + b")\n")


def body_registers(body):
    """The integer and SSE registers a lifted body's code names, and whether
    it uses the x87 stack."""
    code = COMMENT.sub(b" ", body)
    if b"PUSHAD(" in code or b"POPAD(" in code:
        gprs = GPRS
    else:
        named = set(GPR_NAME.findall(code))
        if b"RECOMP_CALL(" in code or b"RECOMP_ICALL(" in code:
            named.add(b"esp")
        gprs = tuple(r for r in GPRS if r in named)
    indices = XMM_INDEX.findall(code)
    xmm = tuple(range(8)) if len(indices) != len(XMM_NAME.findall(code)) else tuple(sorted({int(i) for i in indices}))
    return gprs, xmm, bool(X87_NAME.search(code))


def safe_quit_sites(text, name):
    sites = {
        "sims2_A0C38000.c": (
            b"void s2_lot_quit_dialog(void);",
            b"RECOMP_CALL(sub_A0C2F1E8); /* 0xA0C3BED9:",
            b"RECOMP_CALL(s2_lot_quit_dialog); /* 0xA0C3BED9:", 1),
        "sims2_A0C40000.c": (
            b"void s2_lot_write_path_finished(unsigned);",
            b"MEM32(esi + 0x10) = eax; /* 0xA0C4694C:",
            b"s2_lot_write_path_finished(esi);\n    MEM32(esi + 0x10) = eax; /* 0xA0C4694C:", 2),
        "sims2_A0C30000.c": (
            b"void s2_normal_save_finished(void);",
            b"ecx = MEM32(ebp + 0xC); /* 0xA0C360DB:",
            b"RECOMP_CALL(s2_normal_save_finished);\n    ecx = MEM32(ebp + 0xC); /* 0xA0C360DB:", 2),
    }
    if name not in sites:
        return text
    declaration, old, new, count = sites[name]
    if text.count(old) != count:
        raise ValueError(f"{name}: save/quit site changed")
    return declaration + b"\n" + text.replace(old, new)


def pie_menu_null_sites(text, name):
    if name != "sims2_A05C0000.c":
        return text
    newline = b"\r\n" if b"\r\n" in text else b"\n"
    load = b"    eax = MEM32(eax + 0xC); /* 0xA05C7F39: mov eax, dword ptr [eax + 0xc] */" + newline
    if text.count(load) != 2:
        raise ValueError(f"{name}: expected two pie-menu map value loads")
    # Both overlapping entries write the key to the out pointer on this path.
    return text.replace(load, load + b"    if (eax == 0) goto L_A05C8033;" + newline)


def localize_registers(text):
    parts, pos = [], 0
    for match in FUNCTION_START.finditer(text):
        end = FUNCTION_END.search(text, match.end())
        if not end or match.start() < pos:
            continue
        body = text[match.end():end.end()]
        if re.fullmatch(rb'\s*void_castaway_enter_static\(0x[0-9A-F]+u\);\s*\}\s*', body):
            parts += [text[pos:match.start()], match.group(0), body]
            pos = end.end()
            continue
        entries = FUNCTION_ENTER.findall(COMMENT.sub(b" ", body))
        if len(entries) != 1:
            raise ValueError(f"expected one literal RECOMP_ENTER in {match.group(0)!r}, got {len(entries)}")
        gprs, xmm, x87 = body_registers(body)
        init = (b"\n    xmm_t l_xmm[8]; " + b" ".join(b"l_xmm[%d] = g_xmm[%d];" % (i, i) for i in xmm)) if xmm else b""
        if x87:
            init += b"\n    double *l_stp = g_stp;"
        parts += [text[pos:match.start()], register_macros(gprs, xmm, x87, entries[0]), match.group(0), init, body]
        pos = end.end()
    return b"".join(parts + [text[pos:]]) if parts else text


def prefetch_particles(text):
    """Warm the next particle in the two measured linked-list loops."""
    sites = {
        b"void sub_A0BB6830(void) {": (b"L_A0BB7AA0:", b"MEM32(edi + 0x14)"),
        b"void sub_A0BBDD50(void) {": (b"L_A0BBE771:", b"MEM32(MEM32(MEM32(ebp - 0x30) + 0x74) + 0x14)"),
    }
    # Keep the new guard in a helper: a call leaves each large body's
    # instrumentation hash and trained branch counts intact.
    helper = b"""static inline __attribute__((always_inline)) void prefetch_particle(uint32_t node, uint32_t head)
{
    uint32_t next = MEM32(node);
    /* A non-sentinel successor is a live 12-byte node; only hint its payload. */
    if (next != head && next >= 0x10000u && next <= 0xFFFDFFF4u)
        __builtin_prefetch((const void *)ADDR(MEM32(next + 8)), 0, 3);
}

"""
    parts, pos = [], 0
    for match in FUNCTION_START.finditer(text):
        site = sites.get(match.group(0).rstrip(b"\r"))
        if site is None:
            continue
        end = FUNCTION_END.search(text, match.end())
        if end is None:
            raise ValueError("unterminated particle body")
        body = text[match.end():end.end()]
        label, head = site
        newline = b"\r\n" if b"\r\n" in body else b"\n"
        anchor = label + newline
        if body.count(anchor) != 1:
            raise ValueError(f"expected one particle prefetch site {label!r}")
        hint = b"    prefetch_particle(esi, " + head + b");" + newline
        parts += [text[pos:match.start()], helper.replace(b"\n", newline) if not parts else b"",
                  text[match.start():match.end()], body.replace(anchor, anchor + hint, 1)]
        pos = end.end()
    return b"".join(parts + [text[pos:]]) if parts else text


def skip_startup_intro(text):
    """Use GameLoad's original input-skip path for the Android main intro."""
    for match in FUNCTION_START.finditer(text):
        if match.group(0).rstrip(b"\r") != b"void sub_A05C0D83(void) {":
            continue
        end = FUNCTION_END.search(text, match.end())
        if end is None:
            raise ValueError("unterminated GameLoad startup body")
        body = text[match.end():end.end()]
        newline = b"\r\n" if b"\r\n" in body else b"\n"
        anchor = b"L_A05C11F9:" + newline
        if body.count(anchor) != 1:
            raise ValueError("expected one GameLoad main-intro state 6")
        # State 6 checks this exact key-skip latch before opening the main
        # intro. Keep its original branch/cleanup and the PGO control flow.
        skip = (b"    /* Android: request the original main-intro key-skip path. */" + newline +
                b"    s2_intro_latch(ebx);" + newline)
        return b"extern void s2_intro_latch(unsigned int owner);\n" + text[:match.end()] + body.replace(anchor, anchor + skip, 1) + text[end.end():]
    return text


def default_neighborhood_flythrough_off(text):
    """Use the camera's existing no-flythrough path unless explicitly enabled."""
    for match in FUNCTION_START.finditer(text):
        if match.group(0).rstrip(b"\r") != b"void sub_A0361370(void) {":
            continue
        end = FUNCTION_END.search(text, match.end())
        if end is None:
            raise ValueError("unterminated camera-effects initialization body")
        body = text[match.end():end.end()]
        newline = b"\r\n" if b"\r\n" in body else b"\n"
        anchor = (b"L_A036161D:" + newline +
                  b"    MEM32(ebp + (-0x28)) = 0xA0D9C670u; /* 0xA036161D: mov dword ptr [ebp - 0x28], 0xa0d9c670 */" + newline +
                  b"    MEM8(ebp + (-0x24)) = (uint8_t)(1); /* 0xA0361624: mov byte ptr [ebp - 0x24], 1 */")
        if body.count(anchor) != 1:
            raise ValueError("expected one absent neighborhood-flythrough default")
        # The preceding property-exists branch preserves explicit true/false.
        replacement = anchor.replace(b"(uint8_t)(1); /* 0xA0361624", b"(uint8_t)(0); /* 0xA0361624")
        return text[:match.end()] + body.replace(anchor, replacement, 1) + text[end.end():]
    return text


def touch_camera_hover_guard(text):
    """Reuse StandardAction's held-input path during touch camera navigation."""
    marker = b"void sub_A068C624(void) {"
    if marker not in text:
        return text
    if text.count(marker) != 1:
        raise ValueError("duplicate StandardAction input handler")
    start = text.index(marker)
    end = FUNCTION_END.search(text, start)
    if end is None:
        raise ValueError("unterminated StandardAction input handler")
    body = text[start:end.end()]
    newline = b"\r\n" if b"\r\n" in body else b"\n"
    anchor = b"L_A068D4EA:" + newline
    if body.count(anchor) != 1:
        raise ValueError("StandardAction hover branch layout changed")
    # The original event-3/10 branch already skips this work for held input.
    # Preserve its point update, normal clicks and exact shared return path.
    check = b"    if(s2_touch_camera_hover_active())goto L_A068D4F5;" + newline
    declaration = b"extern int s2_touch_camera_hover_active(void);" + newline
    return declaration + text[:start] + body.replace(anchor, anchor + check, 1) + text[end.end():]


def native_cs_blend_rows(text):
    """Keep the original MMX function/yields, replacing only safe whole rows."""
    marker = b"void sub_00CE17D0(void) {"
    if marker not in text: return text
    if text.count(marker) != 1: raise ValueError("duplicate CS bitmap blend body")
    start = text.index(marker); end = FUNCTION_END.search(text, start)
    if end is None: raise ValueError("unterminated CS bitmap blend body")
    body = text[start:end.end()]
    newline = b"\r\n" if b"\r\n" in body else b"\n"
    anchor = b"L_00CE181D:" + newline
    entry = anchor + b"    _mm[0] = (uint64_t)(uint32_t)(MEM32(ecx + eax)); /* 0x00CE181D: movd mm0, dword ptr [ecx + eax] */"
    exit_ = b"L_00CE1843:" + newline + b"    _flag_a = (uint32_t)(ecx); _flag_b = (uint32_t)(esi);"
    if body.count(entry) != 1 or body.count(exit_) != 1:
        raise ValueError("CS MMX bitmap blend loop layout changed")
    hook = (b"    if (s2_cs_blend_mode > 0 && (!recomp_yield_hook || (g_backedges < RECOMP_YIELD_EVERY && ((0u-eax)>>2) < RECOMP_YIELD_EVERY-g_backedges))) {" + newline +
            b"    RECOMP_REGS_OUT();" + newline +
            b"    if (s2_cs_blend_row()) { RECOMP_REGS_IN(); _flag_k=FK_ADD; _flag_a=0xfffffffcu; _flag_b=4; _cf=1; goto L_00CE1843; }" + newline +
            b"    RECOMP_REGS_IN(); }" + newline)
    body = body.replace(anchor, anchor + hook, 1)
    return b"extern int s2_cs_blend_row(void), s2_cs_blend_mode;" + newline + text[:start] + body + text[end.end():]


def native_normal_map_rows(text, castaway=False, sites=None):
    """D3DXComputeNormalMap's pixel and height loops run natively: android/host/sims2_normalmap.c
    computes the row and leaves the loop's state, or returns 0 and the lifted loop runs.
    sites: the addresses in Pet Stories or Life Stories (map_stories_kernels.normal_map_sites)."""
    stories, castaway = sites is not None, castaway or sites is not None
    if stories:
        pass
    elif castaway:
        sites = b"00D3D3AE 00D3D891 00D3DC21 00D3D838 00D3D888 0x1199500 0x1199500"
    else:
        sites = b"A001D884 A001DD67 A001E0F7 A001DD0E A001DD5E (-0x5F25FC18) 0xa0da03e8"
    sites = dict(zip(b"owner pixel pixel_end height height_end operand address".split(), sites.split()))
    marker = (b"void sub_%(owner)s(void) {" % sites)
    if marker not in text and (stories or not castaway):
        return text
    if text.count(marker) != 1:
        raise ValueError("duplicate D3DXComputeNormalMap body")
    start = text.index(marker)
    end = FUNCTION_END.search(text, start)
    if end is None:
        raise ValueError("unterminated D3DXComputeNormalMap body")
    body = text[start:end.end()]
    newline = b"\r\n" if b"\r\n" in body else b"\n"
    anchor = (b"L_%(pixel)s:" % sites) + newline
    entry = anchor + (b"    fp_push(*(float*)&MEM32(%(operand)s)); /* 0x%(pixel)s: fld dword ptr [%(address)s] */" % sites)
    exit_ = (b"L_%(pixel_end)s:" % sites) + newline + (b"    PUSH32(esp, MEM32(ebp + (-0x20))); /* 0x%(pixel_end)s: push dword ptr [ebp - 0x20] */" % sites)
    if body.count(entry) != 1 or body.count(exit_) != 1:
        raise ValueError("D3DXComputeNormalMap pixel loop layout changed")
    # After the loop the only live state is ebx (= the width) and its last compare.
    hook = (b"    RECOMP_REGS_OUT();" + newline +
            b"    if (s2_normal_map_row()) { RECOMP_REGS_IN(); _flag_k = FK_CMP; _flag_a = _flag_b = ebx; _cf = 0; " +
            (b"goto L_%(pixel_end)s; }" % sites) + newline +
            b"    RECOMP_REGS_IN();" + newline)
    # debug.s2.normalmap=check: the lifted loop ran after a native trial; compare their states.
    check = (b"    if (s2_normal_map_pending) { RECOMP_REGS_OUT(); s2_normal_map_check(_flag_k, _flag_a, _flag_b, _cf); "
             b"RECOMP_REGS_IN(); }" + newline)
    body = body.replace(anchor, anchor + hook, 1)
    body = body.replace((b"L_%(pixel_end)s:" % sites) + newline, (b"L_%(pixel_end)s:" % sites) + newline + check, 1)
    # The height row of the row below, right after its reader returns.
    heights_at = (b"    RECOMP_FLAGS_IN();" + newline +
                  (b"    eax = MEM32(ebp + (-0x4C)); /* 0x%(height)s: mov eax, dword ptr [ebp - 0x4c] */" % sites))
    heights_exit = (b"L_%(height_end)s:" % sites) + newline
    if body.count(heights_at) != 1 or body.count(heights_exit) != 1:
        raise ValueError("D3DXComputeNormalMap height row layout changed")
    heights = (b"    RECOMP_FLAGS_IN();" + newline +
               b"    RECOMP_REGS_OUT();" + newline +
               (b"    if (s2_normal_map_heights()) { RECOMP_REGS_IN(); goto L_%(height_end)s; }" % sites) + newline +
               b"    RECOMP_REGS_IN();" + newline +
               heights_at[len(b"    RECOMP_FLAGS_IN();" + newline):])
    body = body.replace(heights_at, heights, 1)
    body = body.replace(heights_exit, heights_exit + b"    if (s2_normal_map_heights_pending) { RECOMP_REGS_OUT(); "
                        b"s2_normal_map_heights_check(); RECOMP_REGS_IN(); }" + newline, 1)
    declarations = (b"extern int s2_normal_map_row(void), s2_normal_map_pending;" + newline +
                    b"extern void s2_normal_map_check(unsigned int, unsigned int, unsigned int, unsigned int);" + newline +
                    b"extern int s2_normal_map_heights(void), s2_normal_map_heights_pending;" + newline +
                    b"extern void s2_normal_map_heights_check(void);" + newline)
    if castaway:
        for name in (b"s2_normal_map_row(", b"s2_normal_map_heights("):
            declarations = declarations.replace(name, b"s2_cs_" + name[3:])
            body = body.replace(name, b"s2_cs_" + name[3:])
    return declarations + text[:start] + body + text[end.end():]


X87_CONTROL_LOAD = re.compile(rb"(_fpu_cw = MEM16\([^;\n]*\))(; /\* 0x[0-9A-F]+: fldcw )")
X87_STATE_LOAD = re.compile(rb"(lift32_env\(ADDR\([^;\n]*\), [01], 1, [01], 0x[0-9A-F]+u\);)")


def x87_control_word(text):
    """Bit 6 of the x87 control word is always 1 in a processor, whatever fldcw, fldenv or frstor loaded.

    The C runtime's _controlfp loads 023F; a processor reads that back as 027F. sin, cos, acos, floor and
    some thirty more test (word & 7F) == 7F before their SSE2 code and took the slow x87 fallback instead.
    The bit is set on every load, so every later store (also fnstenv, fnsave and the native rows that keep
    the word) has it. The rest of the runtime starts with 027F and never clears it."""
    text = X87_CONTROL_LOAD.sub(rb"\1 | 0x40u\2", text)
    return X87_STATE_LOAD.sub(rb"\1 _fpu_cw |= 0x40u;", text)


def native_light_loops(text):
    """The two loops that choose an object's lights run natively: android/host/sims2_lights.c does the whole
    loop and leaves its lists, or returns 0 and the lifted loop runs."""
    for owner, entry, exit_, call in ((b"A0AA2F40", b"A0AA3262", b"A0AA3378", b"s2_lights_changed"),
                                      (b"A0AA0130", b"A0AA02A6", b"A0AA039C", b"s2_lights_all")):
        marker = b"void sub_%s(void) {" % owner
        if marker not in text:
            continue
        if text.count(marker) != 1:
            raise ValueError("duplicate light choice body")
        start = text.index(marker)
        end = FUNCTION_END.search(text, start)
        if end is None:
            raise ValueError("unterminated light choice body")
        body = text[start:end.end()]
        newline = b"\r\n" if b"\r\n" in body else b"\n"
        enter, leave = b"L_%s:" % entry + newline, b"L_%s:" % exit_ + newline
        if body.count(enter) != 1 or body.count(leave) != 1:
            raise ValueError("light choice loop layout changed")
        body = body.replace(enter, enter + b"    RECOMP_REGS_OUT(); if (%s()) { RECOMP_REGS_IN(); goto L_%s; }" % (call, exit_) + newline)
        # debug.s2.lights=check: the lifted loop ran after a native trial; compare the lists.
        body = body.replace(leave, leave + b"    if (s2_lights_pending) { RECOMP_REGS_OUT(); s2_lights_check(); }" + newline)
        text = (b"extern int %s(void), s2_lights_pending;" % call + newline + b"extern void s2_lights_check(void);" + newline +
                text[:start] + body + text[end.end():])
    return text


DOT_INLINE_CALLS = (0xA0AF26A9, 0xA0AF2739, 0xA0AF2754, 0xA0AF2841, 0xA0AF2856, 0xA0AF286B)
# Keep the rare x87 recenter branches outside the caller's pre-inlining CFG,
# preserving its trained PGO hash while clang still inlines the helper.
DOT_INLINE_HELPER = b'''static inline __attribute__((always_inline)) double *dot_inline_push(double *sp, double value)
{
    if (__builtin_expect(sp == g_stbuf, 0)) sp += fp_recentre_by(sp);
    --sp;
    unsigned p=(g_fpu_top_bias-(unsigned)X87_DEPTH(sp))&7;
    if (((g_fpu_tw>>(2*p))&3)!=3) { --g_fp_bias; g_fpu_top_bias=(g_fpu_top_bias-1)&7; }
    g_fpu_tw &= ~(3u<<(2*p)); lift32_clear_c1();
    sp[0] = value;
    X87_SHADOW(sp)[0] = 0;
    return sp;
}

'''


def inline_dot(text, callee=None):
    """Inline the exact float4 leaf at six measured A0AF25A0 call sites."""
    marker = b"void sub_A0AF25A0(void) {"
    if marker not in text:
        return text
    crlf = b"\r\n" in text
    text = text.replace(b"\r\n", b"\n")
    if callee is None:
        source = (GENERATED / "sims2-x86/sims2_A01A0000.c").read_bytes().replace(b"\r\n", b"\n")
        first = source.index(b"void sub_A01A6840(void) {")
        callee = source[first:source.index(b"\n}\n", first) + 3]
    callee = callee.replace(b"\r\n", b"\n")
    # The common non-DOS RET lowering also checks computed returns. At these
    # exact inline sites PUSH32 writes RECOMP_RETADDR and this checked leaf
    # never modifies that slot. Accept only that exact epilogue substitution;
    # keep the original whole-leaf hash guard for every arithmetic instruction.
    dot_ret_old = b"    RECOMP_FLAGS_OUT(); esp += 4; { RECOMP_REGS_OUT(); return; } /* 0xA01A6884: ret  */"
    dot_ret_new = b"    { uint32_t _rt = MEM32(esp); esp += 4; RECOMP_FLAGS_OUT(); if (_rt != RECOMP_RETADDR) RECOMP_RET_JUMP(_rt); { RECOMP_REGS_OUT(); return; } } /* 0xA01A6884: ret  */"
    checked_callee = callee.replace(dot_ret_new, dot_ret_old, 1) if callee.count(dot_ret_new) == 1 else callee
    if hashlib.sha256(checked_callee).hexdigest() != "37248e73b518dd252148842585b577f31d052f0ef85b841b442d14817ccfd862":
        raise ValueError("changed original dot leaf")
    if text.count(marker) != 1:
        raise ValueError("duplicate dot caller")
    start = text.index(marker)
    end = text.index(b"\n}\n", start) + 3
    body = text[start:end]
    first = callee.index(b"    ecx = MEM32(esp + 0x4);")
    last = callee.index(dot_ret_new if dot_ret_new in callee else dot_ret_old, first)
    arithmetic = callee[first:last]
    old_push = b"    fp_push(*(float*)&MEM32(esp + 0x4));"
    if arithmetic.count(old_push) != 1:
        raise ValueError("changed dot x87 result")
    arithmetic = arithmetic.replace(old_push,
        b"    g_st = dot_inline_push(g_st, *(float*)&MEM32(esp + 0x4));")
    if re.search(rb"\b(_cf|_flag_\w*|RECOMP_CALL|RECOMP_ICALL|goto)\b", arithmetic):
        raise ValueError("dot is no longer a straight-line leaf")
    for address in DOT_INLINE_CALLS:
        old = (f"    RECOMP_CALL(sub_A01A6840); /* 0x{address:08X}: call 0xa01a6840 */\n"
               "    RECOMP_FLAGS_IN();").encode()
        if body.count(old) != 1:
            raise ValueError(f"changed/missing dot site {address:08X}")
        # Preserve the guest return/argument writes, diagnostics and global
        # flags. The leaf reads no GPR/XMM bank or guest callback, so those
        # stay in the caller's locals instead of being packed around a call.
        new = (b"    /* Exact leaf inline: retain the guest return slot and argument overwrite. */\n"
               b"    PUSH32(esp, RECOMP_RETADDR);\n"
               b"    RECOMP_FLAGS_OUT();\n"
               b"    g_cur_func = 0xA01A6840u;\n"
               b"#ifdef RECOMP_TRACE\n"
               b"    g_enter_trace[g_enter_idx++ & (RECOMP_ENTER_SIZE - 1)] = 0xA01A6840u;\n"
               b"#endif\n" + arithmetic +
               b"    esp += 4;\n"
               b"    g_cur_func = 0xA0AF25A0u;")
        body = body.replace(old, new)
    if body.count(b"RECOMP_CALL(sub_A01A6840)"):
        raise ValueError("unexpected extra dot site")
    result = text[:start] + DOT_INLINE_HELPER + body + text[end:]
    return result.replace(b"\n", b"\r\n") if crlf else result




# `jmp [reg*4 + table]` reaches its target through the body's `_ljump`
# switch over guest addresses; with a few hundred sparse cases clang emits a
# binary search (the script VM's opcode dispatch spent most of its time
# there). Each such jump gets a dense switch over the table index built from
# the jump table in the image the code was lifted from (clang lowers it to a
# table of its own); an index past it, or an entry that is not a label of the
# body, still goes through the address switch. Not `goto *` over a table of
# label addresses: clang 18 (NDK r27) dropped a destination from such an
# indirectbr's successors, so liveness and AArch64 Redundant Copy Elimination
# saw a block with one predecessor and deleted the `eax = 0` the table entry
# relied on: the CRT memcmp returned a code address for equal 32-byte buffers.
# Capstone prints a displacement at or above 0x80000000 as a negative number
# (Sims2EP9.exe lives at 0xA0000000): `MEM32(eax * 4 + (-0x5FBE8AE0))`.
JUMP_TABLE = re.compile(rb"\{ _itail_tgt = \(uint32_t\)\(MEM32\((e[a-d]x|e[sd]i|ebp|esp) \* 4 \+ "
                        rb"(?:0x([0-9A-F]{8})|\(-0x([0-9A-F]{1,8})\))\)\); goto _ljump; \}")
LABEL = re.compile(rb"^L_([0-9A-F]{8}):", re.M)
MODULE_IMAGES = {"sims2": "generated/input/Sims2EP9.exe", "ijl15": "generated/input/ijl15.dll",
                 "castaway": "generated/input/SimsCS.exe"}


class Image:
    """A PE image's bytes by virtual address (the lifted, possibly rebased, copy)."""
    def __init__(self, path):
        data = Path(path).read_bytes()
        pe = int.from_bytes(data[0x3C:0x40], "little")
        count = int.from_bytes(data[pe + 6:pe + 8], "little")
        optional = pe + 24
        self.base = int.from_bytes(data[optional + 28:optional + 32], "little")
        table = optional + int.from_bytes(data[pe + 20:pe + 22], "little")
        self.sections = []
        for i in range(count):
            at = table + 40 * i
            vsize, va, raw_size, raw = (int.from_bytes(data[at + o:at + o + 4], "little") for o in (8, 12, 16, 20))
            self.sections.append((self.base + va, max(vsize, raw_size), raw, raw_size))
        self.data = data
        self.sha256 = hashlib.sha256(data).hexdigest()

    def u32(self, va):
        for start, size, raw, raw_size in self.sections:
            if start <= va and va + 4 <= start + size:
                offset = va - start
                return int.from_bytes(self.data[raw + offset:raw + offset + 4], "little") if offset + 4 <= raw_size else 0
        return None


_images = {}


# Another release (tools/lift_release.py) builds from generated/<release>/
# into build/arm64-<release>; set by --release.
GENERATED = ROOT / "generated"
RELEASE = None


def module_image(module):
    """The image a generated module was lifted from, checked against its report."""
    if module not in _images:
        image = Image(ROOT / MODULE_IMAGES[module])
        report = json.loads((GENERATED / f"{module}-x86/report.json").read_text())
        expected = report.get("sha256")
        if expected and expected != image.sha256:
            raise SystemExit(f"{module}: image {MODULE_IMAGES[module]} does not match report.json")
        _images[module] = image
    return _images[module]


def direct_jump_tables(text, image):
    parts, pos = [], 0
    for match in FUNCTION_START.finditer(text):
        end = FUNCTION_END.search(text, match.end())
        if not end or match.start() < pos:
            continue
        body = text[match.end():end.end()]
        if b"  _ljump:" not in body or not JUMP_TABLE.search(body):
            continue
        labels = {int(label, 16) for label in LABEL.findall(body)}
        if len(labels) > 2000:
            # Bodies labelled at nearly every instruction (the CRT's memcpy
            # family: 112 tables, ~5,000 labels) took clang over ten minutes
            # with label tables; they keep the switch.
            continue
        low, high = min(labels), max(labels)

        def table_jump(jump):
            register = jump.group(1)
            table = int(jump.group(2), 16) if jump.group(2) else (-int(jump.group(3), 16)) & 0xFFFFFFFF
            targets = []
            while len(targets) < 1024:
                target = image.u32(table + 4 * len(targets))
                if target is None or not low <= target <= high:
                    break
                targets.append(target)
            if not targets:
                return jump.group(0)
            cases = b" ".join(b"case %du: goto L_%08X;" % (i, t) for i, t in enumerate(targets) if t in labels)
            return (b"{ uint32_t _jx = %s; _itail_tgt = (uint32_t)(MEM32(%s * 4 + 0x%08Xu)); "
                    b"switch (_jx) { %s default: goto _ljump; } }" % (register, register, table, cases))

        parts += [text[pos:match.end()], JUMP_TABLE.sub(table_jump, body)]
        pos = end.end()
    return b"".join(parts + [text[pos:]]) if parts else text


# (call text, injected return address, lifted callee that executes the ret).
# The address is a host tag. It is safe when that callee's ret returns natively,
# or when the host puts 0xDEAD0000 back before the lifted body (Castaway rets
# dispatch any other value). tools/check_ui_sampling_returns.py enforces this.
UI_SAMPLING_RETURN_SITES = (
    (b"    RECOMP_CALL(sub_A08B8390); /* 0xA08B874C: call 0xa08b8390 */", b"0xA08B8751u", "sub_A08B8390"),
    (b"    RECOMP_ICALL(MEM32(esi + 0x78)); /* 0xA08C2BCC: call dword ptr [esi + 0x78] */", b"0xA08C2BCFu", "sub_A08BB970"),
    (b"    RECOMP_ICALL(MEM32(edx + 0x78)); /* 0x00933792: call dword ptr [edx + 0x78] */", b"0x00933795u", "sub_009367D0"),
)


def ui_sampling_return_sites(text):
    """Retain original return addresses at the guarded UI call sites."""
    for call, address, _callee in UI_SAMPLING_RETURN_SITES:
        if call not in text:
            continue
        if text.count(call) != 1:
            raise SystemExit("UI sampling call site is not unique")
        text = text.replace(call, b'#pragma push_macro("RECOMP_RETADDR")\n#undef RECOMP_RETADDR\n'
            b'#define RECOMP_RETADDR ' + address + b'\n' + call + b'\n#pragma pop_macro("RECOMP_RETADDR")', 1)
    return text


def resource_enumeration_source(local_xmm=True):
    """A separate clone keeps the original enumeration's PGO name and object intact."""
    if RELEASE is not None or "sims2" not in available_modules():
        return None
    source = GENERATED / "sims2-x86/sims2_A09A8000.c"
    text = source.read_bytes()
    match = re.search(rb"^void sub_A09AC040\(void\) \{.*?\n\}", text, re.M | re.S)
    if not match:
        raise ValueError("missing original DBPF enumeration")
    body = match.group().replace(b"void sub_A09AC040(void)", b"void sub_A09AC040_native(void)", 1)
    body = body.replace(b"\r\n", b"\n")
    anchor = b"L_A09AC120:\n"
    if body.count(anchor) != 1 or body.count(b"L_A09AC118:\n") != 1 or body.count(b"    RECOMP_REGS_LOCALS") != 1:
        raise ValueError("DBPF enumeration loop layout changed")
    body = body.replace(b"    RECOMP_REGS_LOCALS", b"    uint32_t _skip_try=0;\n    RECOMP_REGS_LOCALS", 1)
    # Physical production-VM/dispatch probes lose on one/two-row buckets.
    # Keep their exact original loop without invoking the guarded helper.
    body = body.replace(b"L_A09AC118:\n", b"L_A09AC118:\n    _skip_try=(edx>esi&&edx-esi>=64);\n", 1)
    injection = b'''L_A09AC120:
#ifndef RECOMP_TRACE
    if(_skip_try){ uint32_t _skipped=s2_resource_skip(esp,ebx,esi,MEM32(esp+0x1C));
      if(_skipped){
        esi+=_skipped*16;ecx=MEM32(esp+0x5C);edx=esp+0x44;eax=MEM32(ebx+4)&0xFFFFFF00u;
        _flag_k=FK_CMP;_flag_a=esi;_flag_b=MEM32(esp+0x1C);_cf=esi<_flag_b;
        if(esi==_flag_b)goto L_A09AC193;
      }else if(!(recomp_yield_hook&&g_backedges>=RECOMP_YIELD_EVERY-1))_skip_try=0;
    }
#endif
'''
    declarations = b'''#include "recomp_types.h"
void sub_A09A5500(void),sub_A09A37D0(void),sub_A09A5E20(void),sub_A09B2FB0(void),sub_A0824624(void),sub_A01443B0(void),sub_A082A797(void);
void void_lift_trap(uint32_t,const char *);
uint32_t s2_resource_skip(uint32_t,uint32_t,uint32_t,uint32_t);
'''
    result = declarations + body.replace(anchor, injection, 1) + b"\n"
    if local_xmm:
        result = localize_registers(result)
    target = OUT / "native-generated/sims2_resource_enum.c"
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.is_file() or target.read_bytes() != result:
        target.write_bytes(result)
    return target


def msvc_jumps(text):
    """Arm setjmp in the actual caller; keep the original guest CRT on both paths."""
    call = b"RECOMP_CALL(sub_A0C49D20)"
    tail = b"{ _itail_tgt = (uint32_t)(MEM32(edx + 0x14)); goto _ljump; }"
    changed = False

    def owner(match):
        nonlocal changed
        body = match.group(0)
        count = body.count(call)
        if not count:
            return body
        changed = True
        anchor = re.search(rb"    RECOMP_ENTER\([^\n]*\);\r?\n", body)
        if anchor is None:
            raise ValueError("setjmp owner has no register prologue")
        body = body[:anchor.end()] + (b"    const uint32_t _sj_entry = g_esp;\n"
                                     + b"    guest_jmp_frame _sj[%d];\n" % count) + body[anchor.end():]
        for slot in range(count):
            body = body.replace(call, b"RECOMP_MSVC_SETJMP(sub_A0C49D20, _sj[%d])" % slot, 1)
        leave = b"".join(b"void_guest_jmp_leave(&_sj[%d]); " % slot for slot in range(count))
        return body.replace(b"return;", leave + b"return;")

    text = re.sub(rb"\nvoid sub_[A-Fa-f0-9]+(?:_lifted)?\(void\) \{.*?\n\}", owner, text, flags=re.S)
    if tail in text and b"0x56433230u" in text:
        changed = True
        text = text.replace(tail, b"RECOMP_REGS_OUT();\n    void_guest_jmp_try_resume();\n    RECOMP_REGS_IN();\n    " + tail)
    return b'#include "guest_jmp.h"\n' + text if changed else text


def castaway_protection_entries(text):
    """Keep direct compiled references on the verified CPS route too.

    These are the fixed .text bounds of the hash-pinned SimsCS image. The
    Selected .text continuations also use CPS: their push/RET loops otherwise
    grow the C stack once per guest iteration. The configuration is checked
    against the source-backed graph by lift_castaway_resolver.py. The
    normal generated catalog contains speculative functions in its protected
    sections; their symbols remain available, but their bodies cannot bypass
    the verified graph or turn a guest API return into a native C tail return.
    """
    changed = False

    def wrapper(match):
        nonlocal changed
        va = int(match[1], 16)
        if 0x00401000 <= va < 0x01195000 and va not in CASTAWAY_NATIVE_CPS:
            return match[0]
        changed = True
        return (b'\nvoid sub_' + match[1] + b'(void) {\n'
                b'    void_castaway_enter_static(0x' + match[1] + b'u);\n}')

    result = re.sub(rb'\nvoid sub_([0-9A-F]{8})\(void\) \{.*?\n\}', wrapper, text, flags=re.S)
    return b'void void_castaway_enter_static(unsigned int);\n' + result if changed else text


# The lifter walked 007735E0 (xor al,al -> FK_TEST) before the real entry, so
# the entry je was emitted as TEST_Z. The predecessor is the cmp in 0048B13E:
# IID 856C8CF7 compares equal with ZF=1 while (a & b) != 0, and TEST_Z rejects
# it. One owner, one branch. A miss raises; nothing else is rewritten.
_INCOMING_OWNER = re.compile(rb"^void sub_00784049\(void\) \{\r?$", re.M)
_INCOMING_BRANCH = (
    b"    if (TEST_Z(_flag_a, _flag_b)) goto L_00784057; "
    b"/* 0x00784049: je 0x784057 */")
_INCOMING_FIXED = (
    b"    if (recomp_cond_cf(_flag_k, _flag_a, _flag_b, CC_E, _cf)) goto L_00784057; "
    b"/* 0x00784049: je 0x784057 */")


def castaway_save_completion_site(text, filename=None):
    """Observe the original whole-Save result without reading a message layout."""
    if filename != "castaway_00E78000.c":
        return text
    if b"void_files_neighborhood_save_result(" in text:
        raise ValueError("Castaway Save handler was already instrumented")
    header = b"void sub_00E7D85A(void) {"
    if text.count(header) != 1:
        raise ValueError("Castaway Save handler layout changed")
    start = text.index(header)
    end = FUNCTION_END.search(text, start)
    if end is None:
        raise ValueError("Castaway Save handler end is missing")
    body = text[start:end.end()]
    guards = (
        b"MEM8(ebp + (-0x28)) = (uint8_t)(LO8(eax)); /* 0x00E81376: mov byte ptr [ebp - 0x28], al */",
        b"MEM8(ebp + (-0x18)) = (uint8_t)(LO8(eax)); /* 0x00E81385: mov byte ptr [ebp - 0x18], al */",
    )
    eol = b"\r\n" if b"\r\n" in body else b"\n"
    site = (b"    RECOMP_ICALL(MEM32(edx + 0x10)); /* 0x00E8141B: call dword ptr [edx + 0x10] */"
            + eol + b"    RECOMP_FLAGS_IN();")
    if any(body.count(guard) != 1 or text.count(guard) != 1 for guard in (*guards, site)):
        raise ValueError("Castaway whole-Save completion site changed")
    hook = eol.join((b"", b"    RECOMP_REGS_OUT();",
        b'    void_log("[files] CS Save result: result38_ok=%u result4c_ok=%u", (unsigned)MEM8(ebp + (-0x28)), (unsigned)MEM8(ebp + (-0x18)));',
        b"    void_files_neighborhood_save_result(MEM8(ebp + (-0x28)) == 1 && MEM8(ebp + (-0x18)) == 1);",
        b"    RECOMP_REGS_IN();"))
    return (b"void void_files_neighborhood_save_result(int);" + eol
            + b"void void_log(const char *, ...);" + eol + text.replace(site, site + hook, 1))


def castaway_incoming_flag_sites(text, filename=None):
    """Use the incoming lazy flags at sub_00784049's entry je.

    `filename` is accepted and ignored for every other translation unit, so a
    whole-module pass can call this the same way as the other Castaway hooks.
    """
    if filename is not None and filename != "castaway_00780000.c":
        return text
    starts = list(_INCOMING_OWNER.finditer(text))
    if len(starts) != 1:
        if filename == "castaway_00780000.c" or starts:
            raise ValueError(f"sub_00784049 definitions: {len(starts)}")
        return text
    end = re.compile(rb"\n\}\r?\n").search(text, starts[0].end())
    if end is None:
        raise ValueError("sub_00784049 has no closing brace")
    body = text[starts[0].start():end.end()]
    found = body.count(_INCOMING_BRANCH)
    if found != 1 or body.count(b"0x00784049: je") != 1:
        raise ValueError(f"incoming-flag entry 00784049 je 00784057: found {found}")
    label = b"\nL_00784049:\r\n" if b"\nL_00784049:\r\n" in body else b"\nL_00784049:\n"
    if body.count(b"\nL_00784049:") != 1 or not body[body.find(label) + len(label):].startswith(_INCOMING_BRANCH):
        raise ValueError("L_00784049 is not the TEST_Z entry je")
    body = body.replace(_INCOMING_BRANCH, _INCOMING_FIXED, 1)
    return text[:starts[0].start()] + body + text[end.end():]


# Original FF 15 (absolute IAT) and E8 (direct) instructions in the three PEs.
# Preserve the import return PC; direct calls into lifted wrappers must keep
# their sentinel because Castaway uses it to distinguish computed returns.
_HEAP_IAT = (rb"a0d9a1d8|a0d9a0f8|a0d9a3e8|a0d9a134|a0d9a420|"
             rb"11951b0|1195128|11952c8|11951a4|6004d04c")
_HEAP_WRAPPERS = (rb"A00CF717|A01BE421|A0831A6F|A083A371|A08461F2|A0849A00|A0824632|"
                  rb"0040E786|00DE499A|00D025F5|00D02670|00D04436|00D04BB5|00D0DFA9|00D0E334|"
                  rb"6004723C|600494CF|60049B6C|6004A355")
_HEAP_IMPORT_CALL = re.compile(rb"RECOMP_ICALL\(([^\n;]+)\);( /\* 0x([0-9A-F]{8}): call dword ptr "
                               rb"\[0x(?:" + _HEAP_IAT + rb")\] \*/)")
_HEAP_DIRECT_CALL = re.compile(rb"RECOMP_CALL\((sub_(?:" + _HEAP_WRAPPERS + rb"))\);"
                               rb"( /\* 0x([0-9A-F]{8}): call 0x[0-9a-f]+ \*/)")


def heaptrack_calls(text):
    def annotate(match, length, macro):
        pc = int(match[3], 16) + length
        return macro + b"(" + match[1] + b", 0x%08Xu);" % pc + match[2]

    # SimsCS loads LocalAlloc from [01195128] into EDI at 00E6B766.
    for pc in (0x00E6B76C, 0x00E6B79E):
        call = b"RECOMP_ICALL(edi); /* 0x%08X: call edi */" % pc
        text = text.replace(call, b"HT_IMPORT(edi, 0x%08Xu); /* 0x%08X: call edi */" % (pc + 2, pc))
    text = _HEAP_IMPORT_CALL.sub(lambda m: annotate(m, 6, b"HT_IMPORT"), text)
    text = _HEAP_DIRECT_CALL.sub(lambda m: annotate(m, 5, b"HT_DIRECT"), text)
    return text


def load_hot_functions(path):
    """Symbols that stay at -O2. Missing file: one warning, no minsize attributes."""
    global HOT_FUNCTIONS, CASTAWAY_HOT
    path = Path(path)
    if path.resolve() != (ROOT / "build/pgo/hot-functions.txt").resolve():
        raise ValueError("Use the frozen register-sync hot list")
    CASTAWAY_HOT = register_sync.hot_names('CS', ROOT)
    if not path.is_file():
        print("[warn] cold minsize off: build/pgo/hot-functions.txt is missing", flush=True)
        HOT_FUNCTIONS = None
        return
    HOT_FUNCTIONS = register_sync.hot_names("B", ROOT)


def cold_minsize(text, hot):
    """Redeclare cold sub_* definitions with minsize. Definition lines stay intact
    (tools/common_functions.py FUNCTION_START). One block, file newline style,
    directly before the first cold definition."""
    matches = [match for match in _COLD_DEF.finditer(text) if match.group(1).decode("ascii") not in hot]
    if not matches:
        return text
    newline = b"\r\n" if b"\r\n" in text else b"\n"
    seen = set()
    lines = []
    for match in matches:
        name = match.group(1)
        if name in seen:
            continue
        seen.add(name)
        lines.append(b"__attribute__((minsize)) void " + name + b"(void);")
    block = newline.join(lines) + newline
    first = matches[0].start()
    return text[:first] + block + text[first:]


def copied_data_flag_sites(text):
    sites = {
        b"0xA0C412BF": (b"sub_A0C3FD0A", b"MEM32(ebp + 0x5C)"),
        b"0x00E8999F": (b"sub_00E87FF9", b"MEM32(ebp + (-0x130))"),
        b"0x00E1C29F": (b"sub_00E1A042", b"MEM32(ebp + (-0x1A0))"),
        b"0x00DAA8F2": (b"sub_00DA90E6", b"MEM32(ebp + (-0x124))"),
    }
    lines = text.splitlines(keepends=True)
    newline = b"\r\n" if b"\r\n" in text else b"\n"
    current_function = b""
    count = 0
    for index, line in enumerate(lines):
        function = re.match(rb"\s*void (sub_[0-9A-Fa-f]+)(?:_lifted)?\(void\) \{", line)
        if function:
            current_function = function.group(1)
        pc = next((key for key in sites if key in line), None)
        if not pc or b"RECOMP_ICALL" not in line or current_function != sites[pc][0]:
            continue
        if index + 1 >= len(lines) or b"RECOMP_FLAGS_IN();" not in lines[index + 1]:
            raise ValueError("copied-data setter hook moved from its post-call boundary: " + pc.decode())
        lines.insert(index + 2, b"    s2_copied_data_flag_capture(" + sites[pc][1] + b");" + newline)
        count += 1
    if count:
        text = b"void s2_copied_data_flag_capture(unsigned int);" + newline + b"".join(lines)
    return text, count


# Original Apply entry, Yes and No/timeout blocks, then Game, Audio and
# Camera Restore Defaults. Hook the compiled copy only. A failed atomic
# publish takes the same guest rollback as No, with all original locals live.
SETTING_HANDLERS = {
    "sims2":     ("A064ADC6", "A064B4B0", "A064B5E4", "A0650E0D", "A064EC93", "A0652119"),
    "castaway":  ("0050BFA4", "0050C978", "0050C77B", "00506C48", "005096EE", "00504CCE"),
    "petstories":("004FC683", "004FCFA1", "004FCDCF", "004F767B", "004F9F39", "004F5C1F"),
    "lifestories":("004E8FE9", "004E98F8", "004E9729", "004E44EC", "004E6915", "004E2B5D"),
}


# Quality 4 and 3 first set videoCaptureQuality, then videoCaptureAudioOn.
# Legacy shares the second call with other buttons. The guard belongs to
# this invocation, including through that common tail and nested events.
CAMERA_PAIRS = {
    "sims2":      ("A0652A1E", ("A0652E94", "A0652F85"), ("A06531E1", "A0652FB3")),
    "castaway":   ("0050550B", ("00505E85", "00505FBF"), ("00505ED3", "0050600D")),
    "petstories": ("004F6376", ("004F6BE7", "004F6CF7"), ("004F6C22", "004F6D32")),
    "lifestories":("004E329C", ("004E3AD4", "004E3BDE"), ("004E3B0C", "004E3C16")),
}


def camera_pairs(body, entry, module):
    _, quality, audio = CAMERA_PAIRS[module]
    lines = body.splitlines(keepends=True)
    found = set()
    for i, line in enumerate(lines):
        site = next((s for s in quality + audio if b"/* 0x" + s.encode() + b":" in line), None)
        if not site:
            continue
        if site in found or b"RECOMP_ICALL(" not in line or b"RECOMP_FLAGS_IN();" not in lines[i + 1]:
            raise ValueError(f"camera setter moved at {site}")
        found.add(site)
        if site in quality:
            lines[i] = b"    s2_setting_camera_begin(); camera_pair = 1;\n" + line
        else:
            lines[i + 1] += (b"    if (camera_pair) { RECOMP_REGS_OUT(); "
                             b"s2_setting_camera_end(); camera_pair = 0; }\n")
    if len(found) != 4:
        raise ValueError(f"missing camera setters for {module}: {found}")
    return b"".join(lines).replace(entry, entry + b"""
    extern void s2_setting_camera_begin(void);
    extern void s2_setting_camera_end(void);
    int camera_pair = 0;""")


def setting_handlers(text, module):
    if module not in SETTING_HANDLERS:
        return text
    apply, yes, no, *defaults = SETTING_HANDLERS[module]
    first = re.search(rb"\nvoid sub_([0-9A-F]{8})(?:_lifted)?\(void\) \{", text)
    if not first:
        return text
    camera = CAMERA_PAIRS[module][0]
    for name in [apply, *defaults, camera]:
        if int(first[1], 16) >> 15 != int(name, 16) >> 15:
            continue
        entry = b"\nvoid sub_%s(void) {" % name.encode()
        if entry not in text:  # Legacy Apply also has a native shadow logger.
            entry = b"\nvoid sub_%s_lifted(void) {" % name.encode()
        start = text.index(entry)
        end = text.index(b"\n}", start)
        body = text[start:end]
        if name == camera:
            text = text[:start] + camera_pairs(body, entry, module) + text[end:]
            continue
        if body.count(b"RECOMP_RET_JUMP(") != 1 or body.count(b"return;") != 1:
            raise ValueError(f"settings handler exits changed: {name}")
        ret = body.rindex(b"\n", 0, body.index(b"RECOMP_RET_JUMP("))
        body = body[:ret] + b"\n    s2_setting_batch_end();" + body[ret:]
        if name == apply:
            accept, reject = (b"L_" + label.encode() + b":" for label in (yes, no))
            if body.count(accept) != 1 or body.count(reject) != 1 or b"0x53018149u" not in body:
                raise ValueError(f"settings decision changed: {name}")
            body = body.replace(accept, accept + b"\n    if (!s2_setting_batch_decide(1)) goto L_" + no.encode() + b";")
            body = body.replace(reject, reject + b"\n    s2_setting_batch_decide(0);")
        body = body.replace(entry, entry + b"""
    extern void s2_setting_batch_begin(int);
    extern int s2_setting_batch_decide(int);
    extern void s2_setting_batch_end(void);
    s2_setting_batch_begin(%d);""" % (name != apply))
        text = text[:start] + body + text[end:]
    return text


def override_source(source, local_xmm):
    """The file to compile for a generated source and its extra flags: a
    patched copy under build/ when it defines one of NATIVE_OVERRIDES or (with
    local_xmm) a body that uses the SSE file, and with direct jump tables."""
    original = text = source.read_bytes()
    flags = []
    if RELEASE is None:
        if source.name == "recomp_dispatch.c" and "sims2" in available_modules():
            # This virtual method has no direct generated calls. Keep its old
            # symbol/PGO body as the exact OFF control, routing the guest VA here.
            entry = b"{0xA09AC040u, sub_A09AC040}"
            if text.count(entry) != 1:
                raise ValueError("DBPF enumeration dispatch layout changed")
            text = b"void sims2_resource_enumerate(void);\n" + text.replace(entry, b"{0xA09AC040u, sims2_resource_enumerate}", 1)
        elif b"RECOMP_CALL(sub_A09AC040)" in text:
            raise ValueError("DBPF enumeration gained a direct call; update native routing before building")
    for name in NATIVE_OVERRIDES:
        text = text.replace(b"\nvoid %s(void) {" % name.encode(), b"\nvoid %s_lifted(void) {" % name.encode(), 1)
    text, copied_sites = copied_data_flag_sites(text)
    expected_sites = {"sims2_A0C38000.c": 1, "castaway_00E80000.c": 1}.get(source.name)
    if expected_sites is not None and copied_sites != expected_sites:
        raise ValueError(f"copied-data setter hook count changed in {source.name}: {copied_sites}")
    if source.name != "recomp_dispatch.c":
        module = source.parent.name[:-len("-x86")]
        if module == "castaway":
            text = castaway_protection_entries(text)
        if b"goto _ljump; }" in text:
            text = direct_jump_tables(text, module_image(module))
        if module == "castaway":
            if source.name == "castaway_00CE0000.c":
                text = native_cs_blend_rows(text)
            if source.name == "castaway_00D38000.c":
                text = native_normal_map_rows(text, castaway=True)
            if source.name == "castaway_009D0000.c":
                newline = b"\r\n" if b"\r\n" in text else b"\n"
                anchor = newline.join((
                    b"    if (TEST_Z(_flag_a, _flag_b)) goto L_009D7340; /* 0x009D72E0: je 0x9d7340 */",
                    b"L_009D72E2:",
                    b"    MEM32(esp + 0x24) = esi; /* 0x009D72E2: mov dword ptr [esp + 0x24], esi */",
                    b"    MEM8(esp + 0x28) = (uint8_t)(1); /* 0x009D72E6: mov byte ptr [esp + 0x28], 1 */"))
                if text.count(anchor) != 1:
                    raise ValueError("expected one Castaway flythrough default")
                replacement = anchor.replace(b"(uint8_t)(1)", b"(uint8_t)(0)")
                text = (b"void s2_cs_flythrough_default(void);" + newline +
                        text.replace(anchor, replacement + newline + b"    s2_cs_flythrough_default();"))
            text = castaway_save_completion_site(text, source.name)
            patched = castaway_drag_sites.apply(text, source.name)
            if patched is not text:
                text = patched
                flags.append("-Iandroid/host")
            text = ui_sampling_return_sites(text)
        if module == "sims2":
            if RELEASE is None:
                text = ts2_extender_patches.apply(text, source.name)
                if text.startswith(b'#include "sims2_extender.h"'):
                    flags.append("-Iandroid/host")
            if RELEASE is None:
                text = safe_quit_sites(text, source.name)
            text = pie_menu_null_sites(text, source.name)
            text = ui_sampling_return_sites(text)
            text = prefetch_particles(text)
            text = skip_startup_intro(text)
            text = default_neighborhood_flythrough_off(text)
            if RELEASE is None and source.name == "sims2_A07B0000.c":
                call = b"RECOMP_ICALL(MEM32(esi + 0x18)); /* 0xA07B44F5:"
                if text.count(call) != 1:
                    raise ValueError("lot-card family thumbnail call site changed")
                text = b"void s2_defer_card_family_preview(void);\n" + text.replace(
                    call, b"RECOMP_CALL(s2_defer_card_family_preview); /* 0xA07B44F5:", 1)
            if RELEASE is None and source.name == "sims2_A05D8000.c":
                # Leave the title, visibility and selection in the original setter.
                calls = {
                    b"RECOMP_ICALL(MEM32(esi + 0x18)); /* 0xA05D80E9:": b"s2_defer_family_preview",
                    b"RECOMP_CALL(sub_A07444D5); /* 0xA05DA7A3:": b"s2_defer_lot_preview",
                }
                for call, wrapper in calls.items():
                    if text.count(call) != 1:
                        raise ValueError("thumbnail call site changed: " + str(call))
                    text = b"void " + wrapper + b"(void);\n" + text.replace(
                        call, b"RECOMP_CALL(" + wrapper + b"); /*" + call.split(b"/*", 1)[1], 1)
            if RELEASE is None:
                if source.name == "sims2_A0640000.c":
                    # cTSWinProcLivePanel (sub_A0640C90) dereferences the button container it looked up
                    # into [this+0x250] without a check; a failed lookup crashed 0.3.1-dev-test-3 with
                    # SIGSEGV at guest NULL. Leave before the push and keep [this+0x26C] pending.
                    push = b"    PUSH32(esp, edx); /* 0xA0640D2F: push edx */"
                    if text.count(push) != 1:
                        raise ValueError("live panel button container site changed")
                    text = text.replace(push, b"    if (!ecx) goto L_A0640D5F;\n" + push, 1)
                text = touch_camera_hover_guard(text)
                text = native_normal_map_rows(text)
                text = native_light_loops(text)
                if source.name == "sims2_A0670000.c":
                    # Compare the cTSMainToolbar floor around the UCP button handler's setter.
                    call = b"    RECOMP_ICALL(MEM32(edx + 0x6C)); /* 0xA06739F9: call dword ptr [edx + 0x6c] */"
                    if text.count(call) != 1:
                        raise ValueError("expected one UCP floor button call")
                    before = b"    const uint32_t toolbar = esi, old_floor = MEM32(toolbar + 0x34);\n"
                    after = b"\n    if (MEM32(toolbar + 0x34) != old_floor) s2_touch_note_floor_button();"
                    text = b"void s2_touch_note_floor_button(void);\n" + text.replace(
                        call, before + call + after, 1)
            text = inline_dot(text)
            text = msvc_jumps(text)
            if b'#include "guest_jmp.h"' in text:
                if "-Iandroid/host" not in flags:
                    flags.append("-Iandroid/host")
        if module == "castaway":
            text = castaway_incoming_flag_sites(text, source.name)
        text = x87_control_word(text)
        if local_xmm:
            text = localize_registers(text)
        if module in ("sims2", "castaway", "ijl15"):
            text = heaptrack_calls(text)
        text = cache_locks(text, module)
        text = setting_handlers(text, module)
        # Last transform, Legacy lifted modules only. Castaway and the dispatch
        # table stay on the translation-unit -O2 (hot functions keep -O2 via the list).
        if module in ("sims2", "ijl15") and HOT_FUNCTIONS is not None:
            text = cold_minsize(text, HOT_FUNCTIONS)
    from density import transform
    text = transform(text, arm32_identity=CASTAWAY_ONLY)
    if text == original:
        return source, []
    patched = OUT / "patched" / source.parent.name / source.name
    patched.parent.mkdir(parents=True, exist_ok=True)
    if not patched.is_file() or patched.read_bytes() != text:
        patched.write_bytes(text)
    return patched, flags + ["-I" + source.parent.relative_to(ROOT).as_posix()]


# cTSPersistSystem keeps its resource caches under one lock, which every method takes that adds, looks up, removes or
# lists a resource. Only its trim and its flush (functions of a second interface) do not, in all four games, while its
# loader thread adds resources during a load. An insert keeps a place in the hash map while it allocates or rebuilds the
# table, and the trim erased, inserted and looked up in the middle of it: stale table contents followed as nodes (crash
# of 2026-12-27), writes through freed nodes, keys entered twice, a loop in the node list.
# {lifted module: (this - lock, {trim, flush: (first statement under the lock, first after it, cache calls)},
#                  (cache's own trim, resource->Release(), the statement after it))}
CACHE_LOCKS = {
    "sims2": (0x20, {"A01DF160": ("A01DF199", "A01DF1CF", "0x5C"), "A01DEF30": ("A01DEF69", "A01DEF8D", "0x44")},
              ("A01FB870", "A01FBAD6", "A01FBADE")),
    "castaway": (0x1C, {"007102E0": ("0071030E", "00710341", "0x5C"), "00710260": ("0071028E", "007102B2", "0x44")},
                 ("00734420", "00734670", "00734677")),
    "petstories": (0x1C, {"006F51F0": ("006F521E", "006F5251", "0x5C"), "006F5170": ("006F519E", "006F51C2", "0x44")},
                   ("00718E50", "007190A0", "007190A7")),
    "lifestories": (0x1C, {"006C0F10": ("006C0F3E", "006C0F71", "0x5C"), "006C0E90": ("006C0EBE", "006C0EE2", "0x44")},
                    ("006E35A0", "006E37F0", "006E37F7")),
}


def cache_locks(text, module):
    """Trim and flush take the manager's lock around the cache calls and let go of it while a resource is released:
    destructors may want other locks, and nothing of the map is kept there (android/host/threads.c, s2_cache_*)."""
    if module not in CACHE_LOCKS:
        return text
    distance, managers, (trim, release, released) = CACHE_LOCKS[module]
    first = re.search(rb"\nvoid sub_([0-9A-F]{8})(?:_lifted)?\(void\) \{", text)
    for va in (*managers, trim):    # a unit holds the functions of 32 KB: one that lost its function is an error, not a skip
        if first and int(first[1], 16) >> 15 == int(va, 16) >> 15 and not re.search(rb"\nvoid sub_%s(?:_lifted)?\(void\) \{" % va.encode(), text):
            raise ValueError("resource cache function sub_%s is missing" % va)
    native = "{ RECOMP_REGS_OUT(); %s; RECOMP_REGS_IN(); }   /* cache_locks */"
    lock = native % "extern void s2_cache_%%s(uint32_t); s2_cache_%%s(esi - 0x%Xu)" % distance
    for va, (first, after, slot) in managers.items():
        text = guarded_calls(text, va, first, after, slot, 3, lock % ("lock", "lock"), lock % ("unlock", "unlock"))
    return guarded_calls(text, trim, release, released, "0x8", 1,
                         native % "extern uint32_t s2_cache_release(void); cache_lock = s2_cache_release()",
                         native % "extern void s2_cache_released(uint32_t); s2_cache_released(cache_lock)",
                         "uint32_t cache_lock = 0;   /* cache_locks */")


def guarded_calls(text, va, first, after, slot, count, before, behind, declaration=None):
    """Put a statement before the one at first and one before that at after, with exactly count virtual calls between."""
    head = re.search(rb"\nvoid sub_%s(?:_lifted)?\(void\) \{\r?\n" % va.encode(), text)
    if not head:
        return text
    body = text[head.start():re.compile(rb"\n\}\r?\n").search(text, head.end()).start()]
    start, end = (re.findall(rb"\n    [^\n]*/\* 0x%s: " % pc.encode(), body) for pc in (first, after))
    enter = re.findall(rb"\n    RECOMP_ENTER\(0x%su\);\r?\n" % va.encode(), body)
    call = re.compile(rb"RECOMP_ICALL\(MEM32\(e[a-d]x \+ %s\)\);" % slot.encode())
    if len(start) != 1 or len(end) != 1 or len(enter) != 1 or b"s2_cache_" in body:
        raise ValueError("resource cache function sub_%s changed" % va)
    start, end = body.index(start[0]) + 1, body.index(end[0]) + 1
    held = body[start:end]
    if len(call.findall(held)) != count or len(call.findall(body)) != count or b"return;" in held:
        raise ValueError("resource cache calls of sub_%s changed" % va)
    newline = b"\r\n" if enter[0].endswith(b"\r\n") else b"\n"
    before, behind = (b"    " + line.encode() + newline for line in (before, behind))
    changed = body[:start] + before + held + behind + body[end:]
    if declaration:
        changed = changed.replace(enter[0], enter[0] + b"    " + declaration.encode() + newline, 1)
    return text[:head.start()] + changed + text[head.start() + len(body):]


def default_profile():
    """The trained profile of Legacy and Castaway (their function names are disjoint), or None."""
    for name in ("legacy.profdata", OLD_PROFILE):
        if (ROOT / "build/pgo" / name).is_file():
            if name == "legacy.profdata":
                import stories_pgo_transfer
                return stories_pgo_transfer.directory(ROOT) / name
            return ROOT / "build/pgo" / name
    return None


NO_OUTLINER_FLAGS = ["-mllvm", "-enable-machine-outliner=never"]
NO_UNWIND_FLAGS = ["-fno-asynchronous-unwind-tables", "-fno-unwind-tables"]


def profile_flags(profile, abi):
    # The profile's digest joins the flags, so objects follow a new profile.
    flags = ["-fprofile-instr-use=" + Path(profile).as_posix(), "-DVOID_PGO_PROFILE_" + sha_file(profile)[:16]]
    if abi == "arm64" and Path(profile).name != OLD_PROFILE:
        # Blocks the training never ran go to a section of their own. A lifted function is
        # several KB and mostly such blocks: the hot half then fits the instruction caches.
        flags += ["-fsplit-machine-functions"]
    return flags


def production_flags(abi, profile):
    """GENERATED_FLAGS as main() leaves them for a default build with the hot list; for the object probes of the checks."""
    return (GENERATED_FLAGS + NO_OUTLINER_FLAGS + (NO_UNWIND_FLAGS if abi == "arm64" else []) +
            ["-DRECOMP_LOCAL_REGS", "-DRECOMP_PLAIN_MEMORY"] + (profile_flags(profile, abi) if profile else []))


def sync_registers(prepared, args):
    """tools/register_sync.py over the hot bodies, when it is switched on. Whole-program, so it runs between the
    per-file transforms and the removal of the shared functions. {staged source: rewritten source}."""
    result = {}
    if register_sync.mode() == "0" or args.pgo_generate or args.global_regs:
        return result
    groups = (("castaway", ("castaway", "ijl15"), CASTAWAY_HOT),) if CASTAWAY_ONLY else (
        ("legacy", ("sims2", "ijl15"), HOT_FUNCTIONS), ("castaway", ("castaway",), CASTAWAY_HOT))
    for engine, modules, hot in groups:
        files = [source for origin, source, _ in prepared
                 if origin.parent.name[:-len("-x86")] in modules and origin.name != "recomp_dispatch.c"]
        if files and hot:
            result.update(register_sync.prune(files, hot, OUT / "register-sync" / engine))
    return result


def sha_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def available_modules():
    """Generated stages present on disk (PhysX joins once tools/lift_physx.py has run)."""
    return [m for m in MODULES if (GENERATED / f"{m}-x86/report.json").exists()]


def generated_sources():
    sources = []
    modules = available_modules()
    for name in modules:
        report = json.loads((GENERATED / f"{name}-x86/report.json").read_text())
        files = report.get("sources")
        if not isinstance(files, list) or not files:
            raise SystemExit(f"{name}: report.json has no source list")
        sources += [GENERATED / f"{name}-x86" / f for f in files]
    dispatch = GENERATED / "dispatch/recomp_dispatch.c"
    if dispatch.is_file():   # absent while a release is still being lifted (--compile-only)
        if RELEASE is None and (CASTAWAY_ONLY or "castaway" not in modules and _CASTAWAY_REPORT.is_file()):
            from liftlib import emit_dispatch
            dispatch = OUT / "dispatch/recomp_dispatch.c"
            dispatch.parent.mkdir(parents=True, exist_ok=True)
            entries, headers = [], []
            for name in modules:
                directory = GENERATED / f"{name}-x86"
                entries += json.loads((directory / "functions.json").read_text())
                headers.append((directory / f"{name}_funcs.h").as_posix())
            emit_dispatch(dispatch, entries, headers)
        sources.append(dispatch)
    return sources


def host_sources():
    excludes = {"sims2_resource.c", "sims2_safe_quit.c"} if RELEASE is not None else set()
    if "castaway" not in available_modules():
        # Do not link even empty Castaway-only translation units: their FILE symbols
        # otherwise leave castaway_ names in a Legacy engine's symbol table.
        excludes.update(("castaway_resolver.c", "sims2_castaway_audio.c", "sims2_castaway_lifetime.c"))
    if CASTAWAY_ONLY:
        excludes.update(("sims2_audio.c", "sims2_resource.c"))
    return sorted(p for p in (ROOT / "android/host").glob("*.c") if p.name not in excludes and not p.name.startswith(("petstories_", "lifestories_"))) + [
        ROOT / "android/launcher/native/zipmount.c"]


def castaway_resolver_source(source):
    """Each build reads its own includes while another ABI compiles its snapshot."""
    if source.name != 'castaway_resolver.c':
        return source
    text = source.read_text(encoding='utf-8')
    prefix = '../../generated/castaway-resolver/'
    if text.count(prefix) != 5:
        raise ValueError('Castaway resolver include layout changed')
    text = text.replace(prefix, (OUT / 'castaway-resolver').as_posix() + '/')
    if CASTAWAY_ONLY and DENSITY_FLAGS:
        from density import transform
        text = transform(text.encode('utf-8'), arm32_identity=True).decode('utf-8')
    target = OUT / 'native-generated/castaway_resolver.c'
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.is_file() or target.read_text(encoding='utf-8') != text:
        target.write_text(text, encoding='utf-8', newline='\n')
    return target


def header_digest(paths):
    digest = hashlib.sha256()
    for path in sorted(paths):
        digest.update(path.relative_to(ROOT).as_posix().encode())
        digest.update(sha_file(path).encode())
    return digest.hexdigest()


def included_fragments(source, seen=None):
    """Hash local included C/INC bodies without invalidating unrelated host objects."""
    seen = set() if seen is None else seen
    found = set()
    for name in re.findall(r'^\s*#\s*include\s*"([^"\n]+\.(?:inc|c))"', source.read_text(encoding="utf-8"), re.M):
        path = (source.parent / name).resolve()
        if path in seen:
            continue
        if not path.is_file():
            raise FileNotFoundError(f"Included fragment missing: {path}")
        seen.add(path)
        found.add(path)
        found.update(included_fragments(path, seen))
    return sorted(found)


def compile_one(source, obj, flags, fingerprint, cache):
    fingerprint = object_reuse.compile_key(fingerprint, source, flags, ROOT)
    rel = source.relative_to(ROOT).as_posix() if source.is_relative_to(ROOT) else "ndk/" + source.as_posix().split("/third_party/", 1)[-1]
    entry = cache.get(rel)
    if entry and object_reuse.matches(entry.get("fingerprint"), fingerprint, source, ROOT) and obj.is_file() and sha_file(obj) == entry.get("object_sha256"):
        return rel, "reused", 0.0, dict(entry, fingerprint=fingerprint)
    obj.parent.mkdir(parents=True, exist_ok=True)
    start = time.time()
    if (REUSE_OBJECTS is not None and REUSE_OBJECTS.copy(fingerprint, obj)) or object_reuse.imported_copy(ROOT, source, obj, fingerprint):
        return rel, "reused", 0.0, {"fingerprint": fingerprint, "object_sha256": sha_file(obj)}
    # __FILE__ of a host source must not carry the path of this PC. Not part of the fingerprint: the code is the same.
    paths = ["-ffile-prefix-map=" + spelling + "=." for spelling in (str(ROOT), ROOT.as_posix())]
    command = [str(CLANGXX if source.suffix == ".cpp" else CLANG)] + flags + paths + ["-c", str(source), "-o", str(obj)]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    elapsed = time.time() - start
    if result.returncode:
        raise RuntimeError(f"{rel}: clang failed ({result.returncode})\n{result.stderr[-4000:]}")
    if result.stderr.strip():
        print(f"[warn] {rel}:\n{result.stderr.strip()[-3000:]}", flush=True)
    return rel, "compiled", elapsed, {"fingerprint": fingerprint, "object_sha256": sha_file(obj)}


def main():
    # One declaration for the whole function. A later `global` after an assignment
    # is a SyntaxError, and the arm32 branch assigns several of these names.
    global TARGET, OUT, COMMON, GENERATED_FLAGS, HOST_FLAGS, MOJO_FLAGS, RENDER_GEN
    global GENERATED, RELEASE, MODULES, MODULE_IMAGES, NATIVE_OVERRIDES, CASTAWAY_ONLY, REUSE_OBJECTS
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--abi", choices=("arm64", "arm32"), default="arm64")
    parser.add_argument("--module", choices=("SimsPS",),
                        help="Compile the isolated Pet Stories lifted module (requires --compile-only; no host/link)")
    parser.add_argument("--no-castaway", action="store_true", help="Exclude the Castaway engine even when lifted sources exist")
    parser.add_argument("--castaway-only", action="store_true", help="Build libsimscs.so from CS+ijl15 only; combined default stays available")
    parser.add_argument("--reuse-objects", action="append", type=Path, default=[], help="Read-only fingerprint-checked object reuse from another build directory")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 4) - 4))
    shader_support.add_arguments(parser)
    parser.add_argument("--host-only", action="store_true", help="Recompile host sources and relink only")
    parser.add_argument("--castaway-opt", type=int, choices=(0, 1, 2), default=2,
                        help="Protected Castaway code optimization; 0/1 shorten development builds (default: 2)")
    parser.add_argument("--shared", action="store_true", help="Link libvoid.so for the APK instead of the executable")
    parser.add_argument("--global-regs", action="store_true",
                        help="Keep the integer registers in globals (upstream model) instead of RECOMP_LOCAL_REGS")
    parser.add_argument("--volatile-memory", action="store_true",
                        help="Volatile guest memory accesses (upstream) instead of RECOMP_PLAIN_MEMORY")
    parser.add_argument("--pgo-generate", action="store_true",
                        help="Instrument the generated code for a profile (build/arm64-pgogen; LLVM_PROFILE_FILE "
                             "names the output, the script command 'profile' writes it)")
    parser.add_argument("--pgo-use", metavar="PROFDATA", default=None,
                        help="Optimise the generated code with a merged profile (llvm-profdata merge); "
                             "default build/pgo/legacy.profdata when present")
    parser.add_argument("--no-pgo", action="store_true", help="Build without the profile")
    parser.add_argument("--no-cold-minsize", action="store_true",
                        help="Compile every lifted function at -O2 (default: minsize on functions "
                             "absent from build/pgo/hot-functions.txt)")
    parser.add_argument("--compile-only", action="store_true", help="Compile the objects, do not link")
    parser.add_argument("--lto", action="store_true",
                        help="ThinLTO over the generated code and the host (build/arm64-lto): the hot small "
                             "functions inline across chunks")
    parser.add_argument("--trace", action="store_true",
                        help="Keep the ring of the last function entries in the generated code (crash dumps list them)")
    parser.add_argument("--rt-check", action="store_true", help="Assert GL/EGL calls run on the GLES render thread")
    parser.add_argument("--release", metavar="NAME",
                        help="Build another release of the game lifted by tools/lift_release.py "
                             "(generated/NAME, build/arm64-NAME, libvoid_NAME.so); never with the 2009 profile")
    parser.add_argument("--output", type=Path, metavar="DIR",
                        help="Isolated output directory; must be a strict subdirectory of build/")
    args = parser.parse_args()
    CASTAWAY_ONLY = args.castaway_only
    if args.castaway_only:
        if args.no_castaway or args.release or args.module:
            parser.error("--castaway-only cannot be combined with --no-castaway, --release or --module")
        if not _CASTAWAY_REPORT.is_file():
            parser.error("Castaway lifted sources are missing")
        MODULES = ("ijl15", "castaway")
    elif args.no_castaway:
        MODULES = ("sims2", "ijl15")
    if args.reuse_objects:
        REUSE_OBJECTS = object_reuse.ObjectReuse(ROOT, args.reuse_objects)
    if args.shared_support and (not args.shared or args.compile_only):
        parser.error("--shared-support requires an app shared-library build")
    if args.module == "SimsPS":
        if not args.compile_only or args.abi != "arm64":
            parser.error("SimsPS phase 1 requires --compile-only --abi arm64")
        if (args.release or args.host_only or args.pgo_use or args.pgo_generate or
                args.lto or args.trace or args.global_regs or args.volatile_memory):
            parser.error("SimsPS phase 1 supports only the unprofiled local-register module build")
        from build_petstories_module import compile_module
        compile_module(sys.modules[__name__], args)
        return
    explicit_out = None
    if args.output is not None:
        build_root = (ROOT / "build").resolve()
        candidate = args.output if args.output.is_absolute() else ROOT / args.output
        explicit_out = candidate.resolve()
        if explicit_out == build_root or not explicit_out.is_relative_to(build_root):
            parser.error("--output must be a strict descendant of build/")
    if args.abi == "arm32":
        TARGET = f"armv7a-linux-androideabi{API}"
        OUT = ROOT / "build/arm32"
        RENDER_GEN = OUT / "gen"
        # Thumb-2. The same chunk is 850 KB of ARM code and 560 KB of Thumb
        # (sims2_A0288000.c, -O2). LLD inserts range-extension thunks, so this
        # does not pass -mlong-calls. arm64 is unchanged.
        COMMON = ["--target=" + TARGET, "-mthumb", "-mfpu=neon", "-fno-strict-aliasing", "-fwrapv",
                  "-fvisibility=hidden", "-fPIC", "-ffp-contract=off", "-fno-math-errno", "-g0",
                  "-ffunction-sections"]
        # x87 memory operands are *(float*) and *(double*). That cast drops the
        # aligned(1) typedef, and Thumb VLDR, VSTR and STRD fault (SIGBUS
        # BUS_ADRALN) on a guest address that is only 2-aligned. This caps the
        # alignment the compiler may assume. alignof and struct layout stay
        # put, so it is not applied to host or renderer code.
        GENERATED_FLAGS = COMMON + ["-O2", "-w", "-DRECOMP_GENERATED_CODE", "-Iandroid/runtime",
                                    "-fmax-type-align=1"] + DENSITY_FLAGS + register_sync_flags()
        HOST_FLAGS = COMMON + ["-O2", "-std=gnu11", "-Wall", "-Wno-unused-function", "-Wno-unused-variable",
                               "-D_FILE_OFFSET_BITS=64", "-DRECOMP_TRACE", "-Iandroid/runtime", "-Iandroid/host"] + density_runtime_flags("arm32")
        MOJO_FLAGS = COMMON + ["-O2", "-w", "-DMOJOSHADER_FLIP_RENDERTARGET", "-DMOJOSHADER_DEPTH_CLIPPING",
                               "-DSUPPORT_PROFILE_HLSL=0", "-DSUPPORT_PROFILE_ARB1=0", "-DSUPPORT_PROFILE_ARB1_NV=0",
                               "-DSUPPORT_PROFILE_METAL=0", "-DSUPPORT_PROFILE_SPIRV=0", "-DSUPPORT_PROFILE_GLSPIRV=0",
                               "-DSUPPORT_PROFILE_GLSL120=0", "-I" + MOJO_DIR, "-Iandroid/runtime"]
        # Fresh instrumentation counts are architecture independent; default_profile()
        # serves both ABIs. The stale historical profile remains arm64-only.
        if args.pgo_use is None and not args.pgo_generate and default_profile() is not None and default_profile().name == OLD_PROFILE:
            args.no_pgo = True
    from prepare_dependencies import prepare
    prepare("mojoshader", "dlmalloc")
    if args.release:
        GENERATED = ROOT / "generated" / args.release
        if (GENERATED / "release.json").is_file():
            RELEASE = json.loads((GENERATED / "release.json").read_text())
        elif args.compile_only:
            # Still lifting (tools/lift_release.py --only): the modules done so far.
            spec = json.loads((ROOT / "config/releases" / f"{args.release}.json").read_text())
            done = [m for m in spec["modules"] if (GENERATED / f"{m['prefix']}-x86/report.json").is_file()
                    and json.loads((GENERATED / f"{m['prefix']}-x86/report.json").read_text()).get("status") == "GENERATED"]
            reports = [json.loads((GENERATED / f"{m['prefix']}-x86/report.json").read_text()) for m in done]
            native = [f"sub_{int(a, 16):08X}" for r in reports for a in r["overrides"]["crt_memmove"]]
            native += [f"sub_{int(r['overrides']['mdct_backward'], 16):08X}" for r in reports if "mdct_backward" in r["overrides"]]
            RELEASE = {"modules": [m["prefix"] for m in done], "native_overrides": native,
                       "images": {m["prefix"]: r["input_image"] for m, r in zip(done, reports)}}
        else:
            raise SystemExit(f"run tools/lift_release.py {args.release} (or --finish) first")
        MODULES = tuple(RELEASE["modules"])
        MODULE_IMAGES = dict(RELEASE["images"])
        release_native = list(RELEASE["native_overrides"])
        if "sims2" in MODULES:
            release_native.append("sub_A0C3FD0A")
        if "castaway" in MODULES:
            release_native.append("sub_00E87FF9")
        NATIVE_OVERRIDES = tuple(dict.fromkeys(release_native))
        args.no_pgo = True
    # The first location gains ~12% (42-51 fps against 38-45) from the
    # profile, the map's settled phase more; a build without it is an explicit
    # choice, since it recompiles every generated object.
    if args.pgo_use is None and not args.no_pgo and not args.pgo_generate and default_profile() is not None:
        args.pgo_use = str(default_profile())
    if args.no_pgo:
        args.pgo_use = None
    if not args.no_cold_minsize:
        load_hot_functions(ROOT / "build/pgo/hot-functions.txt")
    if HOT_FUNCTIONS is not None:
        # minsize without the machine outliner: outlined sequences shrink the
        # stripped arm64 library (-9%) but remove the repetition xz packs (APK
        # entry +7.6%); without it both shrink. Thumb-2 does not outline by default.
        GENERATED_FLAGS = GENERATED_FLAGS + NO_OUTLINER_FLAGS
    if args.abi == "arm64":
        # Lifted frames carry no unwind tables (arm32 never had them): guest C++
        # EH leaves through _longjmp (android/host/eh.c), nothing unwinds through
        # lifted code but the diagnostic void_backtrace, which then stops at the
        # first lifted frame. -6 MB stripped, -1 MB xz.
        GENERATED_FLAGS = GENERATED_FLAGS + NO_UNWIND_FLAGS
    # The default generated code keeps registers in locals and accesses guest
    # memory plainly (first location on the Redmi Note 8 Pro: 37-43 fps against
    # 33-39 with both off). The upstream modes build in their own directories
    # (build/arm64-globalregs, build/arm64-volatilemem, ...) for A/B runs.
    if args.trace:
        GENERATED_FLAGS = GENERATED_FLAGS + ["-DRECOMP_TRACE"]
        HOST_FLAGS = HOST_FLAGS + ["-DS2_CRT_LIFT_TRACE"]
    GENERATED_FLAGS = (GENERATED_FLAGS + ([] if args.global_regs else ["-DRECOMP_LOCAL_REGS"]) +
                       ([] if args.volatile_memory else ["-DRECOMP_PLAIN_MEMORY"]))
    upstream = [name for name, on in (("globalregs", args.global_regs), ("volatilemem", args.volatile_memory),
                                      ("pgogen", args.pgo_generate), ("lto", args.lto)) if on]
    if args.release:
        upstream.insert(0, args.release)
    if upstream:
        OUT = ROOT / (("build/arm32-" if args.abi == "arm32" else "build/arm64-") + "-".join(upstream))
    if CASTAWAY_ONLY:
        OUT = OUT.with_name(OUT.name + "-castaway")
        RENDER_GEN = OUT / "gen"
    if explicit_out is not None:
        OUT = explicit_out
        RENDER_GEN = OUT / "gen"
    if args.lto:
        GENERATED_FLAGS = GENERATED_FLAGS + ["-flto=thin"]
        HOST_FLAGS = HOST_FLAGS + ["-flto=thin"]
    if args.pgo_generate:
        GENERATED_FLAGS = GENERATED_FLAGS + ["-fprofile-instr-generate"]
    if args.pgo_use:
        profile = Path(args.pgo_use).resolve()
        GENERATED_FLAGS = GENERATED_FLAGS + profile_flags(profile, args.abi)
    os.chdir(ROOT)
    has_castaway = "castaway" in available_modules()
    if args.abi == "arm32" and os.environ.get("RECOMP_EP9_REBASE", "0") == "1" and not CASTAWAY_ONLY:
        import ep9_rebase
        ep9_rebase.install(sys.modules[__name__], args)
    import share_lifted_build
    if share_lifted_build.enabled():
        if has_castaway and not CASTAWAY_ONLY:
            raise ValueError('Lifted sharing requires separate roots: --no-castaway or --castaway-only')
        share_lifted_build.module_ready(sys.modules[__name__], args, 'CS' if CASTAWAY_ONLY else 'B')
    if has_castaway and not args.compile_only:
        resolver = [sys.executable, str(ROOT / "tools/lift_castaway_resolver.py"),
                    "--output", str(OUT / "castaway-resolver")]
        # A native rebuild can use the byte-identical input retained by the lifter.
        image = ROOT / MODULE_IMAGES["castaway"]
        if image.is_file():
            resolver += ["--image", str(image)]
        subprocess.run(resolver, check=True, cwd=ROOT)
    OUT.mkdir(parents=True, exist_ok=True)
    cache_path = OUT / "objects.json"
    cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
    compiler_sha = sha_file(CLANG)
    runtime_headers = sorted((ROOT / "android/runtime").glob("*.h"))
    # A module's sources see the runtime and their own headers; the merged
    # dispatch table (last module) sees every module's headers.
    # Chunks declare what they use themselves (tools/liftlib.py), so only the
    # runtime headers key their objects; the dispatch table sees every header.
    module_digest = {name: header_digest(runtime_headers) for name in available_modules()}
    gen_digest = header_digest(runtime_headers + sorted(p for name in available_modules()
                                                        for p in (GENERATED / f"{name}-x86").glob("*.h")))
    release_headers = [GENERATED / "release_overrides.h"] if args.release and not args.compile_only else []
    builtins = render_builtins()
    host_digest = header_digest(runtime_headers + sorted((ROOT / "android/host").glob("*.h")) +
                                sorted(RENDER_DIR.glob("*.h")) + [builtins] +
                                sorted((ROOT / "android/texconv").glob("*.h")) +
                                [ROOT / "reference/dlmalloc/doc/dlalloc-2.8.6/malloc.c", ROOT / "android/launcher/native/zipmount.h"] + release_headers)
    jobs = []
    import common_functions
    fold_reason = common_functions.disabled_reason(
        release=bool(args.release), pgo_generate=bool(args.pgo_generate),
        lto=bool(args.lto), global_regs=bool(args.global_regs))
    if share_lifted_build.enabled():
        fold_reason = "shared-lifted-external-api"
    fold_context = common_functions.generation_context(
        ROOT, compiler_sha, MODULE_IMAGES, NATIVE_OVERRIDES,
        runtime_headers + sorted((ROOT / "android/host").glob("*.h")))
    fold_receipt = None
    generated_jobs = []
    common_object = None
    if args.host_only:
        # Generated objects stay as the last normal build left them. Refuse a
        # mix of old chunks and a stale helper instead of relinking it.
        common_object = common_functions.require_host_only(
            OUT, flags=GENERATED_FLAGS, runtime_headers=runtime_headers, profile=args.pgo_use,
            generated_paths=generated_sources(), root=ROOT, context=fold_context, cache=cache,
            profdata_exe=TOOLCHAIN / "bin/llvm-profdata.exe")
        print("[common] host-only uses the existing normal-build receipt", flush=True)
    else:
        # override_source restores full bodies (and writes them). Outlining is a
        # second pass over those outputs, before any compile job is recorded.
        staged = []
        preparation_started = time.monotonic()
        prepared = [(origin, *override_source(origin, local_xmm=not args.global_regs)) for origin in generated_sources()]
        pruned = sync_registers(prepared, args)
        for origin, source, extra in prepared:
            module = origin.parent.name
            obj = OUT / "obj" / module / (origin.stem + ".o")
            digest = gen_digest if origin.name == "recomp_dispatch.c" else module_digest[module[:-len("-x86")]]
            source = pruned.get(source, source)
            if "-Iandroid/host" in extra:
                digest += sha_file(ROOT / "android/host/sims2_extender.h")
                digest += sha_file(ROOT / "android/host/guest_jmp.h")
                if module == "castaway-x86":
                    digest += sha_file(ROOT / "android/host/sims2_cs_drag.h")
            if share_lifted_build.enabled() and module in ("sims2-x86", "castaway-x86"):
                source, share_flags = share_lifted_build.stage_source(args.abi, "CS" if module == "castaway-x86" else "B", source, OUT)
                extra = [*extra, *share_flags]
            flags = GENERATED_FLAGS + extra
            staged.append({
                "origin": origin,
                "generated": origin,
                "source": source,
                "obj": obj,
                "flags": flags,
                "digest": digest,
                "module": "dispatch" if origin.name == "recomp_dispatch.c" else module[:-len("-x86")],
            })
        outlined = common_functions.outline_staged(
            staged, out_dir=OUT, generated_flags=list(GENERATED_FLAGS), runtime_headers=runtime_headers,
            native_overrides=NATIVE_OVERRIDES, profile=args.pgo_use,
            profdata_exe=TOOLCHAIN / "bin/llvm-profdata.exe",
            root=ROOT, disabled_reason=fold_reason, context=fold_context)
        common_object = outlined.common_object
        for record in outlined.records:
            fp = object_reuse.fingerprint([
                sha_file(record["source"]), record["digest"], compiler_sha, record["flags"]], ROOT)
            generated_jobs.append((record["source"], record["obj"], record["flags"], fp))
        if outlined.common_source is not None:
            fp = object_reuse.fingerprint([
                sha_file(outlined.common_source), header_digest(runtime_headers), compiler_sha,
                GENERATED_FLAGS], ROOT)
            generated_jobs.append((outlined.common_source, common_object, list(GENERATED_FLAGS), fp))
        if len(generated_jobs) != len({str(job[1]) for job in generated_jobs}):
            raise SystemExit("duplicate generated compile job")
        jobs.extend(generated_jobs)
        if args.pgo_use and Path(args.pgo_use).name != OLD_PROFILE and register_sync.mode() not in ("check", "poison"):
            import pgo_profile
            print("[pgo timing] full-job preparation", round(time.monotonic()-preparation_started,2), "seconds", flush=True)
            pgo_profile.verify(CLANG, TOOLCHAIN / "bin/llvm-profdata.exe", args.pgo_use,
                               [(source, flags) for source, _, flags, _ in generated_jobs], ROOT, OUT / "pgo-profile.json", args.jobs, edition="castaway" if args.castaway_only else "legacy")
        fold_receipt = outlined.receipt
        print(outlined.log, flush=True)
    # This host specialization's clone is also required by --host-only links.
    native_enum = resource_enumeration_source(local_xmm=not args.global_regs)
    if native_enum is not None:
        obj = OUT / "obj/native-generated/sims2_resource_enum.o"
        fp = object_reuse.fingerprint([sha_file(native_enum), module_digest["sims2"], compiler_sha, GENERATED_FLAGS], ROOT)
        jobs.append((native_enum, obj, GENERATED_FLAGS, fp))
    for name in ([] if args.shared_support else MOJO_SOURCES):
        source = ROOT / MOJO_DIR / name
        obj = OUT / "obj/mojoshader" / (source.stem + ".o")
        fp = object_reuse.fingerprint([sha_file(source), header_digest(sorted((ROOT / MOJO_DIR).glob("*.h"))),
                                        compiler_sha, MOJO_FLAGS], ROOT)
        jobs.append((source, obj, MOJO_FLAGS, fp))
    host_flags = HOST_FLAGS + EMULATED_TLS + (["-DVOID_ANDROID_APP"] if args.shared else [])
    if has_castaway:
        host_flags = host_flags + ["-DVOID_HAS_CASTAWAY"]
    if CASTAWAY_ONLY:
        host_flags = host_flags + ["-DVOID_CASTAWAY_ONLY"]
    if args.release:
        host_flags = host_flags + ["-DVOID_RELEASE", "-I" + GENERATED.relative_to(ROOT).as_posix()]
    host_dir = "obj/host-app" if args.shared else "obj/host"
    for source in [] if args.compile_only else host_sources():
        if source.stem == 'state_storage' and not args.shared_support:
            continue
        source = castaway_resolver_source(source)
        if args.shared_support and shader_support.owns(source, sys.modules[__name__]):
            continue
        obj = OUT / host_dir / (source.stem + ".o")
        flags = host_flags + (["-DVOID_RT_CHECK"] if args.rt_check and source.stem.startswith("d3d9_") else [])
        flags += shader_support.root_flags(sys.modules[__name__], source, args.shared_support)
        if source.name in ("sims2_window_search.c", "sims2_cs_window.c", "sims2_base_window.c"):
            # Its fused guest frames use the lift's memory and tracing modes.
            flags = [f for f in flags if f != "-DRECOMP_TRACE"] + [
                f for f in GENERATED_FLAGS if f in ("-DRECOMP_TRACE", "-DRECOMP_PLAIN_MEMORY", "-fmax-type-align=1")]
        if source.name == "castaway_resolver.c" and args.castaway_opt != 2:
            flags = [flag for flag in flags if flag != "-O2"] + [f"-O{args.castaway_opt}"]
            print(f"[host] Castaway protected code: -O{args.castaway_opt}")
        if args.abi == "arm32" and source.name == "castaway_resolver.c":
            # This host TU contains lifted x87 memory operands too.
            flags += ["-fmax-type-align=1"]
        fragments = included_fragments(source)
        inputs = [sha_file(source), host_digest, compiler_sha, flags]
        if fragments:
            inputs.append(header_digest(fragments))
        fp = object_reuse.fingerprint(inputs, ROOT)
        jobs.append((source, obj, flags, fp))
    # The native renderers and glslang (s2r_glslang.cpp) for their device translations.
    render_flags = host_flags + ["-Iandroid/render", "-I" + MOJO_DIR, "-I" + RENDER_GEN.relative_to(ROOT).as_posix()]
    for source in [] if args.compile_only else sorted(RENDER_DIR.glob("*.c")):
        if args.shared_support and shader_support.owns(source, sys.modules[__name__]):
            continue
        obj = OUT / ("obj/render-app" if args.shared else "obj/render") / (source.stem + ".o")
        flags = render_flags + (shader_support.consumer_flags(sys.modules[__name__])
                                if args.shared_support and source.stem in shader_support.CONSUMERS else [])
        inputs = [sha_file(source), host_digest, header_digest(sorted((ROOT / MOJO_DIR).glob("*.h"))), compiler_sha, flags]
        jobs.append((source, obj, flags, object_reuse.fingerprint(inputs, ROOT)))
    glslang_build_info()
    cxx_flags = COMMON + EMULATED_TLS + ["-O2", "-std=c++17", "-fno-exceptions", "-fno-rtti", "-DGLSLANG_OSINCLUDE_UNIX",
                          "-I" + str(GLSLANG), "-I" + str(RENDER_GEN)]
    cxx_sha = sha_file(CLANGXX)
    glslang_digest = header_digest([RENDER_GEN / "glslang/build_info.h"])
    for source in [] if args.compile_only or args.shared_support else [RENDER_DIR / "s2r_glslang.cpp"] + [GLSLANG / n for n in GLSLANG_SOURCES]:
        rel = source.relative_to(GLSLANG).with_suffix(".o") if source.is_relative_to(GLSLANG) else Path(source.stem + ".o")
        obj = OUT / "obj/glslang" / rel
        flags = cxx_flags + (["-Wall"] if source.parent == RENDER_DIR else ["-w"])
        fp = object_reuse.fingerprint([sha_file(source), glslang_digest, cxx_sha, flags, "c++"], ROOT)
        jobs.append((source, obj, flags, fp))
    support_library = (shader_support.build_library(sys.modules[__name__], args.abi, args.jobs, args.support_dir)
                       if args.shared_support else None)
    # Largest first keeps the pool busy at the end.
    jobs.sort(key=lambda j: -j[0].stat().st_size)
    start = time.time()
    compiled = reused = 0
    failures = []
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(compile_one, s, o, f, fp, cache) for s, o, f, fp in jobs]
        for future in as_completed(futures):
            try:
                rel, status, elapsed, entry = future.result()
            except RuntimeError as error:
                failures.append(str(error))
                print(str(error), flush=True)
                continue
            cache[rel] = entry
            if status == "compiled":
                compiled += 1
                if elapsed > 20:
                    print(f"[slow] {rel}: {elapsed:.1f}s", flush=True)
            else:
                reused += 1
            if (compiled + reused) % 50 == 0:
                print(f"[progress] {compiled + reused}/{len(jobs)} ({time.time() - start:.0f}s)", flush=True)
                cache_path.write_text(json.dumps(cache, indent=1))
    cache_path.write_text(json.dumps(cache, indent=1))
    print(f"compiled {compiled}, reused {reused}, failed {len(failures)} in {time.time() - start:.0f}s", flush=True)
    if failures:
        sys.exit(1)
    if fold_receipt is not None:
        common_functions.commit_objects(fold_receipt, generated_jobs, cache, ROOT)
        common_functions.write_receipt(OUT / common_functions.RECEIPT_NAME, fold_receipt)
    if args.compile_only:
        return
    if args.host_only:
        # The generated objects as they stand (objects of sources a later lift
        # or a removed host file left behind are not linked). The common body
        # is added only when the receipt still matches those objects.
        generated_objects = [OUT / "obj" / s.parent.name / (s.stem + ".o") for s in generated_sources()]
        objects = common_functions.build_link_objects(jobs, generated_objects, True, common_object)
    else:
        objects = common_functions.build_link_objects(jobs, [], False, common_object)
    objects, host_library = shader_support.prepare_host_link(
        sys.modules[__name__], args.abi, objects, support_library, args.jobs)
    objects, lifted_link_flags, lifted_record = share_lifted_build.prepare_link(
        sys.modules[__name__], args.abi, 'CS' if CASTAWAY_ONLY else 'B', objects, OUT, args.jobs)
    response = OUT / "link.rsp"
    response.write_text("\n".join(str(o).replace("\\", "/") for o in objects))
    library = "libsimscs.so" if CASTAWAY_ONLY else "libsims2.so"
    output = OUT / (library if args.shared else ("sims2-arm32" if args.abi == "arm32" else "sims2-arm64"))
    # clang++ links glslang's C++ runtime statically (libc++ is not a system library).
    page = "4096" if args.abi == "arm32" else "16384"
    link_target = TARGET[:-len(str(API))] + str(MIN_API)
    # minSdk 26. Packed Android relocations (APS2), not RELR (API 28+).
    link = [str(CLANGXX), "--target=" + link_target, "-fuse-ld=lld", "-Wl,--no-undefined", "-static-libstdc++", "-Wl,--gc-sections", "-Wl,-z,nostart-stop-gc",
            "-Wl,--pack-dyn-relocs=android",
            f"-Wl,--threads={args.jobs}",
            f"-Wl,-z,max-page-size={page}", f"-Wl,-z,common-page-size={page}",
            "-Wl,--build-id=sha1", "@" + str(response), "-o", str(output), "-lm", "-lz", "-llog", "-ldl", "-lEGL", "-lGLESv3"]
    if CASTAWAY_ONLY:
        link += ["-Wl,-soname,libsimscs.so", "-Wl,-Map=" + str(OUT / "link.map")]
    if args.abi == "arm32":
        link.append("-latomic")
    link += ["-shared", "-landroid", "-lOpenSLES", "-laaudio"] if args.shared else ["-pie", "-landroid"]
    if args.pgo_generate:
        link.append("-fprofile-instr-generate")
    # The code the device runs first and together: ~270 MB of lifted code on
    # 4 KB pages misses the instruction TLB unless the hot part is packed.
    if args.lto:
        cache = OUT / "thinlto-cache"
        link += ["-flto=thin", f"-Wl,--thinlto-jobs={args.jobs}", "-Wl,--thinlto-cache-dir=" + cache.as_posix(), "-O2"]
        if args.pgo_use:
            link.append("-fprofile-instr-use=" + Path(args.pgo_use).resolve().as_posix())
    order = ROOT / "build/pgo/order.txt"
    if order.is_file() and not args.pgo_generate:
        link += ["-Wl,--symbol-ordering-file=" + order.as_posix(), "-Wl,--no-warn-symbol-ordering"]
    if support_library is not None:
        link += shader_support.link_flags(support_library, host_library)
        shader_support.check_disk(OUT)
    link += lifted_link_flags
    start = time.time()
    (OUT / "link-command.json").write_text(json.dumps(link, indent=2) + "\n", encoding="utf-8")
    result = subprocess.run(link, cwd=ROOT, capture_output=True, text=True)
    if result.returncode:
        (OUT / "link-errors.log").write_text(result.stderr, encoding="utf-8")
        print(f"link failed ({result.returncode}, 0x{result.returncode & 0xFFFFFFFF:08X})")
        print(result.stderr[-6000:])
        sys.exit(1)
    headers = subprocess.run([str(TOOLCHAIN / "bin/llvm-readelf.exe"), "-lW", str(output)], capture_output=True, text=True).stdout
    if any(line.split()[:1] == ["TLS"] for line in headers.splitlines()):
        print(f"{output} has a PT_TLS segment: Android before 10 cannot load it (compile the object with -femulated-tls)")
        sys.exit(1)
    if support_library is not None:
        shader_support.receipt(sys.modules[__name__], output, support_library, host_library)
    if getattr(sys.modules[__name__], "_EP9_REBASE_INSTALLED", False):
        ep9_rebase.linked(output)
    share_lifted_build.linked(output, lifted_record)
    if args.shared and RELEASE is None:
        receipt = {"format": 1, "edition": "castaway" if CASTAWAY_ONLY else "legacy" if not has_castaway else "combined",
                   "abi": args.abi, "modules": available_modules(), "sha256": sha_file(output)}
        output.with_name(output.name + ".edition.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(f"linked {output} ({output.stat().st_size / 1e6:.1f} MB) in {time.time() - start:.0f}s")


if __name__ == "__main__":
    main()
