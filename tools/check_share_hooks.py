"""Check hook exclusions on the actual lifted sources before a sharing build."""
import sys
from unittest.mock import patch

import build_android
import share_lifted as sharing


def main():
    root = sharing.ROOT
    errors = []
    for edition in ("CS", "PS", "LS"):
        if not (root / sharing.MODULES[edition][0] / "report.json").is_file():
            raise SystemExit(f"Lift {edition} before checking the sharing census")

    # A Legacy-only root can be the first consumer of the four-edition census.
    with patch.object(sys, "argv", ["build_android.py"]):
        expected = set(sharing.audit(root).NATIVE_OVERRIDES)
    with patch.object(sys, "argv", ["build_android.py", "--no-castaway"]):
        actual = set(sharing.audit(root).NATIVE_OVERRIDES)
    if expected != actual:
        errors.append(f"--no-castaway changed the census overrides: {sorted(expected ^ actual)}")

    # Stories compile_module inserts these after register localization. The
    # census must exclude them even when no other edition currently matches.
    for edition, module in (("PS", "petstories"), ("LS", "lifestories")):
        sharing.scan_init(root, edition, True)
        apply, _, _, *defaults = build_android.SETTING_HANDLERS[module]
        targets = {int(pc, 16) for pc in (apply, *defaults)}
        reasons = {}
        for base in sorted({pc & ~0x7fff for pc in targets}):
            rows, _ = sharing.scan_file(f"{module}_{base:08X}.c")
            reasons.update((row[1], row[13]) for row in rows)
        if None not in reasons.values():
            errors.append(f"{edition} excluded every function in the settings files")
        for pc in sorted(targets):
            if not reasons.get(pc):
                errors.append(f"{edition} sub_{pc:08X} missing or eligible for sharing")
    if errors:
        raise SystemExit("\n".join(errors))
    print("PASS Castaway override inventory and Pet/Life Apply and reset exclusions")


if __name__ == "__main__":
    main()
