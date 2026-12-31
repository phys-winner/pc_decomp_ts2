"""Isolated ARM64 compile of the LS lift using build_android's NDK machinery.

Invoked by build_android.py --module SimsLS --compile-only --abi arm64.
Produces an archive of lifted objects, not a runnable engine. No CS/Legacy
address overrides, host sources, protected resolver, PGO, or shared dispatch.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time
import os
import sys


def copied_data_flag_sites(text):
    sites = {
        b"0xA0C412BF": (b"sub_A0C3FD0E", b"MEM32(ebp + 0x5C)"),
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


def compile_module(build, args):
    import object_reuse
    preparation_started = time.monotonic()
    import share_lifted_build
    share_lifted_build.module_ready(build,args,'LS')
    root = build.ROOT
    generated = root / "generated/lifestories"
    directory = generated / "lifestories-x86"
    report = json.loads((directory / "report.json").read_text())
    spec = json.loads((root / "config/LifeStories.json").read_text())
    if report.get("status") != "GENERATED" or not report.get("sources"):
        raise SystemExit("Complete the SimsLS lift first")
    image_path = root / report["input_image"]
    if report["sha256"] != spec["sha256"] or build.sha_file(image_path) != spec["sha256"]:
        raise SystemExit("SimsLS generated input/report/config SHA-256 mismatch")
    out = args.output or root / ("build/gen102/ls6/native/arm32/module" if args.abi=="arm32" else "build/gen101/ls3/native/module")
    out = (root / out).resolve() if not out.is_absolute() else out.resolve()
    build_root = (root / "build").resolve()
    if out == build_root or not out.is_relative_to(build_root):
        raise SystemExit("LS --output must be a strict descendant of build/")
    if not any(out.is_relative_to(root / allowed) for allowed in ("build/gen101/ls3", "build/gen102/ls6")) and not share_lifted_build.owned_output(out):
        raise SystemExit("LS outputs must stay below LS-owned build roots")
    out.mkdir(parents=True, exist_ok=True)
    cache_path = out / "objects.json"
    cache = json.loads(cache_path.read_text()) if cache_path.is_file() else {}
    sources = [directory / name for name in report["sources"]]
    dispatch = generated / "dispatch/recomp_dispatch.c"
    if not dispatch.is_file():
        raise SystemExit("Missing isolated LS dispatch; finish the SimsLS lift first")
    entries = json.loads((directory / "functions.json").read_text())
    dispatch_entries = sorted(entries + json.loads((generated / "ijl15-x86/functions.json").read_text()))
    dispatch_text = dispatch.read_text()
    dispatch_rows = re.findall(r"\{0x([0-9A-F]{8})u, sub_([0-9A-F]{8})\}", dispatch_text)
    if (len(entries) != report["functions"] or
            [(int(va, 16), int(symbol, 16)) for va, symbol in dispatch_rows] != [(va, va) for va in dispatch_entries] or
            '#include "../lifestories-x86/lifestories_funcs.h"' not in dispatch_text):
        raise SystemExit("LS dispatch does not match the isolated lifted function set")
    ijl_directory = generated / "ijl15-x86"
    ijl_report = json.loads((ijl_directory / "report.json").read_text())
    sources += [ijl_directory / name for name in ijl_report["sources"]]
    sources.append(dispatch)
    debug_line_sources = set(filter(None, os.environ.get("LS_DEBUG_LINES_SOURCES", "").split(",")))
    if debug_line_sources - {source.name for source in sources}:
        raise SystemExit("LS_DEBUG_LINES_SOURCES must name existing isolated LS translation units")
    image = build.Image(image_path)
    import pefile
    ps_pe = pefile.PE(str(image_path))
    iat_slots = {item.address for dll in ps_pe.DIRECTORY_ENTRY_IMPORT for item in dll.imports}
    flags = list(build.GENERATED_FLAGS) + [
        "-DRECOMP_LOCAL_REGS", "-DRECOMP_PLAIN_MEMORY",
        "-DVOID_LIFESTORIES", "-include", "android/host/lifestories_runtime.h",
        "-fno-asynchronous-unwind-tables", "-fno-unwind-tables",
    ]
    # The LS CLI can load a frozen build overlay; apply the shared opt-in here too.
    if os.environ.get("RECOMP_DENSITY") == "1" and "-DRECOMP_DENSITY=1" not in flags:
        flags.append("-DRECOMP_DENSITY=1")
    flags += share_lifted_build.compile_flags(args.abi)
    import register_sync
    sync_identity = register_sync.fingerprint()
    flags += build.register_sync_flags()
    import stories_pgo
    flags += stories_pgo.compile_flags(build, 'LS')
    hot_functions = stories_pgo.hot_functions(build, 'LS')
    runtime_headers = sorted((root / "android/runtime").glob("*.h")) + [root / "android/host/lifestories_runtime.h"]
    headers = runtime_headers + sorted(directory.glob("*.h")) + sorted((generated / "ijl15-x86").glob("*.h"))
    digest = build.header_digest(runtime_headers)
    dispatch_digest = build.header_digest(headers)
    compiler = build.sha_file(build.CLANG)
    jobs = []
    full, prune = {}, register_sync.mode() != "0" and hot_functions is not None and os.environ.get("STORIES_PGO") != "generate"
    transformed = 0
    instrumented_calls = sorted({int(value, 16) for value in os.environ.get("LS_INSTRUMENT_CALLS", "").split(",") if value.strip()})
    transform_path = out / "transforms.json"
    transform_cache = json.loads(transform_path.read_text()) if transform_path.is_file() else {}
    audio_header = root / "android/host/lifestories_audio.h"
    audio_overrides = re.findall(r"^#define sub_[0-9A-F]{8} sub_([0-9A-F]{8})$", audio_header.read_text(), re.M)
    feature_header = root / "android/host/stories_features.h"
    feature_text = feature_header.read_text(encoding="utf-8").split("#elif")[1].split("#else")[0]
    audio_overrides += re.findall(r"^#define sub_[0-9A-F]{8} sub_([0-9A-F]{8})$", feature_text, re.M)
    import map_stories_kernels
    audio_overrides += map_stories_kernels.overrides('LS')
    normal_map_sites = map_stories_kernels.normal_map_sites('LS')
    native_names = {"sub_" + pc for pc in audio_overrides}
    from density import transform, fingerprint as density_fingerprint
    transform_digest = hashlib.sha256(json.dumps([build.sha_file(audio_header),build.sha_file(Path(build.__file__)),
        build.sha_file(Path(__file__)),build.sha_file(map_stories_kernels.HEADER),build.sha_file(Path(map_stories_kernels.__file__)),build.sha_file(feature_header),spec["sha256"],instrumented_calls,flags,density_fingerprint()]).encode()).hexdigest()
    transforms_reused = 0
    images = {"lifestories-x86": image, "ijl15-x86": build.Image(generated / "input/ijl15.dll")}
    slots = {name: {item.address for dll in pefile.PE(str(generated / "input" / filename)).DIRECTORY_ENTRY_IMPORT for item in dll.imports}
             for name,filename in (("lifestories-x86","SimsLS.exe"),("ijl15-x86","ijl15.dll"))}

    def fingerprint(path, options, is_dispatch=False):
        return object_reuse.fingerprint([
            build.sha_file(path), dispatch_digest if is_dispatch else digest, compiler, options, sync_identity,
        ], root)

    for source in sources:
        if source != dispatch:
            image = images[source.parent.name]
            iat_slots = slots[source.parent.name]
        original = text = source.read_bytes()
        key = source.relative_to(root).as_posix()
        previous = transform_cache.get(key, {})
        original_digest = hashlib.sha256(original).hexdigest()
        candidate = out / "patched" / source.parent.name / source.name
        whole = out / "full" / source.parent.name / source.name
        reuse_transform = (source != dispatch and previous.get("source_sha256") == original_digest and
            (not prune or whole.is_file() and build.sha_file(whole) == previous.get("full_sha256")) and
            previous.get("transformer_sha256") == transform_digest and candidate.is_file() and
            build.sha_file(candidate) == previous.get("actual_sha256"))
        if source != dispatch and not reuse_transform:
            text = build.direct_jump_tables(text, image)
            text = build.x87_control_word(text)
            text = build.localize_registers(text)
            text = build.native_normal_map_rows(text, sites=normal_map_sites)
            for pc in audio_overrides:
                text = text.replace(f"void sub_{pc}(void) {{".encode(), f"void sub_{pc}_lifted(void) {{".encode())
            text = build.cache_locks(text, "lifestories")
            text = build.setting_handlers(text, "lifestories")
            # The lifter's known-IAT block resumes its own saved return PC.
            # Other LS tail transfers use the general host continuation bridge.
            def raw_iat(match):
                if int(match.group(1),16) in iat_slots:
                    return match.group(0).replace(b"RECOMP_ITAIL",b"LIFESTORIES_ITAIL_RAW",1)
                return match.group(0)
            text = re.sub(rb"RECOMP_ITAIL\(MEM32\(0x([0-9A-Fa-f]+)u\)\);",raw_iat,text)
            # Optional LS diagnosis only: route selected direct calls through the
            # existing dispatch observer, preserving the same guest call frame.
            for address in instrumented_calls:
                text = text.replace(f"RECOMP_CALL(sub_{address:08X})".encode(), f"RECOMP_ICALL(0x{address:08X}u)".encode())
            text, hooked = copied_data_flag_sites(text)
            if source.name == "lifestories_00DA8000.c" and hooked != 1:
                raise ValueError("LS copied-data setter hook site missing or duplicated")
        if not reuse_transform:
            if source != dispatch and hot_functions is not None:
                text = build.cold_minsize(text, hot_functions)
            text = transform(text)
            if source != dispatch:
                if prune:
                    whole.parent.mkdir(parents=True, exist_ok=True)
                    if not whole.is_file() or whole.read_bytes() != text:
                        whole.write_bytes(text)
                text = share_lifted_build.filter_source(args.abi, 'LS', text)
        actual = source
        extra = []
        if reuse_transform or text != original:
            actual = candidate
            actual.parent.mkdir(parents=True, exist_ok=True)
            if not reuse_transform and (not actual.is_file() or actual.read_bytes() != text):
                actual.write_bytes(text)
            extra = ["-I" + source.parent.relative_to(root).as_posix()]
            transformed += 1
            transforms_reused += reuse_transform
            transform_cache[key] = {"source_sha256":original_digest,"transformer_sha256":transform_digest,
                "actual_sha256":build.sha_file(actual)}
            if prune and source != dispatch:
                transform_cache[key]["full_sha256"] = build.sha_file(whole)
                full[actual] = whole
        obj = out / "obj" / source.parent.name / (source.stem + ".o")
        options = flags + extra
        if source.name in debug_line_sources:
            options += ["-gline-tables-only"]
        jobs.append((actual, obj, options, fingerprint(actual, options, source == dispatch)))
    transform_path.write_text(json.dumps(transform_cache,indent=1)+"\n")
    if prune and register_sync.mode() != "0":
        jobs = register_sync.prune_jobs(jobs, full, hot_functions, out / "register-sync",
                                       lambda text: share_lifted_build.filter_source(args.abi, 'LS', text), fingerprint)
    # Diagnostic register-sync modes deliberately add PGO control counters.
    if register_sync.mode() not in ("check", "poison"):
        print('[pgo timing] LS full-job preparation', round(time.monotonic()-preparation_started,2), 'seconds', flush=True)
        stories_pgo.verify(build, 'LS', [(job[0], job[2]) for job in jobs if job[0].name != dispatch.name], out, args.jobs)
    jobs.sort(key=lambda job: -job[0].stat().st_size)
    failures = []
    compiled = reused = 0
    start = time.time()
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        pending = [pool.submit(build.compile_one, s, o, f, fp, cache) for s, o, f, fp in jobs]
        for future in as_completed(pending):
            try:
                rel, status, elapsed, entry = future.result()
            except RuntimeError as error:
                failures.append(str(error))
                print(str(error), flush=True)
                continue
            cache[rel] = entry
            compiled += status == "compiled"
            reused += status == "reused"
            if (compiled + reused) % 25 == 0:
                print(f"[LS] {compiled + reused}/{len(jobs)} in {time.time() - start:.0f}s", flush=True)
                cache_path.write_text(json.dumps(cache, indent=1) + "\n")
    cache_path.write_text(json.dumps(cache, indent=1) + "\n")
    archive = out / "liblifestories-lifted.a"
    summary = {
        "stage": "lifted_module_compile", "abi": build.LS_ANDROID_ABI, "runnable_engine": False,
        "jobs": args.jobs,
        "source_sha256": spec["sha256"], "functions": report["functions"],
        "translation_units": len(jobs), "transformed_units": transformed,
        "compiled": compiled, "reused": reused, "failed": len(failures),
        "errors": failures, "seconds": round(time.time() - start, 1),
        "compiler_sha256": compiler, "flags": flags,
        "instrumented_calls": [f"0x{address:08X}" for address in instrumented_calls],
        "debug_line_sources": sorted(debug_line_sources),
        "transforms_reused": transforms_reused,
    }
    if not failures:
        response = out / "archive.rsp"
        response.write_text("\n".join('"' + job[1].as_posix() + '"' for job in jobs) + "\n")
        # A fresh archive never retains stale members after catalog changes.
        with tempfile.TemporaryDirectory(prefix="ps-archive-", dir=out) as temporary:
            staged_archive = Path(temporary) / archive.name
            result = subprocess.run([str(build.TOOLCHAIN / "bin/llvm-ar.exe"), "rcs",
                                     str(staged_archive), "@" + str(response)], cwd=root,
                                    capture_output=True, text=True)
            if result.returncode:
                summary["archive_error"] = result.stderr
                print("LS archive failed:\n" + result.stderr, flush=True)
            else:
                staged_archive.replace(archive)
                summary["archive"] = str(archive.relative_to(root))
                summary["archive_bytes"] = archive.stat().st_size
                summary["archive_sha256"] = build.sha_file(archive)
        # Resolve all lifted chunks against one another without providing a fake
        # host. This detects duplicate definitions and exposes any missing lifted
        # entries; runtime/HLE symbols deliberately remain undefined at this stage.
        if "archive_error" not in summary:
            partial = out / "lifestories-lifted.o"
            result = subprocess.run([str(build.TOOLCHAIN / "bin/ld.lld.exe"), "-r",
                                     "@" + str(response), "-o", str(partial)],
                                    cwd=root, capture_output=True, text=True)
            if result.returncode:
                summary["partial_link_error"] = result.stderr
                print("LS partial link failed:\n" + result.stderr, flush=True)
            else:
                summary["partial_link"] = str(partial.relative_to(root))
                symbols = subprocess.run([str(build.TOOLCHAIN / "bin/llvm-nm.exe"),
                                          "--undefined-only", "--format=posix", str(partial)],
                                         cwd=root, capture_output=True, text=True, check=True)
                undefined = [line.split()[0] for line in symbols.stdout.splitlines() if line.strip()]
                summary["undefined_host_symbols"] = sorted(undefined)
                shared_names = share_lifted_build.selection(args.abi, 'LS') if share_lifted_build.enabled() else {}
                summary["undefined_shared_dispatch_symbols"] = sorted(set(undefined) & set(shared_names))
                summary["undefined_lifted_symbols"] = sorted(s for s in undefined if s.startswith("sub_") and s not in native_names and s not in shared_names)
                summary["native_audio_overrides"] = sorted(native_names)
                summary["undefined_native_overrides"] = sorted(set(undefined) & native_names)
                if summary["undefined_lifted_symbols"]:
                    print("LS undefined lifted symbols: " + ", ".join(summary["undefined_lifted_symbols"]), flush=True)
    if not failures and 'partial_link' in summary and not summary.get('undefined_lifted_symbols'):
        register_sync.module_written(partial, args.abi, 'LS', sync_identity)
        share_lifted_build.module_written(args.abi, 'LS', partial)
    summary["seconds"] = round(time.time() - start, 1)
    (out / "lifestories-build.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps({key: summary[key] for key in ("compiled", "reused", "failed", "seconds")}), flush=True)
    if (failures or "archive_error" in summary or "partial_link_error" in summary or
            summary.get("undefined_lifted_symbols")):
        raise SystemExit(1)
    print(f"LS lifted module archive: {archive} (host integration/link still required)", flush=True)

def lift(jobs):
    import os, shutil
    from ls_common import ROOT, OUT, OVERLAY, setup, sha, write
    setup()
    command=[sys.executable,"-I","-B",str(OVERLAY/"tools/lift_sims2.py"),"--module","SimsLS","--jobs",str(jobs)]
    subprocess.run(command,cwd=ROOT,check=True)
    generated=ROOT/"generated/lifestories"
    ijl=json.loads((ROOT/"generated/ijl15-x86/report.json").read_text())
    original=ROOT/"original/ijl15.dll"
    assert sha(original)==ijl["sha256"]=="41d37bfb0a39017497e0aa373dc01f71ac9c5046c75f7cd269bee52112a5f3a1"
    target=generated/"ijl15-x86"; target.mkdir(exist_ok=True)
    for name in ijl["sources"]+["ijl15_funcs.h","functions.json","report.json","static-traps.json"]:
        src=ROOT/"generated/ijl15-x86"/name
        if src.exists(): shutil.copyfile(src,target/name)
    shutil.copyfile(original,generated/"input/ijl15.dll")
    sys.path.insert(0,str(OVERLAY/"tools"))
    from liftlib import emit_dispatch
    entries=[]; headers=[]
    for prefix in ("lifestories","ijl15"):
        entries+=json.loads((generated/f"{prefix}-x86/functions.json").read_text())
        headers.append(f"../{prefix}-x86/{prefix}_funcs.h")
    assert len(entries)==len(set(entries))
    emit_dispatch(generated/"dispatch/recomp_dispatch.c",entries,headers)
    write(OUT/"lift-receipt.json",dict(command=command,LS_functions=len(json.loads((generated/"lifestories-x86/functions.json").read_text())),
        IJL_functions=len(json.loads((generated/"ijl15-x86/functions.json").read_text())),combined_dispatch=len(entries),
        ijl_source_reuse="Hash-pinned shared IJL generated C copied unchanged; compiled anew for LS",
        overlay_sha256={p.relative_to(OVERLAY).as_posix():sha(p) for p in (OVERLAY/"tools").glob("*.py")}))

def load_build(abi="arm64"):
    """The current build machinery, as in build_lifestories_engine.py: the lift overlay's frozen copy of
    build_android.py must not decide how the module is compiled."""
    import importlib.util, sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from petstories_build import configure_abi
    spec = importlib.util.spec_from_file_location("lifestories_module_build", Path(__file__).with_name("build_android.py"))
    build = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = build
    spec.loader.exec_module(build)
    configure_abi(build, abi)
    build.LS_ABI = abi
    build.LS_ANDROID_ABI = "armeabi-v7a" if abi == "arm32" else "arm64-v8a"
    return build


def main():
    import argparse,sys
    from pathlib import Path
    root=Path(__file__).resolve().parents[1]
    sys.path.insert(0,str(root/"build/gen101/ls3"))
    from ls_common import locked
    p=argparse.ArgumentParser(description="Isolated LS lift/module build; no shared source writes")
    p.add_argument("--lift-only",action="store_true"); p.add_argument("--jobs",type=int,default=12)
    p.add_argument("--abi",choices=("arm64","arm32"),default="arm64"); p.add_argument("--lock-held",action="store_true")
    p.add_argument("--output",type=Path)
    args=p.parse_args(); assert 1<=args.jobs<=12
    if args.lift_only: lift(args.jobs); return
    if locked(__file__,sys.argv[1:]): return
    compile_module(load_build(args.abi),args)

if __name__=="__main__": main()
