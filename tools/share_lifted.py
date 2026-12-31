"""Address-parameterized lifted-code sharing experiments.

All inputs and outputs are isolated below --output (default build/gen114/size).
The original x86 is a candidate filter. Generated C token equality, after
reversible address substitution, is mandatory for *every* accepted member.
Nothing enables sharing in production until the complete integration is tested.
"""
from __future__ import annotations

import argparse
import bisect
import concurrent.futures as cf
from collections import Counter, defaultdict
import hashlib
import itertools
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
MODULES = {
    "CS": ("generated/castaway-x86", "SimsCS"),
    "PS": ("generated/petstories/petstories-x86", "SimsPS"),
    "LS": ("generated/lifestories/lifestories-x86", "SimsLS"),
    "B": ("generated/sims2-x86", "Sims2EP9"),
}
DEF = re.compile(rb"^void (sub_([0-9A-Fa-f]+))(?:_lifted)?\(void\) \{\r?$", re.M)
END = re.compile(rb"\n\}\r?(?:\n|$)")
COMMENTS = re.compile(rb"/\*\s*0x([0-9A-Fa-f]+):\s*([^\r\n]*?)\*/")
# Keep strings/chars indivisible and recognize C preprocessing numbers, including
# exponents. Removing whitespace is not tokenization: e.g. + + must stay two tokens.
LEX = re.compile(r'''/\*.*?\*/|//[^\n]*|(?:u8|[LuU])?"(?:\\.|[^"\\])*"|(?:[LuU])?'(?:\\.|[^'\\])*'|(?:\d|\.\d)(?:[eEpP][+-]|[\w.])*|[A-Za-z_]\w*|>>=|<<=|\.\.\.|->|\+\+|--|&&|\|\||<=|>=|==|!=|\+=|-=|\*=|/=|%=|&=|\|=|\^=|<<|>>|##|[^\s]''', re.S)
INT = re.compile(r"(0[xX][0-9a-fA-F]+|[0-9]+)([uUlL]*)\Z")
SYMBOL = re.compile(r"sub_([0-9A-Fa-f]+)\Z")
LABEL = re.compile(r"L_([0-9A-Fa-f]+)\Z")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        data = data.encode("utf-8")
    if not path.is_file() or path.read_bytes() != data:
        path.write_bytes(data)


def dump(path, value):
    # Full plans are hundreds of MiB. Avoid retaining both a giant JSON string
    # and its UTF-8 copy while the complete per-member proof is still resident.
    import threading
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_name(path.name+f'.{os.getpid()}.{threading.get_ident()}.tmp')
    try:
        with temporary.open('w',encoding='utf-8',newline='\n',buffering=1<<20) as handle:
            json.dump(value,handle,indent=2,sort_keys=True)
            handle.write('\n')
        if path.is_file():
            with path.open('rb') as previous,temporary.open('rb') as current:
                same=hashlib.file_digest(previous,'sha256').digest()==hashlib.file_digest(current,'sha256').digest()
            if same:
                temporary.unlink();return
        temporary.replace(path)
    finally:
        if temporary.exists():temporary.unlink()


def disk_guard(path,minimum=12_000_000_000):
    free=shutil.disk_usage(path).free
    if free<minimum:
        raise RuntimeError(f'Link stopped: {free:,} free bytes < {minimum:,}; clean superseded task-local intermediates')
    return free


def tokens(data):
    if isinstance(data, bytes):
        data = data.decode("utf-8")
    return [m[0] for m in LEX.finditer(data) if not m[0].startswith(("/*", "//"))]


def restore_tokens(template,bindings):
    out=[]
    for token in template:
        value=bindings.get(token,token)
        out.extend(value if isinstance(value,list) else [value])
    return out


def render_with_directives(body,template,bindings,replacements):
    """Preserve preprocessing directive line boundaries while substituting C
    tokens. Ordinary bodies retain the compact deterministic token rendering.
    """
    if not re.search(r"^\s*#",body,re.M):
        return " ".join(replacements.get(t,t) for t in template)
    spans=[m for m in LEX.finditer(body) if not m[0].startswith(("/*","//"))]
    out=[]
    index=position=0
    for token in template:
        bound=bindings.get(token,token)
        width=len(bound) if isinstance(bound,list) else 1
        expected=bound if isinstance(bound,list) else [bound]
        part=spans[index:index+width]
        if [m[0] for m in part]!=expected:
            raise AssertionError("Directive renderer does not match the proved C tokens")
        start,finish=part[0].start(),part[-1].end()
        out.extend((body[position:start],replacements.get(token,body[start:finish])))
        position=finish
        index+=width
    if index!=len(spans):
        raise AssertionError("Unconsumed C tokens in directive renderer")
    out.append(body[position:])
    return "".join(out)


def directive_shape(body):
    """Record directive position/end tokens, not insignificant ordinary whitespace."""
    pieces=[]
    position=0
    for match in LEX.finditer(body):
        if match[0].startswith(("/*","//")):
            pieces.extend((body[position:match.start()],re.sub(r"[^\r\n]"," ",match[0])))
            position=match.end()
    pieces.append(body[position:])
    body="".join(pieces)
    seen=0
    shape=[]
    for line in body.splitlines():
        ts=tokens(line)
        if ts and ts[0]=="#":
            shape.append((seen,tuple(ts)))
        seen+=len(ts)
    return shape


def definitions(data):
    for m in DEF.finditer(data):
        end = END.search(data, m.end())
        if end is None:
            raise ValueError(f"unterminated {m[1]!r}")
        yield int(m[2], 16), m.start(), end.end(), data[m.end():end.start()]


class Image:
    def __init__(self, path):
        import pefile
        import capstone
        self.data = Path(path).read_bytes()
        pe = pefile.PE(data=self.data, fast_load=True)
        self.base = pe.OPTIONAL_HEADER.ImageBase
        self.end = self.base + pe.OPTIONAL_HEADER.SizeOfImage
        self.sections = sorted((self.base+s.VirtualAddress, s.PointerToRawData, s.SizeOfRawData) for s in pe.sections)
        self.starts = [s[0] for s in self.sections]
        self.md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
        self.md.detail = True

    def instruction(self, pc):
        i = bisect.bisect_right(self.starts, pc)-1
        if i < 0:
            return None
        start, off, size = self.sections[i]
        if not 0 <= pc-start < size:
            return None
        return next(self.md.disasm(self.data[off+pc-start:off+min(pc-start+15, size)], pc, count=1), None)

    def signature(self, va, body):
        import capstone as cs
        addresses = list(dict.fromkeys(int(pc, 16) for pc, _ in COMMENTS.findall(body)))
        seen = set(addresses)
        slots, chunks, calls, nbytes = {}, [], [], 0
        for pc in addresses:
            ins = self.instruction(pc)
            if ins is None:
                return None
            data = bytearray(ins.bytes)
            branch = ins.group(cs.CS_GRP_JUMP) or ins.group(cs.CS_GRP_CALL)
            locations = []
            for operand in ins.operands:
                value, at, n = None, 0, 0
                if operand.type == cs.x86.X86_OP_IMM:
                    v = operand.imm & 0xffffffff
                    if branch and not ins.group(cs.CS_GRP_CALL) and v in seen:
                        continue
                    if self.base <= v < self.end or branch:
                        value, at, n = v, ins.imm_offset, ins.imm_size
                        if ins.group(cs.CS_GRP_CALL):
                            calls.append(v)
                elif operand.type == cs.x86.X86_OP_MEM:
                    v = operand.mem.disp & 0xffffffff
                    if self.base <= v < self.end:
                        value, at, n = v, ins.disp_offset, ins.disp_size
                if value is not None and n:
                    if value == va:
                        identity = ["entry", 0]
                    elif value in seen:
                        identity = ["local", value-va]
                    else:
                        if value not in slots:
                            slots[value] = len(slots)
                        identity = ["slot", slots[value]]
                    data[at:at+n] = b"\0"*n
                    locations.append([at, n, identity])
            chunks.append([bytes(data).hex(), locations])
            nbytes += ins.size
        if not chunks:
            return None
        return sha(json.dumps(chunks, separators=(",", ":")).encode()), nbytes, calls, addresses


def canonical(va, body, base, end, addresses):
    """Reversible C-token normalization. Bindings preserve exact token spellings."""
    original = tokens(body)
    norm, bindings, values, callees = [], {}, {}, []
    aslots, fslots, lslots = {}, {}, {}
    local = set(addresses)
    instruction_index={pc:i for i,pc in enumerate(dict.fromkeys(addresses))}
    skip=False
    for index,tok in enumerate(original):
        if skip:
            skip=False
            continue
        raw_binding=tok
        negative=False
        if tok=="-" and index+1<len(original) and index and original[index-1] in ("(","+","=",",","[",":","?"):
            following=INT.fullmatch(original[index+1])
            if following and not following[2] and following[1].lower().startswith("0x"):
                magnitude=int(following[1],16)
                if magnitude<=0x7fffffff and base<=((-magnitude)&0xffffffff)<end:
                    raw_binding=[tok,original[index+1]]
                    tok=original[index+1]
                    skip=True
                    negative=True
        label = LABEL.fullmatch(tok)
        symbol = SYMBOL.fullmatch(tok)
        number = INT.fullmatch(tok)
        key, value = None, None
        if label:
            value = int(label[1], 16)
            # Copied target blocks can be arbitrarily far from the public thunk
            # entry. Label spelling carries no C semantics; preserve the exact
            # definition/use graph instead of comparing target-entry distances.
            if value not in lslots:
                lslots[value]=len(lslots)
            key = f"@L{lslots[value]}"
        elif symbol:
            value = int(symbol[1], 16)
            if value not in fslots:
                fslots[value] = len(fslots)
                callees.append(value)
            key = f"@F{fslots[value]}"
        elif number:
            spelling, suffix = number.groups()
            # Generated decimal literals with leading zero use C octal rules.
            value = int(spelling, 16 if spelling.lower().startswith("0x") else 8 if len(spelling)>1 and spelling[0]=="0" else 10)
            if negative:
                value=(-value)&0xffffffff
            if not base <= value < end:
                norm.append(tok)
                continue
            # Preserve the C integer type. Unsuffixed hexadecimal constants above
            # INT_MAX have unsigned type, while decimal constants may be long.
            kind = suffix.lower() or ("u" if spelling.lower().startswith("0x") and value > 0x7fffffff else "i")
            if value == va:
                key = f"@E:{kind}"
            elif value in local:
                key = f"@P{instruction_index[value]}:{kind}"
            else:
                if value not in aslots:
                    aslots[value] = len(aslots)
                key = f"@A{aslots[value]}:{kind}"
        if key is None:
            norm.append(tok)
        else:
            # Different spellings of one address must not be conflated: the proof
            # demands token identity, including literal suffixes/capitalization.
            if key in bindings and bindings[key] != raw_binding:
                key += ":" + json.dumps(raw_binding)
            bindings[key] = raw_binding
            values[key] = value
            norm.append(key)
    if restore_tokens(norm,bindings) != original:
        raise AssertionError("C proof failed during normalization")
    return norm, bindings, values, callees


