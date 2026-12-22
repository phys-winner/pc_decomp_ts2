#!/usr/bin/env python3
"""Stories UI bindings proved on the original bytes.

Pet Stories and Life Stories share the font hooks of sims2_ui_quality.c with
Castaway, and Castaway's menu backdrop hook uses slots and offsets known from
Pet Stories. Both are valid only while the original functions are the same
instructions apart from image addresses. The constants come from the sources,
so an edited address fails here and not on a phone.
"""
from __future__ import annotations

import argparse
import re
import struct
from pathlib import Path

import capstone
import pefile
from capstone import x86

ROOT = Path(__file__).resolve().parents[1]


class Image:
    def __init__(self, path: Path):
        pe = pefile.PE(str(path), fast_load=True)
        base = pe.OPTIONAL_HEADER.ImageBase
        self.sections = [(base + s.VirtualAddress, s.get_data(), s.Characteristics,
                          max(s.Misc_VirtualSize, s.SizeOfRawData)) for s in pe.sections]
        self.low = base + 0x1000
        self.high = max(start + size for start, _, _, size in self.sections)
        self.engine = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
        self.engine.detail = True

    def read(self, address: int, size: int) -> bytes:
        for start, data, _, length in self.sections:
            if start <= address < start + length:
                return data[address - start:address - start + size]
        return b""

    def u32(self, address: int) -> int:
        data = self.read(address, 4)
        return struct.unpack("<I", data)[0] if len(data) == 4 else 0

    def instruction(self, address: int):
        return next(self.engine.disasm(self.read(address, 16), address, 1), None)

    def shape(self, ins) -> tuple[list, list[int]]:
        """Operands with image addresses replaced by a mark, and those addresses."""
        shape, addresses = [ins.mnemonic], []
        for op in ins.operands:
            if op.type == x86.X86_OP_REG:
                shape.append(("r", op.reg))
                continue
            if op.type == x86.X86_OP_IMM:
                key, value = ("i",), op.imm & 0xFFFFFFFF
            else:
                mem = op.mem
                key, value = ("m", mem.segment, mem.base, mem.index, mem.scale, op.size), mem.disp & 0xFFFFFFFF
            if self.low <= value < self.high:
                shape.append(key + ("address",))
                addresses.append(value)
            else:
                shape.append(key + (value,))
        return shape, addresses


def compare(a: Image, start_a: int, b: Image, start_b: int) -> tuple[int, str | None]:
    """Walk both functions together. Returns the instruction count and the first difference."""
    todo, seen = [(start_a, start_b)], {}
    while todo:
        x, y = todo.pop()
        while x not in seen:
            i, j = a.instruction(x), b.instruction(y)
            if not i or not j or len(seen) > 4000:
                return len(seen), f"unreadable at {x:08X}/{y:08X}"
            (shape_i, image_i), (shape_j, image_j) = a.shape(i), b.shape(j)
            if shape_i != shape_j:
                return len(seen), f"{x:08X} {i.mnemonic} {i.op_str} / {y:08X} {j.mnemonic} {j.op_str}"
            seen[x] = y
            branch = i.mnemonic.startswith("j") and image_i and i.operands[0].type == x86.X86_OP_IMM
            near = branch and start_a - 0x2000 < image_i[0] < start_a + 0x4000
            if branch and (near or i.mnemonic != "jmp"):
                todo.append((image_i[0], image_j[0]))
            if i.mnemonic in ("ret", "int3", "jmp"):
                break
            x, y = x + i.size, y + j.size
        else:
            if seen[x] != y:
                return len(seen), f"control flow differs at {x:08X}"
    return len(seen), None


def number_rows(text: str, start: str, end: str) -> list[int]:
    body = text[text.index(start) + len(start):]
    return [int(v, 16) for v in re.findall(r"0x([0-9A-F]{8})u", body[:body.index(end)])]


