"""Compile and run the port's actual native-backend selection, not a Python copy of it.

The C piece is the real functions from android/render/s2r_core.c (shared startup, JNI mode,
default, invalid ids) plus run_gl_init from android/host/d3d9_device.c. The Java piece is the
real renderer expression in GameActivity, compiled and executed.
"""
import re
import shutil
import subprocess
import zig_build
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "android" / "render" / "s2r_core.c"
DEVICE = ROOT / "android" / "host" / "d3d9_device.c"
INTERNAL = ROOT / "android" / "render" / "s2r_internal.h"
ACTIVITY = ROOT / "android" / "app" / "src" / "org" / "sims2" / "port" / "GameActivity.java"


def extract_function(src, signature):
    start = src.find(signature)
    if start < 0:
        raise SystemExit("missing function: " + signature)
    brace = src.find("{", start)
    depth = 0
    for i in range(brace, len(src)):
        if src[i] == "{":
            depth += 1
        elif src[i] == "}":
            depth -= 1
            if depth == 0:
                return src[start:i + 1]
    raise SystemExit("unclosed function: " + signature)


def enum_value(text, name):
    match = re.search(r"\b" + name + r"\s*=\s*(-?\d+)", text)
    if not match:
        raise SystemExit("missing enum " + name)
    return int(match.group(1))


def first_call_argument(src, call_at):
    paren = src.find("(", call_at)
    depth = 0
    begin = paren + 1
    for i in range(paren, len(src)):
        if src[i] == "(":
            depth += 1
        elif src[i] == ")":
            depth -= 1
            if depth == 0:
                raise SystemExit("nativeRenderer call has no comma")
        elif src[i] == "," and depth == 1:
            return src[begin:i].strip()
    raise SystemExit("unclosed nativeRenderer call")


def compile_and_run_c(source, work):
    src_path = work / "native_backend_selection.c"
    src_path.write_text(source, encoding="utf-8")
    exe = work / "native_backend_selection.exe"
    zig = shutil.which("zig")
    if not zig:
        raise SystemExit("zig not on PATH")
    zig_build.run([zig, "cc", "-target", "x86_64-windows-gnu", "-std=c11", "-Wall", "-Wextra", "-Werror",
        "-o", str(exe), str(src_path)], check=True, cwd=work)
    subprocess.run([str(exe)], check=True)


def javac():
    import os
    home = Path(os.environ.get("JAVA_HOME", r"C:\Portable\jdk-24.0.1"))
    exe = home / "bin" / "javac.exe"
    if not exe.is_file():
        found = shutil.which("javac")
        if not found:
            raise SystemExit("javac not found")
        return found
    return str(exe)


def compile_and_run_java(expression, fps_renderer, work):
    source = """public class NativeRendererModeCheck {
  static int mode(String renderer) {
    return %s;
  }
  static int active;
  static int nativeRendererActive() { return active; }
  %s
  static void expectActive(int value, String want) {
    active = value;
    String got = fpsRenderer();
    if (!want.equals(got)) throw new AssertionError(value + " -> " + got + " wanted " + want);
  }
  static void expect(String renderer, int want) {
    int got = mode(renderer);
    if (got != want) throw new AssertionError(String.valueOf(renderer) + " -> " + got + " wanted " + want);
  }
  public static void main(String[] args) {
    expect("gles", 1);
    expect("legacy", 1);
    expect("vulkan", 2);
    expect("vulkan-turnip", 3);
    expect("turnip", 3);
    expect("vulkan-panvk", 4);
    expect("panvk", 4);
    expect("d3d9", 1);
    expect("dxvk", 1);
    expect("direct3d", 1);
    expect("", 1);
    expect(null, 1);
    expectActive(-1, "initializing");
    expectActive(0, "initializing");
    expectActive(1, "gles");
    expectActive(2, "vulkan");
    expectActive(3, "vulkan (turnip)");
    expectActive(4, "vulkan (panvk)");
    expectActive(99, "initializing");
    System.out.println("PASS GameActivity renderer expression: legacy and unknown ids are native OpenGL ES");
    System.out.println("PASS GameActivity FPS renderer label: active backend only");
  }
}
""" % (expression, fps_renderer)
    path = work / "NativeRendererModeCheck.java"
    path.write_text(source, encoding="utf-8")
    java = str(Path(javac()).with_name("java.exe"))
    if not Path(java).is_file():
        java = shutil.which("java")
    subprocess.run([javac(), "--release", "8", "-encoding", "UTF-8", str(path)], check=True, cwd=work)
    subprocess.run([java, "-cp", str(work), "NativeRendererModeCheck"], check=True)


