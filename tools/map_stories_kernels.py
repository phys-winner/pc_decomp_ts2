"""Map the native kernels of Legacy and Castaway onto Pet Stories and Life Stories.

The kernels (android/host/sims2_*.c, crt_native.c) replace functions of the statically linked CRT, D3DX and
EA base libraries. Pet Stories and Life Stories link the same objects at other addresses. A counterpart is
accepted only when every instruction is the same up to absolute addresses; the addresses a kernel names itself
(EDITION_VA(...) in its source) are taken from the operands of matching functions, all votes must agree.

  python -X utf8 -B tools/map_stories_kernels.py            writes android/host/stories_kernels.h
  python -X utf8 -B tools/map_stories_kernels.py --check    fails when the committed header is out of date
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HEADER = ROOT / "android/host/stories_kernels.h"
GENERATED = {"B": "generated/sims2-x86", "CS": "generated/castaway-x86",
             "PS": "generated/petstories/petstories-x86", "LS": "generated/lifestories/lifestories-x86"}
KERNEL_SOURCES = ("crt_native.c", "sims2_fast.c", "sims2_load.c", "sims2_bc1.c", "sims2_rgb24.c", "sims2_pixels.c",
                  "sims2_shaderasm.c", "sims2_normalmap.c", "sims2_pie_crt.h")
# The replaced functions, named as in the edition the kernel was written for.
KERNELS = {
    "sub_00CFF130": "memcpy, older copy", "sub_00D006B0": "memcpy and memmove", "sub_00CFFC90": "memset",
    "sub_00CFF0A0": "strlen", "sub_00D03730": "memchr", "sub_00D04A80": "strchr", "sub_00D05190": "strcspn",
    "sub_00CFFD48": "float to 64-bit integer (_ftol2)",
    "sub_00E2DB74": "Type 1 font encoding search",
    "sub_00CAF050": "material variable lookup", "sub_00CEC210": "material tokens",
    "sub_00D069A6": "CRT thread data", "sub_00D00BFA": "ASCII folding", "sub_00D148B0": "ASCII compare without case",
    "sub_00E50BFE": "compression prefix", "sub_00E50A21": "QFS decoder", "sub_00779080": "DBPF resource index",
    "sub_00692ED0": "pipeline application", "sub_00D89BE1": "RGBX row quantizer", "sub_00D8AF2E": "A8 row quantizer",
    "sub_00D89535": "R8G8B8 row quantizer", "sub_00DC36F2": "BC1 block encoder",
    "sub_A003F972": "BGRA expansion", "sub_A003FA24": "BGRX expansion", "sub_A001E89E": "shader assembler cache",
}
# D3DXComputeNormalMap keeps its body; its loops call the kernel (tools/build_android.py native_normal_map_rows).
NORMAL_MAP = "sub_00D3D3AE"
DEFINITION = re.compile(r"^void (sub_[0-9A-Fa-f]{8})(?:_lifted)?\(void\) \{\r?$", re.M)
COMMENT = re.compile(r"/\*\s*0x[0-9A-Fa-f]+:\s*([^\r\n]*?)\s*\*/")
ADDRESS = re.compile(r"0x[0-9a-f]{5,8}\b")
USED = re.compile(r"EDITION_VA\((0x[0-9A-Fa-f]{8})u?\)")


def bodies(path):
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    starts = list(DEFINITION.finditer(text))
    for index, match in enumerate(starts):
        limit = starts[index + 1].start() if index + 1 < len(starts) else len(text)
        end = text.find("\n}", match.end(), limit)
        yield match.group(1), text[match.end():end if end > 0 else limit]


def instructions(body):
    return [comment.lower() for comment in COMMENT.findall(body)]


def scan(job):
    """(name, digest) of every function; the instructions too for a wanted name, digest or address."""
    path, names, wanted, digests = job
    rows = []
    for name, body in bodies(path):
        lines = instructions(body)
        joined = "\n".join(lines)
        digest = hashlib.sha256(ADDRESS.sub("A", joined).encode()).hexdigest()
        keep = name in names or digest in digests or (wanted and any(word in joined for word in wanted))
        rows.append((name, digest, len(lines), lines if keep else None))
    return rows


def edition(pool, key, names=(), wanted=(), digests=()):
    paths = sorted((ROOT / GENERATED[key]).rglob("*.c"))
    if not paths:
        raise SystemExit(f"{GENERATED[key]} is missing: lift the edition first")
    jobs = [(str(path), frozenset(names), tuple(wanted), frozenset(digests)) for path in paths]
    return [row for rows in pool.map(scan, jobs, chunksize=4) for row in rows]


def derive():
    used = {source: sorted({value.lower() for value in USED.findall((ROOT / "android/host" / source).read_text(encoding="utf-8"))})
            for source in KERNEL_SOURCES}
    wanted = sorted({value for values in used.values() for value in values})
    result = {}
    with cf.ProcessPoolExecutor(12) as pool:
        origin = {}
        for key in ("B", "CS"):
            words = ["0x%x" % int(w, 16) for w in wanted if (int(w, 16) >= 0xA0000000) == (key == "B")]
            origin[key] = [row for row in edition(pool, key, set(KERNELS) | {NORMAL_MAP}, words) if row[3] is not None]
        digests = {row[1] for rows in origin.values() for row in rows}
        for target in ("PS", "LS"):
            found = defaultdict(list)
            for name, digest, count, lines in edition(pool, target, digests=digests):
                # The copy protection's section carries its own CRT; it stays as it is.
                if lines is not None and int(name[4:], 16) < 0x01400000:
                    found[digest].append((name, lines))
            functions, votes = {}, defaultdict(lambda: defaultdict(int))
            twins = []

            def vote(name, lines, match):
                votes["0x%x" % int(name[4:], 16)][int(match[0][4:], 16)] += 1
                for ours, theirs in zip(lines, match[1]):
                    for a, b in zip(ADDRESS.findall(ours), ADDRESS.findall(theirs)):
                        votes["0x%x" % int(a, 16)][int(b, 16)] += 1

            for name, digest, count, lines in (row for rows in origin.values() for row in rows):
                matches = found.get(digest, ())
                if name in KERNELS or name == NORMAL_MAP:
                    functions[name] = [m[0] for m in matches]
                if len(matches) == 1 and count >= 4:
                    vote(name, lines, matches[0])
                elif matches and count >= 4:
                    twins.append((name, lines, matches))
            # Equal code twice (D3DX's CPU variants): the pointer to a copy tells which one it is.
            for name, lines, matches in twins:
                known = votes.get("0x%x" % int(name[4:], 16), {})
                chosen = [m for m in matches if int(m[0][4:], 16) in known]
                if len(known) == 1 and len(chosen) == 1:
                    vote(name, lines, chosen[0])
            addresses = {word: sorted(votes.get("0x%x" % int(word, 16), {}).items(), key=lambda item: -item[1]) for word in wanted}
            result[target] = functions, addresses
    return result


def render(result):
    lines = ["/* Written by tools/map_stories_kernels.py: do not edit.",
             " * The native kernels' functions and addresses in Pet Stories and Life Stories. Every function is the",
             " * same instruction by instruction, up to absolute addresses. */", "#pragma once", "#include <stdint.h>", ""]
    problems = []
    for target, macro in (("PS", "VOID_PETSTORIES"), ("LS", "VOID_LIFESTORIES")):
        functions, addresses = result[target]
        lines.append(f"#ifdef {macro}")
        twins = []
        for name, what in KERNELS.items():
            matches = functions.get(name) or []
            if not matches:
                lines.append(f"/* {name} ({what}): no counterpart */")
                continue
            lines.append(f"#define {name} {matches[0]}")
            lines.append(f"#define {name}_lifted {matches[0]}_lifted  /* {what} */")
            twins += [(matches[0], other) for other in matches[1:]]
        lines.append("/* Second copies of the same function: (kernel, copy). */")
        lines.append("#define STORIES_KERNEL_COPIES(X) " + " ".join(f"X({a}, {b})" for a, b in twins))
        owner = functions.get(NORMAL_MAP) or []
        lines.append(f"/* D3DXComputeNormalMap: {owner[0] if len(owner) == 1 else 'no counterpart'} */")
        lines += ["static inline uint32_t stories_va(uint32_t address)", "{", "    switch (address) {"]
        for word, options in addresses.items():
            if len(options) == 1:
                lines.append(f"    case 0x{int(word, 16):08X}u: return 0x{options[0][0]:08X}u;  /* {options[0][1]} operands */")
            else:
                problems.append(f"{target} {word}: {[(hex(a), n) for a, n in options[:4]]}")
        lines += ["    default: return 0;  /* no counterpart: a kernel must refuse it */", "    }", "}", "#endif", ""]
    return "\n".join(lines), problems


def section(target):
    text = HEADER.read_text(encoding="utf-8")
    start = text.index("#ifdef " + {"PS": "VOID_PETSTORIES", "LS": "VOID_LIFESTORIES"}[target])
    return text[start:text.index("\n#endif", start)]


def overrides(target):
    """The guest functions of the edition that a native kernel replaces, as hexadecimal addresses."""
    text = section(target)
    return re.findall(r"^#define sub_[0-9A-F]{8} sub_([0-9A-F]{8})$", text, re.M) + \
        re.findall(r"X\(sub_[0-9A-F]{8}, sub_([0-9A-F]{8})\)", text)


def normal_map_sites(target):
    """The loop addresses for build_android.native_normal_map_rows: Castaway's, moved to the edition's body."""
    text = section(target)
    owner = int(re.search(r"D3DXComputeNormalMap: sub_([0-9A-F]{8})", text)[1], 16)
    minus_one = int(re.search(r"case 0x01199500u: return (0x[0-9A-F]{8})u;", text)[1], 16)
    labels = [owner + at - 0x00D3D3AE for at in (0x00D3D3AE, 0x00D3D891, 0x00D3DC21, 0x00D3D838, 0x00D3D888)]
    return " ".join(["%08X" % label for label in labels] + ["0x%X" % minus_one, "0x%x" % minus_one]).encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    text, problems = render(derive())
    for problem in problems:
        print("no single address:", problem)
    if args.check:
        if not HEADER.is_file() or HEADER.read_text(encoding="utf-8") != text:
            raise SystemExit("android/host/stories_kernels.h is out of date: run tools/map_stories_kernels.py")
        print("PASS Stories kernel map")
        return
    HEADER.write_text(text, encoding="utf-8", newline="\n")
    print("wrote", HEADER.relative_to(ROOT))


if __name__ == "__main__":
    sys.exit(main())
