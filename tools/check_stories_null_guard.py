"""The Stories UI control message handler must keep its null guard (build/gen114/fix32/RESULT.md).

PS sub_005782B3, LS sub_0055B9A7 and CS sub_00587CC5 look the control up with std::map operator[] (this+0x124, key
[this+4]), which inserts 0 for an unknown control; the original code then read [0+0x68] (arm32 SIGSEGV, fault address
0x68). config/Sims{PS,LS,CS}.patches.json rewrite the 23 bytes at the block entry so that a null value takes the original
not-found path. This check fails if
  - a patch row is missing, no longer matches the original PE bytes, or no longer decodes to the guard,
  - a lifted function in a generated tree (default generated/; --root DIR for a scratch tree) lacks the guard lines,
  - the legacy on_input handlers stop clamping the pointer to the game rect before moving the cursor.
A missing generated tree is only a SKIP unless --require-generated is given.

    python tools/check_stories_null_guard.py [--root DIR ...] [--require-generated]
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# edition: config, original PE, function, generated dir (below a root), chunk, block entry, call target, the instruction
# addresses of the guarded block and the original not-found target.
EDITIONS = {
    "PS": dict(config="SimsPS", exe="SimsPS.exe", fn=0x005782B3, gen="petstories/petstories-x86", chunk="petstories_00578000.c",
               entry=0x5784EC, callee=0x57644E, join=0x578510, notfound=0x5785CB,
               old="8b46048945e88d45e8508d8e24010000e84ddfffff8b00", new="90908d4604508d8e24010000e851dfffff8b0085c0740d"),
    "LS": dict(config="SimsLS", exe="SimsLS.exe", fn=0x0055B9A7, gen="lifestories/lifestories-x86", chunk="lifestories_00558000.c",
               entry=0x55BBDE, callee=0x559B47, join=0x55BC02, notfound=0x55BCBD,
               old="8b46048945e88d45e8508d8e24010000e854dfffff8b00", new="90908d4604508d8e24010000e858dfffff8b0085c0740d"),
    "CS": dict(config="SimsCS", exe="SimsCS.exe", fn=0x00587CC5, gen="castaway-x86", chunk="castaway_00580000.c",
               entry=0x587EFE, callee=0x585E60, join=0x587F22, notfound=0x587FDD,
               old="8b46048945e88d45e8508d8e24010000e84ddfffff8b00", new="90908d4604508d8e24010000e851dfffff8b0085c0740d"),
}
failures = []


def fail(message):
    failures.append(message)
    print("FAIL", message)


def decode(edition, spec, code):
    """The new bytes as instructions at the entry address (capstone when installed)."""
    try:
        import capstone
    except ImportError:
        return None
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
    return [(i.address, i.mnemonic + " " + i.op_str) for i in md.disasm(code, spec["entry"])]


def check_patches():
    import struct
    for edition, spec in EDITIONS.items():
        rows = json.loads((ROOT / "config" / (spec["config"] + ".patches.json")).read_text(encoding="utf-8"))
        mine = [r for r in rows if int(r["va"], 0) == spec["entry"]]
        if len(mine) != 1:
            fail(f"{edition}: expected one patch row at {spec['entry']:#x}, found {len(mine)}")
            continue
        row = mine[0]
        if row["old"] != spec["old"] or row["new"] != spec["new"]:
            fail(f"{edition}: patch bytes at {spec['entry']:#x} changed")
        new = bytes.fromhex(row["new"])
        old = bytes.fromhex(row["old"])
        if len(new) != len(old) or len(new) != 23:
            fail(f"{edition}: patch length")
        # structure by hand: nop nop | lea eax,[esi+4] | push eax | lea ecx,[esi+0x124] | call callee | mov eax,[eax] | test eax,eax | je short
        if new[:12] != bytes.fromhex("90908d4604508d8e24010000") or new[12] != 0xE8 or new[17:21] != bytes.fromhex("8b0085c0") or new[21] != 0x74:
            fail(f"{edition}: patch is not nop,nop,lea,push,lea,call,mov,test,je-short")
            continue
        call_at = spec["entry"] + 12
        if call_at + 5 + struct.unpack("<i", new[13:17])[0] != spec["callee"]:
            fail(f"{edition}: patched call no longer reaches {spec['callee']:#x}")
        if spec["entry"] + 23 + new[22] != spec["join"]:
            fail(f"{edition}: the short je no longer reaches the original je at {spec['join']:#x}")
        listing = decode(edition, spec, new)
        if listing is not None and [m for _, m in listing][-2:] != ["test eax, eax", f"je {spec['join']:#x}"]:
            fail(f"{edition}: capstone listing {listing[-2:]}")
        exe = ROOT / "original" / spec["exe"]
        if exe.is_file():
            import pefile
            pe = pefile.PE(str(exe), fast_load=True)
            image = pe.get_memory_mapped_image()
            base = pe.OPTIONAL_HEADER.ImageBase
            at = spec["entry"] - base
            if image[at:at + 23] != old:
                fail(f"{edition}: original {spec['exe']} bytes at {spec['entry']:#x} differ from the patch's old bytes")
            # the original near je (0f 84) must still sit at the join address with the not-found target
            je = image[spec["join"] - base:spec["join"] - base + 6]
            target = spec["join"] + 6 + struct.unpack("<i", je[2:])[0] if je[:2] == b"\x0f\x84" else None
            if target != spec["notfound"]:
                fail(f"{edition}: original je at {spec['join']:#x} does not reach {spec['notfound']:#x}")
        else:
            print(f"SKIP {edition}: {exe} not present, original bytes not compared")
        print(f"PASS {edition} patch row at {spec['entry']:#x}: 23 bytes, call, test eax/je short -> {spec['join']:#x} -> not-found {spec['notfound']:#x}")


def function_body(text, name):
    start = text.find(f"void {name}(void) {{")
    if start < 0:
        return None
    end = text.find("\n}\n", start)
    return text[start:end + 3]


def check_generated(root, required):
    for edition, spec in EDITIONS.items():
        path = Path(root) / spec["gen"] / spec["chunk"]
        if not path.is_file():  # scratch layout: <root>/<petstories|lifestories|castaway>/<chunk>
            path = Path(root) / spec["gen"].split("/")[0].replace("-x86", "") / spec["chunk"]
        if not path.is_file():
            (fail if required else print)(f"{'' if required else 'SKIP '}{edition}: {path} not present")
            continue
        body = function_body(path.read_bytes().decode("utf-8").replace("\r\n", "\n"), f"sub_{spec['fn']:08X}")
        if body is None:
            fail(f"{edition}: sub_{spec['fn']:08X} not in {path}")
            continue
        j, nf, e = spec["join"], spec["notfound"], spec["entry"]
        want = [
            (r"eax = esi \+ 0x4; /\* 0x%08X: lea eax, \[esi \+ 4\] \*/" % (e + 2), "key by reference (lea eax,[esi+4])"),
            (r"RECOMP_CALL\(sub_%08X\); /\* 0x%08X: call" % (spec["callee"], e + 12), "map operator[] call"),
            (r"eax = MEM32\(eax\); /\* 0x%08X: mov eax, dword ptr \[eax\] \*/\n    /\* test eax, eax \*/ /\* 0x%08X: test eax, eax \*/\n"
             r"    _flag_a = \(uint32_t\)\(eax\); _flag_b = \(uint32_t\)\(eax\);\n    _cf = 0;\n    _flag_k = FK_TEST;\n"
             r"    if \(TEST_Z\(_flag_a, _flag_b\)\) goto L_%08X; /\* 0x%08X: je" % (e + 17, e + 19, j, e + 21), "test eax,eax / je short to the join"),
            (r"\nL_%08X:\n    if \(recomp_cond_cf\(_flag_k, _flag_a, _flag_b, CC_E, _cf\)\) goto L_%08X; /\* 0x%08X: je" % (j, nf, j),
             "join label in front of the original je"),
            (r"\nL_%08X:\n    eax = MEM32\(esi \+ 0x4\);" % nf, "original not-found path"),
        ]
        bad = [what for pattern, what in want if not re.search(pattern, body)]
        # the unguarded original shape must be gone
        if re.search(r"eax = MEM32\(esi \+ 0x4\); /\* 0x%08X: mov eax, dword ptr \[esi \+ 4\] \*/" % e, body):
            bad.append("the original unguarded key copy is still there")
        if bad:
            fail(f"{edition} {path}: guard missing in sub_{spec['fn']:08X}: " + "; ".join(bad))
        else:
            print(f"PASS {edition} sub_{spec['fn']:08X} in {path}: guard present (test eax,eax -> L_{j:08X} -> L_{nf:08X})")


def check_input_sources():
    for name in ("petstories", "lifestories"):
        text = (ROOT / f"android/host/{name}_android.c").read_text(encoding="utf-8")
        i = text.find("static int32_t on_input")
        body = text[i:text.find("\nvoid android_main", i)]
        clamp, move = body.find("s2_stories_clamp_pointer(&x,&y,"), body.find("void_input_mouse_move(x-(int)cx,y-(int)cy)")
        if '#include "stories_input.h"' not in text or not (0 < clamp < move):
            fail(f"{name}_android.c: on_input must clamp x/y (s2_stories_clamp_pointer) before void_input_mouse_move")
        else:
            print(f"PASS {name}_android.c on_input clamps x/y to the game rect before the cursor step")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", action="append", help="generated tree(s) to check (default: generated/)")
    parser.add_argument("--require-generated", action="store_true")
    args = parser.parse_args()
    check_patches()
    for root in args.root or [ROOT / "generated"]:
        check_generated(root, args.require_generated)
    check_input_sources()
    if failures:
        print(f"{len(failures)} failure(s)")
        return 1
    print("PASS stories null guard")
    return 0


if __name__ == "__main__":
    sys.exit(main())