def main():
    core = CORE.read_text(encoding="utf-8")
    device = DEVICE.read_text(encoding="utf-8")
    internal = INTERNAL.read_text(encoding="utf-8")
    activity = ACTIVITY.read_text(encoding="utf-8")
    none_v = enum_value(internal, "S2R_BACKEND_NONE")
    gles_v = enum_value(internal, "S2R_BACKEND_GLES")
    vulkan_v = enum_value(internal, "S2R_BACKEND_VULKAN")
    system_v = enum_value(internal, "S2R_VK_SYSTEM")
    turnip_v = enum_value(internal, "S2R_VK_TURNIP")
    panvk_v = enum_value(internal, "S2R_VK_PANVK")
    if [none_v, gles_v, vulkan_v, system_v, turnip_v, panvk_v] != [0, 1, 2, 0, 1, 2]:
        raise SystemExit("backend enum values changed; the check must be updated with the headers")

    init = extract_function(core, "int s2r_init(")
    jni = extract_function(core, "JNIEXPORT void JNICALL Java_org_sims2_port_GameActivity_nativeRenderer(")
    active = extract_function(core, "JNIEXPORT jint JNICALL Java_org_sims2_port_GameActivity_nativeRendererActive(")
    run_gl = extract_function(device, "static void run_gl_init(")
    if "property_override" in core or "S2R_BACKEND_NONE" in init or "GLES layer" in init:
        raise SystemExit("s2r_init does not resolve a native backend")
    if "s2r_configure_startup" not in jni or "S2R_BACKEND_NONE" in jni:
        raise SystemExit("JNI selection does not use the native-only launcher mode")
    assert 'selected =' not in jni and '__system_property_get("debug.s2.renderer",' not in core
    for edition in ('petstories', 'lifestories'):
        bootstrap=(ROOT/'android/host'/f'{edition}_android.c').read_text(encoding='utf-8')
        owner=extract_function(bootstrap,'void android_main(')
        assert owner.index('s2r_configure_startup(') < owner.index('app->onAppCmd=')
        assert 'getenv("PORT_NATIVE_LIBRARY_DIR")' in owner and 'getenv("PORT_CACHE_DIR")' in owner
        assert 's2_stories_renderer_relay' in bootstrap
    launch=(ROOT/'android/launcher/android/src/port/launcher/Launch.java').read_text(encoding='utf-8')
    assert launch.count('set("PORT_NATIVE_LIBRARY_DIR", activity.getApplicationInfo().nativeLibraryDir)')==2
    assert launch.count('set("PORT_CACHE_DIR", activity.getCacheDir().getAbsolutePath())')==2
    if "return 0" in active or "!g_d3d_device || !active" not in active:
        raise SystemExit("nativeRendererActive can still report a backend that has not started")
    if "d3d_gl_init" in run_gl:
        raise SystemExit("run_gl_init still calls the old GLES layer")
    selected_line = re.search(r"^static int selected = .*?;", core, re.M)
    if not selected_line:
        raise SystemExit("missing selected initializer")

    pieces = [
        extract_function(core, "static int s2r_native_backend("),
        extract_function(core, "static int s2r_jni_mode_backend("),
        extract_function(core, "void s2r_set_mode("),
        extract_function(core, "const char *s2r_backend_name("),
        extract_function(core, "int s2r_configure_startup("),
        run_gl,
        active,
    ]
    source = r"""#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define S2R_LOG(...) ((void)0)
enum { S2R_BACKEND_NONE = %d, S2R_BACKEND_GLES = %d, S2R_BACKEND_VULKAN = %d };
enum { S2R_VK_SYSTEM = %d, S2R_VK_TURNIP = %d, S2R_VK_PANVK = %d };
static int g_vk_writes, g_vk_kind, g_started, g_failure_init;
static char cache_dir[600], g_libraries[600];
static int game_started(void) { return g_started; }
static int (*void_android_game_started)(void) = game_started;
static void port_renderer_failure_init(void) { ++g_failure_init; }
static void s2r_set_vk_driver(int kind, const char *dir) { ++g_vk_writes; g_vk_kind=kind; snprintf(g_libraries,sizeof g_libraries,"%%s",dir?dir:""); }
static int g_s2r_init_rc, g_d3d_gl_init_calls, g_apply_calls;
int s2r_init(void *mirror) { (void)mirror; return g_s2r_init_rc; }
void *d3d_rt_device(void) { return 0; }
int d3d_gl_init(void) { g_d3d_gl_init_calls++; return 1; }
void d3d_rt_apply_cores(void) { g_apply_calls++; }
static int active;
static struct { int backend_kind; } device;
int g_d3d_device;
static int g_driver;
int s2r_vk_active_driver(void) { return g_driver; }
#define JNIEXPORT
#define JNICALL
typedef struct JNIEnv JNIEnv;
typedef int jclass;
typedef int jint;
%s
%s
static void fail(const char *msg) { fprintf(stderr, "FAIL %%s\n", msg); exit(1); }
int main(void) {
    if (selected != S2R_BACKEND_GLES) fail("default is not native OpenGL ES");
    s2r_set_mode(S2R_BACKEND_NONE);
    if (selected != S2R_BACKEND_GLES) fail("s2r_set_mode(NONE) became something else");
    s2r_set_mode(99);
    if (selected != S2R_BACKEND_GLES) fail("invalid s2r_set_mode became Vulkan or stayed invalid");
    s2r_set_mode(S2R_BACKEND_VULKAN);
    if (selected != S2R_BACKEND_VULKAN) fail("s2r_set_mode did not keep Vulkan");
    int kind = 7;
    if (s2r_jni_mode_backend(-1, &kind) || kind != 7) fail("mode -1 changed the driver");
    kind = 7;
    if (s2r_jni_mode_backend(5, &kind) || kind != 7) fail("mode 5 changed the driver");
    if (s2r_jni_mode_backend(0, &kind) != S2R_BACKEND_GLES || kind != S2R_VK_SYSTEM) fail("mode 0");
    if (s2r_jni_mode_backend(1, &kind) != S2R_BACKEND_GLES || kind != S2R_VK_SYSTEM) fail("mode 1");
    if (s2r_jni_mode_backend(2, &kind) != S2R_BACKEND_VULKAN || kind != S2R_VK_SYSTEM) fail("mode 2");
    if (s2r_jni_mode_backend(3, &kind) != S2R_BACKEND_VULKAN || kind != S2R_VK_TURNIP) fail("mode 3");
    if (s2r_jni_mode_backend(4, &kind) != S2R_BACKEND_VULKAN || kind != S2R_VK_PANVK) fail("mode 4");
    if (!s2r_configure_startup("vulkan", "/app/lib", "/private/cache") || selected != S2R_BACKEND_VULKAN || g_vk_kind != S2R_VK_SYSTEM) fail("shared system Vulkan");
    if (strcmp(cache_dir,"/private/cache") || strcmp(g_libraries,"/app/lib") || g_failure_init != 1) fail("shared paths/failure setup");
    if (!s2r_configure_startup("vulkan-turnip","/app/lib","/cache2") || g_vk_kind != S2R_VK_TURNIP) fail("shared Turnip");
    if (!s2r_configure_startup("panvk","/app/lib","/cache2") || g_vk_kind != S2R_VK_PANVK) fail("shared PanVK alias");
    int writes = g_vk_writes;
    if (s2r_configure_startup("bogus", "x", "y") || g_vk_writes != writes || strcmp(cache_dir,"/cache2")) fail("invalid startup mutated state");
    g_started=1;
    if (s2r_configure_startup("gles", "x", "y") || g_vk_writes != writes) fail("started game reconfigured");
    g_started=0;active=1;
    if (s2r_configure_startup("gles", "x", "y") || g_vk_writes != writes) fail("active backend reconfigured");
    active=0;
    if (!s2r_configure_startup("legacy",NULL,NULL) || selected != S2R_BACKEND_GLES || cache_dir[0] || g_libraries[0]) fail("legacy startup default");
    char too_long[601];memset(too_long,'x',sizeof too_long);too_long[600]=0;
    writes=g_vk_writes;
    if(s2r_configure_startup("vulkan","lib",too_long)||g_vk_writes!=writes)fail("oversized private cache accepted");
    if (strcmp(s2r_backend_name(S2R_BACKEND_NONE), "OpenGL ES") || strcmp(s2r_backend_name(S2R_BACKEND_VULKAN), "Vulkan")) fail("backend name");
    int ok = 5;
    g_s2r_init_rc = 0; g_d3d_gl_init_calls = 0; g_apply_calls = 0;
    run_gl_init(&ok);
    if (ok != 0 || g_d3d_gl_init_calls != 0 || g_apply_calls != 0) fail("s2r_init failure fell through to d3d_gl_init");
    g_s2r_init_rc = 1; ok = 0; g_d3d_gl_init_calls = 0; g_apply_calls = 0;
    run_gl_init(&ok);
    if (ok != 1 || g_d3d_gl_init_calls != 0 || g_apply_calls != 1) fail("successful s2r_init did not stay native");
    g_d3d_device = 0; active = 0;
    if (Java_org_sims2_port_GameActivity_nativeRendererActive(0, 0) != -1) fail("active before a device");
    g_d3d_device = 1; active = 0;
    if (Java_org_sims2_port_GameActivity_nativeRendererActive(0, 0) != -1) fail("active with no live backend");
    active = 1; device.backend_kind = S2R_BACKEND_GLES;
    if (Java_org_sims2_port_GameActivity_nativeRendererActive(0, 0) != 1) fail("active gles");
    device.backend_kind = S2R_BACKEND_VULKAN; g_driver = S2R_VK_SYSTEM;
    if (Java_org_sims2_port_GameActivity_nativeRendererActive(0, 0) != 2) fail("active system vulkan");
    g_driver = S2R_VK_TURNIP;
    if (Java_org_sims2_port_GameActivity_nativeRendererActive(0, 0) != 3) fail("active turnip");
    g_driver = S2R_VK_PANVK;
    if (Java_org_sims2_port_GameActivity_nativeRendererActive(0, 0) != 4) fail("active panvk");
    printf("PASS compiled selection: native GLES default, Vulkan drivers preserved, old layer unreachable\n");
    return 0;
}
""" % (none_v, gles_v, vulkan_v, system_v, turnip_v, panvk_v, selected_line.group(0), "\n".join(pieces))
    # The format string uses %% for the fail() printf. Pieces are inserted with %s, so
    # any percent in the C source would break this. The extracted functions have none.
    call = activity.find('nativeRenderer("vulkan"')
    if call < 0:
        raise SystemExit("GameActivity renderer expression not found")
    expression = first_call_argument(activity, call)
    if "legacy" in expression or ":0" in expression.replace(" ", ""):
        raise SystemExit("GameActivity expression still selects a legacy mode: " + expression)
    with tempfile.TemporaryDirectory(prefix="sims2-native-backend-") as folder:
        work = Path(folder)
        compile_and_run_c(source, work)
        compile_and_run_java(expression, extract_function(activity, "private static String fpsRenderer()"), work)


if __name__ == "__main__":
    main()
