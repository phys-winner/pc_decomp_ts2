"""Check Legacy-only native selection and dispatch without compiling the engine."""
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.argv.append("--no-castaway")
import build_android as native


def main():
    assert native.MODULES == ("sims2", "ijl15")
    assert "sub_01070E5C" not in native.NATIVE_OVERRIDES
    with tempfile.TemporaryDirectory(prefix="sims2-legacy-only-") as temporary:
        root = Path(temporary)
        generated = root / "generated"
        for name, address in (("sims2", 0xA0001000), ("ijl15", 0x10001000), ("castaway", 0x00401000)):
            folder = generated / f"{name}-x86"
            folder.mkdir(parents=True)
            (folder / "report.json").write_text(json.dumps({"sources": [f"{name}.c"]}))
            (folder / "functions.json").write_text(json.dumps([address]))
        (generated / "dispatch").mkdir()
        (generated / "dispatch/recomp_dispatch.c").write_text("combined dispatch must not be used")
        with patch.multiple(native, GENERATED=generated, OUT=root / "build", RELEASE=None,
                            _CASTAWAY_REPORT=generated / "castaway-x86/report.json"):
            sources = native.generated_sources()
            assert [p.name for p in sources] == ["sims2.c", "ijl15.c", "recomp_dispatch.c"]
            dispatch = sources[-1].read_text()
            assert "0xA0001000u" in dispatch and "0x10001000u" in dispatch
            assert "castaway" not in dispatch and "0x00401000u" not in dispatch
            assert "recomp_dispatch_count = 2;" in dispatch
            assert "castaway_resolver.c" not in [p.name for p in native.host_sources()]
    print("Legacy-only build PASS: module selection, native overrides, isolated dispatch and host resolver exclusion")


if __name__ == "__main__":
    main()
