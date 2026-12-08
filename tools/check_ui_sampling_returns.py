#!/usr/bin/env python3
"""Injected UI return addresses must not become guest jumps.

A lifted `ret` compares the stacked address with 0xDEAD0000. Base atlas and
filter bodies ignore the slot and return in C, so the original site is only a
tag. Castaway's ret dispatches any other value. That address has to be a
sentinel again before the lifted body runs; a dispatch entry at the next
instruction is not a safe substitute, because the host wrapper also returns
into the caller.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_android as B  # noqa: E402

ROOT = B.ROOT
HOST = ROOT / "android/host/sims2_ui_quality.c"


def function_body(name: str) -> str:
    needle = f"void {name}(void) {{"
    for path in (ROOT / "generated").glob("*/*.c"):
        text = path.read_text(encoding="utf-8", errors="replace")
        start = text.find(needle)
        if start < 0:
            continue
        end = text.find("\nvoid ", start + len(needle))
        if end < 0:
            end = len(text)
        return text[start:end]
    raise SystemExit(f"missing generated body for {name}")


def main() -> None:
    host = HOST.read_text(encoding="utf-8")
    call = host.find("font_atlas_lifted();")
    store = host.rfind("MEM32(sp)=0xDEAD0000u", 0, call if call >= 0 else 0)
    if call < 0 or store < 0 or store > call:
        raise SystemExit("host atlas path does not restore the ret sentinel before the lifted body")
    for _call, address, callee in B.UI_SAMPLING_RETURN_SITES:
        site = int(address.rstrip(b"u"), 16)
        body = function_body(callee)
        jumps = "RECOMP_RET_JUMP" in body
        if not jumps:
            print(f"{callee} ret is native; site 0x{site:08X} stays a tag")
            continue
        token = f"0x{site:08X}"
        if token.lower() not in host.lower():
            raise SystemExit(f"{callee} ret dispatches 0x{site:08X}, and the host never names that site")
        print(f"{callee} ret would jump; host restores 0xDEAD0000 before the body (site 0x{site:08X})")
    print("ui sampling return sites: PASS")


if __name__ == "__main__":
    main()