def section(text: str, start: str, end: str) -> str:
    begin = text.find(start)
    if begin < 0:
        raise SystemExit(f"stories ui binding: FAIL, not in the sources: {start}")
    return text[begin:text.index(end, begin + len(start))]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sources", type=Path, default=ROOT)
    parser.add_argument("--original", type=Path, default=ROOT / "original")
    options = parser.parse_args()
    root = options.sources
    images = {n: Image(options.original / f"Sims{n}.exe") for n in ("CS", "PS", "LS")}
    failures: list[str] = []
    checked = 0

    def same(label: str, edition: str, cs: int, other: int) -> None:
        nonlocal checked
        count, error = compare(images["CS"], cs, images[edition], other)
        checked += 1
        if error or not count:
            failures.append(f"{edition} {label} {cs:08X}/{other:08X}: {error}")

    quality = (root / "android/host/sims2_ui_quality.c").read_text(encoding="utf-8")
    features = (root / "android/host/stories_features.h").read_text(encoding="utf-8")
    settings = (root / "android/host/sims2_settings.c").read_text(encoding="utf-8")
    builder = (root / "tools/build_android.py").read_text(encoding="utf-8")

    # Tables, operator new, constructor, map find and insert, Draw, atlas setup.
    castaway = number_rows(quality, "font_cs = {", "};")
    stories = section(quality, "font_stories = {", "};").split("#ifdef VOID_PETSTORIES")
    names = ("font table", "renderer table", "canvas table", "operator new", "constructor", "map find",
             "map insert", "Draw", "atlas setup")
    castaway.remove(0x00933795)  # Draw's return tag, no function
    hooks = {"Begin": (0x00932F60, "sub_A08C2670"), "End": (0x00932B30, "sub_A08C27E0"), "Draw": (0x00933420, "sub_A08C2840"),
             "atlas draw": (0x009367D0, "sub_A08BB970"), "destructor": (0x00E26408, "sub_A090A94E"),
             "atlas bitmap": (0x0092F290, "sub_A08C58C0")}
    for index, edition in enumerate(("PS", "LS")):
        rows: list[int] = []
        for part in stories[1:]:
            rows += [int(v, 16) for v in re.findall(r"0x([0-9A-F]{8})u", part.split("#else")[index].split("#endif")[0])]
        if len(rows) != len(names) or len(castaway) != len(names):
            raise SystemExit(f"{edition}: {len(rows)} font addresses, Castaway {len(castaway)}, expected {len(names)}")
        for name, cs, other in zip(names, castaway, rows):
            if not name.endswith("table"):
                same(name, edition, cs, other)
        # Methods the hooks call through the tables.
        used = {int(v, 16) for v in re.findall(r"font_method\([^;]*?,\s*0x([0-9A-F]+)", quality)}
        for slot in sorted(used):
            same(f"font slot {slot:X}", edition, images["CS"].u32(castaway[0] + slot), images[edition].u32(rows[0] + slot))
        split = features.index("#elif defined(VOID_LIFESTORIES)")
        block = features[:split] if edition == "PS" else features[split:features.index("#else", split)]
        for name, (cs, alias) in hooks.items():
            found = re.search(rf"#define {alias} sub_([0-9A-F]{{8}})\n", block)
            if not found:
                failures.append(f"{edition} {name}: {alias} has no address")
                continue
            same(name, edition, cs, int(found[1], 16))
            if f"#define {alias}_lifted sub_{found[1]}_lifted" not in block:
                failures.append(f"{edition} {name}: the lifted alias differs")

    # Castaway's menu backdrop: Pet Stories' slots, and the stock painter's call order.
    cs_table, ps_table = 0x011CC370, 0x01155830
    for slot in (0x100, 0x148, 0x14C, 0x1F4, 0x238):
        same(f"bitmap slot {slot:X}", "PS", images["CS"].u32(cs_table + slot), images["PS"].u32(ps_table + slot))
    same("bitmap paint", "PS", 0x006D6DCB, 0x006BB733)
    if 0x006D6DCB not in (images["CS"].u32(cs_table + s) for s in range(0, 0x240, 4)):
        failures.append("the bitmap table does not name 006D6DCB")
    order = [int(i.op_str.split("+ ")[1].rstrip("]"), 16) for i in
             images["CS"].engine.disasm(images["CS"].read(0x006D6DCB, 0x122), 0x006D6DCB)
             if i.mnemonic == "call" and "+ " in i.op_str]
    paint = section(settings, "void sub_006D6DCB(void)", "\n}\n")
    ours = [int(v, 16) for v in re.findall(r"cs_backdrop_call\(\w+, 0x([0-9A-F]+)", paint)]
    stock = [s for s in order if s != 0x28]  # 28 asks the image flags; our layout replaces them
    if sorted(ours) != sorted(stock) or [s for s in ours if s != 0x30] != [s for s in stock if s != 0x30]:
        failures.append(f"backdrop calls {[hex(s) for s in ours]}, stock {[hex(s) for s in stock]}")
    for needle, text in (('NATIVE_OVERRIDES += ("sub_006D6DCB",)', builder), ("cs_backdrop_layout(g_ecx);", settings),
                         ("MEM32(window) != 0x011CC370u", settings), ("MEM32(window + 0x10) != 0x0DA36C7Du", settings)):
        if needle not in text:
            failures.append(f"missing in the sources: {needle}")
    if failures:
        raise SystemExit("\n".join(["stories ui binding: FAIL", *failures]))
    print(f"stories ui binding: PASS ({checked} original functions compared)")


if __name__ == "__main__":
    main()