def freeze(args):
    """Freeze reports, catalogs, headers, patches, images and every generated TU."""
    out = args.output / "snapshot"
    import register_sync
    frozen_hot = register_sync.frozen_hot(ROOT)
    if (out / "manifest.json").exists():
        existing=json.loads((out/"manifest.json").read_bytes())
        unchanged=(existing.get("register_sync_hot")==frozen_hot and set(existing["editions"])==set(args.editions) and not existing["live_changed_during_freeze"] and
            all((ROOT/r["path"]).is_file() and sha((ROOT/r["path"]).read_bytes())==r["sha256"] and
                sha((out/r["path"]).read_bytes())==r["sha256"] for r in existing["files"]))
        if unchanged:
            print(json.dumps(dict(stage="freeze",reused=True,files=len(existing["files"]))),flush=True)
            return
        raise SystemExit("Frozen generation differs from live inputs; choose a fresh --output generation (existing measurements remain immutable)")
    paths = {Path(__file__).resolve(), ROOT/"tools/build_android.py", ROOT/"tools/build_petstories_module.py",
             ROOT/"tools/build_lifestories_module.py", ROOT/"tools/castaway_drag_sites.py", ROOT/"tools/ts2_extender_patches.py"}
    paths.update(ROOT/'tools'/name for name in ('density.py','common_functions.py','liftlib.py','lift_sims2.py','petstories_flags.py','sse_ext.py','control_flow_targets.py','map_stories_kernels.py') if (ROOT/'tools'/name).is_file())
    if (ROOT/'port.json').is_file():paths.add(ROOT/'port.json')
    paths.update(ROOT/"config"/name for name in ("Castaway.json", "PetStories.json", "LifeStories.json"))
    paths.update((ROOT/"android/runtime").glob("*.h"))
    from share_lifted_production import config as production_config
    if production_config(str(out)):
        from share_lifted_build import HOST_INPUTS
        paths.update(ROOT/'android/host'/name for name in HOST_INPUTS)
    else:
        paths.update((ROOT/"android/host").glob("*.h"))
    paths.update((ROOT/"build/pgo").glob("*.symbols.txt"))
    if (ROOT/"build/pgo/hot-functions.txt").is_file():
        paths.add(ROOT/"build/pgo/hot-functions.txt")
    if (ROOT/"build/pgo/order.txt").is_file():
        paths.add(ROOT/"build/pgo/order.txt")
    # gen153: Stories PGO hot lists join the frozen snapshot; plan() excludes their members from the shared
    # library, so membership must be pinned by the freeze like the Legacy hot-functions.txt. The .profdata
    # binaries stay outside this snapshot: the module builds read them from the build/pgo junction and pin
    # them via their own -DVOID_PGO_* digests (tools/stories_pgo.py).
    for pgo_name in ("petstories.hot.txt", "lifestories.hot.txt"):
        if (ROOT/"build/pgo"/pgo_name).is_file():
            paths.add(ROOT/"build/pgo"/pgo_name)
    for edition in args.editions:
        folder, catalog = MODULES[edition]
        report_path = ROOT/folder/"report.json"
        report = json.loads(report_path.read_bytes())
        paths.update((report_path, ROOT/folder/"functions.json", ROOT/report["input_image"]))
        paths.update(ROOT/folder/name for name in report["sources"])
        paths.update((ROOT/folder).glob("*.h"))
        paths.update((ROOT/"config").glob(catalog+"*.json"))
        # A future private relift must also pin the decoder's declared switch
        # and function-tail boundaries, not only its emitted C and entry list.
        specs=[]
        if (ROOT/'port.json').is_file():specs+=json.loads((ROOT/'port.json').read_bytes()).get('modules',[])
        for config_name in ('Castaway','PetStories','LifeStories'):
            path=ROOT/f'config/{config_name}.json'
            if path.is_file():specs.append(json.loads(path.read_bytes()))
        for spec in specs:
            if spec.get('name')!=catalog:continue
            names=[spec.get('ida_catalog'),spec.get('ida_switches'),f'research/ida/{catalog}.switches.json']
            paths.update(ROOT/name for name in names if name and (ROOT/name).is_file())
    for row in frozen_hot.values():
        if row['sha256']:
            path = Path(row['path']) if Path(row['path']).is_absolute() else ROOT/row['path']
            if not path.is_relative_to(ROOT): raise ValueError('Sharing hot lists must be inside the frozen root')
            paths.add(path)
    rows = []
    for path in sorted(paths):
        data = path.read_bytes()
        relative = path.relative_to(ROOT).as_posix()
        write(out/relative, data)
        rows.append(dict(path=relative, bytes=len(data), sha256=sha(data)))
    # A copy is valid even while another worker relifts; fail rather than mixing
    # generations if any live source/report changed during the freeze.
    changed = [r["path"] for r in rows if sha((ROOT/r["path"]).read_bytes()) != r["sha256"]]
    dump(out/"manifest.json", dict(editions=args.editions, files=rows, live_changed_during_freeze=changed, register_sync_hot=frozen_hot))
    if changed:
        raise SystemExit("Inputs changed during snapshot; use a new output directory")
    print(json.dumps(dict(stage="freeze", files=len(rows), bytes=sum(r["bytes"] for r in rows))), flush=True)


def audit(snapshot):
    """Conservative, explicit inventory plus automatic changed-body detection."""
    import importlib.util
    # Load frozen build code, while retaining its normal import dependencies. ROOT
    # points at the snapshot so no transformation reads a live generated TU.
    spec = importlib.util.spec_from_file_location("shs_frozen_build", snapshot/"tools/build_android.py")
    build = importlib.util.module_from_spec(spec)
    # The census belongs to all editions, even when the first root to
    # request it is Legacy. build_android reads this flag at import time.
    argv = sys.argv
    try:
        sys.argv = [arg for arg in argv if arg != "--no-castaway"]
        spec.loader.exec_module(build)
    finally:
        sys.argv = argv
    build.ROOT = snapshot
    build.GENERATED = snapshot/"generated"
    build.OUT = snapshot.parent/"transformed"
    build.RELEASE = None
    for name in ("castaway_drag_sites", "ts2_extender_patches"):
        dependency = importlib.util.spec_from_file_location("shs_frozen_"+name, snapshot/"tools"/(name+".py"))
        module = importlib.util.module_from_spec(dependency)
        dependency.loader.exec_module(module)
        setattr(build, name, module)
    return build


_SCAN = None


def kernel_section(snapshot, edition):
    """The edition's part of the native kernel map (tools/map_stories_kernels.py)."""
    text = (snapshot/"android/host/stories_kernels.h").read_bytes()
    start = text.index(b"#ifdef " + {"PS": b"VOID_PETSTORIES", "LS": b"VOID_LIFESTORIES"}[edition])
    return text[start:text.index(b"\n#endif", start)]


def kernel_targets(text):
    return {int(v, 16) for pattern in (rb"^#define sub_[0-9A-F]{8} sub_([0-9A-F]{8})\r?$", rb"X\(sub_[0-9A-F]{8}, sub_([0-9A-F]{8})\)")
            for v in re.findall(pattern, text, re.M)}


def scan_native(snapshot,edition,build):
    if edition in ("PS", "LS"):
        header = snapshot/"android/host"/("petstories_audio.h" if edition=="PS" else "lifestories_audio.h")
        native = set(re.findall(rb"sub_([0-9A-F]{8})", header.read_bytes()))
        features = (snapshot/"android/host/stories_features.h").read_bytes()
        part = features.split(b"#elif")[0 if edition=="PS" else 1].split(b"#else")[0]
        native.update(re.findall(rb"sub_([0-9A-F]{8})", part))
        kernels = kernel_section(snapshot, edition)
        native.update(re.findall(rb"D3DXComputeNormalMap: sub_([0-9A-F]{8})", kernels))  # hooked inside its body
        return {int(n, 16) for n in native} | kernel_targets(kernels)
    return {int(n[4:], 16) for n in build.NATIVE_OVERRIDES}


def native_targets(snapshot,edition):
    audio=(snapshot/"android/host"/("petstories_audio.h" if edition=="PS" else "lifestories_audio.h")).read_bytes()
    features=(snapshot/"android/host/stories_features.h").read_bytes()
    part=features.split(b"#elif")[0 if edition=="PS" else 1].split(b"#else")[0]
    return {int(v,16) for text in (audio,part) for v in re.findall(rb"^#define sub_[0-9A-F]{8} sub_([0-9A-F]{8})\r?$",text,re.M)} | \
        kernel_targets(kernel_section(snapshot, edition))


def scan_init(snapshot, edition, all_entries):
    global _SCAN
    snapshot = Path(snapshot)
    folder, catalog = MODULES[edition]
    report = json.loads((snapshot/folder/"report.json").read_bytes())
    cat = {row["address"] for row in json.loads((snapshot/"config"/(catalog+".functions.json")).read_bytes())}
    build = audit(snapshot)
    image = Image(snapshot/report["input_image"])
    if edition in ("CS", "B"):
        build._images["castaway" if edition=="CS" else "sims2"] = build.Image(snapshot/report["input_image"])
    patches = []
    for path in (snapshot/"config").glob(catalog+"*.patches.json"):
        for row in json.loads(path.read_bytes()):
            patches.append((int(row["va"], 0), len(bytes.fromhex(row["new"])), path.name))
    native=scan_native(snapshot,edition,build)
    build._shs_image=build.Image(snapshot/report["input_image"])
    build._shs_iat=set()
    if edition in ("PS","LS"):
        import pefile
        pe=pefile.PE(str(snapshot/report["input_image"]))
        build._shs_iat={item.address for dll in pe.DIRECTORY_ENTRY_IMPORT for item in dll.imports}
    _SCAN = (snapshot, edition, cat, build, image, patches, native, all_entries)


