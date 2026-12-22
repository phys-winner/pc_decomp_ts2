"""Bounded, independent PS IDA catalog/switch export for phase-1 lifting.

python -I tools/ida_petstories.py --seconds 300
Requires idapro/idalib and IDADIR. Like the initial CS export, catalog only
original .text function starts; protected flow needs separate source evidence.
Checkpoints preserve a partial export if more analysis is required later.
"""
import argparse
import hashlib
import json
from pathlib import Path
import time

import idapro
import ida_auto
import ida_bytes
import ida_funcs
import ida_idaapi
import ida_nalt
import ida_segment
import idautils

ROOT = Path(__file__).resolve().parents[1]


def export(spec, source, start, steps, scoped_complete):
    functions, switches = [], []
    text = ida_segment.get_segm_by_name(".text")
    if text is None:
        raise ValueError("PS .text segment is missing")
    for ea in idautils.Functions(text.start_ea, text.end_ea):
        function = ida_funcs.get_func(ea)
        tails = []
        if function.tailqty:
            iterator = ida_funcs.func_tail_iterator_t(function)
            ok = iterator.first()
            while ok:
                chunk = iterator.chunk()
                tails.append([chunk.start_ea, chunk.end_ea])
                ok = iterator.next()
        functions.append({"address": ea, "end": function.end_ea,
                          "size": function.end_ea - ea,
                          "name": ida_funcs.get_func_name(ea),
                          "flags": function.flags, "tails": tails})
    for ea in idautils.Heads(text.start_ea, text.end_ea):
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
    metadata = {"input": source.relative_to(ROOT).as_posix(),
                "source_sha256": spec["sha256"], "image_base": ida_nalt.get_imagebase(),
                "analysis_complete": ida_auto.auto_is_ok(), "scope": ".text",
                "scoped_queue_complete": scoped_complete,
                "analysis_seconds": round(time.monotonic() - start, 1),
                "analysis_steps": steps, "ida_version": idapro.get_library_version()}
    for path, data in [
        (spec["ida_catalog"], dict(metadata, function_count=len(functions), functions=functions)),
        (spec["ida_switches"], dict(metadata, switch_count=len(switches), switches=switches)),
    ]:
        output = ROOT / path
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary = output.with_suffix(output.suffix + ".tmp")
        temporary.write_text(json.dumps(data) + "\n", encoding="utf-8")
        temporary.replace(output)
    print(f"checkpoint: {len(functions)} .text functions, {len(switches)} switches, "
          f"{steps} steps, scoped_complete={scoped_complete}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=300)
    parser.add_argument("--input", type=Path, default=ROOT / "build/gen98/ps/ida/SimsPS.exe")
    args = parser.parse_args()
    spec = json.loads((ROOT / "config/PetStories.json").read_text())
    source = args.input.resolve()
    if hashlib.sha256(source.read_bytes()).hexdigest() != spec["sha256"]:
        raise SystemExit("PS IDA source SHA-256 mismatch")
    ida_auto.enable_auto(False)
    companion = source.with_suffix(source.suffix + ".i64")
    database = companion if companion.is_file() else source
    if idapro.open_database(str(database), False):
        raise SystemExit("cannot open PS IDA input")
    start = time.monotonic()
    steps = 0
    complete = False
    try:
        database_sha = ida_nalt.retrieve_input_file_sha256()
        if database_sha is None or database_sha.hex() != spec["sha256"]:
            raise ValueError("PS IDA database input SHA-256 mismatch")
        text = ida_segment.get_segm_by_name(".text")
        if text is None or ida_nalt.get_imagebase() != int(spec["base"], 0):
            raise ValueError("PS image/segment mismatch")
        ida_auto.enable_auto(True)
        checkpoint = start
        while time.monotonic() - start < args.seconds:
            if not ida_auto.auto_make_step(text.start_ea, text.end_ea):
                complete = True
                break
            steps += 1
            if time.monotonic() - checkpoint >= 60:
                export(spec, source, start, steps, False)
                checkpoint = time.monotonic()
        export(spec, source, start, steps, complete)
    finally:
        ida_auto.enable_auto(False)
        idapro.close_database(True)


if __name__ == "__main__":
    main()
