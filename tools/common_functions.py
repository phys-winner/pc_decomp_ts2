"""Post-transform common-body outlining inside one existing engine.

Eligible sims2+castaway functions whose transformed bodies, register macros
and codegen flags match become tiny wrappers. Each wrapper passes its original
guest entry VA to one hidden noinline helper in a single extra translation
unit. The helper is compiled with the same generated flags as the chunks,
including PGO-use when that is the build's mode. Hot and positively covered
functions stay in their own bodies.

This module does not edit generated sources, runtime headers, or override_source.
"""
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
import object_reuse

VERSION = 1
ROOT = Path(__file__).resolve().parents[1]
COMMON_SOURCE_REL = "patched/common/recomp_common_bodies.c"
COMMON_OBJECT_REL = "obj/common/recomp_common_bodies.o"
COMMON_OBJECT_SUFFIX = "obj/common/recomp_common_bodies.o"
RECEIPT_NAME = "common-functions.json"
COVERAGE_CACHE_NAME = "common-coverage.json"

MODULE_RANK = {"sims2": 0, "ijl15": 1, "castaway": 2}
FUNCTION_START = re.compile(rb"^void (sub_\w+)\(void\) \{\r?$", re.M)
FUNCTION_END = re.compile(rb"\n\}\r?\n")
# Cold minsize redeclarations sit immediately before a definition, often inside
# the register-macro block. They are not part of the guest body.
MINSIZE_PROTO = re.compile(rb"__attribute__\(\(minsize\)\) void sub_[0-9A-Fa-f]+\(void\);")
ENTER_RE = re.compile(r"\bRECOMP_ENTER\((0x[0-9A-Fa-f]+u?)\)")
LABEL_RE = re.compile(r"\bL_[0-9A-Fa-f]+\b")
CALL_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(")
SUB_RE = re.compile(r"\b(sub_[0-9A-Fa-f]+)\b")
HOST_RE = re.compile(
    r"\b(?:s2_[A-Za-z0-9_]+|prefetch_particle[A-Za-z0-9_]*|__builtin_prefetch|"
    r"void_guest_jmp[A-Za-z0-9_]*|RECOMP_MSVC_SETJMP)\b")
TRACE_RE = re.compile(r"\b(?:g_enter_trace|RECOMP_TRACE)\b")
JUMP_RE = re.compile(r"switch\s*\(\s*_jx\s*\)|\*\s*4\s*\+")
STATIC_RE = re.compile(r"\bstatic\b")
PREPROC_RE = re.compile(r"(?m)^[ \t]*#")
ENTRY_PARAM_RE = re.compile(r"\bentry_parameter\b")
WRAPPED_RE = re.compile(r"\s*recomp_common_[0-9a-f]+\(0x[0-9A-Fa-f]+u?\);\s*\}\s*")
PROTECTED_RE = re.compile(r"\bvoid_castaway_enter_static\s*\(")
KEYWORDS = {
    "if", "for", "while", "switch", "return", "sizeof", "do", "else", "defined",
    "alignof", "_Alignof", "typeof", "__typeof__", "__typeof", "static_assert",
    "_Static_assert", "offsetof",
}
_ALLOWLISTS = {}


class UnsafeInput(ValueError):
    """A strict outlining input is duplicate or unterminated."""


class Plan:
    def __init__(self):
        self.groups = []
        self.exclusions = {}
        self.rewritten = {}
        self.common = None
        self.stats = {}
        self.file_protos = {}


class Outline:
    def __init__(self):
        self.records = []
        self.common_source = None
        self.common_object = None
        self.receipt = {}
        self.log = "[common] outlining off: not run"


def disabled_reason(*, release=False, pgo_generate=False, lto=False, global_regs=False):
    """Modes that must not outline. PGO-use is not one of them."""
    if release:
        return "release builds keep per-edition bodies"
    if pgo_generate:
        return "pgo instrumentation generation"
    if lto:
        return "thinlto can re-inline outlined helpers"
    if global_regs:
        return "global registers need a dynamic RECOMP_CALLER_VA"
    return None


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def hash_names(names):
    body = "\n".join(sorted(set(names))).encode()
    return sha_bytes(body)


def relposix(path, root):
    path = Path(path).resolve()
    root = Path(root).resolve()
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return Path(path).as_posix()


def codegen_flags(flags):
    return [str(flag) for flag in flags or [] if not str(flag).startswith("-I")]


def write_if_changed(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and path.read_bytes() == data:
        return False
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)
    return True


def guest_symbol(name):
    """Guest sub_* identity. File-qualified statics such as file.c:sse_f32 are not guests."""
    if not name:
        return None
    name = name.split(".llvm.", 1)[0]
    if ";" in name:
        name = name.split(";")[-1]
    if ":" in name:
        name = name.rsplit(":", 1)[-1]
    if re.fullmatch(r"sub_[0-9A-Fa-f]+", name):
        return name
    return None


def guest_set(names):
    found = set()
    for name in names or ():
        symbol = guest_symbol(name)
        if symbol:
            found.add(symbol)
    return frozenset(found)


def parse_count_lines(lines):
    """llvm-profdata show --all-functions --counts, positive Function count only.

    Strips a trailing .llvm. suffix. A file;name or file:name form is kept for
    the caller; guest_symbol decides whether it names a guest function.
    """
    out, name = [], None
    for line in lines:
        matched = re.match(r"\s{2}(\S+):$", line)
        if matched:
            name = matched.group(1)
            continue
        matched = re.match(r"\s+Function count: (\d+)", line)
        if matched and name is not None:
            if int(matched.group(1)) > 0:
                out.append(name.split(".llvm.", 1)[0])
            name = None
    return out


def read_profile_names(profile, exe, extra_args=None, out_dir=None):
    """Return (raw positive names, profile sha, error).

    Coverage comes from the selected profile and its matching LLVM tool.
    """
    profile = Path(profile)
    profile_sha = sha_file(profile)
    names = None
    tool_sha = sha_file(exe)
    if names is None and out_dir is not None:
        cache_path = Path(out_dir) / COVERAGE_CACHE_NAME
        if cache_path.is_file():
            try:
                cached = json.loads(cache_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                cached = None
            if (cached and cached.get("profile_sha256") == profile_sha
                    and cached.get("tool_sha256") == tool_sha
                    and isinstance(cached.get("names"), list)
                    and cached.get("names_sha256") == hash_names(cached["names"])):
                names = cached["names"]
    if names is None:
        command = [str(exe)] + list(extra_args or ["show", "--all-functions", "--counts", str(profile)])
        try:
            proc = subprocess.run(command, capture_output=True, text=True)
        except OSError as error:
            return None, profile_sha, str(error)
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "llvm-profdata failed").strip()
            return None, profile_sha, detail[-400:]
        if "Function count:" not in proc.stdout:
            return None, profile_sha, "profile report had no function counts"
        names = parse_count_lines(proc.stdout.splitlines())
        if out_dir is not None:
            payload = {"profile_sha256": profile_sha, "tool_sha256": tool_sha,
                       "names": sorted(set(names)), "names_sha256": hash_names(names)}
            write_if_changed(Path(out_dir) / COVERAGE_CACHE_NAME,
                             json.dumps(payload, indent=1, sort_keys=True).encode() + b"\n")
    return names, profile_sha, None


def sampled_hot(root=None):
    """Protect sampled symbols and the current linker order, in addition to real coverage."""
    directory = Path(root or ROOT) / "build/pgo"
    order = directory / "order.txt"
    names = set(order.read_text().splitlines()) if order.is_file() else set()
    for path in directory.glob("*.symbols.txt"):
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            match = re.match(r"\s*[\d.]+%\s+(\d+)\s+(\S+)\s*$", line)
            if match and int(match[1]):
                names.add(match[2])
    return frozenset(names)


def hot_guests(names):
    return guest_set(names)


def pieces(text):
    """Split into code and raw string/character tokens. Comments become a space."""
    out, buf = [], []
    i, n = 0, len(text)

    def flush():
        if buf:
            out.append(("code", "".join(buf)))
            buf.clear()

    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "*":
            flush()
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            if i + 1 >= n:
                raise UnsafeInput("unterminated comment")
            i += 2
            buf.append(" ")
            continue
        if ch == "/" and nxt == "/":
            flush()
            i += 2
            while i < n and text[i] != "\n":
                i += 1
            buf.append(" ")
            continue
        if ch in "\"'":
            flush()
            quote = ch
            j = i + 1
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == quote:
                    j += 1
                    break
                j += 1
            else:
                raise UnsafeInput("unterminated literal")
            out.append(("str", text[i:j]))
            i = j
            continue
        buf.append(ch)
        i += 1
    flush()
    return out


def code_only(text):
    if '"' not in text and "'" not in text:
        if text.count("/*") != text.count("*/"):
            raise UnsafeInput("unbalanced comments")
        return re.sub(r"//[^\n]*", " ", re.sub(r"/\*.*?\*/", " ", text, flags=re.S))
    return "".join(part for kind, part in pieces(text) if kind == "code")


def _rewrite_code(piece, symbol, entry, labels, state):
    def lab(match):
        token = match.group(0)
        if token not in labels:
            labels[token] = "L_%d" % (len(labels) + 1)
        return labels[token]

    piece = LABEL_RE.sub(lab, piece)
    if not state["symbol"]:
        piece, count = re.subn(r"\b" + re.escape(symbol) + r"\b", "FUNCTION", piece, count=1)
        state["symbol"] = count > 0
    if not state["enter"]:
        needle = "RECOMP_ENTER(%s)" % entry
        if needle in piece:
            piece = piece.replace(needle, "RECOMP_ENTER(ENTRY)", 1)
            state["enter"] = True
    if not state["caller"]:
        needle = "#define RECOMP_CALLER_VA %s" % entry
        if needle in piece:
            piece = piece.replace(needle, "#define RECOMP_CALLER_VA ENTRY", 1)
            state["caller"] = True
    return piece


def canon_scan(text, symbol, entry):
    labels, state = {}, {"symbol": False, "enter": False, "caller": False}
    merged = []
    for kind, piece in pieces(text):
        if kind == "str":
            merged.append(piece)
        else:
            merged.append(re.sub(r"\s+", " ", _rewrite_code(piece, symbol, entry, labels, state)))
    return "".join(merged).strip()


def canon_fast(text, symbol, entry):
    """Regex path for spans with no quotes. Must match canon_scan."""
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    text = re.sub(r"//[^\n]*", " ", text)
    state = {"symbol": False, "enter": False, "caller": False}
    return re.sub(r"\s+", " ", _rewrite_code(text, symbol, entry, {}, state)).strip()


def canon(span, symbol, entry):
    text = span.decode("latin1") if isinstance(span, (bytes, bytearray)) else span
    symbol = symbol.decode("ascii") if isinstance(symbol, bytes) else symbol
    entry = entry.decode("ascii") if isinstance(entry, bytes) else entry
    at = re.search(r"(?m)^void " + re.escape(symbol) + r"\(void\) \{", text)
    if at is None:
        raise UnsafeInput("missing function definition")
    # Directive boundaries are semantic. Normalize only their entry literal and CRLF.
    macro = text[:at.start()].replace("\r\n", "\n")
    macro = re.sub(r"(?m)^__attribute__\(\(minsize\)\) void sub_[0-9A-Fa-f]+\(void\);\n?", "", macro)
    macro = macro.replace("#define RECOMP_CALLER_VA " + entry,
                          "#define RECOMP_CALLER_VA ENTRY", 1)
    body = text[at.start():]
    normalized = canon_fast(body, symbol, entry) if '"' not in body and "'" not in body else canon_scan(body, symbol, entry)
    return macro + normalized


def header_allowlist(header_text):
    if isinstance(header_text, bytes):
        header_text = header_text.decode("utf-8", "replace")
    key = sha_bytes(header_text.encode("utf-8", "replace"))
    cached = _ALLOWLISTS.get(key)
    if cached is not None:
        return cached
    names = set(CALL_RE.findall(code_only(header_text)))
    names.update(re.findall(r"#\s*define\s+([A-Za-z_][A-Za-z0-9_]*)", header_text))
    names.update(KEYWORDS)
    _ALLOWLISTS[key] = names
    return names


def _bump(counter, reason):
    counter[reason] = counter.get(reason, 0) + 1


def _newlines(text):
    return b"\r\n" if b"\r\n" in text else b"\n"


def _macro_start(text, func_start):
    head = text.rfind(b"#undef RECOMP_CALLER_VA", max(0, func_start - 8000), func_start)
    if head < 0:
        return func_start
    block = text[head:func_start]
    for line in block.splitlines():
        if line.startswith(b"#") or line.strip() == b"" or MINSIZE_PROTO.fullmatch(line):
            continue
        return func_start
    return head


def _caller_token(macro):
    matched = re.search(rb"#define RECOMP_CALLER_VA (0x[0-9A-Fa-f]+u?)", macro)
    return matched.group(1) if matched else None


def _exclude_body(body, macro, allow):
    raw = body.decode("latin1")
    # Only the plain generated arithmetic/control subset is admitted here.
    if '"' in raw or "'" in raw:
        return "quoted_source"
    code = code_only(raw)
    if b"l_xmm" in macro or b"l_stp" in macro:
        return "floating_specialization"
    if SUB_RE.search(code):
        return "direct_callee"
    if PROTECTED_RE.search(code):
        return "protected"
    if WRAPPED_RE.fullmatch(raw):
        return "wrapped"
    if HOST_RE.search(code):
        return "host_hook"
    if TRACE_RE.search(code):
        return "trace"
    if JUMP_RE.search(code):
        return "jump_table"
    if STATIC_RE.search(code):
        return "static"
    if PREPROC_RE.search(code):
        return "preprocessor"
    if ENTRY_PARAM_RE.search(code) or ENTRY_PARAM_RE.search(code_only(macro.decode("latin1"))):
        return "entry_parameter"
    allowed = set(allow)
    allowed.update(re.findall(r"#\s*define\s+([A-Za-z_][A-Za-z0-9_]*)", macro.decode("latin1")))
    for name in CALL_RE.findall(code):
        if name in allowed:
            continue
        if re.fullmatch(r"sub_[0-9A-Fa-f]+", name) or name == "void_lift_trap":
            continue
        return "unknown_callee"
    return None


def _parse_file(path, text, module, flags, allow, native, strict, exclusions, errors):
    spans = []
    for matched in FUNCTION_START.finditer(text):
        ending = FUNCTION_END.search(text, matched.end())
        if ending is None or FUNCTION_START.search(text, matched.end(), ending.start()):
            if strict:
                errors.append("unterminated function in " + path)
            _bump(exclusions, "unterminated")
            return []
        spans.append((_macro_start(text, matched.start()), ending.end()))
    gaps, previous = [], 0
    for start, end in spans:
        if start < previous:
            raise UnsafeInput("overlapping function spans in " + path)
        gaps.append(text[previous:start])
        previous = end
    gaps.append(text[previous:])
    outside = "".join(part for _kind, part in pieces(b"\n".join(gaps).decode("latin1")))
    preamble = re.compile(
        r'\s*(?:#define RECOMP_GENERATED_CODE|#include "recomp_types\.h"|'
        r'void sub_[0-9A-Fa-f]{8}(?:_lifted)?\(void\);|'
        # build_android cold minsize: one redeclaration, the definition line stays parseable.
        r'__attribute__\(\(minsize\)\) void sub_[0-9A-Fa-f]+\(void\);|'
        r'void void_lift_trap\(uint32_t address, const char \*instruction\);)\s*')
    if preamble.sub("", outside).strip() or (Path(path).parent / "recomp_types.h").is_file():
        _bump(exclusions, "file_context")
        return []
    members = []
    cursor = 0
    for match in FUNCTION_START.finditer(text):
        if match.start() < cursor:
            continue
        symbol = match.group(1).decode("ascii")
        end = FUNCTION_END.search(text, match.end())
        if end is None or FUNCTION_START.search(text, match.end(), end.start()):
            message = "unterminated %s in %s" % (symbol, path)
            if strict:
                errors.append(message)
            else:
                _bump(exclusions, "unterminated")
            return []
        if symbol.endswith("_lifted") or symbol in native:
            _bump(exclusions, "override")
            cursor = end.end()
            continue
        macro_at = _macro_start(text, match.start())
        macro = text[macro_at:match.start()]
        body = text[match.end():end.end()]
        reason = _exclude_body(body, macro, allow)
        if reason == "wrapped":
            cursor = end.end()
            continue
        if reason:
            _bump(exclusions, reason)
            cursor = end.end()
            continue
        code = code_only(body.decode("latin1"))
        enters = ENTER_RE.findall(code)
        if len(enters) != 1:
            _bump(exclusions, "enter")
            cursor = end.end()
            continue
        entry = enters[0].encode("ascii")
        caller = _caller_token(macro)
        if caller != entry:
            _bump(exclusions, "caller_mismatch")
            cursor = end.end()
            continue
        span = text[macro_at:end.end()]
        normalized = canon(span, symbol, entry.decode("ascii"))
        proof = sha_bytes((normalized + "\n--\n" + "\n".join(codegen_flags(flags))).encode())
        members.append({
            "module": module,
            "symbol": symbol,
            "entry": entry.decode("ascii"),
            "source": path,
            "macro_at": macro_at,
            "func_at": match.start(),
            "end": end.end(),
            "macro": macro,
            "func": text[match.start():end.end()],
            "proof": proof,
            "normalized": normalized,
            "xmm": b"l_xmm" in macro,
            "x87": b"l_stp" in macro,
        })
        cursor = end.end()
    return members


def _prototypes(helpers):
    symbols, trap = set(), False
    for helper in helpers:
        code = code_only(helper.decode("latin1"))
        symbols.update(SUB_RE.findall(code))
        if "void_lift_trap(" in code:
            trap = True
    lines = ["void %s(void);" % name for name in sorted(symbols)]
    if trap:
        lines.append("void void_lift_trap(uint32_t address, const char *instruction);")
    return lines


def _emit_helper(member, ident):
    macro = member["macro"].replace(
        b"#define RECOMP_CALLER_VA " + member["entry"].encode("ascii"),
        b"#define RECOMP_CALLER_VA entry_parameter",
        1,
    )
    func = code_only(member["func"].decode("latin1")).encode("latin1")
    signature = b"void " + member["symbol"].encode("ascii") + b"(void)"
    replacement = (b'__attribute__((noinline, visibility("hidden")))\nvoid recomp_common_'
                   + ident.encode("ascii") + b"(uint32_t entry_parameter)")
    if signature not in func:
        raise UnsafeInput("missing signature for %s" % member["symbol"])
    func = func.replace(signature, replacement, 1)
    enter = b"RECOMP_ENTER(" + member["entry"].encode("ascii") + b")"
    if enter not in func:
        raise UnsafeInput("missing RECOMP_ENTER for %s" % member["symbol"])
    func = func.replace(enter, b"RECOMP_ENTER(entry_parameter)", 1)
    if not macro.endswith(b"\n"):
        macro += b"\n"
    return macro + func


def _emit_common(groups):
    helpers = []
    for group in groups:
        canonical = min(group["members"], key=lambda item: (MODULE_RANK.get(item["module"], 9), item["symbol"]))
        group["canonical"] = canonical["symbol"]
        helpers.append(_emit_helper(canonical, group["id"]))
    header = (
        "/* Generated by tools/common_functions.py. Do not edit.\n"
        " * One hidden helper per cold cross-edition equality group.\n"
        " * Wrappers pass their original guest entry VA as entry_parameter.\n"
        " */\n"
        "#define RECOMP_GENERATED_CODE\n"
        '#include "recomp_types.h"\n\n'
    )
    proto = _prototypes(helpers)
    body = header + ("\n".join(proto) + "\n\n" if proto else "")
    parts = [helper.decode("latin1").replace("\r\n", "\n") for helper in helpers]
    return (body + "\n".join(parts)).encode("latin1") + b"\n"


def _rewrite_file(text, members):
    newline = _newlines(text)
    pieces_out = []
    cursor = len(text)
    ids = []
    removed = 0
    added = 0
    for member in sorted(members, key=lambda item: item["macro_at"], reverse=True):
        pieces_out.append(text[member["end"]:cursor])
        wrapper = ("void %s(void) { recomp_common_%s(%s); }" % (member["symbol"], member["id"], member["entry"])).encode("ascii") + newline
        # The minsize block is inserted before the first cold definition, which
        # is inside this span when that function is outlined. Keep the prototypes.
        kept = []
        for line in text[member["macro_at"]:member["func_at"]].splitlines():
            if MINSIZE_PROTO.fullmatch(line):
                kept.append(line + newline)
        pieces_out.append(b"".join(kept) + wrapper)
        removed += member["end"] - member["macro_at"]
        added += len(wrapper)
        ids.append(member["id"])
        cursor = member["macro_at"]
    pieces_out.append(text[:cursor])
    rewritten = b"".join(reversed(pieces_out))
    unique = []
    for ident in sorted(set(ids)):
        line = ("void recomp_common_%s(uint32_t entry_parameter);" % ident).encode("ascii") + newline
        if line not in rewritten:
            unique.append(line)
    proto = b"".join(unique)
    include = re.search(rb'#include "recomp_types.h"\r?\n', rewritten)
    if include:
        rewritten = rewritten[:include.end()] + proto + rewritten[include.end():]
    else:
        rewritten = proto + rewritten
    return rewritten, removed, added, len(proto)


def plan(files, *, native_overrides=(), header_text="", covered=frozenset(), hot=frozenset(), flags=None, strict=False):
    """Group post-transform functions. `files` items provide module, source, text or path, and flags."""
    exclusions, errors = {}, []
    allow = header_allowlist(header_text or "")
    native = {item.decode("ascii") if isinstance(item, bytes) else str(item) for item in native_overrides}
    covered_guests = guest_set(covered)
    hot_names = hot_guests(hot)
    seen = {}
    parsed = []
    for item in files:
        module = str(item.get("module", "")).replace("-x86", "")
        source = str(item.get("source") or item.get("path") or "")
        if item.get("dispatch") or source.endswith("recomp_dispatch.c"):
            continue
        text = item.get("text")
        if text is None:
            text = Path(source).read_bytes()
        if isinstance(text, str):
            text = text.encode("latin1")
        file_flags = item.get("flags", flags)
        if flags is not None and codegen_flags(file_flags) != codegen_flags(flags):
            _bump(exclusions, "incompatible_helper_flags")
            continue
        found = _parse_file(source, text, module, file_flags, allow, native, strict, exclusions, errors)
        if errors and strict:
            raise UnsafeInput(errors[0])
        # A non-strict unterminated file returns no members and was counted once.
        for member in found:
            parsed.append((item, text, member))
            seen.setdefault(member["symbol"], []).append(member)
    if errors and strict:
        raise UnsafeInput(errors[0])
    duplicates = {name for name, items in seen.items() if len(items) > 1}
    if duplicates and strict:
        raise UnsafeInput("duplicate symbol %s" % sorted(duplicates)[0])
    grouped = {}
    for item, text, member in parsed:
        if member["symbol"] in duplicates:
            _bump(exclusions, "duplicate")
            continue
        grouped.setdefault(member["proof"], []).append((item, text, member))
    result = Plan()
    result.exclusions = exclusions
    eligible = []
    removed = added_wrappers = added_protos = 0
    by_file = {}
    for proof, rows in grouped.items():
        modules = {row[2]["module"] for row in rows}
        if "sims2" not in modules or "castaway" not in modules:
            for _item, _text, _member in rows:
                _bump(exclusions, "single_edition")
            continue
        if any(row[2]["symbol"] in covered_guests or row[2]["symbol"] in hot_names for row in rows):
            for _item, _text, _member in rows:
                _bump(exclusions, "hot")
            continue
        ident = proof[:16]
        members = []
        for item, text, member in rows:
            member = dict(member)
            member["id"] = ident
            members.append(member)
            bucket = by_file.setdefault(member["source"], {"item": item, "text": text, "members": []})
            bucket["members"].append(member)
        eligible.append({
            "id": ident,
            "proof": proof,
            "members": members,
            "xmm": any(member["xmm"] for member in members),
            "x87": any(member["x87"] for member in members),
        })
    idents = [group["id"] for group in eligible]
    if len(idents) != len(set(idents)):
        raise UnsafeInput("helper id collision")
    eligible.sort(key=lambda group: group["id"])
    if eligible:
        result.common = _emit_common(eligible)
    for bucket in by_file.values():
        if not any(member.get("id") for member in bucket["members"]):
            continue
        chosen = [member for member in bucket["members"] if member.get("id")]
        rewritten, file_removed, file_added, proto_len = _rewrite_file(bucket["text"], chosen)
        removed += file_removed
        added_wrappers += file_added
        added_protos += proto_len
        result.rewritten[str(bucket["item"].get("source") or bucket["item"].get("path"))] = rewritten
        result.file_protos[str(bucket["item"].get("source") or bucket["item"].get("path"))] = proto_len
    common_len = len(result.common or b"")
    result.groups = eligible
    result.stats = {
        "eligible_groups": len(eligible),
        "eligible_members": sum(len(group["members"]) for group in eligible),
        "source_bytes_before": removed,
        "source_bytes_wrappers": added_wrappers,
        "source_bytes_prototypes": added_protos,
        "source_bytes_common": common_len,
        "source_delta": removed - added_wrappers - added_protos - common_len,
        "exclusions": dict(exclusions),
        "xmm_groups": sum(1 for group in eligible if group["xmm"]),
        "x87_groups": sum(1 for group in eligible if group["x87"]),
    }
    return result


def _public_groups(groups, root):
    published = []
    for group in groups:
        members = []
        for member in sorted(group["members"], key=lambda item: (MODULE_RANK.get(item["module"], 9), item["symbol"])):
            members.append({
                "module": member["module"],
                "symbol": member["symbol"],
                "entry": member["entry"],
                "source": relposix(member["source"], root) if member["source"] else "",
            })
        published.append({"id": group["id"], "proof": group["proof"], "members": members})
    return published


def _fingerprint(rows):
    blob = json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()
    return sha_bytes(blob)


def generation_context(root, compiler_sha, images, overrides, headers):
    root = Path(root)
    files = [root / "tools" / name for name in
             ("build_android.py", "ts2_extender_patches.py", "castaway_drag_sites.py")]
    # This configuration selects ordinary native bodies redirected to CPS.
    # A config-only routing change must also invalidate host-only reuse.
    files += [root / "config/Castaway.json"]
    files += list(headers)
    files += [root / image for image in images.values()]
    import register_sync
    sync_codegen = list(register_sync.fingerprint(root))
    if sync_codegen[0] in ("0", "1"): sync_codegen[0] = "normal-0-or-1"
    return _fingerprint({
        "register_sync": sync_codegen,
        "compiler": compiler_sha,
        "overrides": sorted(overrides),
        "files": {relposix(path, root): sha_file(path) if Path(path).is_file() else None
                  for path in sorted(set(Path(item) for item in files))},
    })


def commit_objects(receipt, jobs, cache, root):
    """Bind a receipt to the successful compilation, never just the planned source."""
    rows = []
    for source, obj, flags, expected in jobs:
        expected = object_reuse.compile_key(expected, source, flags, root)
        key = relposix(source, root)
        actual = sha_file(obj)
        entry = cache.get(key, {})
        if entry.get("fingerprint") != expected or entry.get("object_sha256") != actual:
            raise SystemExit("generated object did not finish compiling: " + key)
        rows.append({"source": key, "object": relposix(obj, root),
                     "fingerprint": expected, "sha256": actual})
    receipt["compiled_objects"] = rows
    receipt["compiled_objects_sha256"] = _fingerprint(rows)


def verify_objects(receipt, cache, root):
    rows = receipt.get("compiled_objects")
    if not rows or receipt.get("compiled_objects_sha256") != _fingerprint(rows):
        raise SystemExit("common-function build has no successful object proof; run a normal build")
    for row in rows:
        path = Path(root) / row["object"]
        entry = cache.get(row["source"], {})
        if (entry.get("fingerprint") != row["fingerprint"]
                or entry.get("object_sha256") != row["sha256"]
                or not path.is_file() or sha_file(path) != row["sha256"]):
            raise SystemExit("stale generated object: " + row["object"] + "; run a normal build")


def outline_staged(records, *, out_dir, generated_flags, runtime_headers, disabled_reason=None,
                   native_overrides=(), root=None, profile=None, covered=None, hot=None,
                    load_coverage=True, profdata_exe=None, context=None):
    """Rewrite post-override records in place. Writes sources only; the caller writes the receipt."""
    root = Path(root or ROOT)
    out_dir = Path(out_dir)
    result = Outline()
    result.records = records
    flags = list(generated_flags or [])
    if disabled_reason is None and not any(flag == "-DRECOMP_LOCAL_REGS" for flag in flags):
        disabled_reason = "local register macros are required"
    profile_sha = None
    coverage_names = []
    coverage_error = None
    if profile is not None and load_coverage and covered is None:
        ndk = Path(os.environ.get(
            "ANDROID_NDK", str(Path.home() / "AppData/Local/Android/Sdk/ndk/27.2.12479018")))
        exe = profdata_exe or (ndk / "toolchains/llvm/prebuilt/windows-x86_64/bin/llvm-profdata.exe")
        coverage_names, profile_sha, coverage_error = read_profile_names(profile, exe, out_dir=out_dir)
        if coverage_error:
            disabled_reason = "profile coverage unavailable: " + coverage_error
            covered = frozenset()
        else:
            covered = coverage_names
    elif profile is not None:
        profile_sha = sha_file(profile)
        if covered is None:
            covered = frozenset()
    else:
        if covered is None:
            covered = frozenset()
    if hot is None:
        hot = sampled_hot(root)
    header_text = "\n".join(Path(path).read_text(encoding="utf-8", errors="replace") for path in runtime_headers)
    files = []
    snapshots = []
    for record in records:
        source = Path(record["source"])
        text = source.read_bytes() if record.get("text") is None else record["text"]
        if isinstance(text, str):
            text = text.encode("latin1")
        generated = Path(record.get("generated") or source)
        snapshots.append((record, text, generated))
        files.append({
            "module": record.get("module"),
            "source": str(source),
            "text": text,
            "flags": record.get("flags") or flags,
            "dispatch": record.get("dispatch"),
        })
    if disabled_reason:
        planned = Plan()
        planned.stats = {
            "eligible_groups": 0, "eligible_members": 0, "source_delta": 0,
            "exclusions": {}, "xmm_groups": 0, "x87_groups": 0,
            "source_bytes_before": 0, "source_bytes_wrappers": 0,
            "source_bytes_prototypes": 0, "source_bytes_common": 0,
        }
    else:
        planned = plan(files, native_overrides=native_overrides, header_text=header_text,
                       covered=covered, hot=hot, flags=flags, strict=False)
    for record, text, generated in snapshots:
        key = str(record["source"] if record.get("text") is None else record["source"])
        # plan keys by the source string we passed, which is the pre-outline path.
        new_text = planned.rewritten.get(str(Path(record["source"])))
        if new_text is None:
            new_text = planned.rewritten.get(key)
        if new_text is None:
            continue
        parent = Path(record.get("generated") or record["source"]).parent.name
        dest = Path(record["source"])
        patched_root = out_dir / "patched"
        try:
            dest.resolve().relative_to(patched_root.resolve())
        except ValueError:
            dest = patched_root / parent / Path(record.get("generated") or record["source"]).name
            include = "-I" + Path(record.get("generated") or record["source"]).parent.resolve().relative_to(root.resolve()).as_posix()
            if include not in record["flags"]:
                record["flags"] = list(record["flags"]) + [include]
        write_if_changed(dest, new_text)
        record["source"] = dest
    common_path = out_dir / COMMON_SOURCE_REL
    common_object = out_dir / COMMON_OBJECT_REL
    if planned.common:
        write_if_changed(common_path, planned.common)
        result.common_source = common_path
        result.common_object = common_object
    inputs, outputs = [], []
    for record, text, generated in snapshots:
        inputs.append({"path": relposix(generated, root), "sha256": sha_file(generated) if generated.is_file() else sha_bytes(text)})
        compiled = Path(record["source"])
        outputs.append({"path": relposix(compiled, root), "sha256": sha_bytes(compiled.read_bytes()) if compiled.is_file() else sha_bytes(text)})
    inputs.sort(key=lambda row: row["path"])
    outputs.sort(key=lambda row: row["path"])
    membership = _public_groups(planned.groups, root)
    tool_sha = sha_file(Path(__file__).resolve())
    builder = root / "tools/build_android.py"
    runtime_sha = hashlib.sha256()
    for path in sorted(Path(item) for item in runtime_headers):
        runtime_sha.update(relposix(path, root).encode())
        runtime_sha.update(sha_file(path).encode())
    enabled = planned.common is not None
    reason = disabled_reason
    if not enabled and reason is None:
        reason = "no eligible cross-edition groups"
    result.receipt = {
        "version": VERSION,
        "enabled": enabled,
        "disabled_reason": None if enabled else reason,
        "flags": flags,
        "runtime_header_sha256": runtime_sha.hexdigest(),
        "tool_sha256": tool_sha,
        "builder_sha256": sha_file(builder) if builder.is_file() else None,
        "generation_context": context,
        "register_sync": __import__("register_sync").fingerprint(root),
        "inputs": inputs,
        "outputs": outputs,
        "input_fingerprint": _fingerprint(inputs),
        "wrapper_fingerprint": _fingerprint(outputs),
        "membership_sha256": sha_bytes(json.dumps(membership, sort_keys=True).encode()),
        "groups": membership,
        "common_source": COMMON_SOURCE_REL if enabled else None,
        "common_object": COMMON_OBJECT_REL if enabled else None,
        "common_sha256": sha_bytes(planned.common) if planned.common else None,
        "profile_sha256": profile_sha,
        "coverage_sha256": hash_names(coverage_names if profile is not None and not coverage_error else (covered if profile is None else [])),
        "hot_sha256": hash_names(hot_guests(hot) if not isinstance(hot, (str, bytes)) else ()),
        "stats": planned.stats,
        "pgo_use": any(str(flag).startswith("-fprofile-instr-use=") for flag in flags),
    }
    if profile is not None and covered is not None and not coverage_error and not load_coverage:
        result.receipt["coverage_sha256"] = hash_names(covered)
    if profile is not None and coverage_error is None and load_coverage and covered is not None:
        result.receipt["coverage_sha256"] = hash_names(coverage_names or covered)
    stats = planned.stats
    if disabled_reason and disabled_reason != "no eligible cross-edition groups":
        result.log = "[common] outlining off: " + disabled_reason
    else:
        result.log = "[common] %d groups, %d functions, source delta %d" % (
            stats.get("eligible_groups", 0), stats.get("eligible_members", 0), stats.get("source_delta", 0))
    return result


def write_receipt(path, receipt):
    data = json.dumps(receipt, indent=1, sort_keys=True).encode() + b"\n"
    write_if_changed(path, data)


def host_only_decision(receipt, observed):
    """Pure compare. Returns (ok, reason, common_object or None)."""
    if receipt is None:
        return False, "missing build receipt; rebuild generated objects", None
    if not receipt.get("register_sync") or receipt.get("register_sync") != observed.get("register_sync"):
        return False, "register_sync mismatch", None
    if receipt.get("version") != VERSION:
        return False, "receipt version mismatch", None
    keys = ("flags", "runtime_header_sha256", "tool_sha256", "input_fingerprint",
            "wrapper_fingerprint", "profile_sha256", "coverage_sha256", "hot_sha256",
            "generation_context")
    for key in keys:
        if observed.get(key) != receipt.get(key):
            return False, key + " mismatch", None
    if observed.get("membership_sha256") != receipt.get("membership_sha256"):
        return False, "membership_sha256 mismatch", None
    if receipt.get("builder_sha256") and observed.get("builder_sha256") != receipt.get("builder_sha256"):
        return False, "builder_sha256 mismatch", None
    if not receipt.get("enabled"):
        return True, "disabled", None
    if observed.get("common_source_sha256") != receipt.get("common_sha256"):
        return False, "common source mismatch", None
    if not observed.get("common_object_exists"):
        return False, "common object missing", None
    return True, "ok", receipt.get("common_object")


def _hash_headers(paths, root):
    digest = hashlib.sha256()
    for path in sorted(Path(item) for item in paths):
        digest.update(relposix(path, root).encode())
        digest.update(sha_file(path).encode())
    return digest.hexdigest()


def require_host_only(out_dir, *, root, flags, runtime_headers, profile, generated_paths,
                       profdata_exe=None, hot=None, context=None, cache=None):
    """Refuse a stale mix. Return the common object path, or None when linking without one."""
    out_dir = Path(out_dir)
    root = Path(root)
    receipt_path = out_dir / RECEIPT_NAME
    common_source = out_dir / COMMON_SOURCE_REL
    common_object = out_dir / COMMON_OBJECT_REL
    if not receipt_path.is_file():
        raise SystemExit("missing generated build receipt; rebuild before host-only linking")
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    current_inputs = []
    for row in receipt.get("inputs") or []:
        path = root / row["path"]
        if not path.is_file():
            raise SystemExit("grouped source missing: " + row["path"])
        current_inputs.append({"path": row["path"], "sha256": sha_file(path)})
    current_inputs.sort(key=lambda row: row["path"])
    recorded = sorted(receipt.get("inputs") or [], key=lambda row: row["path"])
    if {row["path"] for row in recorded} != {relposix(path, root) for path in generated_paths}:
        raise SystemExit("generated source list changed since the common-functions receipt")
    outputs = []
    for row in receipt.get("outputs") or []:
        path = root / row["path"]
        if not path.is_file():
            raise SystemExit("outlined source missing: " + row["path"])
        outputs.append({"path": row["path"], "sha256": sha_file(path)})
    outputs.sort(key=lambda row: row["path"])
    profile_sha = sha_file(profile) if profile else None
    if profile_sha != receipt.get("profile_sha256"):
        raise SystemExit("profile_sha256 mismatch")
    if profile is not None:
        ndk = Path(os.environ.get(
            "ANDROID_NDK", str(Path.home() / "AppData/Local/Android/Sdk/ndk/27.2.12479018")))
        exe = profdata_exe or (ndk / "toolchains/llvm/prebuilt/windows-x86_64/bin/llvm-profdata.exe")
        names, _sha, error = read_profile_names(profile, exe, out_dir=out_dir)
        if error:
            raise SystemExit("profile coverage unavailable: " + error)
        coverage_sha = hash_names(names)
    else:
        coverage_sha = hash_names(())
    observed = {
        "register_sync": __import__("register_sync").fingerprint(root),
        "flags": list(flags),
        "runtime_header_sha256": _hash_headers(runtime_headers, root),
        "tool_sha256": sha_file(Path(__file__).resolve()),
        "builder_sha256": sha_file(root / "tools/build_android.py"),
        "generation_context": context,
        "input_fingerprint": _fingerprint(current_inputs),
        "wrapper_fingerprint": _fingerprint(outputs),
        "profile_sha256": profile_sha,
        "coverage_sha256": coverage_sha,
        "hot_sha256": hash_names(hot_guests(sampled_hot(root) if hot is None else hot)),
        "common_source_sha256": sha_file(common_source) if common_source.is_file() else None,
        "common_object_exists": common_object.is_file(),
        "common_source_exists": common_source.is_file(),
        "membership_sha256": sha_bytes(json.dumps(receipt.get("groups", []), sort_keys=True).encode()),
    }
    ok, reason, _obj = host_only_decision(receipt, observed)
    if not ok:
        raise SystemExit("refusing stale common-function link: " + reason)
    if cache is None:
        cache_path = out_dir / "objects.json"
        cache = json.loads(cache_path.read_text()) if cache_path.is_file() else {}
    verify_objects(receipt, cache, root)
    if not receipt.get("enabled"):
        return None
    if not common_object.is_file():
        raise SystemExit("common-functions receipt is enabled but the common object is missing")
    return common_object


def assert_link_inputs(objects, common_object):
    norms = [str(path).replace("\\", "/") for path in objects]
    if len(norms) != len(set(norms)):
        raise SystemExit("duplicate link inputs")
    hits = [path for path in norms if path.endswith(COMMON_OBJECT_SUFFIX)]
    if common_object is None:
        if hits:
            raise SystemExit("stale common object in link inputs")
        return
    want = str(common_object).replace("\\", "/")
    if not want.endswith(COMMON_OBJECT_SUFFIX):
        raise SystemExit("common object path is not " + COMMON_OBJECT_SUFFIX)
    if hits != [want]:
        raise SystemExit("common object must appear exactly once")


def build_link_objects(jobs, generated_object_paths, host_only, common_object):
    """Link list shared by the engine and the tests. The common object is one input."""
    if host_only:
        objects = [str(path) for path in generated_object_paths]
        objects += [str(obj) for _source, obj, _flags, _fp in jobs]
        if common_object is not None:
            objects.append(str(common_object))
    else:
        objects = [str(obj) for _source, obj, _flags, _fp in jobs]
    assert_link_inputs(objects, common_object)
    return objects
