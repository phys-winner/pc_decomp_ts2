"""Package the game library into an APK (no Gradle) and optionally install it.

    python tools/build_game_apk.py [--abi both|arm64|arm32] [--install] [--serial SERIAL]
                                   [--skip-native] [--java-only] [--push-lib] [--library PATH]

The default APK supports arm64-v8a and armeabi-v7a. Select one ABI for
development builds; --library and --push-lib default to arm64.

The library comes from tools/build_android.py --shared (or --library PATH,
which skips the native build). Port resources and the two pinned PE images
from the PC installation ship in the APK. The game data and writable profile
live under /sdcard/Sims2 on the device.
--java-only packs no library: the activity then loads the one pushed into its
own files by --push-lib (run-as, debuggable APK), which keeps iterations on
the touch layer to a small install. (The Void port's tool, adapted.)

The library travels as xz in assets/native (LZMA2 behind the ARM64 branch
filter, one stream per 128 MiB chunk): 36 MB instead of 69 MB deflated in lib/.
The first start of a build unpacks it into the app's files with libs2xz.so
(android/unpack/unpack.c, XZ Embedded; NativeLibrary.java).
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import lzma
import build_identity
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

import stories_editions
import native_graph
import castaway_split
import register_sync
import shader_support
from xz_tool import find as xz_tool


ROOT = Path(__file__).resolve().parents[1]
SDK = Path(os.environ.get("ANDROID_SDK", str(Path(os.environ["LOCALAPPDATA"]) / "Android/Sdk")))
TOOLS = SDK / "build-tools/37.0.0"
ANDROID_JAR = SDK / "platforms/android-37.2/android.jar"
JAVA_HOME = Path(os.environ.get("JAVA_HOME", r"C:\Portable\jdk-24.0.1"))
OUT = ROOT / "build/android-game"
ADB = SDK / "platform-tools/adb.exe"
PACKAGE = "org.sims2.port"


def launcher_root():
    for folder in (Path(os.environ.get("PORT_LAUNCHER", ROOT.parent / "launcher")), ROOT / "android/launcher"):
        if (folder / "tools/launcher.py").is_file():
            return folder
    raise SystemExit("Launcher sources not found: set PORT_LAUNCHER or supply android/launcher")


def run(*args, **kwargs):
    result = subprocess.run([str(a) for a in args], capture_output=True, text=True, **kwargs)
    if result.returncode:
        print(result.stdout[-3000:], result.stderr[-3000:])
        raise SystemExit(f"{Path(str(args[0])).name} failed ({result.returncode})")
    return result


XZ_EMBEDDED = ROOT / "reference/xz-embedded"   # dependencies.json (0BSD)
NATIVE_XZ = ROOT / "build/native-xz"
CHUNK = 128 << 20   # NativeLibrary.java / android/unpack/unpack.c take it from assets/native/index.txt
NDK = Path(os.environ.get("ANDROID_NDK", str(SDK / "ndk/27.2.12479018")))


def refuse_diagnostic_engine(parser, paths):
    """A register-sync check or poison engine is a test instrument (slow, or wrong on purpose): never in an APK."""
    for path in sorted({Path(path) for path in paths}):
        reason = register_sync.diagnostic_engine(path)
        if reason:
            parser.error(f"{path}: this is a diagnostic engine ({reason}); rebuild it without RECOMP_REG_SYNC=check/poison")


def strip_library(library, output):
    """Strip only the packaged copy; retain the build-id and host symbol file."""
    tool = NDK / "toolchains/llvm/prebuilt/windows-x86_64/bin/llvm-objcopy.exe"
    run(tool, "--strip-all", library, output)
    print(f"native: {library} -> {output.stat().st_size} bytes stripped "
          f"(from {library.stat().st_size})")
    return output


def compress_library(library, bcj="arm64", low_memory=False, profile=None):
    """XZ with an ARM branch filter and word-aligned LZMA literals (lc=0, lp=2), a CHUNK-sized
    dictionary and one independent stream per CHUNK, which the device unpacks in
    parallel straight into the mapped library file. Cached by content.
    low_memory streams sequentially with a dictionary capped at 16 MiB.
    bcj is the xz filter name: arm64, or armthumb for armeabi-v7a.
    Returns (path, sha256, unpacked size, comma-separated stream sizes)."""
    profile = profile or os.environ.get("FULL_NATIVE_COMPRESSION", "release")
    if profile not in ("release", "fast"):
        raise ValueError("Native compression profile must be release or fast")
    preset = "1" if profile == "fast" else "9e"
    dictionary = min(CHUNK, 16 << 20) if low_memory or profile == "fast" else CHUNK
    compressor = Path(xz_tool())
    with compressor.open("rb") as handle:
        compressor_sha = hashlib.file_digest(handle, "sha256").hexdigest()
    recipe = dict(requested_encoder_sha256=compressor_sha, profile=profile, preset=preset, dictionary=dictionary, chunk=CHUNK,
                  bcj=bcj, lc=0, lp=2, pb=2, check="crc32")
    hasher, size = hashlib.sha256(), 0
    with library.open("rb") as source:
        for data in iter(lambda: source.read(1 << 20), b""):
            hasher.update(data)
            size += len(data)
    if not size:
        raise ValueError("Cannot compress an empty native library")
    digest = hasher.hexdigest()
    cache = NATIVE_XZ if bcj == "arm64" else NATIVE_XZ / bcj
    recipe_key = hashlib.sha256(json.dumps(recipe,sort_keys=True).encode()).hexdigest()[:16]
    out = cache / f"{library.name}.{digest[:16]}.r{recipe_key}.xz"
    table = out.with_suffix(".sizes")
    legacy = cache / f"{library.name}.{digest[:16]}.{CHUNK >> 20}m-lp2{'.lm16' if low_memory else ''}.xz"
    legacy_stamp = legacy.with_suffix(".verified.json")
    migrated = False
    encoded_now = False
    if not (out.is_file() and table.is_file()) and profile == "release" and legacy.is_file() and legacy.with_suffix(".sizes").is_file():
        prior = json.loads(legacy_stamp.read_bytes()) if legacy_stamp.is_file() else None
        if prior is None or prior.get("recipe") == recipe:
            # Bootstrap only the historical release recipe. Its actual stream
            # boundaries and decoded SHA are proved below before publication.
            cache.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(legacy,out)
            shutil.copyfile(legacy.with_suffix(".sizes"),table)
            migrated = True
    if not (out.is_file() and table.is_file()):
        cache.mkdir(parents=True, exist_ok=True)
        tool = xz_tool()
        encoded_now = True

        part = out.with_suffix(".part")
        if low_memory:
            command = [tool, "--stdout", "--" + bcj,
                       f"--lzma2=preset={preset},dict={dictionary},lc=0,lp=2,pb=2",
                       "--check=crc32", "--threads=1"]
            sent, sent_size, sizes = hashlib.sha256(), 0, []
            try:
                with part.open("wb", buffering=0) as target, library.open("rb") as source:
                    while True:
                        data = source.read(min(1 << 20, CHUNK))
                        if not data:
                            break
                        start = part.stat().st_size
                        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=target)
                        try:
                            remaining = CHUNK
                            while data:
                                process.stdin.write(data)
                                sent.update(data)
                                sent_size += len(data)
                                remaining -= len(data)
                                data = source.read(min(1 << 20, remaining)) if remaining else b""
                            process.stdin.close()
                            code = process.wait()
                            if code:
                                raise subprocess.CalledProcessError(code, command)
                        finally:
                            try:
                                process.stdin.close()
                            finally:
                                try:
                                    if process.poll() is None:
                                        process.kill()
                                finally:
                                    process.wait()
                        sizes.append(part.stat().st_size - start)
                if sent_size != size or sent.hexdigest() != digest:
                    raise RuntimeError(f"{library.name} changed while compressing")
            except BaseException:
                part.unlink(missing_ok=True)
                raise
        else:
            data = library.read_bytes()
            if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
                raise RuntimeError(f"{library.name} changed while compressing")

            def pack(at):
                return subprocess.run([tool, "--stdout", "--" + bcj, f"--lzma2=preset={preset},dict={dictionary},lc=0,lp=2,pb=2",
                                       "--check=crc32", "--threads=1"],
                                      input=data[at:at + CHUNK], capture_output=True, check=True).stdout

            with ThreadPoolExecutor(max_workers=max(1, int(os.environ.get("FULL_JOBS", str((os.cpu_count() or 4) - 2))))) as pool:
                streams = list(pool.map(pack, range(0, len(data), CHUNK)))
            part.write_bytes(b"".join(streams))
            sizes = [len(stream) for stream in streams]
        pending = table.with_name(table.name + ".part")
        try:
            pending.write_text(",".join(map(str, sizes)))
            part.replace(out)
            pending.replace(table)
        except BaseException:
            part.unlink(missing_ok=True)
            pending.unlink(missing_ok=True)
            raise
    def file_sha(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()
    stream_table = table.read_text()
    lengths = [int(x) for x in stream_table.split(",")]
    if any(n <= 0 for n in lengths) or sum(lengths) != out.stat().st_size or len(lengths) != (size+CHUNK-1)//CHUNK:
        raise ValueError("Invalid native XZ stream table")
    actual = dict(recipe=recipe, source_sha256=digest, source_bytes=size,
                  xz_sha256=file_sha(out), sizes_sha256=file_sha(table))
    stamp = out.with_suffix(".verified.json")
    if stamp.is_file():
        previous_stamp = json.loads(stamp.read_bytes())
        if any(previous_stamp.get(k) != v for k,v in actual.items()):
            raise ValueError("Native XZ cache bytes/recipe changed: "+str(out))
    else:
        decoded = hashlib.sha256(); decoded_size = 0
        external_decoder = bcj == "arm64" and not hasattr(lzma, "FILTER_ARM64")
        if external_decoder:
            # Some Python builds ship liblzma older than the ARM64 BCJ filter.
            # xz's stream index proves exact boundaries before external decode;
            # successful concatenated decoding alone would not prove the table.
            listing = subprocess.run([str(compressor), "--robot", "--list", "--verbose", str(out)],
                                     capture_output=True, text=True, check=True).stdout
            indexed = [line.split("\t") for line in listing.splitlines() if line.startswith("stream\t")]
            offset = 0
            if len(indexed) != len(lengths):
                raise ValueError("Invalid native XZ stream boundary")
            for number, (row, length) in enumerate(zip(indexed, lengths)):
                if (int(row[3]) != offset or int(row[4]) != number*CHUNK or
                        int(row[5]) != length or int(row[9]) != 0):
                    raise ValueError("Invalid native XZ stream boundary")
                if int(row[6]) != min(CHUNK, size-number*CHUNK):
                    raise ValueError("Invalid native XZ decoded chunk length")
                offset += length
            if offset != out.stat().st_size:
                raise ValueError("Invalid native XZ stream boundary")
        with out.open("rb") as stream:
            for number,length in enumerate(lengths):
                before_stream = decoded_size
                data = stream.read(length)
                if external_decoder:
                    block = subprocess.run([str(compressor), "--decompress", "--stdout", "--threads=1"],
                                           input=data, capture_output=True, check=True).stdout
                    decoded.update(block); decoded_size += len(block)
                else:
                    decoder = lzma.LZMADecompressor(format=lzma.FORMAT_XZ)
                    block = decoder.decompress(data, max_length=1 << 20)
                    decoded.update(block); decoded_size += len(block)
                    while not decoder.needs_input and not decoder.eof:
                        block = decoder.decompress(b"", max_length=1 << 20)
                        decoded.update(block); decoded_size += len(block)
                    if not decoder.eof or decoder.unused_data:
                        raise ValueError("Invalid native XZ stream boundary")
                if decoded_size-before_stream != min(CHUNK,size-number*CHUNK):
                    raise ValueError("Invalid native XZ decoded chunk length")
        if decoded_size != size or decoded.hexdigest() != digest:
            raise ValueError("Native XZ roundtrip mismatch")
        actual["origin"] = "legacy release cache, decoded and boundary-verified" if migrated else "encoded with requested tool" if encoded_now else "unsealed cache, decoded and boundary-verified"
        temporary = stamp.with_suffix(".part")
        temporary.write_text(json.dumps(actual,sort_keys=True)+"\n",encoding="utf-8")
        temporary.replace(stamp)
        if migrated and not legacy_stamp.exists():
            temporary = legacy_stamp.with_suffix(".part")
            temporary.write_text(json.dumps(actual,sort_keys=True)+"\n",encoding="utf-8")
            temporary.replace(legacy_stamp)
    return out, digest, size, stream_table


def build_unpacker(abi="arm64", stories=False, root=None):
    """libs2xz.so: XZ Embedded and its JNI entry (android/unpack/unpack.c), which
    unpacks the engine from assets/native on the first start of a build.
    On arm32 its constructor also holds the PE image addresses."""
    if not (XZ_EMBEDDED / "linux/include/linux/xz.h").is_file():
        raise SystemExit("reference/xz-embedded is missing: git submodule update --init reference/xz-embedded")
    out = OUT / abi / "libs2xz.so"
    out.parent.mkdir(exist_ok=True)
    xz = XZ_EMBEDDED / "linux/lib/xz"
    if abi == "arm32":
        target, define, page = "armv7a-linux-androideabi26", "XZ_DEC_ARMTHUMB", "4096"
    else:
        target, define, page = "aarch64-linux-android26", "XZ_DEC_ARM64", "16384"
    feature_flags = []
    if not stories:
        # Edition selection is an opt-in APK feature. Preserve the original Legacy/CS unpacker
        # binary when Stories are absent, without changing the native owner's source file.
        prefix = OUT / abi / "unpacker-default.h"
        prefix.write_text('#include <stdlib.h>\n#include <string.h>\n'
                          '#define getenv(name) (__builtin_strcmp((name), "PORT_DISTRIBUTION") == 0 ? (char *)0 : getenv(name))\n',
                          encoding="ascii", newline="\n")
        feature_flags = ["-include", str(prefix)]
    unpacker_source = ROOT / "android/unpack/unpack.c"
    if os.environ.get("RECOMP_SHARE_LIFTED", "0") == "1":
        import share_lifted_build
        unpacker_source, sharing_flags = share_lifted_build.unpacker_source(abi, unpacker_source)
        feature_flags += sharing_flags
    elif abi == "arm32" and os.environ.get("RECOMP_EP9_REBASE", "0") == "1":
        import ep9_rebase
        unpacker_source, rebase_flags = ep9_rebase.unpacker_source(root, unpacker_source)
        feature_flags += rebase_flags
    run(NDK / "toolchains/llvm/prebuilt/windows-x86_64/bin/clang.exe", "--target=" + target, "-O2", *feature_flags,
        "-std=gnu11", "-fPIC", "-shared", "-Wall", "-Wextra", "-D" + define, "-DXZ_USE_CRC64", "-DXZ_DEC_SINGLE",
        "-I" + str(XZ_EMBEDDED / "linux/include/linux"), "-I" + str(XZ_EMBEDDED / "userspace"),
        "-ffile-prefix-map=" + str(ROOT) + "=.",
        unpacker_source, *(xz / name for name in ("xz_crc32.c", "xz_crc64.c", "xz_dec_stream.c",
                                                                  "xz_dec_lzma2.c", "xz_dec_bcj.c")),
        f"-Wl,-z,max-page-size={page}", "-Wl,--build-id=sha1", "-Wl,-s", "-pthread", "-landroid", "-llog", "-o", out)
    return out


def glslang_notice():
    """The distinct leading license comments of the glslang sources tools/build_android.py links."""
    sys.path.insert(0, str(ROOT / "tools"))
    import build_android
    seen, parts = set(), ["glslang (Khronos Group), compiled from the Android NDK's shaderc sources.\n"
                          "The license notices of the source files in libsims2.so follow.\n"]
    for name in build_android.GLSLANG_SOURCES:
        text = (build_android.GLSLANG / name).read_text(encoding="utf-8", errors="replace")
        lines = []
        for line in text.splitlines():
            if line.startswith("//") or line.startswith("/*") or line.startswith(" *") or line.startswith("*") or not line.strip():
                lines.append(line)
                if line.strip().endswith("*/") and not line.startswith("//"):
                    break
                continue
            break
        block = "\n".join(lines).strip()
        if block and "Copyright" in block and block not in seen:
            seen.add(block)
            parts.append(f"--- {name} (and the files with the same notice)\n{block}\n")
    return "\n".join(parts)


# The app-local Vulkan drivers of the native Vulkan renderer (port.json modes "vulkan-turnip" and
# "vulkan-panvk", android/render/s2r_vkdriver.c): adrenotools with its hooks and libc++_shared, Mesa
# Turnip, Mesa PanVK. Each library must match its pin in dependencies.json. PanVK is the shared
# reference of all ports, ../launcher/drivers/panvk (S2_PANVK_DIR overrides), whose MANIFEST.json must
# name the same hash; the others come from build/vulkan-runtime (or S2_VULKAN_RUNTIME), staged from the
# ut3 port's Turnip runtime.
VULKAN_RUNTIME = Path(os.environ.get("S2_VULKAN_RUNTIME", ROOT / "build/vulkan-runtime"))
VULKAN_PINS = ("adrenotools", "turnip", "panvk", "libcxx_shared")
VULKAN_LICENSES = {"adrenotools.txt": ("adrenotools", "adrenotools.BSD-2-Clause.txt"),
                   "linkernsbypass.txt": ("adrenotools", "linkernsbypass.BSD-2-Clause.txt"),
                   "turnip-mesa.txt": ("turnip", "Turnip-LICENSE-NOTE.txt"),
                   "PanVK-NOTICE.txt": ("panvk", "NOTICE.txt"),
                   "libcxx-ndk.txt": ("libcxx_shared", "NOTICE")}


def panvk_reference():
    """The shared PanVK folder (launcher/drivers/panvk), or None when this checkout has none."""
    folder = Path(os.environ.get("S2_PANVK_DIR", ROOT.parent / "launcher/drivers/panvk"))
    return folder if (folder / "MANIFEST.json").is_file() else None


def vulkan_drivers():
    """[(file, packaged name)] of the driver libraries and [(file, license name)], checked against the pins."""
    import json
    pins = json.loads((ROOT / "dependencies.json").read_text(encoding="utf-8"))
    reference = panvk_reference()
    if reference:
        manifest = json.loads((reference / "MANIFEST.json").read_text(encoding="utf-8"))
        for name, digest in pins["panvk"]["runtime"].items():
            if manifest["library"]["file"] != name or manifest["library"]["sha256"] != digest:
                raise SystemExit(f"{reference / 'MANIFEST.json'}: names {manifest['library']['sha256'][:12]}..., "
                                 f"dependencies.json pins {digest[:12]}... for {name}")
    libraries, licenses = [], []
    for component in VULKAN_PINS:
        for name, digest in pins[component]["runtime"].items():
            path = (reference if component == "panvk" and reference else VULKAN_RUNTIME) / name
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise SystemExit(f"{path}: missing or not the pinned {component} library ({digest[:12]}...)")
            libraries.append((path, name))
    for name, (component, pinned) in VULKAN_LICENSES.items():
        path = reference / pinned if component == "panvk" and reference else VULKAN_RUNTIME / "licenses" / name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != pins[component]["licenses"][pinned]:
            raise SystemExit(f"{path}: missing or not the pinned {component} notice")
        licenses.append((path, name))
    return libraries, licenses


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--abi", choices=("both", "arm64", "arm32"))
    parser.add_argument("--no-castaway", "--legacy-only", dest="no_castaway", action="store_true", help="Package Legacy only, without Castaway code or data")
    parser.add_argument("--version-code", type=int, help="Override the generated manifest versionCode")
    parser.add_argument("--version-name", help="Override the generated manifest versionName")
    parser.add_argument("--install", action="store_true")
    parser.add_argument("--serial", default=os.environ.get("S2_SERIAL"))
    shader_support.add_arguments(parser)
    native_graph.add_arguments(parser)
    castaway_split.add_arguments(parser)
    parser.add_argument("--skip-native", action="store_true")
    parser.add_argument("--native-compression", choices=("release", "fast"), help="Local fast xz; release recipe remains the default")
    parser.add_argument("--low-memory", action="store_true", help="One build job; stream engine compression sequentially with a 16 MiB dictionary")
    parser.add_argument("--java-only", action="store_true", help="no native library in the APK (see --push-lib)")
    parser.add_argument("--push-lib", action="store_true",
                        help="copy the built library into the installed app's files (development)")
    parser.add_argument("--library", type=Path,
                        help="package/push this existing library instead of building the default one")
    parser.add_argument("--library-arm64", type=Path,
                        help="existing ARM64 engine; provide a path for every requested ABI")
    parser.add_argument("--library-arm32", type=Path,
                        help="existing ARM32 engine; provide a path for every requested ABI")
    parser.add_argument("--work-dir", type=Path, help="Isolated APK scratch directory under build/")
    stories_editions.arguments(parser)
    args = parser.parse_args()
    if args.native_compression:
        os.environ["FULL_NATIVE_COMPRESSION"] = args.native_compression
    identity = build_identity.read(ROOT, with_commit=False)
    if args.version_code is None: args.version_code = identity['version_code']
    if args.version_name is None: args.version_name = identity['version_name']
    if args.work_dir is not None:
        OUT = args.work_dir.resolve()
    if args.version_code is not None and args.version_code < 1:
        parser.error("--version-code must be positive")
    build_root, output_root = (ROOT / "build").resolve(), OUT.resolve()
    if output_root == build_root or not output_root.is_relative_to(build_root):
        parser.error("APK output must be a strict subdirectory of build/")
    abi = args.abi or ("arm64" if args.library or args.push_lib else "both")
    if abi == "both" and (args.library or args.push_lib):
        parser.error("--library and --push-lib require a single ABI")
    abis = ("arm64", "arm32") if abi == "both" else (abi,)
    stories = stories_editions.select(args, abis, ROOT, parser)
    castaway_libraries = castaway_split.libraries(args, abis, ROOT, parser)
    explicit_libraries = {target: path for target, path in
                          (("arm64", args.library_arm64), ("arm32", args.library_arm32)) if path is not None}
    if explicit_libraries and (args.library or set(explicit_libraries) != set(abis)):
        parser.error("ABI-specific libraries require one path for every requested ABI and cannot be mixed with --library")
    if (args.install or args.push_lib) and not args.serial:
        parser.error("--install/--push-lib requires --serial or S2_SERIAL")
    keystore = (ROOT / "build/android/debug.keystore").resolve()
    if not keystore.is_file():
        parser.error("Signing key missing: restore build/android/debug.keystore; a replacement cannot update installed APKs")
    if args.java_only and (args.shared_support or args.native_graph_arm64 or args.native_graph_arm32):
        parser.error("Native graphs cannot be combined with --java-only")
    if args.java_only or args.library or explicit_libraries:
        args.skip_native = True
    libraries = {target: explicit_libraries[target].resolve() if explicit_libraries else
                 args.library.resolve() if args.library else ROOT / "build" / (target + "-legacy" if args.split_castaway else target) / "libsims2.so"
                 for target in abis}
    sharing = None
    sharing_enabled = os.environ.get("RECOMP_SHARE_LIFTED", "0") == "1"
    if sharing_enabled and args.java_only:
        parser.error("Lifted native graphs cannot be combined with --java-only")
    if sharing_enabled and os.environ.get('RECOMP_SHARE_MANIFEST'):
        import share_lifted_packaging
        sharing = share_lifted_packaging.load_manifest(abis, libraries, stories)
    if sharing_enabled and sharing is None and not args.no_castaway and not args.split_castaway:
        parser.error("Production lifted sharing requires --split-castaway (or --no-castaway)")
    inputs = [keystore, *castaway_libraries.values()]
    if sharing is not None:
        inputs.extend(sharing["_inputs"])
    for edition in stories.values():
        inputs.extend(edition["engines"].values())
    if args.output is not None:
        args.output = args.output.resolve()
        if not args.output.is_relative_to(build_root) or args.output.suffix.lower() != ".apk":
            parser.error("--output must be an APK path under build/")
        if args.output in [p.resolve() for p in inputs] or args.output in [p.resolve() for p in libraries.values()]:
            parser.error("--output cannot replace an input")
    if not args.java_only or args.push_lib:
        inputs.extend(libraries.values())
    inputs.extend([ROOT / "build/arm64", ROOT / "build/arm32", ROOT / "original", ROOT / "pub",
                   Path(os.environ.get("S2_GAME_DATA", ROOT / "original")),
                   Path(os.environ.get("PORT_LAUNCHER", ROOT.parent / "launcher")), ROOT / "android/launcher"])
    inputs.extend(stories_editions.packaging_inputs(ROOT))
    inputs.extend((SDK, NDK, JAVA_HOME, XZ_EMBEDDED, VULKAN_RUNTIME))
    inputs.extend(p for p in (args.native_graph_arm64, args.native_graph_arm32, args.support_dir) if p is not None)
    # Validate before native work and before creating any scratch directory.
    for source in inputs:
        source = source.resolve()
        if output_root == source or output_root.is_relative_to(source) or source.is_relative_to(output_root):
            parser.error(f"APK output would remove input or overlaps input: {source}")
    if not args.skip_native:
        for target in abis:
            subprocess.run([sys.executable, str(ROOT / "tools/build_android.py"), "--shared", "--jobs", "1" if args.low_memory else "12",
                            "--abi", target, *(["--no-castaway"] if args.no_castaway or args.split_castaway else []),
                            *(["--output", str(libraries[target].parent)] if args.split_castaway else []),
                            *(["--shared-support"] if args.shared_support else []),
                            *(["--support-dir", str(args.support_dir)] if args.support_dir else [])], check=True)
        if args.split_castaway:
            for target in abis:
                if getattr(args, "castaway_library_" + target) is not None:
                    continue  # Explicit engines are read-only packaging inputs.
                subprocess.run([sys.executable, str(ROOT / "tools/build_castaway_engine.py"), "--shared",
                                "--jobs", "1" if args.low_memory else "12", "--abi", target,
                                "--output", str(castaway_libraries[target].parent),
                                *(["--shared-support"] if args.shared_support else []),
                                *(["--support-dir", str(args.support_dir)] if args.support_dir else [])], check=True)
    if args.split_castaway:
        for target in abis:
            try:
                castaway_split.validate(libraries[target], target, "legacy")
                castaway_split.validate(castaway_libraries[target], target, "castaway")
            except (OSError, ValueError) as error:
                parser.error(str(error))
    if not args.java_only or args.push_lib:
        if sharing is not None:
            sharing = share_lifted_packaging.load_manifest(abis, libraries, stories)
        for target, library in libraries.items():
            if not library.is_file():
                parser.error(f"library does not exist: {library}")
            try:
                with library.open("rb") as engine:
                    header = engine.read(20)
            except OSError as error:
                parser.error(f"cannot read {target} engine {library}: {error}")
            elf_class, machine = (1, 40) if target == "arm32" else (2, 183)
            if (len(header) != 20 or header[:4] != b"\x7fELF" or header[4] != elf_class or
                    header[5] != 1 or int.from_bytes(header[16:18], "little") != 3 or
                    int.from_bytes(header[18:20], "little") != machine):
                parser.error(f"{library}: expected a little-endian {target} ELF shared library")
            if args.no_castaway:
                # Reject accidentally reused merged engines, including --skip-native / explicit paths.
                import mmap
                with library.open("rb") as engine, mmap.mmap(engine.fileno(), 0, access=mmap.ACCESS_READ) as data:
                    if any(data.find(marker) >= 0 for marker in (b"castaway_", b"Castaway resolver ")):
                        parser.error(f"{library}: Castaway module present; rebuild with --no-castaway")
    if args.java_only and args.push_lib:
        refuse_diagnostic_engine(parser, libraries.values())
        for target, library in libraries.items():
            dependencies = set(native_graph.elf_info(library, target)["needed"]) - native_graph.SYSTEM
            if dependencies:
                parser.error("--java-only cannot replace a native graph APK; keep its graph assets and push a compatible root override. Required modules: " + ", ".join(sorted(dependencies)))
    graphs = {}
    if not args.java_only:
        if sharing_enabled and sharing is None:
            import share_lifted_build
            selected_roots={target:[libraries[target],*([castaway_libraries.get(target,libraries[target])] if not args.no_castaway else []),
                *[selected['engines'][target] for selected in stories.values() if target in selected['engines']]] for target in abis}
            share_lifted_build.validate_packaging(abis,selected_roots)
        for target in abis:
            roots = {"legacy": libraries[target]}
            if not args.no_castaway: roots["castaway"] = castaway_libraries.get(target, libraries[target])
            for edition, selected in stories.items():
                if target in selected["engines"]: roots[edition] = selected["engines"][target]
            extra = getattr(args, "native_graph_" + target)
            if sharing is not None:
                if extra:
                    extra_path = extra
                    extra = json.loads(extra_path.read_text(encoding="utf-8"))
                    for row in extra.get("modules", []):
                        source = Path(row["path"])
                        if not source.is_absolute(): row["path"] = str((extra_path.parent / source).resolve())
                else:
                    extra = {"format": 1, "modules": []}
                # N3a and shader support use the same validated, atomic graph path.
                for key, row in sharing["libraries"][target].items():
                    extra["modules"].append(dict(name="lib" + key + ".so", path=str(row["_path"]), contract="lifted-v1:" + sharing["source_manifest_sha256"]))
                if "simscs" in sharing["roots"][target] and not args.no_castaway:
                    shared_cs = sharing["roots"][target]["simscs"]["_path"]
                    if args.split_castaway and shared_cs != roots["castaway"]:
                        parser.error("N3a and --split-castaway select different Castaway roots")
                    roots["castaway"] = shared_cs
            graph = native_graph.discover(roots, target, extra, args.shared_support or args.split_castaway or sharing_enabled)
            refuse_diagnostic_engine(parser, [*roots.values(), *([module["path"] for module in graph["modules"].values()] if graph else [])])
            from build_shadow_fix import native_overlay_ready
            guarded = {edition for edition, selected in stories.items() if target in selected['engines']}
            if not args.no_castaway and (ROOT / 'generated/castaway-x86/report.json').is_file():
                guarded.add('castaway')
            for edition in guarded:
                candidates = ([graph['modules'][name]['path'] for name in native_graph.closure(graph, graph['roots'][edition])]
                              if graph is not None else [roots[edition]])
                if not any(native_overlay_ready(path) for path in candidates):
                    parser.error(f'{edition}/{target}: rebuild native host before packaging guarded shadow overlays')
            if graph is not None:
                if args.shared_support and any(shader_support.NAME not in native_graph.closure(graph, name) for name in graph["roots"].values()):
                    parser.error("--shared-support requires every selected engine to use libsimssupport.so")
                for module in graph["modules"].values():
                    source = module["path"]
                    if output_root == source or output_root.is_relative_to(source) or source.is_relative_to(output_root):
                        parser.error("APK work directory overlaps a native graph input")
                graphs[target] = graph
    with stories_editions.packaging_lock(ROOT):
        output_container = OUT.resolve()
        OUT, ownership_marker, ownership_identity = stories_editions.owned_workspace(output_container, inputs, parser)
        old_runtime = OUT / "assets/runtime.zip"
        if not old_runtime.is_file(): old_runtime = output_container / "assets/runtime.zip"
        try:
            previous_runtime = old_runtime.read_bytes() if old_runtime.is_file() else None
        except OSError:
            previous_runtime = None
        # No deletion of the supplied container, its siblings, or an unowned child.
        if ownership_marker.read_text(encoding="utf-8") != ownership_identity:
            parser.error("APK workspace ownership changed; refusing cleanup")
        shutil.rmtree(OUT)
        OUT.mkdir()
        ownership_marker.write_text(ownership_identity, encoding="utf-8", newline="\n")
        (OUT / "classes").mkdir()
        (OUT / "dex").mkdir()
        (OUT / "generated").mkdir()
        sys.path.insert(0, str(launcher_root() / "tools"))
        import launcher as port_launcher
        spec_path = ROOT / "android/port.json"
        castaway_report = ROOT / "generated/castaway-x86/report.json"
        with_castaway = castaway_report.is_file() and not args.no_castaway
        manifest = ROOT / "android/app/AndroidManifest.xml"
        spec, manifest_text = stories_editions.filter_configuration(
            json.loads(spec_path.read_text(encoding="utf-8")), manifest.read_text(encoding="utf-8"), stories)
        spec_path = OUT / "launcher-spec.json"
        spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        manifest = OUT / "AndroidManifest.xml"
        manifest.write_text(manifest_text, encoding="utf-8")
        if not with_castaway:
            # A Legacy-only source checkout can still build its supported edition.
            spec = json.loads(spec_path.read_text(encoding="utf-8"))
            spec["distributions"] = [d for d in spec["distributions"] if d["id"] != "castaway"]
            prefixes = spec["app"].get("downloadArchivePrefixes")
            if isinstance(prefixes, dict):
                prefixes.pop("castaway", None)
            spec["options"] = [o for o in spec["options"] if o.get("only") != ["castaway"]]
            for option in spec["options"]:
                if "only" in option:
                    option["only"] = [edition for edition in option["only"] if edition != "castaway"]
            spec["folders"] = [f for f in spec.get("folders", []) if "castaway-userdata" not in f.get("path", "")]
            spec["hints"]["gameFiles"] = {
                "en": "Choose the installed Legacy Collection folder with Base, EP1...EP9 and SP folders, or its ZIP archive. Stored ZIPs can be played without unpacking.",
                "ru": "Выберите папку установленной Legacy Collection с Base, EP1...EP9 и SP либо ZIP-архив этой папки. ZIP без сжатия можно открыть без распаковки.",
            }
            spec_path = OUT / "launcher-spec.json"
            spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
            import re
            manifest_text = re.sub(r'    <activity android:name="\.CastawayActivity"[\s\S]*?/>\s*', '', manifest.read_text(encoding="utf-8"))
            manifest = OUT / "AndroidManifest.xml"
            manifest.write_text(manifest_text, encoding="utf-8")
        if args.version_code is not None or args.version_name is not None:
            original = manifest.read_text(encoding="utf-8")
            import re
            for attribute, value in (("versionCode", args.version_code), ("versionName", args.version_name)):
                if value is not None:
                    from xml.sax.saxutils import quoteattr
                    original = re.sub(r'android:' + attribute + r'="[^"]*"',
                                      lambda match: "android:" + attribute + "=" + quoteattr(str(value)), original, count=1)
            manifest = OUT / "AndroidManifest.xml"
            manifest.write_text(original, encoding="utf-8")
        prepared = build_identity.prepare_launcher(port_launcher, ROOT, spec_path, manifest, OUT / "launcher")
        assets = OUT / "assets"
        shutil.copytree(prepared["assets"], assets)
        if sharing is not None and not graphs:
            share_lifted_packaging.prepare_assets(sharing, assets)
        packed_stories = {}
        for edition, inputs in stories.items():
            for target, engine in inputs["engines"].items():
                filename = stories_editions.EDITIONS[edition][1]
                stripped_dir = OUT / "stories-validated" / edition / target
                stripped_dir.mkdir(parents=True, exist_ok=True)
                stripped = strip_library(engine, stripped_dir / filename)
                try:
                    audit = stories_editions.inspect_engine(stripped, edition, target, NDK)
                    if target in graphs: native_graph.elf_info(stripped, target)
                except (ValueError, subprocess.CalledProcessError) as error:
                    raise SystemExit(str(error))
                if not args.dev_single_abi_stories and (not audit["bootstrap"] or (target == "arm32" and not audit["arm32Ready"])):
                    raise SystemExit(f"{edition}/{target}: stripped engine has no verified edition bootstrap/ARMv7 holds contract")
                packed, digest, size, sizes = compress_library(stripped, "armthumb" if target == "arm32" else "arm64", low_memory=args.low_memory)
                try:
                    provenance = stories_editions.validate_contract(audit, digest, edition, target, args.dev_single_abi_stories)
                except ValueError as error:
                    raise SystemExit(str(error))
                inputs["receipts"][target] = dict(audit, library=filename, sha256=digest, bytes=size, provenance=provenance)
                packed_stories[edition, target] = packed, digest, size, sizes
        packed_graphs = {}
        for target, graph in graphs.items():
            payloads, packed_modules = {}, {}
            for filename, module in graph["modules"].items():
                if native_graph.sha(module["path"]) != module["input_sha256"]:
                    raise SystemExit("Native graph source changed while packaging: " + filename)
                story = next((edition for edition, selected in stories.items()
                              if selected["engines"].get(target) == module["path"]), None)
                if story is not None:
                    packed, digest, size, sizes = packed_stories[story, target]
                else:
                    stripped_dir = OUT / "graph-validated" / target
                    stripped_dir.mkdir(parents=True, exist_ok=True)
                    stripped = strip_library(module["path"], stripped_dir / filename)
                    native_graph.elf_info(stripped, target)
                    packed, digest, size, sizes = compress_library(stripped, "armthumb" if target == "arm32" else "arm64", low_memory=args.low_memory)
                payloads[filename] = (size, digest, CHUNK, sizes)
                packed_modules[filename] = packed
            manifest, generation = native_graph.encode(graph, payloads)
            native_graph.parse(manifest)
            packed_graphs[target] = (manifest, generation, payloads, packed_modules)
            for edition, selected in stories.items():
                if target in selected.get("receipts", {}):
                    selected["receipts"][target]["nativeGraph"] = generation
        stories_editions.write_bootstrap_assets(assets, stories)
        overlay_args = [sys.executable, str(ROOT / "tools/build_overlay.py")]
        castaway_overlay = OUT / "overlay-castaway"
        if with_castaway:
            overlay_args.extend(("--castaway", "--castaway-out", str(castaway_overlay)))
        subprocess.run(overlay_args, check=True)
        # The native renderers' shader library (tools/build_shaderlib.py; none without captured shaders:
        # the renderers then translate every shader on the device, as they do for mods).
        subprocess.run([sys.executable, str(ROOT / "tools/build_shaderlib.py"), "build"], check=True)
        shader_library = ROOT / "generated/shaders/s2r_shaderlib.bin"
        runtime = assets / "runtime.zip"
        runtime_temporary = runtime.with_name(runtime.name + ".building")
        with zipfile.ZipFile(runtime_temporary, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted((ROOT / "build/overlay").rglob("*")):
                if path.is_file():
                    archive.write(path, "overlay/" + path.relative_to(ROOT / "build/overlay").as_posix())
            if shader_library.is_file():
                archive.write(shader_library, "shaders/s2r_shaderlib.bin")
            if with_castaway:
                castaway = json.loads((ROOT / "config/Castaway.json").read_text(encoding="utf-8"))
                image = ROOT / "generated/input/SimsCS.exe"
                if hashlib.sha256(image.read_bytes()).hexdigest() != castaway["sha256"]:
                    raise SystemExit("Castaway image does not match config/Castaway.json")
                archive.write(image, "castaway/TSBin/SimsCS.exe")
                for path in sorted(castaway_overlay.rglob("*")):
                    if path.is_file():
                        archive.write(path, "castaway/" + path.relative_to(castaway_overlay).as_posix())
            for source, name in stories_editions.runtime_files(ROOT, stories):
                archive.write(source, name)
        # Gate: read every shipped DBPF package with the game's decompression rule (tools/dbpf.py). The -6/-7/-8
        # Materials packages stored literal QFS that the game hands to its parser raw; never ship that again.
        import dbpf_gate
        try:
            for report in dbpf_gate.check_archive(runtime_temporary, require_originals=True):
                print("package gate PASS", report["name"], {k: v for k, v in report.items() if k != "name"})
        except dbpf_gate.GateError as error:
            runtime_temporary.unlink()
            raise SystemExit(f"package gate FAILED: {error}")
        os.replace(runtime_temporary, runtime)
        stories_editions.reuse_runtime(runtime, previous_runtime)
        (assets / "runtime.version").write_text(hashlib.sha256(runtime.read_bytes()).hexdigest(), encoding="ascii")
        (assets / "licenses").mkdir(exist_ok=True)
        shutil.copyfile(ROOT / "reference/pcrecomp/LICENSE", assets / "licenses/pcrecomp.txt")
        shutil.copyfile(ROOT / "reference/mojoshader/LICENSE.txt", assets / "licenses/mojoshader.txt")
        # glslang (the native Vulkan renderer's device translations), from the pinned NDK's shaderc sources,
        # which carry no LICENSE file: the license headers of the files the build compiles, each once.
        (assets / "licenses/glslang.txt").write_text(glslang_notice(), encoding="utf-8", newline="\n")
        shutil.copyfile(ROOT / "android/host/fsr1.h", assets / "licenses/fidelityfx-fsr1.txt")
        shutil.copyfile(ROOT / "android/render/sgsr1.h", assets / "licenses/sgsr1.txt")
        # The launcher's texture converter (port.json "textures": TextureCache). arm32 is ETC2 only.
        probes = {}
        ndk = os.environ.get("ANDROID_NDK", str(NDK))
        for target in abis:
            subprocess.run([sys.executable, str(ROOT / "tools/build_texconv.py"), "--abi", target], check=True)
            probes[target] = port_launcher.build_probe(OUT / "probe" / target, prepared["package"], ndk=ndk, api=26, abi=target)
        shutil.copyfile(ROOT / "reference/astcenc/LICENSE.txt", assets / "licenses/astcenc.txt")
        shutil.copyfile(ROOT / "reference/etcpak/LICENSE.txt", assets / "licenses/etcpak.txt")
        shutil.copyfile(XZ_EMBEDDED / "COPYING", assets / "licenses/xz-embedded.txt")
        if "arm64" in abis:
            drivers, driver_licenses = vulkan_drivers()
            for path, name in driver_licenses:
                shutil.copyfile(path, assets / "licenses" / name)
        else:
            drivers = []
        run(TOOLS / "aapt2.exe", "compile", "--dir", ROOT / "android/app/res", "-o", OUT / "resources.zip")
        run(TOOLS / "aapt2.exe", "link", "-I", ANDROID_JAR, "--manifest", prepared["manifest"],
            "--java", OUT / "generated", "-A", assets, "-o", OUT / "base.apk", OUT / "resources.zip")
        sources = sorted((ROOT / "android/app/src").rglob("*.java")) + [Path(p) for p in prepared["sources"]]
        if not with_castaway:
            sources = [p for p in sources if p.name != "CastawayActivity.java"]
        disabled_sources = set()
        for edition in set(stories_editions.EDITIONS) - set(stories):
            activity = stories_editions.EDITIONS[edition][0]
            disabled_sources.update((activity + ".java", activity.replace("Activity", "NativeActivity") + ".java"))
        if not stories:
            disabled_sources.update(("StoriesActivity.java", "StoriesEntryActivity.java", "StoriesEngine.java"))
        sources = [p for p in sources if p.name not in disabled_sources]
        sources += sorted((OUT / "generated").rglob("*.java"))
        if sharing is not None and not graphs:
            sources = share_lifted_packaging.java_sources(sharing, sources, OUT)
        run(JAVA_HOME / "bin/javac.exe", "--release", "8", "-cp", ANDROID_JAR, "-d", OUT / "classes", *sources)
        classes = sorted((OUT / "classes").rglob("*.class"))
        # cmd.exe limits d8.bat to 8191 characters; the launcher's class list exceeds it.
        inputs = OUT / "d8-inputs.txt"
        inputs.write_text("".join(f"{path}\n" for path in classes), encoding="utf-8")
        run(TOOLS / "d8.bat", "--lib", ANDROID_JAR, "--min-api", "26", "--output", OUT / "dex", "@" + str(inputs), shell=False)
        unsigned = OUT / "unsigned.apk"
        shutil.copy(OUT / "base.apk", unsigned)
        with zipfile.ZipFile(unsigned, "a", zipfile.ZIP_DEFLATED) as apk:
            apk.write(OUT / "dex/classes.dex", "classes.dex")
            # Windows aapt2 emits backslashes inside nested asset names.
            for path, name in drivers:
                apk.write(path, "lib/arm64-v8a/" + name)
            for target, library in libraries.items():
                arm32 = target == "arm32"
                libdir = "lib/armeabi-v7a" if arm32 else "lib/arm64-v8a"
                native = "assets/native/armeabi-v7a" if arm32 else "assets/native"
                probe = probes[target]
                texconv = ROOT / "build" / f"{target}-texconv" / "libs2texconv.so"
                apk.write(probe, libdir + "/" + probe.name)
                apk.write(texconv, libdir + "/" + texconv.name)
                apk.write(build_unpacker(target, stories=bool(stories), root=libraries[target]), libdir + "/libs2xz.so")
                if stories:
                    support = OUT / (target + "-storiesrestore.so")
                    triple = "armv7a-linux-androideabi26" if arm32 else "aarch64-linux-android26"
                    run(NDK / "toolchains/llvm/prebuilt/windows-x86_64/bin/clang.exe", "--target=" + triple,
                        "-shared", "-fPIC", "-Os", "-Wl,-z,max-page-size=16384", ROOT / "android/app/stories_restore.c",
                        "-landroid", "-o", support)
                    apk.write(support, libdir + "/libstoriesrestore.so")
                if target in packed_graphs:
                    manifest, generation, payloads, packed_modules = packed_graphs[target]
                    native_graph.write_archive(apk, native + "/", manifest, generation, payloads, packed_modules)
                elif not args.java_only:
                    # libs2xz.so maps this stored asset directly and unpacks it in parallel.
                    with tempfile.TemporaryDirectory(prefix="native-strip-", dir=OUT) as temporary:
                        stripped = strip_library(library, Path(temporary) / library.name)
                        packed, digest, size, sizes = compress_library(stripped, "armthumb" if arm32 else "arm64", low_memory=args.low_memory)
                    apk.write(packed, native + "/libsims2.so.xz", compress_type=zipfile.ZIP_STORED)
                    index_rows = [f"libsims2.so {size} {digest} {CHUNK} {sizes}\n"]
                    for edition, inputs in stories.items():
                        engine = inputs["engines"].get(target)
                        if engine is None:
                            continue
                        filename = stories_editions.EDITIONS[edition][1]
                        packed, digest, size, sizes = packed_stories[edition, target]
                        apk.write(packed, native + "/" + filename + ".xz", compress_type=zipfile.ZIP_STORED)
                        index_rows.append(f"{filename} {size} {digest} {CHUNK} {sizes}\n")
                    if sharing is not None:
                        index_rows.extend(share_lifted_packaging.pack(sharing, target, apk, native,
                            strip_library, compress_library, OUT, low_memory=args.low_memory))
                    apk.writestr(native + "/index.txt", "".join(index_rows))
        aligned = OUT / "aligned.apk"
        run(TOOLS / "zipalign.exe", "-f", "-P", "16", "4", unsigned, aligned)
        apk = OUT / "sims2.apk"
        run(TOOLS / "apksigner.bat", "sign", "--ks", keystore, "--ks-pass", "pass:android", "--key-pass", "pass:android",
            "--out", apk, aligned)
        if args.output is None: args.output = output_container / "sims2.apk"
        if args.output is not None and args.output != apk.resolve():
            args.output.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(apk, args.output)
            apk = args.output
        print(f"APK: {apk} ({apk.stat().st_size / 1e6:.1f} MB)")
        if args.install:
            # Package replacement can relaunch the default profile without the QA intent.
            run(ADB, "-s", args.serial, "shell", "am", "force-stop", PACKAGE)
            run(ADB, "-s", args.serial, "install", "-r", "-g", apk)
            print("installed")
            if not args.java_only and not args.push_lib:
                subprocess.run([str(ADB), "-s", args.serial, "shell", f"run-as {PACKAGE} sh -c 'rm -f files/lib*.so'"],
                               capture_output=True)
        if args.push_lib:
            library = libraries[abi]
            run(ADB, "-s", args.serial, "push", library, "/data/local/tmp/sims2/libsims2.so")
            run(ADB, "-s", args.serial, "shell", f"run-as {PACKAGE} sh -c 'mkdir -p files && "
                "rm -f files/libsims2.so.new && cp /data/local/tmp/sims2/libsims2.so files/libsims2.so.new && chmod 444 files/libsims2.so.new && mv files/libsims2.so.new files/libsims2.so'")
            print(f"pushed {library} into the app's files/libsims2.so")


if __name__ == "__main__":
    main()