def scan_file(name):
    snapshot, edition, cat, build, image, patches, native, all_entries = _SCAN
    folder = MODULES[edition][0]
    path = snapshot/folder/name
    raw = path.read_bytes()
    if edition in ("CS", "B"):
        actual, _ = build.override_source(path, local_xmm=False)
        transformed = actual.read_bytes()
    else:
        transformed = build.direct_jump_tables(raw,build._shs_image)
        # The Stories builders apply this rewrite too: such a body keeps its own copy, a shared one would lose the fix.
        # A tree without the rewrite has nothing to compare.
        transformed = getattr(build, "x87_control_word", lambda text: text)(transformed)
        module = "petstories" if edition == "PS" else "lifestories"
        for hook in ("cache_locks", "setting_handlers"):
            if hasattr(build, hook):
                transformed = getattr(build, hook)(transformed, module)
        def raw_iat(match):
            if int(match[1],16) in build._shs_iat:
                return match[0].replace(b"RECOMP_ITAIL",b"PETSTORIES_ITAIL_RAW" if edition=="PS" else b"LIFESTORIES_ITAIL_RAW",1)
            return match[0]
        transformed=re.sub(rb"RECOMP_ITAIL\(MEM32\(0x([0-9A-Fa-f]+)u\)\);",raw_iat,transformed)
    post = {va:body for va, _, _, body in definitions(transformed)}
    # Known-IAT tail lowering is implemented by a per-edition callback slot in
    # the shared body. Other build-time edits still exclude only that member.
    comparable_post={va:b.replace(b'PETSTORIES_ITAIL_RAW',b'RECOMP_ITAIL').replace(b'LIFESTORIES_ITAIL_RAW',b'RECOMP_ITAIL') for va,b in post.items()}
    rows, counts = [], Counter()
    for va, start, finish, body in definitions(raw):
        if not all_entries and va not in cat:
            counts["not_catalog_entry"] += 1
            continue
        sig = image.signature(va, body)
        if sig is None:
            counts["no_original_instructions"] += 1
            continue
        xhash, nbytes, calls, addresses = sig
        reason = None
        if va in native:
            reason = "native_override_or_macro_alias"
        elif va not in comparable_post or tokens(comparable_post[va]) != tokens(body):
            reason = "build_time_body_transformation"
        elif any(any(pc <= p < pc+15 for pc in addresses) for p, n, _ in patches):
            reason = "patch_overlaps_instruction"
        # Edition tail macros are bound through an edition callback and a mode
        # slot in the shared runtime. Their two original branches remain intact.
        norm, bindings, values, callees = canonical(va, body, image.base, image.end, addresses)
        rows.append((edition, va, name, start, finish, nbytes, xhash, sha(json.dumps(norm).encode()),
                     json.dumps(calls), json.dumps(callees), json.dumps(norm), json.dumps(bindings),
                     json.dumps(values), reason, body.decode("utf-8")))
        counts[reason or "eligible"] += 1
    return rows, dict(counts)


