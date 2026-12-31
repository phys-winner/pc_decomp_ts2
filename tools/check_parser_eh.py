"""Check Legacy parser catches directly from the PC executable, without a full lift."""
import json

import lift_sims2
from liftlib import ROOT, lift_body


def main():
    module = next(m for m in lift_sims2.CONFIG["modules"] if m["name"] == "Sims2EP9")
    entries = json.loads((ROOT / "generated/sims2-x86/functions.json").read_text(encoding="utf-8"))
    lift_sims2._worker_init(ROOT / module["file"], lift_sims2.load_tables(module),
                             entries, "sims2", ROOT)
    worker = lift_sims2._WORKER
    # Adjacent methods on LOD, material, lighting, effects and base parser,
    # plus the common implementations. Two thunks jump backwards per method.
    biased = (0xA0AB73B9, 0xA0ADC5D0, 0xA0B3F57C, 0xA0BD16BB, 0xA0B046A7, 0xA0B046B0)
    ordinary = (0xA0AB73C4, 0xA0ADC5DE, 0xA0B3F58A, 0xA0BD16C9, 0xA0B04934, 0xA0B04940)
    for va in biased + ordinary:
        function = worker["decoder"].disassemble_function(va, worker["imports"])
        body, _ = lift_body(worker["lifter"], worker["decoder"], worker["imports"],
                            function, f"sub_{va:08X}")
        resume = 0xA0B04853 if va in biased else 0xA0B04EA4
        assert function.eh_resume == {resume}, hex(va)
        assert function.eh_frame_bias == (0x68 if va in biased else 0), hex(va)
        if va in biased:
            assert 0xA0B047FE in function.calls_to and "_ehf.entry_esp -= 0x68u;" in body
        assert body.count("RECOMP_EH_ENTER();") == 1
        assert f"case 0x{resume:08X}u: goto L_{resume:08X};" in body
        assert "RECOMP_EH_LEAVE();" in body
    print("PASS Legacy parser catches and continuations on twelve entries")


if __name__ == "__main__":
    main()
