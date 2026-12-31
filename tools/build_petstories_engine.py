"""Build the PS-only console from shared platform sources, no Legacy/CS lift."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import object_reuse
import shader_support
import build_android as b


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--abi", choices=("arm64", "arm32"), default="arm64")
    parser.add_argument("--shared", action="store_true", help="PS-only NativeActivity development library")
    parser.add_argument("--output-dir", type=Path, help="Isolated PS output below build/, ending in -petstories")
    parser.add_argument("--overlay", type=Path, help="PS-only source overlay below build/")
    parser.add_argument("--module-object", type=Path, help="Read-only lifted object snapshot for a private host build")
    parser.add_argument("--private-host", action="store_true", help="Isolated host verification, at most six jobs")
    shader_support.add_arguments(parser)
    args = parser.parse_args()
    if args.shared_support and not args.shared:
        parser.error("--shared-support requires --shared")
    if not 1 <= args.jobs <= 12:
        parser.error("PS builds allow 1..12 jobs")
    from petstories_build import configure_abi, android_abi, included_fragments
    configure_abi(b, args.abi)
    import share_lifted_build
    share_lifted_build.module_ready(b,args,'PS')
    root = b.ROOT
    out = root / ("build/" + args.abi + ("-shared-petstories" if args.shared else "-engine-petstories"))
    if args.output_dir:
        out = args.output_dir.resolve()
        private_output=out.is_relative_to((root/"build/gen114/parityport/out").resolve())
        if not out.is_relative_to((root / "build").resolve()) or not (out.name.endswith("-petstories") or args.private_host and private_output):
            parser.error("PS output must be below build/ and end in -petstories")
    if args.private_host and (args.jobs>6 or not args.module_object or not args.output_dir or not private_output):
        parser.error("Private host builds require a module snapshot, parityport/out directory and at most six jobs")
    overlay = args.overlay.resolve() if args.overlay else None
    if overlay and not overlay.is_relative_to((root / "build").resolve()):
        parser.error("PS overlay must be below build/")
    out.mkdir(parents=True, exist_ok=True)
    b.OUT = out
    b.RENDER_GEN = out / "gen"
    b.render_builtins(); b.glslang_build_info()
    common = list(b.HOST_FLAGS) + b.EMULATED_TLS + ["-DVOID_PETSTORIES", "-Iandroid/render", "-I" + b.MOJO_DIR,
        "-I" + str(b.RENDER_GEN)]
    if args.shared:
        common += ["-DVOID_ANDROID_APP", "-I" + str(b.NDK / "sources/android/native_app_glue")]
    platform = [p for p in (root / "android/host").glob("*.c") if
        not p.name.startswith(("sims2_", "castaway_", "lifestories_")) and p.name not in ("main.c", "android_main.c", "crt_native.c")]
    platform += [root / "android/host/sims2_shims.c", root / "android/host/sims2_ui_quality.c",
                 root / "android/launcher/native/zipmount.c"]
    if args.shared:
        platform += [b.NDK / "sources/android/native_app_glue/android_native_app_glue.c"]
    sources = [(p, common) for p in platform]
    sources += [(p, common) for p in (root / "android/render").glob("*.c")]
    if overlay:
        sources = [(overlay / p.relative_to(root), flags) if p.is_relative_to(root) and
                   (overlay / p.relative_to(root)).is_file() else (p, flags) for p, flags in sources]
    sources += [(root / b.MOJO_DIR / name, list(b.MOJO_FLAGS)) for name in b.MOJO_SOURCES]
    cxx_flags = list(b.COMMON) + b.EMULATED_TLS + ["-O2", "-std=c++17", "-fno-exceptions", "-fno-rtti",
        "-DGLSLANG_OSINCLUDE_UNIX", "-I" + str(b.GLSLANG), "-I" + str(b.RENDER_GEN), "-Iandroid/render"]
    sources += [(p, cxx_flags) for p in [root / "android/render/s2r_glslang.cpp"] + [b.GLSLANG / n for n in b.GLSLANG_SOURCES]]
    sources = shader_support.prepare_sources(b, sources, args.shared_support)
    support_library = None
    if args.shared_support:
        support_library = shader_support.build_library(b, args.abi, args.jobs, args.support_dir)
    cache_path = out / "objects.json"
    cache = json.loads(cache_path.read_text()) if cache_path.is_file() else {}
    # Header changes in either the shared runtime or PS adapter invalidate PS objects only.
    headers = sorted((root / "android").rglob("*.h")) + sorted(b.RENDER_GEN.rglob("*.h")) + [b.RENDER_GEN / "s2r_builtins.inc"]
    headers.append(root / 'android/host/state_storage.inc')
    digest = b.header_digest(headers)
    covered = set(headers)
    compiler = b.sha_file(b.CLANG)
    jobs = []
    for source, flags in sources:
        tag = hashlib.sha256(str(source).encode()).hexdigest()[:10]
        obj = out / "obj" / (source.stem + "-" + tag + ".o")
        inputs = [b.sha_file(source), digest, compiler, flags]
        # Keep the existing key when all fragments already participate in digest.
        fragments = [(str(p), b.sha_file(p)) for p in included_fragments(source, root, flags) if p not in covered]
        if fragments:
            inputs.append(fragments)
        fp = object_reuse.fingerprint(inputs, root)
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
                print(f"[PS host] {i}/{len(jobs)} in {time.monotonic()-started:.0f}s", flush=True)
    cache_path.write_text(json.dumps(cache, indent=1) + "\n")
    if failures:
        (out / "errors.json").write_text(json.dumps(failures, indent=2) + "\n")
        raise SystemExit(1)
    module = root / ("build/" + args.abi + "-petstories/petstories-lifted.o")
    if args.module_object:
        module=args.module_object.resolve()
        if not module.is_relative_to((root/"build").resolve()) or not module.is_file():
            parser.error("Lifted object snapshot must exist below build/")
    import register_sync
    register_sync.validate_module(module, args.abi, 'PS')
    response = out / "link.rsp"
    host_objects,host_library=shader_support.prepare_host_link(b,args.abi,[module]+[j[1] for j in jobs],support_library,args.jobs)
    link_objects,lifted_flags,lifted_record=share_lifted_build.prepare_link(b,args.abi,'PS',host_objects,out,args.jobs)
    response.write_text("\n".join('"' + p.as_posix() + '"' for p in link_objects) + "\n")
    exe = out / ("libsimsps.so" if args.shared else "simsps-probe")
    command = [str(b.CLANGXX), "--target=" + ("armv7a-linux-androideabi26" if args.abi == "arm32" else "aarch64-linux-android26"), *( ["-mthumb", "-mfpu=neon"] if args.abi == "arm32" else []), "-fuse-ld=lld", "-static-libstdc++", "-shared" if args.shared else "-pie",
        "-Wl,--no-undefined", "-Wl,--error-limit=0", "-Wl,--gc-sections", "-Wl,-z,nostart-stop-gc",
        "-Wl,-z,max-page-size=16384", "-Wl,--build-id=sha1", "@" + str(response), "-o", str(exe),
        "-lm", "-lz", "-llog", "-ldl", "-lEGL", "-lGLESv3", "-landroid", "-lOpenSLES", "-laaudio"]
    if support_library is not None:
        command += shader_support.link_flags(support_library, host_library)
        shader_support.check_disk(out)
    command += lifted_flags
    import stories_pgo
    command += stories_pgo.link_flags(b, 'PS')
    (out / "link-command.json").write_text(json.dumps(command, indent=2) + "\n", encoding="utf-8")
    result = subprocess.run(command, cwd=root, capture_output=True, text=True)
    (out / "link.log").write_text(result.stdout + result.stderr)
    print(result.stderr, flush=True)
    if result.returncode:
        raise SystemExit(result.returncode)
    if support_library is not None:
        shader_support.receipt(b, exe, support_library, host_library)
    share_lifted_build.linked(exe,lifted_record)
    register_sync.validate_module(module, args.abi, 'PS')
    receipt = {"target": str(exe.relative_to(root)), "bytes": exe.stat().st_size, "sha256": b.sha_file(exe),
               "module_sha256": b.sha_file(module), "register_sync": register_sync.fingerprint(), "jobs": args.jobs, "host_sources": [str(p.relative_to(root)) for p, _ in sources if p.is_relative_to(root)],
               "ps_only": True, "abi": android_abi(args.abi), "link_command": command}
    (out / "engine.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print("LINKED " + str(exe), flush=True)


if __name__ == "__main__":
    main()
