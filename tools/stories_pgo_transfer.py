"""Fill unobserved Stories PGO records before freezing shared release builds.

The trained profiles stay immutable. RECOMP_CROSS_PGO=1 also enables this in
standalone builds, 0 disables it. Explicit Stories profile choices take priority.
"""
import hashlib
import json
import os
import re
import subprocess
import tempfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

import map_stories_kernels as kernels

NAMES = {"PS": "petstories", "LS": "lifestories", "CS": "castaway"}
PROFILES = {**NAMES, "CS": "legacy"}
RECORD = re.compile(rb"^(sub_[0-9A-F]{8})\n# Func Hash:\n(\d+)\n# Num Counters:\n(\d+)\n"
                    rb"# Counter Values:\n((?:\d+\n)+)", re.M)
COMMENT = re.compile(rb"/\* 0x([0-9A-Fa-f]+): ([^\r\n]*?) \*/")
VA = re.compile(rb"\b0x[0-9a-f]{6,8}\b")
DEFINITION = re.compile(rb"^void (sub_[0-9A-F]{8})\(void\) \{\r?$", re.M)


def normalized(body):
    """Keep local branch destinations and address equality, even across relocations."""
    lines = COMMENT.findall(body)
    if len(lines) < 4:
        return None
    labels = {int(pc, 16): i for i, (pc, _) in enumerate(lines)}
    slots = {}

    def replace(match):
        value = int(match[0], 16)
        if value in labels:
            return b"L%d" % labels[value]
        if 0x400000 <= value < 0x2000000:
            return b"A%d" % slots.setdefault(value, len(slots))
        return match[0]

    return hashlib.sha256(VA.sub(replace, b"\n".join(op.lower() for _, op in lines))).digest()


def records(exe, path):
    text = subprocess.check_output([exe, "show", "--all-functions", "--counts", "--text", path])
    found = {}
    for name, cfg, n, data in RECORD.findall(text.replace(b"\r", b"")):
        if int(name[4:], 16) >= 0x1400000:
            continue
        values = tuple(map(int, data.split()))
        if len(values) != int(n):
            raise ValueError(f"Bad counter vector for {name!r} in {path}")
        # Multiple CFG versions in a profile are ambiguous.
        found[name] = (int(cfg), values) if name not in found else None
    return found


def index(paths):
    result = {}
    for path in paths:
        data = path.read_bytes()
        for match in DEFINITION.finditer(data):
            if int(match[1][4:], 16) >= 0x1400000:
                continue
            end = data.index(b"\n}", match.end()) + 2
            key = normalized(data[match.end():end])
            if key:
                result[key] = (match[1], path, match.start(), end) if key not in result else None
    return result


def candidates(indexes, profiles):
    for ed, entries in indexes.items():
        for key, entry in entries.items():
            if not entry:
                continue
            target = profiles[ed].get(entry[0])
            if not target or any(target[1]):
                continue
            offers = []
            for other in indexes:
                peer = indexes[other].get(key)
                if ed == other or not peer:
                    continue
                source = profiles[other].get(peer[0])
                if source and source[1][0]:
                    same = (target[0], len(target[1])) == (source[0], len(source[1]))
                    if same or "CS" in (ed, other):
                        offers.append((same, max(source[1]), other, peer[0]))
            if offers:
                same, _, other, name = max(offers)
                yield ed, entry, other, name, same


INCREMENT = re.compile(rb"@llvm.instrprof.increment\(ptr @__profn_(sub_\w+), i64 (-?\d+), "
                       rb"i32 (\d+), i32 (\d+)\).*?!dbg !(\d+)")
LOCATION = re.compile(rb"^!(\d+) = !DILocation\(line: (\d+), column: (\d+),", re.M)


def instrument(root, clang, code, stories):
    """Identify Clang's own counter numbering. No target object is emitted."""
    flags = ["-DVOID_PETSTORIES", "-include", "petstories_runtime.h"] if stories else []
    cmd = [clang, "--target=aarch64-linux-android29", "-Iandroid/runtime", "-Iandroid/host",
           "-DRECOMP_GENERATED_CODE", "-DRECOMP_LOCAL_REGS", "-DRECOMP_PLAIN_MEMORY",
           "-O2", "-w", "-fprofile-instr-generate", "-Xclang", "-disable-llvm-passes",
           "-gline-tables-only", "-S", "-emit-llvm", *flags, "-x", "c", "-", "-o", "-"]
    ir = subprocess.check_output(cmd, cwd=root, input=code)
    locations = {i: (int(line), int(col)) for i, line, col in LOCATION.findall(ir)}
    layouts = {}
    lines = code.splitlines()
    for name, cfg, n, index_, debug in INCREMENT.findall(ir):
        if name not in layouts:
            layouts[name] = (int(cfg) % (1 << 64), [None] * int(n))
        line, col = locations.get(debug, (0, 0))
        if not line or line > len(lines):
            continue
        site = lines[line - 1][col - 1:]
        layouts[name][1][int(index_)] = "ret" if site.startswith(b"RECOMP_RET_JUMP(") else (line, col)
    return layouts


def project(source, target, before, after):
    """CS expands RET dispatch inline. Only insert/remove *unexecuted* RET counters."""
    for profile, layout in ((source, before), (target, after)):
        if not layout or layout[0] != profile[0] or len(layout[1]) != len(profile[1]):
            return None
    # Clang reserves some dead counter slots without emitting an increment.
    # Accept holes only in identical positions and only if the donor has zero.
    if any(n for n, loc in zip(source[1], before[1]) if loc in (None, "ret")):
        return None
    if [x for x in before[1] if x != "ret"] != [x for x in after[1] if x != "ret"]:
        return None
    counts = iter(n for n, loc in zip(source[1], before[1]) if loc != "ret")
    return tuple(0 if loc == "ret" else next(counts) for loc in after[1])


