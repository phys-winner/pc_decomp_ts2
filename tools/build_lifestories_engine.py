"""Build the LS-only console from shared platform sources, no Legacy/CS lift."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import shader_support
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"build/gen101/ls3"))
from ls_common import locked


def load_build(abi="arm64"):
    # Host compilation uses the current build machinery. No frozen overlay
    # tools or overlay include paths may shadow the normal source tree.
    import importlib.util
    from petstories_build import configure_abi
    spec = importlib.util.spec_from_file_location("lifestories_host_build", Path(__file__).with_name("build_android.py"))
    build = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = build
    spec.loader.exec_module(build)
    configure_abi(build, abi)
    build.LS_ABI = abi
    build.LS_ANDROID_ABI = "armeabi-v7a" if abi == "arm32" else "arm64-v8a"
    return build


b = load_build()


def ls_included_fragments(source, seen=None):
    # Included C bodies participate in the cache fingerprint just like headers.
    import re
    seen = set() if seen is None else seen
    found = set()
    for name in re.findall(r'^\s*#\s*include\s*"([^"\n]+\.(?:inc|c))"', source.read_text(encoding="utf-8"), re.M):
        candidates = [source.parent / name, b.ROOT / "android/host" / name, b.RENDER_GEN / name, b.ROOT / "android/render" / name]
        path = next((p.resolve() for p in candidates if p.is_file()), None)
        if path is None:
            raise FileNotFoundError(f"LS included fragment missing: {source}: {name}")
        if path in seen:
            continue
        seen.add(path); found.add(path)
        found.update(ls_included_fragments(path, seen))
    return sorted(found)


def main():
    # The legacy native-lock hop uses -I; opt-in sharing also needs the user's
    # already-installed PE/ELF build dependencies inside that isolated child.
    if __import__('os').environ.get('RECOMP_SHARE_LIFTED')=='1' and sys.flags.isolated:
        import site
        sys.path.append(site.getusersitepackages())
    global b
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--abi", choices=("arm64","arm32"), default="arm64")
    parser.add_argument("--jobs", type=int, default=12)
    parser.add_argument("--shared", action="store_true", help="LS-only NativeActivity development library")
    parser.add_argument("--lock-held",action="store_true")
    parser.add_argument("--output-dir",type=Path,help="Isolated LS build output below build/")
    parser.add_argument("--overlay",type=Path,help="Additional isolated LS source overlay")
    parser.add_argument("--module-object",type=Path,help="Read-only lifted object snapshot for a private host build")
    parser.add_argument("--private-host",action="store_true",help="Isolated host verification, at most six jobs")
    shader_support.add_arguments(parser)
    args = parser.parse_args()
    if args.shared_support and not args.shared:
        parser.error("--shared-support requires --shared")
    if args.private_host:
        private_root=Path(__file__).resolve().parents[1]/"build/gen114/parityport/out"
        if args.jobs>6 or not args.module_object or not args.output_dir or not args.output_dir.resolve().is_relative_to(private_root.resolve()):
            parser.error("Private host builds require a module snapshot, parityport/out directory and at most six jobs")
    elif locked(__file__,sys.argv[1:]): return
    if not 1 <= args.jobs <= 12:
        parser.error("LS builds allow 1..12 jobs")
    b = load_build(args.abi)
    import share_lifted_build
    share_lifted_build.module_ready(b,args,'LS')
    root = b.ROOT
    out = root / (("build/gen102/ls6/native/arm32/shared" if args.shared else "build/gen102/ls6/native/arm32/console") if args.abi=="arm32" else ("build/gen101/ls3/native/shared" if args.shared else "build/gen101/ls3/native/console"))
    if args.output_dir:
        out=args.output_dir.resolve()
        if not out.is_relative_to((root/"build").resolve()): parser.error("LS output must be below build/")
    extra_overlay=args.overlay.resolve() if args.overlay else None
    if extra_overlay and not extra_overlay.is_relative_to((root/"build").resolve()): parser.error("LS overlay must be below build/")
    out.mkdir(parents=True, exist_ok=True)
    b.OUT = out
    b.RENDER_GEN = out / "gen"
    b.render_builtins(); b.glslang_build_info()
    common = list(b.HOST_FLAGS) + b.EMULATED_TLS + ["-D_GNU_SOURCE=", "-DVOID_LIFESTORIES", "-Iandroid/render", "-I" + b.MOJO_DIR,
        "-I" + str(b.RENDER_GEN)]
    if args.shared:
        common += ["-DVOID_ANDROID_APP", "-I" + str(b.NDK / "sources/android/native_app_glue")]
    platform = [p for p in (root / "android/host").glob("*.c") if
        not p.name.startswith(("sims2_", "castaway_", "petstories_")) and p.name not in ("main.c", "android_main.c", "crt_native.c")]
    platform += [root / "android/host/sims2_shims.c", root / "android/host/sims2_ui_quality.c",
                 root / "android/launcher/native/zipmount.c"]
    if args.shared:
        platform += [b.NDK / "sources/android/native_app_glue/android_native_app_glue.c"]
    sources = [(p, common) for p in platform]
    sources += [(p, common) for p in (root / "android/render").glob("*.c")]
    sources += [(root / b.MOJO_DIR / name, list(b.MOJO_FLAGS)) for name in b.MOJO_SOURCES]
    cxx_flags = list(b.COMMON) + b.EMULATED_TLS + ["-O2", "-std=c++17", "-fno-exceptions", "-fno-rtti",
        "-DGLSLANG_OSINCLUDE_UNIX", "-I" + str(b.GLSLANG), "-I" + str(b.RENDER_GEN), "-Iandroid/render"]
    sources += [(p, cxx_flags) for p in [root / "android/render/s2r_glslang.cpp"] + [b.GLSLANG / n for n in b.GLSLANG_SOURCES]]
    if extra_overlay:
        sources=[(extra_overlay/p.relative_to(root),flags) if p.is_relative_to(root) and
                 (extra_overlay/p.relative_to(root)).is_file() else (p,flags) for p,flags in sources]
    sources = shader_support.prepare_sources(b, sources, args.shared_support)
    support_library = None
    if args.shared_support:
        support_library = shader_support.build_library(b, args.abi, args.jobs, args.support_dir)
    cache_path = out / "objects.json"
    cache = json.loads(cache_path.read_text()) if cache_path.is_file() else {}
    # Header changes in either the shared runtime or LS adapter invalidate LS objects only.
    headers = sorted((root / "android").rglob("*.h")) + sorted(b.RENDER_GEN.rglob("*.h")) + [b.RENDER_GEN / "s2r_builtins.inc"]
    headers.append(root / 'android/host/state_storage.inc')
    digest = b.header_digest(headers)
    compiler = b.sha_file(b.CLANG)
    jobs = []
    for source, flags in sources:
        tag = hashlib.sha256(str(source).encode()).hexdigest()[:10]
        obj = out / "obj" / (source.stem + "-" + tag + ".o")
        fragments = [(str(p), b.sha_file(p)) for p in ls_included_fragments(source)]
        fp = hashlib.sha256(json.dumps([b.sha_file(source), fragments, digest, compiler, flags]).encode()).hexdigest()
        jobs.append((source, obj, flags, fp))
    failures = []
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        pending = [pool.submit(b.compile_one, s, o, f, fp, cache) for s, o, f, fp in jobs]
        for i, future in enumerate(as_completed(pending), 1):
            try:
                rel, status, elapsed, entry = future.result()
                cache[rel] = entry
            except Exception as error:
                failures.append(str(error)); print(str(error), flush=True)
            if i % 20 == 0:
                print(f"[LS host] {i}/{len(jobs)} in {time.monotonic()-started:.0f}s", flush=True)
    cache_path.write_text(json.dumps(cache, indent=1) + "\n")
    if failures:
        (out / "errors.json").write_text(json.dumps(failures, indent=2) + "\n")
        raise SystemExit(1)
    module = root / ("build/gen102/ls6/native/arm32/module/lifestories-lifted.o" if args.abi=="arm32" else "build/gen101/ls3/native/module/lifestories-lifted.o")
    if args.module_object:
        module=args.module_object.resolve()
        if not module.is_relative_to((root/"build").resolve()) or not module.is_file():
            parser.error("Lifted object snapshot must exist below build/")
    import register_sync
    register_sync.validate_module(module, args.abi, 'LS')
    response = out / "link.rsp"
    host_objects,host_library=shader_support.prepare_host_link(b,args.abi,[module]+[j[1] for j in jobs],support_library,args.jobs)
    link_objects,lifted_flags,lifted_record=share_lifted_build.prepare_link(b,args.abi,'LS',host_objects,out,args.jobs)
    response.write_text("\n".join('"' + p.as_posix() + '"' for p in link_objects) + "\n")
    exe = out / ("libsimsls.so" if args.shared else "simsls-probe")
    link_target = b.TARGET[:-len(str(b.API))] + str(b.MIN_API) if support_library is not None else b.TARGET
    command = [str(b.CLANGXX), "--target=" + link_target, "-fuse-ld=lld", "-static-libstdc++", "-shared" if args.shared else "-pie",
        "-Wl,--no-undefined", "-Wl,--error-limit=0", "-Wl,--gc-sections", "-Wl,-z,nostart-stop-gc",
        "-Wl,-z,max-page-size=" + ("4096" if args.abi=="arm32" else "16384"), "-Wl,--build-id=sha1", "@" + str(response), "-o", str(exe),
        "-lm", "-lz", "-llog", "-ldl", "-lEGL", "-lGLESv3", "-landroid", "-lOpenSLES", "-laaudio"]
    if args.abi=="arm32": command.append("-latomic")
    if support_library is not None:
        command += shader_support.link_flags(support_library, host_library)
        shader_support.check_disk(out)
    command += lifted_flags
    import stories_pgo
    command += stories_pgo.link_flags(b, 'LS')
    result = subprocess.run(command, cwd=root, capture_output=True, text=True)
    (out / "link.log").write_text(result.stdout + result.stderr)
    print(result.stderr, flush=True)
    if result.returncode:
        raise SystemExit(result.returncode)
    if support_library is not None:
        shader_support.receipt(b, exe, support_library, host_library)
    share_lifted_build.linked(exe,lifted_record)
    register_sync.validate_module(module, args.abi, 'LS')
    receipt = {"target": str(exe.relative_to(root)), "bytes": exe.stat().st_size, "sha256": b.sha_file(exe),
               "module_sha256": b.sha_file(module), "register_sync": register_sync.fingerprint(), "jobs": args.jobs, "host_sources": [str(p.relative_to(root)) for p, _ in sources if p.is_relative_to(root)],
               "ls_only": True, "abi": b.LS_ANDROID_ABI, "link_command": command}
    (out / "engine.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print("LINKED " + str(exe), flush=True)


if __name__ == "__main__":
    main()
