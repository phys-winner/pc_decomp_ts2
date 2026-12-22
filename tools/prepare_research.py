"""Create, check, pack and restore the local analysis files in research/ida/.

The lifter needs them. Git holds only those that cannot be recreated exactly
(SimsCS.*, Sims2EP9.*); the others are local:

    <module>.ida.json, <module>.switches.json   exported from IDA (this script)
    SimsCS.resolver.json                        accumulated Castaway resolver graph;
                                                NOT an IDA export, restore it from Git or a pack

    python -X utf8 tools/prepare_research.py                      # export what is missing
    python -X utf8 tools/prepare_research.py --module SimsPS --force
    python -X utf8 tools/prepare_research.py --check
    python -X utf8 tools/prepare_research.py --pack  D:/backup/research.zip
    python -X utf8 tools/prepare_research.py --restore D:/backup/research.zip

Exporting needs IDA with idalib (`import idapro`). The original PE is read from
original/ and verified by SHA-256. original/<module>.i64 is used when present
(or --database); otherwise IDA analyses the PE from scratch, which takes from
seconds (ijl15) to about 45 minutes (Sims2EP9). IDA works on a copy in
build/research-ida/, so the original database is never written.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]
RESEARCH = ROOT / "research/ida"
WORK = ROOT / "build/research-ida"
# scope: None = every executable section. functions/switches: counts of the
# exports the 0.6-dev engines were lifted from; a much smaller export means
# that the analysis did not finish.
MODULES = {
    "Sims2EP9": dict(file="Sims2EP9.exe", scope=None, functions=106930, switches=1301,
                     sha256="7b65c2e8cb3100368d3e10db422768d99ef07169a7cee3aa30e6908aefd0ea88"),
    "ijl15": dict(file="ijl15.dll", scope=None, functions=576, switches=31,
                  sha256="41d37bfb0a39017497e0aa373dc01f71ac9c5046c75f7cd269bee52112a5f3a1"),
    "SimsCS": dict(file="SimsCS.exe", scope=".text", functions=41583, switches=794,
                   sha256="cf3a34df999fc50e73ca9b67ae1269702b903ab0cff3b5a9b64486c9adc10081"),
    "SimsPS": dict(file="SimsPS.exe", scope=".text", functions=48947, switches=843,
                   sha256="d222cf42ac224c15d5f8b0996b180feb506ea52188008693a507c51e8c72551b"),
    "SimsLS": dict(file="SimsLS.exe", scope=None, functions=66497, switches=1175,
                   sha256="279ec7aff8858ae1eccb637bff9f757f2a0de4021c7262d09f81647f348e56f5"),
}
RESOLVER = "SimsCS.resolver.json"
TOLERANCE = 0.98


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def names():
    return [f"{name}.{kind}.json" for name in MODULES for kind in ("ida", "switches")] + [RESOLVER]


def problems(folder, name):
    """Problems of one file; an empty list means that the lifter can use it."""
    path = folder / name
    if not path.is_file():
        return ["missing"]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        return [f"not valid JSON: {error}"]
    module, kind = name.split(".")[:2]
    spec = MODULES[module]
    found = []
    # The oldest exports carry no source hash; they are checked by count only.
    if data.get("source_sha256", spec["sha256"]) != spec["sha256"]:
        found.append("made from another executable")
    if kind == "resolver":
        if data.get("schema") != 1 or not data.get("sites") or not data.get("entries"):
            found.append("not a resolver graph")
        return found
    key = "functions" if kind == "ida" else "switches"
    count = len(data.get(key, []))
    if count < spec[key] * TOLERANCE:
        found.append(f"{count} {key}, expected about {spec[key]}: analysis incomplete")
    return found


def check(folder, wanted):
    bad = 0
    for name in wanted:
        found = problems(folder, name)
        bad += bool(found)
        print(f"{'FAIL' if found else 'PASS'} {name}{': ' + '; '.join(found) if found else ''}", flush=True)
        if found and name == RESOLVER:
            print("     This graph cannot be exported from IDA. Restore it with --restore PACK.zip,\n"
                  "     or from Git: "
                  "git restore research/ida/SimsCS.resolver.json", flush=True)
    return bad


def export(name, database, output, seconds):
    """Runs in its own process: idalib keeps one database per process."""
    import idapro  # must load before the ida_* modules
    import ida_auto
    import ida_bytes
    import ida_funcs
    import ida_idaapi
    import ida_nalt
    import ida_segment
    import idautils

    spec = MODULES[name]
    start = time.monotonic()
    analysed = database.suffix.lower() == ".i64"
    if analysed:
        ida_auto.enable_auto(False)  # export the saved analysis as it is
    if idapro.open_database(str(database), False):
        raise SystemExit(f"IDA cannot open {database}")
    try:
        digest = ida_nalt.retrieve_input_file_sha256()
        if digest is None or digest.hex() != spec["sha256"]:
            raise SystemExit(f"{database}: the database belongs to another executable")
        # Keep plain addresses: IDA reuses segment objects, so stored ones go stale.
        segments = []
        for ea in idautils.Segments():
            segment = ida_segment.getseg(ea)
            title = ida_segment.get_segm_name(segment)
            if title == spec["scope"] if spec["scope"] else segment.perm & ida_segment.SEGPERM_EXEC or title == ".text":
                segments.append((segment.start_ea, segment.end_ea))
        if not segments:
            raise SystemExit(f"{database}: no code segment")
        complete = True
        if not analysed:
            ida_auto.enable_auto(True)
            report = start
            if spec["scope"] is None and not seconds:
                ida_auto.auto_wait()
            # The protected sections of SimsCS and SimsPS can keep the full queue
            # busy for hours, so only the queue of the original code is drained.
            for low, high in segments:
                while ida_auto.auto_make_step(low, high):
                    now = time.monotonic()
                    if now - report >= 60:
                        print(f"{name}: analysing, {now - start:.0f} s", flush=True)
                        report = now
                    if seconds and now - start > seconds:
                        complete = False
                        break
            ida_auto.enable_auto(False)
        functions, switches = [], []
        for low, high in segments:
            for ea in idautils.Functions(low, high):
                function = ida_funcs.get_func(ea)
                tails = []
                if function.tailqty:
                    iterator = ida_funcs.func_tail_iterator_t(function)
                    ok = iterator.first()
                    while ok:
                        chunk = iterator.chunk()
                        tails.append([chunk.start_ea, chunk.end_ea])
                        ok = iterator.next()
                functions.append({"address": ea, "end": function.end_ea, "size": function.end_ea - ea,
                                  "name": ida_funcs.get_func_name(ea), "flags": function.flags, "tails": tails})
            for ea in idautils.Heads(low, high):
                if not ida_bytes.is_code(ida_bytes.get_flags(ea)):
                    continue
                si = ida_nalt.get_switch_info(ea)
                if si is None:
                    continue
                row = {"jump": ea, "table": si.jumps, "count": si.get_jtable_size(),
                       "element_size": si.get_jtable_element_size(), "lowcase": si.lowcase,
                       "default": si.defjump if si.defjump != ida_idaapi.BADADDR else None,
                       "flags": si.flags, "targets": sorted(set(idautils.CodeRefsFrom(ea, 0)))}
                if si.is_indirect():
                    row.update(values=si.values, values_size=si.get_vtable_element_size(), ncases=si.ncases)
                if si.elbase:
                    row["elbase"] = si.elbase
                switches.append(row)
        common = {"input": f"original/{spec['file']}", "source_sha256": spec["sha256"],
                  "image_base": ida_nalt.get_imagebase(), "scope": spec["scope"] or "all executable sections",
                  "from_database": analysed, "analysis_complete": complete,
                  "ida_version": idapro.get_library_version()}
        for kind, key, rows in (("ida", "function", functions), ("switches", "switch", switches)):
            plural = "functions" if kind == "ida" else "switches"
            data = dict(common, **{f"{key}_count": len(rows), plural: rows})
            (output / f"{name}.{kind}.json").write_text(json.dumps(data) + "\n", encoding="utf-8", newline="\n")
    finally:
        # IDA objects must be freed before their database closes; later is a crash.
        function = iterator = chunk = si = segment = None
        idapro.close_database(False)
    print(f"{name}: {len(functions)} functions, {len(switches)} switches, "
          f"{time.monotonic() - start:.0f} s", flush=True)


def run_export(name, folder, database, seconds):
    spec = MODULES[name]
    source = ROOT / "original" / spec["file"]
    if not source.is_file():
        raise SystemExit(f"{source} is missing: copy it from your own installation of the game")
    if sha256(source) != spec["sha256"]:
        raise SystemExit(f"{source}: SHA-256 differs from the supported version")
    if database is not None:
        candidates = [database]
    else:
        saved = source.with_name(source.name + ".i64")
        candidates = ([saved] if saved.is_file() else []) + [source]
    work = WORK / name
    results = [f"{name}.ida.json", f"{name}.switches.json"]
    for database in candidates:
        if not database.is_file():
            raise SystemExit(f"{database} is missing")
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        copy = work / (spec["file"] + (".i64" if database.suffix.lower() == ".i64" else ""))
        shutil.copyfile(database, copy)
        print(f"{name}: exporting from {database}", flush=True)
        try:
            code = subprocess.run([sys.executable, "-X", "utf8", "-W", "ignore::DeprecationWarning",
                                   str(Path(__file__).resolve()), "--worker", name, "--database", str(copy),
                                   "--output", str(work), "--seconds", str(seconds)]).returncode
            found = [f"{result}: {', '.join(p)}" for result in results if (p := problems(work, result))]
            if not (work / "complete").is_file():
                found.insert(0, f"IDA process failed with code {code}")
            if not found:
                folder.mkdir(parents=True, exist_ok=True)
                for result in results:
                    shutil.move(work / result, folder / result)
                return
        finally:
            shutil.rmtree(work, ignore_errors=True)
        print(f"{name}: export rejected, research files unchanged. {'; '.join(found)}", flush=True)
    raise SystemExit(f"{name}: no usable export")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--module", choices=MODULES, action="append", help="only this module (repeatable)")
    parser.add_argument("--force", action="store_true", help="export again even if the files are valid")
    parser.add_argument("--database", type=Path, help="IDA database (.i64) to export from, with one --module")
    parser.add_argument("--seconds", type=float, default=0, help="limit a fresh analysis (0 = until it is done)")
    parser.add_argument("--output", type=Path, default=RESEARCH, help="destination folder")
    parser.add_argument("--check", action="store_true", help="only check the files")
    parser.add_argument("--pack", type=Path, metavar="ZIP", help="save all files to a new archive")
    parser.add_argument("--restore", type=Path, metavar="ZIP", help="restore missing files from an archive")
    parser.add_argument("--worker", choices=MODULES, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        export(args.worker, args.database, args.output, args.seconds)
        # Written last: an exit code alone does not prove that the files are complete.
        (args.output / "complete").touch()
        return
    if args.database and len(args.module or []) != 1:
        parser.error("--database needs exactly one --module")

    if args.pack:
        if check(args.output, names()):
            raise SystemExit("Nothing packed: fix the files above first")
        with zipfile.ZipFile(args.pack, "x", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            for name in names():
                archive.write(args.output / name, name)
        print(f"Packed {len(names())} files: {args.pack} ({args.pack.stat().st_size / 1e6:.1f} MB)")
        return
    if args.restore:
        work = WORK / "restore"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        try:
            with zipfile.ZipFile(args.restore) as archive:
                for name in sorted(set(names()) & set(archive.namelist())):
                    if (args.output / name).exists() and not args.force:
                        print(f"kept existing {name}")
                        continue
                    (work / name).write_bytes(archive.read(name))
                    if found := problems(work, name):
                        raise SystemExit(f"{args.restore}: {name}: {'; '.join(found)}")
                    args.output.mkdir(parents=True, exist_ok=True)
                    shutil.move(work / name, args.output / name)
                    print(f"restored {name}")
        finally:
            shutil.rmtree(work, ignore_errors=True)
    elif not args.check:
        for name in args.module or MODULES:
            pair = [f"{name}.ida.json", f"{name}.switches.json"]
            if args.force or any(problems(args.output, file) for file in pair):
                run_export(name, args.output, args.database, args.seconds)
    wanted = names() if not args.module else [n for n in names() if n.split(".")[0] in args.module]
    raise SystemExit(bool(check(args.output, wanted)))


if __name__ == "__main__":
    main()