def batch(root, clang, rows, profiles):
    # Compile identical C under the two return ABIs. Both resulting CFG hashes
    # must match the respective frozen training records. Reject other changes.
    code = b"\n".join(body for _, _, _, _, body in rows)
    decls = sorted(set(re.findall(rb"\bsub_[0-9A-F]{8}\b", code)))
    code = (b'#include "recomp_types.h"\nvoid void_lift_trap(uint32_t, const char *);\n' +
            b"".join(b"void " + n + b"(void);\n" for n in decls) + code)
    with ThreadPoolExecutor(2) as pool:
        cs, stories = pool.map(lambda s: instrument(root, clang, code, s), (False, True))
    for ed, name, other, donor, _ in rows:
        left, right = (stories, cs) if ed == "CS" else (cs, stories)
        values = project(profiles[other][donor], profiles[ed][name], left.get(name), right.get(name))
        if values:
            yield ed, name, other, donor, values


def transfers(root, clang, indexes, profiles):
    pending = []
    size = 0
    for ed, (name, path, start, end), other, donor, same in candidates(indexes, profiles):
        if same:
            yield ed, name, other, donor, profiles[other][donor][1]
            continue
        with path.open("rb") as f:
            f.seek(start)
            body = f.read(end - start)
        if b"RECOMP_RET_JUMP(" not in body or b"RECOMP_ITAIL(" in body:
            continue
        if size > 600000 or any(name == r[1] for r in pending):
            yield from batch(root, clang, pending, profiles)
            pending, size = [], 0
        pending.append((ed, name, other, donor, body))
        size += len(body)
    if pending:
        yield from batch(root, clang, pending, profiles)


def merge(directory, original, exe, edition, rows):
    """Add only vectors for the destination's original zero-count records."""
    extra = directory / (edition + ".txt")
    hot = NAMES[edition] + ".hot.txt"
    profile = PROFILES[edition] + ".profdata"
    names = set((original / hot).read_bytes().split())
    with extra.open("wb") as f:
        for name, cfg, counts in sorted(rows):
            names.add(name)
            f.write(b"%s\n# Func Hash:\n%d\n# Num Counters:\n%d\n# Counter Values:\n"
                    % (name, cfg, len(counts)))
            f.write(b"".join(b"%d\n" % n for n in counts) + b"\n")
    (directory / hot).write_bytes(b"".join(n + b"\n" for n in sorted(names)))
    inputs = [original / profile] + ([extra] if rows else [])
    subprocess.run([exe, "merge", "-j", "1", *inputs, "-o", directory / profile], check=True)


def generate(root, out, clang, exe, paths):
    trained = root / "build/pgo"
    with ThreadPoolExecutor(3) as pool:
        profiles = dict(zip(NAMES, pool.map(lambda e: records(exe, trained / (PROFILES[e] + ".profdata")), NAMES)))
    # Use processes only for the CPU-bound Python normalization.
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(3) as pool:
        indexes = dict(zip(NAMES, pool.map(index, paths)))
    manifest = {}
    rows = {ed: [] for ed in NAMES}
    for ed, name, other, donor, counts in transfers(root, clang, indexes, profiles):
        rows[ed].append((name, profiles[ed][name][0], counts))
        manifest[ed + ":" + name.decode()] = [other, donor.decode(), counts[0], max(counts)]
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(lambda e: merge(out, trained, exe, e, rows[e]), NAMES))
    (out / "transfers.json").write_text(json.dumps(manifest, sort_keys=True, indent=1) + "\n", encoding="utf-8")


def digest(paths):
    result = hashlib.sha256()
    for path in paths:
        result.update(path.name.encode())
        result.update(hashlib.sha256(path.read_bytes()).digest())
    return result.digest()


@lru_cache(None)
def prepare(root, cache, clang):
    exe = clang.with_name("llvm-profdata.exe")
    paths = [sorted((root / kernels.GENERATED[e]).glob("*.c")) for e in NAMES]
    original = root / "build/pgo"
    files = [Path(__file__), clang, exe, root / "android/host/petstories_runtime.h",
             *sorted((root / "android/runtime").glob("*.h")),
             *(original / (v + ".profdata") for v in PROFILES.values()),
             *(original / (v + ".hot.txt") for v in NAMES.values())]
    if not all(paths):
        raise ValueError("Lift PS, LS and CS before preparing cross-edition PGO")
    with ThreadPoolExecutor(2) as pool:
        key = hashlib.sha256(b"".join(pool.map(digest, [files, *paths]))).hexdigest()
    directory = cache / key
    if not directory.exists():
        cache.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache) as temp:
            stage = Path(temp) / "output"
            stage.mkdir()
            generate(root, stage, clang, exe, paths)
            try:
                stage.rename(directory)
            except OSError:
                if not directory.is_dir():
                    raise
    return directory


def directory(root):
    """Bind profile and hot-list consumers to the same immutable generation."""
    shared = os.environ.get("RECOMP_SHARE_LIFTED") == "1"
    if os.environ.get("RECOMP_CROSS_PGO", "1" if shared else "0") != "1":
        return root / "build/pgo"
    if any(os.environ.get(key, "").strip() for key in ("STORIES_PGO", "STORIES_PGO_PS", "STORIES_PGO_LS")):
        return root / "build/pgo"
    import build_android
    return prepare(root, root / "build/pgo-transfer", build_android.CLANG)