def census(args):
    snapshot = args.output/"snapshot"
    manifest = json.loads((snapshot/"manifest.json").read_bytes())
    if manifest["live_changed_during_freeze"]:
        raise SystemExit("Mixed-generation snapshot rejected")
    # Never accept a stale or edited frozen input.
    for row in manifest["files"]:
        if sha((snapshot/row["path"]).read_bytes()) != row["sha256"]:
            raise SystemExit("Snapshot hash mismatch: "+row["path"])
    con = sqlite3.connect(args.output/"classes.sqlite")
    con.execute("CREATE TABLE IF NOT EXISTS f(ed TEXT,va INTEGER,file TEXT,start INTEGER,finish INTEGER,xbytes INTEGER,xhash TEXT,chash TEXT,xcalls TEXT,ccalls TEXT,norm TEXT,bindings TEXT,vals TEXT,excluded TEXT,body TEXT,PRIMARY KEY(ed,va))")
    summary = {}
    for edition in args.editions:
        report = json.loads((snapshot/MODULES[edition][0]/"report.json").read_bytes())
        names = [name for name in report["sources"] if name.endswith(".c")]
        counts = Counter()
        con.execute("DELETE FROM f WHERE ed=?", (edition,))
        with cf.ProcessPoolExecutor(max_workers=args.jobs, initializer=scan_init,
                                    initargs=(str(snapshot), edition, args.all_entries)) as pool:
            for i, (rows, tally) in enumerate(pool.map(scan_file, names)):
                con.executemany("INSERT INTO f VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
                counts.update(tally)
                if i % 30 == 0:
                    con.commit()
                    print(edition, i+1, "/", len(names), dict(counts), flush=True)
        con.commit()
        summary[edition] = dict(counts)
        dump(args.output/"census.json", summary)
    con.close()


def refine(rows):
    """Partition refinement over direct call edges; cycles terminate without hashes
    recursively changing forever. Unknown/native callees remain pointer slots.
    """
    keys = sorted({r["xhash"] for r in rows})
    ids = {key:i for i, key in enumerate(keys)}
    labels = {(r["ed"], r["va"]):ids[r["xhash"]] for r in rows}
    rounds = []
    while True:
        signatures = {}
        for row in rows:
            key = (row["ed"], row["va"])
            signatures[key] = (labels[key], tuple(labels.get((row["ed"], va), -1) for va in json.loads(row["xcalls"])))
        signatures_unique = sorted(set(signatures.values()))
        new_ids = {sig:i for i, sig in enumerate(signatures_unique)}
        new = {key:new_ids[sig] for key, sig in signatures.items()}
        rounds.append(len(new_ids))
        if len(set(labels.values())) == len(new_ids):
            return new, rounds
        labels = new


def recheck(args):
    """Re-tokenize frozen bodies after scanner changes without repeating x86 decode."""
    con=sqlite3.connect(args.output/"classes.sqlite")
    con.row_factory=sqlite3.Row
    for ed in args.editions:
        by_file=defaultdict(list)
        for row in con.execute('SELECT ed,va,file,start,finish FROM f WHERE ed=? ORDER BY va',(ed,)):
            by_file[row['file']].append(dict(row))
        count=0
        tasks=[(ed,name,ms) for name,ms in sorted(by_file.items())]
        with cf.ProcessPoolExecutor(max_workers=args.jobs,initializer=plan_init,initargs=(str(args.output/'snapshot'),)) as pool:
            for i,result in enumerate(pool.map(normalize_file,tasks)):
                con.executemany('UPDATE f SET chash=?,norm=?,bindings=?,vals=?,ccalls=? WHERE ed=? AND va=?',result)
                count+=len(result)
                if i%20==0:
                    con.commit();print('recheck',ed,i+1,'/',len(tasks),count,flush=True)
        con.commit();print('recheck complete',ed,count,flush=True)
    con.close()


def incoming_file(path):
    raw=Path(path).read_bytes()
    raw=re.sub(rb"^void sub_[0-9A-Fa-f]+\(void\)(?:;| \{)",b"",raw,flags=re.M)
    return Counter(int(v,16) for v in re.findall(rb"\bsub_([0-9A-Fa-f]+)\b",raw))


def incoming(args):
    """Find dispatch-only prototype members, without dropping any census proof."""
    snapshot=args.output/"snapshot"
    result={}
    for ed in args.editions:
        folder=MODULES[ed][0]
        report=json.loads((snapshot/folder/"report.json").read_bytes())
        paths=[str(snapshot/folder/name) for name in report["sources"] if name.endswith(".c")]
        counter=Counter()
        with cf.ProcessPoolExecutor(max_workers=args.jobs) as pool:
            for tally in pool.map(incoming_file,paths):
                counter.update(tally)
        result[ed]={str(k):v for k,v in counter.items()}
        print("incoming",ed,len(counter),sum(counter.values()),flush=True)
    host=Counter()
    paths=list((ROOT/"android/host").glob("*.c"))+list((ROOT/"android/host").glob("*.h"))
    with cf.ProcessPoolExecutor(max_workers=args.jobs) as pool:
        for tally in pool.map(incoming_file,[str(p) for p in paths]):
            host.update(tally)
    result["host"]={str(k):v for k,v in host.items()}
    dump(args.output/"incoming.json",result)


def candidate_class_key(row,labels,call_policy):
    # A caller remains shareable when edition callees differ: its proved C calls
    # a function-pointer slot. Strict graph partitions are still computed and
    # recorded, and direct edges require one proved callee class at emission.
    return (labels[(row["ed"],row["va"])],row["chash"]) if call_policy=="strict" else (row["xhash"],row["chash"])


def instance_classes(members, min_editions):
    """One separately bound body for each matched instance index.

    No process can bind one body twice. Different instances therefore receive
    distinct body indices and slot vectors, while retaining direct dispatch.
    """
    by_ed=defaultdict(list)
    for member in members:
        by_ed[member['ed']].append(member)
    for edition in by_ed:
        by_ed[edition].sort(key=lambda m:m['va'])
    for index in range(max(map(len,by_ed.values()),default=0)):
        selected=[ms[index] for ed,ms in sorted(by_ed.items()) if index<len(ms)]
        if len(selected)>=min_editions:
            yield index,selected


_PLAN_CONTEXT=None


def plan_init(snapshot):
    global _PLAN_CONTEXT
    snapshot=Path(snapshot)
    manifest=json.loads((snapshot/"manifest.json").read_bytes())
    _PLAN_CONTEXT=(snapshot,{row["path"]:row["sha256"] for row in manifest["files"]},{})


def plan_file(task):
    import pefile
    ed,name,members=task
    snapshot,manifest,images=_PLAN_CONTEXT
    folder=MODULES[ed][0]
    if ed not in images:
        report=json.loads((snapshot/folder/"report.json").read_bytes())
        pe=pefile.PE(str(snapshot/report["input_image"]),fast_load=True)
        images[ed]=(pe.OPTIONAL_HEADER.ImageBase,pe.OPTIONAL_HEADER.ImageBase+pe.OPTIONAL_HEADER.SizeOfImage)
        pe.close()
    base,end=images[ed]
    path=snapshot/folder/name
    data=path.read_bytes()
    if sha(data)!=manifest[path.relative_to(snapshot).as_posix()]:
        raise ValueError("Frozen C changed during proof: "+str(path))
    output=[]
    for row in members:
        va,_,_,body=next(definitions(data[row["start"]:row["finish"]]))
        if va!=row["va"]:
            raise AssertionError("Frozen definition offset changed")
        addresses=[int(pc,16) for pc,_ in COMMENTS.findall(body)]
        norm,bindings,values,callees=canonical(va,body,base,end,addresses)
        if 'chash' in row and sha(json.dumps(norm).encode())!=row["chash"]:
            raise AssertionError("Frozen C canonicalization changed; repeat census")
        full=dict(row,norm=json.dumps(norm),bindings=json.dumps(bindings),vals=json.dumps(values),ccalls=json.dumps(callees),body=body.decode(),
                  original_tokens_sha256=sha(json.dumps(tokens(body)).encode()))
        output.append(full)
    from share_lifted_production import runtime_members
    return runtime_members(snapshot,ed,name,data,output)


def normalize_file(task):
    # Reuse the same frozen-file hash verification and raw-C reconstruction as
    # planning; the obsolete normalized hash is intentionally absent here.
    members=plan_file(task)
    return [(sha(m['norm'].encode()),m['norm'],m['bindings'],m['vals'],m['ccalls'],m['ed'],m['va']) for m in members]


def plan(args):
    con = sqlite3.connect(args.output/"classes.sqlite")
    con.row_factory = sqlite3.Row
    mechanism_path=args.output/"mechanisms.json"
    # Raw IAT tails are no longer a blanket exclusion: emission binds their
    # original per-edition helper, and proves the macro rewrite explicitly.
    rows = [dict(r) for r in con.execute("SELECT ed,va,file,start,finish,xbytes,xhash,chash,xcalls,excluded FROM f ORDER BY ed,va") if r['ed'] in args.editions]
    if args.inherit_census:
        inherited=sqlite3.connect(args.inherit_census);inherited.row_factory=sqlite3.Row
        present={r['ed'] for r in rows}
        other=[dict(r) for r in inherited.execute('SELECT ed,va,file,start,finish,xbytes,xhash,chash,xcalls,excluded FROM f ORDER BY ed,va') if r['ed'] in args.editions and r['ed'] not in present]
        rows.extend(other);rows.sort(key=lambda r:(r['ed'],r['va']));inherited.close()
    import common_functions
    # The same immutable edition sets feed both rewriting and sharing. No
    # Legacy fallback for Castaway, and custom Stories lists stay profile-bound.
    frozen = json.loads((args.output/"snapshot/manifest.json").read_bytes()).get('register_sync_hot')
    if frozen is None: raise ValueError('Re-freeze sharing with register-sync hot identities')
    _no_hot = frozenset()
    edition_hot = {ed: frozenset(row['names'] or ()) for ed,row in frozen.items()}
    if args.stories_hot == 'on' and any(not edition_hot.get(ed) for ed in args.editions if ed in ('PS','LS')):
        raise ValueError('--stories-hot on requires both frozen Stories hot lists')
    if args.stories_hot == 'off':
        if __import__('register_sync').mode() != '0': raise ValueError('Register sync requires Stories hot exclusion')
        edition_hot['PS'] = edition_hot['LS'] = _no_hot
    labels, rounds = refine(rows)
    groups = defaultdict(list)
    excluded = Counter()
    for row in rows:
        if row["excluded"]:
            excluded[row["excluded"]] += 1
        elif not args.include_hot and "sub_%08X" % row["va"] in edition_hot.get(row['ed'], _no_hot):
            excluded["PGO_hot"] += 1
        else:
            groups[candidate_class_key(row,labels,args.call_policy)].append(row)
    classes, proof_members = [], 0
    pending=[]
    by_file=defaultdict(list)
    for key, members in sorted(groups.items()):
        if len(members) < 2:
            continue
        used=0
        for instance,selected in instance_classes(members,args.min_editions):
            used+=len(selected)
            pending.append(((key,instance),selected,[m['ed'] for m in selected]))
            for member in selected:
                by_file[(member["ed"],member["file"])].append(member)
        excluded['unpaired_instance_members']+=len(members)-used
    con.close()
    proved={}
    tasks=[(ed,name,members) for (ed,name),members in sorted(by_file.items())]
    with cf.ProcessPoolExecutor(max_workers=args.jobs,initializer=plan_init,initargs=(str(args.output/"snapshot"),)) as pool:
        for i,members in enumerate(pool.map(plan_file,tasks)):
            proved.update(((m["ed"],m["va"]),m) for m in members)
            if i%50==0:
                print("proof files",i+1,"/",len(tasks),"members",len(proved),flush=True)
    for key,selected,editions in pending:
        selected=[proved[(m["ed"],m["va"])] for m in selected]
        rejected=[m for m in selected if m.get('runtime_excluded')]
        for member in rejected:excluded[member['runtime_excluded']]+=1
        selected=[m for m in selected if not m.get('runtime_excluded')]
        editions=sorted({m['ed'] for m in selected})
        if len(editions)<args.min_editions:continue
        template = json.loads(selected[0]["norm"])
        for member in selected:
            if json.loads(member["norm"]) != template:
                raise AssertionError("normalized C hash collision")
            bindings = json.loads(member["bindings"])
            if sha(json.dumps(restore_tokens(template,bindings)).encode()) != member["original_tokens_sha256"]:
                raise AssertionError("C member proof failed")
            proof_members += 1
        classes.append(dict(key=sha(json.dumps(key).encode()), editions=editions,
                            xbytes=sum(m["xbytes"] for m in selected),
                            members=[{k:m[k] for k in ("ed", "va", "file", "start", "finish", "xbytes", "bindings", "vals", "ccalls", "runtime_vals", "runtime_va", "runtime_proof") if k in m} for m in selected],
                            template=template, representative_body=selected[0]["body"]))
    # Stable rank favors the largest actual x86 bodies, with deterministic tie
    # breaking. --limit affects emission only; proof above covers every class.
    classes.sort(key=lambda c:(-c["xbytes"], c["key"]))
    con.close()
    table = []
    for n in range(2, len(args.editions)+1):
        for editions in itertools.combinations(sorted(args.editions), n):
            matching = [c for c in classes if set(editions) <= set(c["editions"])]
            table.append(dict(editions=editions, classes=len(matching), functions=sum(sum(m["ed"] in editions for m in c["members"]) for c in matching),
                              x86_bytes=sum(sum(m["xbytes"] for m in c["members"] if m["ed"] in editions) for c in matching)))
    dump(args.output/"plan.json", dict(classes=classes, summary=table, exclusions=excluded,
                                       refinement_partitions=rounds, proof_members=proof_members,
                                       call_policy=args.call_policy,
                                       include_hot=args.include_hot, instance_policy='matched_index',
                                       inherited_census=str(args.inherit_census) if args.inherit_census else None,
                                       snapshot_manifest_sha256=sha((args.output/"snapshot/manifest.json").read_bytes())))
    print(json.dumps(dict(stage="plan", classes=len(classes), proof_members=proof_members,
                          exclusions=excluded, pairs=table)), flush=True)


def boundary(snapshot, destination, state="pointer"):
    """Keep the edition's state and bind typed pointers once, including inline
    helpers. No hidden or TLS data symbol crosses the DSO boundary accidentally.
    Only the isolated copy of the runtime header is adapted.
    """
    refs = {}
    for path in sorted((snapshot/"android/runtime").glob("*.h")):
        text = path.read_text(encoding="utf-8")
        if path.name=="instruction_math.h":
            declaration="void void_lift_trap(uint32_t address, const char *instruction);"
            if text.count(declaration)!=1:
                raise ValueError("Instruction-math trap declaration changed")
            text=text.replace(declaration,declaration+'\nextern __attribute__((visibility("hidden"))) __typeof__(void_lift_trap) *shs_ref_void_lift_trap;\n#define void_lift_trap (*shs_ref_void_lift_trap)')
        if path.name in ("recomp_types.h", "arm32_image.h"):
            text = text.replace('extern __attribute__((visibility("hidden"))) uint32_t s2_arm32_image_delta;',
                                'extern VOID_HIDDEN uint32_t s2_arm32_image_delta;' if path.name=="recomp_types.h" else
                                'extern uint32_t s2_arm32_image_delta;')

            def variable(match):
                typ, decl = match[1], match[2]
                if "(" in decl or "recomp_dispatch_" in decl or "g_enter_" in decl:
                    return match[0]
                result = []
                for item in decl.split(","):
                    m = re.fullmatch(r"\s*([A-Za-z_]\w*)(\[[^]]+\])?\s*", item)
                    if not m:
                        return match[0]
                    name, array = m.groups()
                    if name=="g_m" and state=="import":
                        return 'extern __attribute__((visibility("default"))) recomp_machine_t g_m;'
                    ref = "shs_ref_"+name
                    declaration = f"{typ} (*{ref}){array};" if array else f"{typ} *{ref};"
                    refs[name] = dict(declaration=declaration, kind="data")
                    result += ["extern __attribute__((visibility(\"hidden\"))) "+declaration,
                               f"#define {name} (*{ref})"]
                return "\n".join(result)

            text = re.sub(r"^extern (?:VOID_HIDDEN )?([\w ]+?) ([^;\n]+);", variable, text, flags=re.M)
            # A pointer to a function-pointer variable needs a second star.
            old = "extern VOID_HIDDEN void (*recomp_yield_hook)(void);"
            if old in text:
                decl = "void (**shs_ref_recomp_yield_hook)(void);"
                refs["recomp_yield_hook"] = dict(declaration=decl, kind="data")
                text = text.replace(old, "extern VOID_HIDDEN "+decl+"\n#define recomp_yield_hook (*shs_ref_recomp_yield_hook)")
            if path.name == "recomp_types.h":
                def callback(match):
                    name = match[2]
                    if name.startswith(("static", "MEM")):
                        return match[0]
                    ref = "shs_ref_"+name
                    decl = f"__typeof__({name}) *{ref};"
                    refs[name] = dict(declaration=decl, kind="function")
                    addition = "\nextern VOID_HIDDEN "+decl
                    if name != "void_fpu_remainder":
                        addition += f"\n#define {name} (*{ref})"
                    return match[0]+addition
                text = re.sub(r"^(void|int|uint\d+_t|recomp_func_t)\s+(\w+)\(([^;\n]*)\);", callback, text, flags=re.M)
                text = text.replace("(void_fpu_remainder)((address), (nearest))", "(*shs_ref_void_fpu_remainder)((address), (nearest))")
        write(destination/path.name, text)
    # arm32_image.h may also be included directly, before recomp_types.h.
    return refs


def slot_cast(expression, marker):
    kind = marker.split(":", 1)[1] if ":" in marker else "u"
    kind = kind.split(":")[0]
    ctype = {"i":"int32_t", "u":"uint32_t", "l":"long", "ul":"unsigned long", "lu":"unsigned long",
             "ll":"long long", "ull":"unsigned long long", "llu":"unsigned long long"}.get(kind)
    if ctype is None:
        raise ValueError("unsupported integer suffix "+kind)
    return f"(({ctype})({expression}))"


def lower_address_cases(formatted, template, substitutions, members, allow_case_base=False):
    """Integer-constant cases, with an exact inverse text-edit certificate.

    Entry-relative switches are preferred. Noncontiguous copied blocks use an
    index switch; its discriminator is evaluated once and keeps the default.
    """
    if 'case' not in template:return formatted,[]
    switches=[]
    for i,tok in enumerate(template):
        if tok!='switch' or i+1>=len(template) or template[i+1]!='(':continue
        depth=1;j=i+2
        while j<len(template) and depth:
            depth+=(template[j]=='(')-(template[j]==')');j+=1
        close=j-1
        if j>=len(template) or template[j]!='{':continue
        level=1;k=j+1
        while k<len(template) and level:
            level+=(template[k]=='{')-(template[k]=='}');k+=1
        switches.append(dict(start=i,expr=(i+2,close),end=k,cases=[]))
    for i,tok in enumerate(template):
        if tok!='case':continue
        enclosing=[sw for sw in switches if sw['start']<i<sw['end']]
        if not enclosing:continue
        sw=max(enclosing,key=lambda sw:sw['start']);j=i+1
        while j<len(template) and template[j]!=':':j+=1
        sw['cases'].append((i+1,j))
    active=[sw for sw in switches if any(any(t.startswith('@') for t in template[a:b]) for a,b in sw['cases'])]
    if not active:return formatted,[]
    offsets=[0]
    for tok in template:offsets.append(offsets[-1]+len(tokens(substitutions.get(tok,tok))))
    lex=[m for m in LEX.finditer(formatted) if not m[0].startswith(('/*','//'))]
    if len(lex)!=offsets[-1]:raise AssertionError('Switch lowering token map')
    def span(a,b):return lex[offsets[a]].start(),lex[offsets[b]-1].end()
    edits=[];certificates=[]
    entry=next(t for t in template if t.startswith('@E'))
    for sw in active:
        values=[];expressions=[]
        for a,b in sw['cases']:
            if b!=a+1:raise ValueError('Non-literal address case needs explicit expression proof')
            tok=template[a]
            if tok.startswith('@'):
                values.append([json.loads(m['vals'])[tok] for m in members]);expressions.append(substitutions[tok])
            else:
                literal=INT.fullmatch(tok)
                if not literal:raise ValueError('Non-integer case')
                v=int(literal[1],0);values.append([v]*len(members));expressions.append(tok)
        relative=[[(v-m['va'])&0xffffffff for v,m in zip(vs,members)] for vs in values]
        use_relative=all(len(set(vs))==1 for vs in relative)
        base_expression=substitutions[entry];method='entry_relative'
        if not use_relative and allow_case_base:
            alternative=[[(v-base)&0xffffffff for v,base in zip(vs,values[0])] for vs in values]
            if all(len(set(vs))==1 for vs in alternative):
                relative=alternative;use_relative=True;base_expression=expressions[0];method='case_base_relative'
        a,b=sw['expr'];start,finish=span(a,b);original=formatted[start:finish]
        if use_relative:
            discriminator=f'((uint32_t)({original})-(uint32_t)({base_expression}))'
            constants=[f'0x{vs[0]:08X}u' for vs in relative]
        else:
            discriminator=f'shs_case_index((uint32_t)({original}),(const uint32_t[]){{'+','.join(expressions)+f'}},{len(values)}u)'
            constants=[f'{i}u' for i in range(len(values))]
        edits.append((start,finish,discriminator))
        for (a,b),constant in zip(sw['cases'],constants):
            start,finish=span(a,b);edits.append((start,finish,constant))
        certificates.append(dict(method=method if use_relative else 'index',case_values=values,relative=relative,members=[(m['ed'],m['va']) for m in members]))
    edits.sort()
    if any(b>c for (a,b,x),(c,d,y) in zip(edits,edits[1:])):raise ValueError('Overlapping nested switch edits')
    pieces=[];inverse=[];cursor=0;out_at=0
    for start,finish,replacement in edits:
        prefix=formatted[cursor:start];pieces.extend((prefix,replacement));out_at+=len(prefix)
        inverse.append((out_at,out_at+len(replacement),formatted[start:finish]));out_at+=len(replacement);cursor=finish
    pieces.append(formatted[cursor:]);result=''.join(pieces);restored=result
    for start,finish,original in reversed(inverse):restored=restored[:start]+original+restored[finish:]
    if restored!=formatted:raise AssertionError('Switch inverse certificate failed')
    return result,certificates


def variant_name(args):
    return args.layout+("-import" if getattr(args,"state","pointer")=="import" else "")+("-"+args.cohort if getattr(args,"cohort","") else "")


def address_base(vector,anchors,active,max_delta=65535):
    """Find a common relocation base, proving every member's modulo-32 value."""
    for anchor in anchors:
        deltas={((vector[i]-anchor[i]+0x80000000)&0xffffffff)-0x80000000 for i in active}
        if len(deltas)==1:
            delta=next(iter(deltas))
            if abs(delta)<=max_delta:
                if any((anchor[i]+delta)&0xffffffff!=vector[i] for i in active):raise AssertionError('Address-base proof')
                return anchor,delta
    anchors.append(vector)
    return vector,0


def lower_iat_calls(formatted,template,substitutions,members,iat,mode_slot):
    if 'RECOMP_ITAIL' not in template:return formatted,[]
    lex=[m for m in LEX.finditer(formatted) if not m[0].startswith(('/*','//'))]
    actual=[m[0] for m in lex];edits=[];proof=[];seen=set()
    for i,tok in enumerate(template):
        if tok!='RECOMP_ITAIL' or template[i+1:i+4]!=['(','MEM32','(']:continue
        marker=template[i+4]
        if not marker.startswith('@') or template[i+5:i+7]!=[')',')']:continue
        mode={m['ed']:int(json.loads(m['vals'])[marker] in iat.get(m['ed'],set()) and m['ed'] in ('PS','LS')) for m in members}
        if not any(mode.values()):continue
        slot=mode_slot(mode)
        target='MEM32('+substitutions[marker]+')'
        pattern=tokens('RECOMP_ITAIL('+target+')')
        for at in range(len(actual)-len(pattern)+1):
            if actual[at:at+len(pattern)]!=pattern or at in seen:continue
            seen.add(at);first=lex[at].start();last=lex[at+len(pattern)-1].end();original=formatted[first:last]
            replacement=f'SHS_ITAIL_SITE({target},shs_va[{slot}])'
            edits.append((first,last,replacement,original));proof.append(dict(token=i,marker=marker,mode=mode,slot=slot))
    edits.sort()
    result=formatted;inverse=[];delta=0
    for first,last,replacement,original in edits:
        inverse.append((first+delta,first+delta+len(replacement),original));delta+=len(replacement)-(last-first)
    for first,last,replacement,original in reversed(edits):result=result[:first]+replacement+result[last:]
    restored=result
    for first,last,original in reversed(inverse):restored=restored[:first]+original+restored[last:]
    if restored!=formatted:raise AssertionError('IAT inverse edit proof')
    return result,proof


def emit(args):
    plan = json.loads((args.output/"plan.json").read_bytes())
    classes = [c for c in plan["classes"] if len(c["editions"])>=args.min_editions]
    constant_context=[]
    if args.sample:
        # A roughly minute-sized compile sample, spanning body sizes. The entire
        # census was proved before this selection. No proof is sampled.
        classes = [c for c in classes if 48 <= c["xbytes"]/len(c["members"]) <= 512]
        classes.sort(key=lambda c:(c["members"][0]["file"], c["members"][0]["va"], c["key"]))
    if args.dispatch_only:
        incoming=json.loads((args.output/"incoming.json").read_bytes())
        classes=[c for c in classes if all(not incoming[m["ed"]].get(str(m["va"])) and not incoming["host"].get(str(m["va"])) for m in c["members"])]
    if args.limit:
        classes = classes[:args.limit]
    classes.sort(key=lambda c:c["key"])
    chosen = {(m["ed"],m["va"]):i for i,c in enumerate(classes) for m in c["members"]}
    folder = args.output/"emit"/variant_name(args)
    dump(folder/"constant_context_exclusions.json",constant_context)
    snapshot = args.output/"snapshot"
    refs = boundary(snapshot, folder/"runtime",args.state)
    # The raw generated sources declare this separately from recomp_types.h.
    refs["void_lift_trap"] = dict(declaration="__typeof__(void_lift_trap) *shs_ref_void_lift_trap;", kind="function")
    build = audit(snapshot)
    vas, calls, vamap, callmap = [], [], {}, {}
    bodies, proofs, mapping = [], [], []
    baseline = defaultdict(list)
    baseline_symbols = defaultdict(set)
    all_editions = sorted(args.editions)
    iat={}
    import pefile
    for ed in all_editions:
        report=json.loads((snapshot/MODULES[ed][0]/'report.json').read_bytes())
        pe=pefile.PE(str(snapshot/report['input_image']))
        iat[ed]={item.address for dll in getattr(pe,'DIRECTORY_ENTRY_IMPORT',[]) for item in dll.imports};pe.close()
    # One process-wide mode word retains the original generic versus PS/LS tail
    # macro implementation. It is not a guest address and is never normalized.
    vas.append(tuple(int(ed in ("PS","LS")) for ed in all_editions))
    refs["shs_edition_tail"] = dict(declaration="void (*shs_ref_shs_edition_tail)(uint32_t);",kind="function")
    refs['shs_edition_raw_tail']=dict(declaration='void (*shs_ref_shs_edition_raw_tail)(uint32_t);',kind='function')
    def mode_slot(mode):
        vector=tuple(mode.get(ed,0) for ed in all_editions)
        if vector not in vamap:
            vamap[vector]=len(vas);vas.append(vector)
        return vamap[vector]
    for index, cls in enumerate(classes):
        members = {m["ed"]:m for m in cls["members"]}
        member_vals={ed:json.loads(m.get('runtime_vals',m['vals']) if args.abi=='arm32' else m['vals']) for ed,m in members.items()}
        member_bindings={ed:json.loads(m['bindings']) for ed,m in members.items()}
        if index%1000==0:print('emit proof',index,'/',len(classes),flush=True)
        substitutions, undo = {}, {}
        base_at = len(vas)
        local_slots = {}
        address_anchors=[tuple((members[ed].get('runtime_va',members[ed]['va']) if args.abi=='arm32' else members[ed]['va']) if ed in members else 0 for ed in all_editions)]
        active=[i for i,ed in enumerate(all_editions) if ed in members]
        derivations=[]
        for marker in dict.fromkeys(t for t in cls["template"] if t.startswith("@")):
            if marker.startswith("@L"):
                expression = "L_shs_"+marker[2:].replace("-", "m")
            elif marker.startswith("@F"):
                vector = tuple(member_vals[ed][marker] if ed in members else 0 for ed in all_editions)
                targets = [chosen.get((ed, v)) for ed,v in zip(all_editions,vector) if ed in members]
                target = targets[0] if targets and targets[0] is not None and all(t==targets[0] for t in targets) else None
                # Direct calls require that the target class covers the caller's
                # entire edition set. An edition-only override stays a pointer.
                if target is not None and set(cls["editions"]) <= set(classes[target]["editions"]):
                    expression = f"shs_{target:06d}"
                else:
                    if vector not in callmap:
                        callmap[vector] = len(calls)
                        calls.append(vector)
                    expression = f"(*shs_calls[{callmap[vector]}])"
            else:
                full_vector=tuple(member_vals[ed][marker] if ed in members else 0 for ed in all_editions)
                if args.address_bases and len({full_vector[i] for i in active})==1:
                    binding=member_bindings[next(iter(members))][marker]
                    expression=' '.join(binding) if isinstance(binding,list) else binding
                    substitutions[marker]=expression;undo[marker]=tokens(expression)
                    derivations.append(dict(marker=marker,literal=full_vector[active[0]]))
                    continue
                # Own entry and internal return/EH addresses share one VA slot.
                delta=None
                if marker.startswith('@P'):
                    deltas={member_vals[m['ed']][marker]-m['va'] for m in cls['members']}
                    if len(deltas)==1:delta=next(iter(deltas))
                isinternal = marker.startswith(("@E", "@I")) or delta is not None
                if isinternal:
                    vector = tuple(members[ed]["va"] if ed in members else 0 for ed in all_editions)
                else:
                    vector = tuple(member_vals[ed][marker] if ed in members else 0 for ed in all_editions)
                if args.address_bases:
                    vector,delta=address_base(full_vector,address_anchors,active)
                    derivations.append(dict(marker=marker,base=list(vector),delta=delta))
                if args.layout == "unique":
                    slots = vamap
                else:
                    slots = local_slots
                if vector not in slots:
                    slots[vector] = len(vas)
                    vas.append(vector)
                at = slots[vector]
                address = f"_shs_base[{at-base_at}]" if args.layout=="base" else f"shs_va[{at}]"
                if args.address_bases:
                    if delta:address+=f' + ({delta})'
                elif marker.startswith("@I"):
                    address += f" + ({marker[2:].split(':')[0]})"
                elif delta:
                    address += f' + ({delta})'
                expression = slot_cast(address, marker)
            substitutions[marker] = expression
            etokens = tuple(tokens(expression))
            # Two distinct lexical markers may emit the same expression (e.g.
            # capitalization of a literal). Retain per-position proof mapping.
            undo[marker] = list(etokens)
        rendered = []
        for tok in cls["template"]:
            rendered.extend(tokens(substitutions[tok]) if tok in substitutions else [tok])
        for member in cls["members"]:
            # Reconstruct from the actual emitted token runs and each member's
            # frozen binding, not merely from the normalized hash.
            restored, cursor = [], 0
            bindings = member_bindings[member['ed']]
            for tok in cls["template"]:
                width = len(undo[tok]) if tok in undo else 1
                expected = undo[tok] if tok in undo else [tok]
                if rendered[cursor:cursor+width] != expected:
                    raise AssertionError("emitted C token proof failed")
                value=bindings.get(tok,tok)
                restored.extend(value if isinstance(value,list) else [value])
                cursor += width
            original = restore_tokens(cls["template"],bindings)
            if restored != original or cursor != len(rendered):
                raise AssertionError("emitted member proof failed")
            proofs.append(dict(edition=member["ed"], va=member["va"], shared=index,
                               restored_tokens_sha256=sha(json.dumps(restored).encode())))
        raw_body = cls["representative_body"].encode()
        formatted=render_with_directives(cls["representative_body"],cls["template"],json.loads(cls["members"][0]["bindings"]),substitutions)
        if tokens(formatted)!=rendered:
            raise AssertionError("Formatted shared C differs from its emission proof")
        formatted,case_proof=lower_address_cases(formatted,cls['template'],substitutions,cls['members'],args.address_bases)
        if case_proof:
            constant_context.append(dict(key=cls['key'],proof=case_proof))
        formatted,iat_proof=lower_iat_calls(formatted,cls['template'],substitutions,cls['members'],iat,mode_slot)
        if iat_proof:
            constant_context.append(dict(key=cls['key'],iat_proof=iat_proof))
        if directive_shape(cls["representative_body"]):
            for member in cls["members"]:
                path=snapshot/MODULES[member["ed"]][0]/member["file"]
                with path.open("rb") as handle:
                    handle.seek(member["start"])
                    chunk=handle.read(member["finish"]-member["start"])
                _,_,_,original_body=next(definitions(chunk))
                restored_text=render_with_directives(cls["representative_body"],cls["template"],json.loads(cls["members"][0]["bindings"]),
                    {key:" ".join(value) if isinstance(value,list) else value for key,value in json.loads(member["bindings"]).items()})
                if directive_shape(restored_text)!=directive_shape(original_body.decode()):
                    raise AssertionError("Member preprocessing structure differs")
        gprs,xmm,x87 = build.body_registers(raw_body)
        entry_marker = next(t for t in cls["template"] if t.startswith("@E"))
        macros = build.register_macros(gprs,xmm,x87,substitutions[entry_marker].encode()).decode()
        init = ""
        if xmm:
            init += "xmm_t l_xmm[8]; "+" ".join(f"l_xmm[{i}]=g_xmm[{i}];" for i in xmm)+"\n"
        if x87:
            init += "double *l_stp = g_stp;\n"
        if args.layout=="base":
            init += f"const uint32_t *const _shs_base = shs_va+{base_at};\n"
        bodies.append(macros+f"\nvoid shs_{index:06d}(void) {{\n"+init+formatted+"\n}\n")
        for ed, member in members.items():
            bindings=member_bindings[ed]
            btokens=restore_tokens(cls["template"],bindings)
            bmacros=build.register_macros(gprs,xmm,x87,f"0x{member['va']:08X}u".encode()).decode()
            binit=""
            if xmm:
                binit += "xmm_t l_xmm[8]; "+" ".join(f"l_xmm[{i}]=g_xmm[{i}];" for i in xmm)+"\n"
            if x87:
                binit += "double *l_stp = g_stp;\n"
            bformatted=render_with_directives(cls["representative_body"],cls["template"],json.loads(cls["members"][0]["bindings"]),
                {key:" ".join(value) if isinstance(value,list) else value for key,value in bindings.items()})
            if tokens(bformatted)!=btokens:
                raise AssertionError("Formatted baseline C differs from member proof")
            if not args.shared_only:
                baseline[ed].append(bmacros+f"\nvoid sub_{member['va']:08X}(void) {{\n"+binit+bformatted+"\n}\n")
                baseline_symbols[ed].update(t for t in btokens if SYMBOL.fullmatch(t))
        mapping.append(dict(index=index, editions=cls["editions"], members=cls["members"], xbytes=cls["xbytes"],
                            address_derivations=derivations,
                            direct_calls=sum(v.startswith("shs_") for k,v in substitutions.items() if k.startswith("@F")),
                            pointer_calls=sum(not v.startswith("shs_") for k,v in substitutions.items() if k.startswith("@F"))))
    runtime_identity=[(p.name,sha(p.read_bytes())) for p in sorted((folder/"runtime").glob("*.h"))]
    signature_inputs=dict(keys=[c["key"] for c in classes],layout=args.layout,state=args.state,
        bodies_sha256=sha("\n".join(bodies).encode()),runtime=runtime_identity,refs=sorted(refs),editions=all_editions)
    from share_lifted_production import config as production_config
    if production_config(str(snapshot)):
        import density
        signature_inputs.update(production=production_config(str(snapshot)),abi=args.abi,density=density.fingerprint())
    signature=int(sha(json.dumps(signature_inputs).encode())[:16],16)
    header = ("#ifndef SHS_API_H\n#define SHS_API_H\n#include <stdint.h>\n"
              "typedef void (*shs_func_t)(void);\n"
              "struct shs_api_t { uint32_t version, bodies_count, va_count, call_count, ref_count; "
              "int (*init)(const uint32_t *,const uintptr_t *,const shs_func_t *); const shs_func_t *bodies; uint64_t signature; };\n"
              "extern __attribute__((visibility(\"default\"))) const struct shs_api_t shs_api;\n#endif\n")
    write(folder/"shs_api.h", header)
    preamble = '#include "recomp_types.h"\n#include "shs_api.h"\n'
    preamble += 'extern VOID_HIDDEN uint32_t shs_va[];\nextern VOID_HIDDEN void (*shs_ref_shs_edition_tail)(uint32_t);\n'
    preamble += 'extern VOID_HIDDEN void (*shs_ref_shs_edition_raw_tail)(uint32_t);\n'
    preamble += 'static inline uint32_t shs_case_index(uint32_t v,const uint32_t *p,uint32_t n){for(uint32_t i=0;i<n;++i)if(p[i]==v)return i;return UINT32_MAX;}\n'
    preamble += '''#undef RECOMP_ITAIL
#undef RECOMP_RET_JUMP
#define RECOMP_ITAIL(target_va) do { \\
    uint32_t _va = (uint32_t)(target_va); \\
    if (shs_va[0] && _va >= 0x7FF00000u && _va < 0x7FFD0000u) { \\
        RECOMP_FLAGS_OUT(); RECOMP_REGS_OUT(); \\
        shs_ref_shs_edition_tail(_va); RECOMP_REGS_IN(); \\
    } else { \\
        RECOMP_ICALL_RECORD(_va); \\
        if (_va != RECOMP_RETADDR) { \\
            recomp_func_t _fn; RECOMP_RESOLVE_CACHED(_va,_fn); \\
            RECOMP_FLAGS_OUT(); RECOMP_REGS_OUT(); _fn(); RECOMP_REGS_IN(); \\
        } \\
    } \\
} while(0)
#define RECOMP_RET_JUMP(target_va) RECOMP_ITAIL(target_va)
#define SHS_ITAIL_SITE(target_va, raw) do { \
    uint32_t _shs_target=(uint32_t)(target_va); \
    if(raw){ RECOMP_FLAGS_OUT(); RECOMP_REGS_OUT(); \
        shs_ref_shs_edition_raw_tail(_shs_target); RECOMP_REGS_IN(); \
    }else{ RECOMP_ITAIL(_shs_target); } \
}while(0)
'''
    # definitions using typeof(function) need the unremapped original declaration.
    declarations = []
    for name, row in sorted(refs.items()):
        decl = row["declaration"]
        if row["kind"] == "function":
            # Macro expansion of typeof(name) after the header sees the pointer;
            # use the declared pointer's own type instead.
            decl = f"__typeof__(shs_ref_{name}) shs_ref_{name};"
        if name == "s2_arm32_image_delta":
            declarations.append("#ifdef __arm__\n"+decl+"\n#endif")
        else:
            declarations.append(decl)
    common = preamble+"\n".join(declarations)+"\n"
    common += f"uint32_t shs_va[{max(1,len(vas))}];\nshs_func_t shs_calls[{max(1,len(calls))}];\n"
    common += "\n".join(f"void shs_{i:06d}(void);" for i in range(len(classes)))+"\n"
    # Split into moderate TUs; macros are reset for every body by register_macros.
    chunks = [bodies[i:i+40] for i in range(0,len(bodies),40)]
    externs = preamble+f"extern VOID_HIDDEN uint32_t shs_va[{max(1,len(vas))}];\nextern VOID_HIDDEN shs_func_t shs_calls[{max(1,len(calls))}];\n"
    for i,chunk in enumerate(chunks):
        code="\n".join(chunk)
        names=sorted(set(re.findall(r"\bshs_\d+\b",code)))
        declarations="\n".join(f"void {name}(void);" for name in names)+"\n"
        write(folder/f"bodies_{i:04d}.c", externs+declarations+code)
    for ed,bbodies in baseline.items():
        prefix='#include "recomp_types.h"\nvoid void_lift_trap(uint32_t,const char *);\n'
        if ed in ("PS","LS"):
            prefix += '#include "'+("petstories_runtime.h" if ed=="PS" else "lifestories_runtime.h")+'"\n'
        for i in range(0,len(bbodies),40):
            code="\n".join(bbodies[i:i+40])
            names=sorted(set(re.findall(r"\bsub_[0-9A-Fa-f]+\b",code)))
            declarations="\n".join(f"void {name}(void);" for name in names)+"\n"
            write(folder/"baseline"/ed/f"bodies_{i//40:04d}.c",prefix+declarations+code)
    common += "static int shs_initialized;\nstatic int shs_init(const uint32_t *va,const uintptr_t *refs,const shs_func_t *calls) {\n"
    common += "if(shs_initialized) return -1;\n"
    common += f"memcpy(shs_va,va,{len(vas)}*sizeof(uint32_t)); memcpy(shs_calls,calls,{len(calls)}*sizeof(shs_func_t));\n"
    for i,name in enumerate(sorted(refs)):
        line = f"shs_ref_{name} = (void *)refs[{i}];\n"
        common += "#ifdef __arm__\n"+line+"#endif\n" if name=="s2_arm32_image_delta" else line
    common += "shs_initialized=1; return 0;\n}\n"
    common += "static const shs_func_t shs_bodies[]={"+",".join(f"shs_{i:06d}" for i in range(len(classes)))+"};\n"
    common += f'__attribute__((visibility("default"))) const struct shs_api_t shs_api={{2,{len(classes)},{len(vas)},{len(calls)},{len(refs)},shs_init,shs_bodies,0x{signature:016X}ULL}};\n'
    write(folder/"shared.c",common)
    for ed in all_editions:
        ei = all_editions.index(ed)
        code = '#include "recomp_types.h"\n#include "arm32_image.h"\n#include "shs_api.h"\nvoid void_lift_trap(uint32_t,const char *);\n'
        if ed in ("PS","LS"):
            fn="petstories_ret_jump" if ed=="PS" else "lifestories_ret_jump"
            code += f"void {fn}(uint32_t);\nstatic void shs_edition_tail(uint32_t va){{ {fn}(va); }}\n"
            raw_fn='petstories_raw_tail' if ed=='PS' else 'lifestories_raw_tail'
            code += f'void {raw_fn}(uint32_t);\nstatic void shs_edition_raw_tail(uint32_t va){{ {raw_fn}(va); }}\n'
        else:
            code += "static void shs_edition_tail(uint32_t va){ (void)va; __builtin_trap(); }\n"
            code += 'static void shs_edition_raw_tail(uint32_t va){(void)va;__builtin_trap();}\n'
        shared_call_bindings={i:chosen[(ed,v[ei])] for i,v in enumerate(calls) if (ed,v[ei]) in chosen}
        funcs = sorted({v[ei] for i,v in enumerate(calls) if v[ei] and i not in shared_call_bindings})
        code += "\n".join(f"void sub_{v:08X}(void);" for v in funcs)+"\n"
        code += "static const uint32_t shs_edition_va[]={"+(",".join(f"0x{v[ei]:08X}u" for v in vas) or "0")+"};\n"
        code += "static "+("" if shared_call_bindings else "const ")+"shs_func_t shs_edition_calls[]={"+(",".join(f"sub_{v[ei]:08X}" if v[ei] and i not in shared_call_bindings else "0" for i,v in enumerate(calls)) or "0")+"};\n"
        code += "static const uintptr_t shs_edition_refs[]={\n"
        for name in sorted(refs):
            code += "#ifdef __arm__\n(uintptr_t)&s2_arm32_image_delta,\n#else\n0,\n#endif\n" if name=="s2_arm32_image_delta" else f"(uintptr_t)&{name},\n"
        code += f"}};\nint shs_edition_init(void) {{ if(shs_api.version!=2 || shs_api.bodies_count!={len(classes)} || shs_api.va_count!={len(vas)} || shs_api.call_count!={len(calls)} || shs_api.ref_count!={len(refs)} || shs_api.signature!=0x{signature:016X}ULL) return -2;\n"
        if shared_call_bindings:
            pairs=','.join(f'{{{slot}u,{index}u}}' for slot,index in sorted(shared_call_bindings.items()))
            code += f'static const uint32_t bindings[][2]={{{pairs}}};\n'
            code += f'for(uint32_t i=0;i<{len(shared_call_bindings)}u;++i)shs_edition_calls[bindings[i][0]]=shs_api.bodies[bindings[i][1]];\n'
        code += "\nreturn shs_api.init(shs_edition_va,shs_edition_refs,shs_edition_calls); }\n"
        write(folder/f"edition_{ed}.c",code)
    result = dict(layout=args.layout, state=args.state, classes=len(classes), functions=len(proofs), va_slots=len(vas), call_slots=len(calls),
                  address_bases=args.address_bases,
                  refs=refs, mapping=mapping, x86_bytes=sum(c["xbytes"] for c in classes),
                  direct_calls=sum(m["direct_calls"] for m in mapping), pointer_calls=sum(m["pointer_calls"] for m in mapping),
                  proof_all_plan_members=plan["proof_members"], proof_emitted_members=len(proofs),
                  snapshot_manifest_sha256=plan["snapshot_manifest_sha256"])
    dump(folder/"proof.json",proofs)
    dump(folder/'constant_context_proofs.json',constant_context)
    result["sources"]=[f"bodies_{i:04d}.c" for i in range(len(chunks))]+["shared.c"]
    result["baseline_sources"]={ed:[f"baseline/{ed}/bodies_{i:04d}.c" for i in range((len(bbodies)+39)//40)] for ed,bbodies in baseline.items()}
    paths=[folder/name for name in result["sources"]]
    paths += [folder/name for names in result["baseline_sources"].values() for name in names]
    paths += [folder/f"edition_{ed}.c" for ed in all_editions]
    paths += list((folder/"runtime").glob("*.h"))+[folder/"shs_api.h",folder/"proof.json",folder/'constant_context_proofs.json']
    from share_lifted_production import lower
    lower(folder,args,result)
    result["emitted_files"]={p.relative_to(folder).as_posix():sha(p.read_bytes()) for p in paths}
    dump(folder/"emission.json",result)
    print(json.dumps({k:v for k,v in result.items() if k not in ("refs","mapping","emitted_files","sources","baseline_sources")}),flush=True)


def native_flags(args, shared=True):
    build=audit(args.output/"snapshot")
    flags=["--target="+("armv7a-linux-androideabi29" if args.abi=="arm32" else "aarch64-linux-android29"),
           "-fno-strict-aliasing","-fwrapv","-fvisibility=hidden","-fPIC","-ffp-contract=off","-fno-math-errno",
           "-g0","-ffunction-sections","-O2","-w","-DRECOMP_GENERATED_CODE","-DRECOMP_LOCAL_REGS","-DRECOMP_PLAIN_MEMORY",
           "-fno-asynchronous-unwind-tables","-fno-unwind-tables"]
    if args.abi=="arm32":
        flags += ["-mthumb","-mfpu=neon","-fmax-type-align=1"]
    if os.environ.get('RECOMP_DENSITY')=='1':flags+=['-DRECOMP_DENSITY=1']
    folder=args.output/"emit"/variant_name(args)
    flags += ["-I"+str(folder/"runtime" if shared else args.output/"snapshot/android/runtime"),
              "-I"+str(folder),"-I"+str(args.output/"snapshot/android/host")]
    return build,flags


def invoke(command):
    start=time.monotonic()
    proc=subprocess.run([str(s) for s in command],cwd=ROOT,capture_output=True,text=True)
    return dict(command=[str(s) for s in command],returncode=proc.returncode,seconds=round(time.monotonic()-start,3),
                stderr=proc.stderr[-12000:])


def text_symbols(path):
    from elftools.elf.elffile import ELFFile
    with path.open("rb") as handle:
        elf=ELFFile(handle)
        symbols=elf.get_section_by_name(".symtab")
        return {s.name:int(s["st_size"]) for s in symbols.iter_symbols() if s["st_info"]["type"]=="STT_FUNC" and s["st_shndx"]!="SHN_UNDEF"} if symbols else {}


def package_xz(path,abi):
    import contextlib
    import time
    @contextlib.contextmanager
    def encoder_budget():
        # A packaging-exact 128 MiB / 9e encoder needs over a GiB. ABI/root
        # workers share a bounded budget; compression settings never change.
        lock=ROOT/'build/gen114/size/xz-worker.lock'
        budget=lock.with_name('xz-budget.json')
        slots=int(json.loads(budget.read_bytes()).get('encoders',1)) if budget.is_file() else 1
        if not 1<=slots<=3:raise ValueError('XZ encoder budget must be 1..3')
        lock.parent.mkdir(parents=True,exist_ok=True)
        with lock.open('a+b') as handle:
            if handle.tell()<slots:handle.write(bytes(slots-handle.tell()));handle.flush()
            handle.seek(0)
            if os.name=='nt':
                import msvcrt
                while True:
                    held=None
                    for index in range(slots):
                        handle.seek(index)
                        try:msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1);held=index;break
                        except OSError:pass
                    if held is not None:break
                    time.sleep(.25)
                try:yield
                finally:handle.seek(held);msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)
            else:
                import fcntl
                fcntl.flock(handle,fcntl.LOCK_EX)
                try:yield
                finally:fcntl.flock(handle,fcntl.LOCK_UN)
    import xz_tool
    xz=xz_tool.find()
    chunks=[]
    packed=path.with_suffix(path.suffix+'.xz');temporary=packed.with_suffix(packed.suffix+'.tmp')
    with path.open("rb") as handle, temporary.open("wb") as target:
        while data:=handle.read(128<<20):
            cmd=[str(xz),"--stdout","--threads=1","--check=crc32","--"+("armthumb" if abi=="arm32" else "arm64"),
                 "--lzma2=preset=9e,dict=134217728,lc=0,lp=2,pb=2"]
            with encoder_budget():
                result=subprocess.run(cmd,input=data,capture_output=True)
                if result.returncode:raise RuntimeError('Packaging-exact xz failed: '+result.stderr.decode('utf-8','replace'))
                compressed=result.stdout
            restored=subprocess.run([str(xz),"-dc"],input=compressed,capture_output=True,check=True).stdout
            if restored != data:
                raise AssertionError("xz round trip failed")
            target.write(compressed)
            chunks.append(len(compressed))
    temporary.replace(packed)
    return dict(xz_bytes=sum(chunks),streams=chunks,roundtrip=True)


def bind_used_refs(args):
    folder=args.output/"emit"/variant_name(args)
    receipt=json.loads((folder/"emission.json").read_bytes())
    out=args.output/"native"/args.abi/variant_name(args)
    build,flags=native_flags(args,False)
    objects=[out/(Path(name).stem+".o") for name in receipt.get("sources",[]) if name.startswith("bodies_")]
    if not objects:
        objects=sorted(out.glob("bodies_*.o"))
    response=out/"nm-bodies.rsp"
    write(response,"\n".join('"'+p.as_posix()+'"' for p in objects)+"\n")
    command=[str(build.TOOLCHAIN/"bin/llvm-nm.exe"),"--undefined-only","--format=posix","@"+str(response)]
    result=subprocess.run(command,capture_output=True,text=True,check=True)
    used={m[1] for m in re.finditer(r"\bshs_ref_(\w+)\b",result.stdout)}
    results=[]
    for ed in args.editions:
        source=folder/f"edition_{ed}.c"
        data=source.read_text(encoding="utf-8")
        for name in receipt["refs"]:
            if name not in used:
                data=data.replace(f"(uintptr_t)&{name},", "0,")
        staged=out/f"edition_bound_{ed}.c"
        write(staged,data)
        options=flags+(["-DVOID_PETSTORIES"] if ed=="PS" else ["-DVOID_LIFESTORIES"] if ed=="LS" else [])
        row=invoke([str(build.CLANG),*options,"-c",str(staged),"-o",str(out/f"edition_{ed}.o")])
        row.update(edition=ed,used_refs=sorted(used),unused_refs=sorted(set(receipt["refs"])-used))
        results.append(row)
        if row["returncode"]:
            raise SystemExit(row["stderr"])
    dump(out/"bound-refs.json",results)
    print(json.dumps(dict(stage="bind_used_refs",abi=args.abi,variant=variant_name(args),active=len(used),unused=len(set(receipt["refs"])-used))),flush=True)


def build(args):
    folder=args.output/"emit"/variant_name(args)
    receipt=json.loads((folder/"emission.json").read_bytes())
    if "emitted_files" not in receipt:
        raise SystemExit("Re-run emit to record the source/proof manifest before rebuilding this early prototype")
    for name,digest in receipt["emitted_files"].items():
        if sha((folder/name).read_bytes())!=digest:
            raise SystemExit("Emitted source/proof changed: "+name)
    if sha((args.output/"snapshot/manifest.json").read_bytes())!=receipt["snapshot_manifest_sha256"]:
        raise SystemExit("Emission belongs to a different snapshot")
    out=args.output/"native"/args.abi/variant_name(args)
    build,flags=native_flags(args)
    compiler_digest=sha(build.CLANG.read_bytes())
    runtime_digest=sha(b"".join(p.read_bytes() for p in sorted((folder/"runtime").glob("*.h"))))
    sources=[folder/name for name in receipt["sources"]]
    tasks=[(p,out/(p.stem+".o"),flags) for p in sources]
    _,baseflags=native_flags(args,False)
    for ed in args.editions:
        edflags=baseflags+(["-DVOID_PETSTORIES"] if ed=="PS" else ["-DVOID_LIFESTORIES"] if ed=="LS" else [])
        if not args.shared_only:
            tasks += [(folder/name,out/"baseline"/ed/(Path(name).stem+".o"),edflags) for name in receipt["baseline_sources"].get(ed,[])]
        tasks += [(folder/f"edition_{ed}.c",out/f"edition_{ed}.o",edflags)]
    def compile_task(task):
        source,obj,options=task
        obj.parent.mkdir(parents=True,exist_ok=True)
        cmd=[str(build.CLANG),*options,"-c",str(source),"-o",str(obj)]
        fingerprint=sha(json.dumps(cmd).encode()+source.read_bytes()+compiler_digest.encode()+runtime_digest.encode())
        target=obj.with_suffix(".json")
        if target.is_file() and obj.is_file():
            previous=json.loads(target.read_bytes())
            if previous.get("fingerprint")==fingerprint and previous.get("object_sha256")==sha(obj.read_bytes()) and not previous.get("returncode"):
                return previous
        row=invoke(cmd)
        row.update(source=str(source.relative_to(ROOT)),object=str(obj.relative_to(ROOT)),fingerprint=fingerprint)
        if not row["returncode"]:
            row.update(object_sha256=sha(obj.read_bytes()),symbols=text_symbols(obj),bytes=obj.stat().st_size)
        dump(target,row)
        return row
    results=[]
    with cf.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for i,row in enumerate(pool.map(compile_task,tasks)):
            results.append(row)
            if row["returncode"]:
                print(row["source"],row["stderr"][-5000:],flush=True)
            elif i%10==0:
                print("compile",args.abi,args.layout,i+1,"/",len(tasks),flush=True)
    dump(out/"compile.json",results)
    if any(r["returncode"] for r in results):
        raise SystemExit("Compile failed; see native receipts")
    objects=[out/(p.stem+".o") for p in sources]
    response=out/"shared.rsp"
    write(response,"\n".join('"'+p.as_posix()+'"' for p in objects)+"\n")
    library_name=getattr(args,'library_name','libshs_stories.so')
    dso=out/library_name
    cmd=[str(build.CLANG),"--target="+("armv7a-linux-androideabi26" if args.abi=="arm32" else "aarch64-linux-android26"),
         "-shared","-fuse-ld=lld",*(["-Wl,--no-undefined"] if args.state=="pointer" else []),"-Wl,--gc-sections","-Wl,--pack-dyn-relocs=android","-Wl,--threads=1",
         "-Wl,-soname,"+library_name,"-Wl,-z,max-page-size="+("4096" if args.abi=="arm32" else "16384"),
         "@"+str(response),"-o",str(dso),"-lm"]
    disk_guard(args.output)
    link=invoke(cmd)
    dump(out/"link.json",link)
    if link["returncode"]:
        print(link["stderr"],flush=True)
        raise SystemExit("Shared library link failed")
    if args.state=="import":
        # A normal plugin-style parent import, with an explicit symbol audit in
        # place of --no-undefined for this one intentional engine-owned object.
        from elftools.elf.elffile import ELFFile
        # Header-expanded x87 environment checks use this narrow runtime ABI.
        # It is root/host-owned and protected-exported alongside machine state;
        # retaining a direct import avoids recompiling all otherwise identical
        # bodies and is compatible with the common-host design's runtime API.
        engine_imports={'g_m','void_lift32_span'}
        allowed=set(engine_imports)
        triple="arm-linux-androideabi" if args.abi=="arm32" else "aarch64-linux-android"
        sysroot=build.TOOLCHAIN/"sysroot/usr/lib"/triple/"26"
        for library in ("libc.so","libm.so","libdl.so"):
            with (sysroot/library).open("rb") as handle:
                symbols=ELFFile(handle).get_section_by_name(".dynsym")
                allowed.update(sym.name for sym in symbols.iter_symbols() if sym["st_shndx"]!="SHN_UNDEF")
        with dso.open("rb") as handle:
            symbols=ELFFile(handle).get_section_by_name(".dynsym")
            imported={sym.name for sym in symbols.iter_symbols() if sym.name and sym["st_shndx"]=="SHN_UNDEF" and sym["st_info"]["bind"]!="STB_WEAK"}
        unexpected=imported-allowed
        dump(out/"imports.json",dict(imported=sorted(imported),unexpected=sorted(unexpected),engine_owned=sorted(imported&engine_imports)))
        if unexpected:
            raise SystemExit("Unexpected shared-library imports: "+repr(unexpected))
    sizes=dict(raw_bytes=dso.stat().st_size,shared_functions=receipt["classes"],member_functions=receipt["functions"],
               direct_calls=receipt["direct_calls"],pointer_calls=receipt["pointer_calls"],va_slots=receipt["va_slots"],
               baseline_text={},shared_text=sum(n for name,n in text_symbols(dso).items() if name.startswith("shs_") and name[4:].isdigit()),
               adapter_object_bytes={ed:(out/f"edition_{ed}.o").stat().st_size for ed in args.editions})
    for ed in ([] if args.shared_only else args.editions):
        symbols={}
        for name in receipt["baseline_sources"].get(ed,[]):
            p=out/"baseline"/ed/(Path(name).stem+".o")
            symbols.update(text_symbols(p))
        sizes["baseline_text"][ed]=sum(n for name,n in symbols.items() if SYMBOL.fullmatch(name))
    strip=invoke([str(build.TOOLCHAIN/"bin/llvm-strip.exe"),"--strip-all",str(dso),"-o",str(out/(Path(library_name).stem+'.stripped.so'))])
    if strip["returncode"]:
        raise SystemExit(strip["stderr"])
    stripped=out/(Path(library_name).stem+'.stripped.so')
    sizes["stripped_bytes"]=stripped.stat().st_size
    sizes.update(package_xz(stripped,args.abi))
    sizes["cohort_text_saved"]=None if args.shared_only else sum(sizes["baseline_text"].values())-sizes["shared_text"]
    bind_used_refs(args)
    sizes["adapter_unpruned_object_bytes"]=sizes["adapter_object_bytes"]
    sizes["adapter_object_bytes"]={ed:(out/f"edition_{ed}.o").stat().st_size for ed in args.editions}
    dump(out/"sizes.json",sizes)
    print(json.dumps(sizes),flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage", choices=("freeze", "census", "recheck", "incoming", "plan", "emit", "build", "bind_used_refs"))
    p.add_argument("--output", type=Path, default=ROOT/"build/gen114/size")
    p.add_argument("--editions", nargs="+", choices=tuple(MODULES), default=["CS", "PS", "LS"])
    p.add_argument("--jobs", type=int, default=6)
    p.add_argument("--all-entries", action="store_true", help="include discovered functions beyond catalogs")
    p.add_argument('--inherit-census',type=Path,help='Read unchanged editions from a prior immutable census; every member is re-proved against the current snapshot')
    p.add_argument("--min-editions", type=int, default=3)
    p.add_argument("--limit", type=int, default=800)
    p.add_argument("--sample", action="store_true", help="small compile sample; never reduces census/proof")
    p.add_argument("--dispatch-only", action="store_true", help="prototype functions without direct callers; census remains complete")
    p.add_argument("--layout", choices=("unique", "runs", "base"), default="unique")
    p.add_argument("--abi", choices=("arm32","arm64"),default="arm64")
    p.add_argument("--state", choices=("pointer","import"),default="pointer")
    p.add_argument("--cohort", choices=("", "calls", "scale", "indexed", "p6", "hot", "affine", "production32", "production64"),default="",help="isolated coverage/compile cohort")
    p.add_argument('--library-name',default='libshs_stories.so')
    p.add_argument('--address-bases',action='store_true',help='prove equal address deltas, bake invariant literals and use copied-block bases for cases')
    p.add_argument("--shared-only",action="store_true",help="scale measurement: build/prove every shared body, omit baseline re-compiles")
    p.add_argument("--call-policy",choices=("slots","strict"),default="slots",help="keep proved caller templates with polymorphic callee slots; strict is a comparison filter")
    p.add_argument("--include-hot",action="store_true",help="measured hot-inclusive variant; default filters every edition with an actual profile (gen153: Stories lists too)")
    p.add_argument("--stories-hot",choices=("auto","on","off"),default="auto",help="PGO-hot Stories (PS/LS) exclusion from the shared library: auto = on per edition whose frozen .hot.txt exists, on = require them, off = Legacy/Castaway only")
    args = p.parse_args()
    args.output = args.output.resolve()
    if not args.output.is_relative_to((ROOT/"build").resolve()):
        p.error("--output must be below build/")
    if not 1 <= args.jobs <= 8:
        p.error("--jobs must be 1..8")
    args.output.mkdir(parents=True, exist_ok=True)
    globals()[args.stage](args)


if __name__ == "__main__":
    main()
