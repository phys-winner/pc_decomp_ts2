"""Check PS opt-in isolation, overlap rejection, and unchanged default modules."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_android as build
import lift_sims2 as lift


def main():
    assert "SimsPS" not in [module["name"] for module in lift.CONFIG["modules"]]
    assert "petstories" not in build.MODULES
    modules_before = json.dumps(lift.CONFIG)
    ps = lift.module_spec("SimsPS")
    assert ps["prefix"] == "petstories" and ps["base"] == "0x00400000"
    assert json.dumps(lift.CONFIG) == modules_before
    with tempfile.TemporaryDirectory(prefix="simsps-isolation-") as temp:
        root = Path(temp)
        normal = root / "generated"
        ps_root = normal / "petstories"
        modules = [lift.module_spec("SimsCS"), lift.module_spec("ijl15")]
        for generated, selected in [(normal, modules), (ps_root, [ps])]:
            for module in selected:
                path = generated / f"{module['prefix']}-x86"
                path.mkdir(parents=True)
                (path / "report.json").write_text("{}")
                va = 0x60001000 if module["name"] == "ijl15" else 0x401000
                (path / "functions.json").write_text(json.dumps([va]))
        with patch.object(lift, "ROOT", root), patch.object(lift, "GENERATED", None):
            lift.finish(modules)
            default_dispatch = (normal / "dispatch/recomp_dispatch.c").read_bytes()
            with patch.object(lift, "GENERATED", ps_root):
                lift.finish([ps])
                ps_dispatch = (ps_root / "dispatch/recomp_dispatch.c").read_text()
                assert "petstories_funcs.h" in ps_dispatch
                assert "castaway_funcs.h" not in ps_dispatch
                assert "ijl15_funcs.h" not in ps_dispatch
                assert (normal / "dispatch/recomp_dispatch.c").read_bytes() == default_dispatch
        # A combined CS+PS dispatch must still reject overlap rather than silently
        # binding one edition's guest VA to the other edition's body.
        with patch.object(lift, "GENERATED", ps_root):
            cs_dir = ps_root / "castaway-x86"
            cs_dir.mkdir()
            (cs_dir / "report.json").write_text("{}")
            (cs_dir / "functions.json").write_text("[4198400]")
            try:
                lift.finish([ps, modules[0]])
            except SystemExit as error:
                assert "dispatch overlap" in str(error)
            else:
                raise AssertionError("overlapping CS and PS dispatch accepted")
    command = [sys.executable, "-I", str(lift.ROOT / "tools/lift_sims2.py"),
               "--module", "SimsPS", "--module", "SimsCS", "--finish"]
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode != 0 and "must be lifted alone" in result.stderr
    result = subprocess.run([sys.executable, "-I", str(lift.ROOT / "tools/build_android.py"),
                             "--module", "SimsPS"], capture_output=True, text=True)
    assert result.returncode != 0 and "requires --compile-only" in result.stderr
    print("PASS: PS opt-in, independent dispatch, overlap rejection, default module set, compile-only guard")


if __name__ == "__main__":
    main()
