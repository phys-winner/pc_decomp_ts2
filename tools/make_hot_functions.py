"""Hot symbols that keep -O2: the PGO profile union the linker order.

A function is hot when llvm-profdata show --all-functions --counts reports a
non-zero Function count or any non-zero Block count. Every line of
build/pgo/order.txt is hot as well (sampled symbols and the packed layout).
The sorted union is build/pgo/hot-functions.txt. Cold lifted functions are the
ones absent from this list; tools/build_android.py marks those minsize.

    python -X utf8 -B tools/make_hot_functions.py
"""
import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_TOOLS = Path(__file__).resolve().parent
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))
from build_android import TOOLCHAIN, default_profile  # noqa: E402

PROFDATA = TOOLCHAIN / "bin/llvm-profdata.exe"
DEFAULT_PROFILE = default_profile() or ROOT / "build/pgo/legacy.profdata"
DEFAULT_ORDER = ROOT / "build/pgo/order.txt"
DEFAULT_OUT = ROOT / "build/pgo/hot-functions.txt"

_FUNC = re.compile(r"^  (\S+):$")
_COUNT = re.compile(r"^    Function count: (\d+)\s*$")
_BLOCKS = re.compile(r"^    Block counts: (.*)$")
_NUMBER = re.compile(r"\d+")


def normalize(name):
    """Drop an LLVM suffix and a file;name prefix. The linker symbol remains."""
    return name.split(".llvm.", 1)[0].split(";")[-1]


def _nonzero(text):
    return any(int(item) > 0 for item in _NUMBER.findall(text))


def profile_hot(profile, exe):
    """Stream llvm-profdata. The report is larger than the profile; do not buffer it."""
    proc = subprocess.Popen(
        [str(exe), "show", "--all-functions", "--counts", str(profile)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    hot = set()
    name = None
    func_count = 0
    block_hot = False
    pending = None

    def finish():
        nonlocal name, func_count, block_hot, pending
        if name is not None and (func_count > 0 or block_hot):
            symbol = normalize(name)
            if symbol:
                hot.add(symbol)
        name = None
        func_count = 0
        block_hot = False
        pending = None

    assert proc.stdout is not None
    for line in proc.stdout:
        line = line.rstrip("\r\n")
        if pending is not None:
            pending += line
            if "]" in line:
                if _nonzero(pending):
                    block_hot = True
                pending = None
            continue
        matched = _FUNC.match(line)
        if matched:
            finish()
            name = matched.group(1)
            continue
        matched = _COUNT.match(line)
        if matched and name is not None:
            func_count = int(matched.group(1))
            continue
        matched = _BLOCKS.match(line)
        if matched and name is not None:
            rest = matched.group(1)
            if "]" not in rest:
                pending = rest
            elif _nonzero(rest):
                block_hot = True
    finish()
    err = proc.stderr.read() if proc.stderr is not None else ""
    code = proc.wait()
    if code != 0:
        detail = (err or "llvm-profdata failed").strip()
        raise SystemExit(f"llvm-profdata exited {code}: {detail[-400:]}")
    return hot


def order_symbols(path):
    if not path.is_file():
        return set()
    return {line for line in path.read_text(encoding="utf-8").splitlines() if line}


def write_hot(path, names):
    """Keep the existing newline style so a regenerated list matches byte for byte."""
    previous = path.read_bytes() if path.is_file() else b""
    newline = b"\r\n" if b"\r\n" in previous[:4096] or (not previous and os.linesep == "\r\n") else b"\n"
    data = newline.join(name.encode("utf-8") for name in names) + newline
    if data != previous:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return previous


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--profile", default=str(DEFAULT_PROFILE))
    parser.add_argument("--order", default=str(DEFAULT_ORDER))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--profdata", default=str(PROFDATA), help="llvm-profdata executable")
    args = parser.parse_args()
    profile = Path(args.profile)
    if not profile.is_file():
        raise SystemExit(f"profile not found: {profile}")
    exe = Path(args.profdata)
    if not exe.is_file():
        raise SystemExit(f"llvm-profdata not found: {exe}")
    names = profile_hot(profile, exe) | order_symbols(Path(args.order))
    ordered = sorted(names)
    out = Path(args.out)
    previous = write_hot(out, ordered)
    old = previous.decode("utf-8").splitlines() if previous else []
    added = len(set(ordered) - set(old))
    removed = len(set(old) - set(ordered))
    subs = sum(1 for name in ordered if name.startswith("sub_"))
    print(f"{len(ordered)} hot symbols ({subs} sub_*) -> {out}")
    print(f"diff vs previous {out.name}: +{added} -{removed}")


if __name__ == "__main__":
    main()
