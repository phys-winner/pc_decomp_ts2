"""Verify Stories transfer selection, counter alignment, release profiles and hot lists."""
import json
import os
from concurrent.futures import ThreadPoolExecutor

import build_android as build
import register_sync
import stories_pgo
import stories_pgo_transfer as pg


def cases():
    body = (b"/* 0x401000: mov eax, 0x500100 */\n/* 0x401005: cmp eax, 0x500100 */\n"
            b"/* 0x401010: jne 0x401000 */\n/* 0x401015: ret 4 */")
    key = pg.normalized(body)
    assert key and key == pg.normalized(body.replace(b"4010", b"4110").replace(b"5001", b"5002"))
    for src, dst in ((b"jne 0x401000", b"jne 0x401005"), (b"ret 4", b"ret 8"),
                     (b"cmp eax, 0x500100", b"cmp eax, 0x500200")):
        assert key != pg.normalized(body.replace(src, dst))
    indexes = {"PS": {key: ("a",)}, "LS": {key: ("b",)}}
    profiles = {"PS": {"a": (1, (0, 0))}, "LS": {"b": (1, (7, 9))}}
    assert list(pg.candidates(indexes, profiles)) == [("PS", ("a",), "LS", "b", True)]
    for target in (None, (1, (0, 1)), (2, (0, 0)), (1, (0,))):
        profiles["PS"]["a"] = target
        assert not list(pg.candidates(indexes, profiles))
    profiles["PS"]["a"] = (1, (0, 0))
    indexes["LS"][key] = None
    assert not list(pg.candidates(indexes, profiles))

    src, dst = (1, (7, 0, 9)), (2, (0, 0, 0, 0))
    left = (1, [(3, 5), None, (5, 6)])
    right = (2, [(3, 5), "ret", None, (5, 6)])
    assert pg.project(src, dst, left, right) == (7, 0, 0, 9)
    assert pg.project((2, (7, 0, 0, 9)), src, right, left) == src[1]
    assert pg.project((2, (7, 2, 0, 9)), src, right, left) is None
    assert pg.project((1, (7, 1, 9)), dst, left, right) is None
    assert pg.project(src, dst, left, (2, [(3, 5), None, "ret", (5, 7)])) is None
    assert pg.project(src, dst, left, None) is None
    assert pg.project(src, (3, dst[1]), left, right) is None


def main():
    cases()
    for name in ("STORIES_PGO", "STORIES_PGO_PS", "STORIES_PGO_LS", "RECOMP_CROSS_PGO"):
        os.environ.pop(name, None)
    root = build.ROOT
    original = root / "build/pgo"
    os.environ.update(RECOMP_SHARE_LIFTED="1", STORIES_PGO_LS="off")
    assert pg.directory(root) == original
    del os.environ["STORIES_PGO_LS"]
    out = pg.directory(root)
    assert out != original
    manifest = json.loads((out / "transfers.json").read_bytes())
    exe = build.CLANG.with_name("llvm-profdata.exe")
    paths = [d / (name + ".profdata") for d in (original, out) for name in pg.PROFILES.values()]
    with ThreadPoolExecutor(3) as pool:
        records = dict(zip(paths, pool.map(lambda path: pg.records(exe, path), paths)))
    for ed in pg.NAMES:
        profile = build.default_profile() if ed == "CS" else stories_pgo.profile(build, ed)
        assert profile == out / (pg.PROFILES[ed] + ".profdata")
        before = records[original / profile.name]
        after = records[profile]
        planned = {k[3:].encode(): v for k, v in manifest.items() if k.startswith(ed + ":")}
        assert before.keys() == after.keys()
        assert {k for k in before if before[k] != after[k]} == planned.keys()
        for name, (other, donor, entry, peak) in planned.items():
            source = records[original / (pg.PROFILES[other] + ".profdata")][donor.encode()]
            cfg, counts = after[name]
            assert ed != other and entry > 0
            assert before[name] == (cfg, (0,) * len(counts))
            assert (entry, peak) == (counts[0], max(counts)) == (source[1][0], max(source[1]))
            assert [v for v in counts if v] == [v for v in source[1] if v]
            if cfg == source[0] and len(counts) == len(source[1]):
                assert counts == source[1]
        hot = register_sync.hot_names(ed, root)
        trained = (original / (pg.NAMES[ed] + ".hot.txt")).read_text().split()
        assert hot == set(trained).union(n.decode() for n in planned)
        decoder = {"PS": "sub_01009D40", "LS": "sub_00F6C2B0", "CS": "sub_0107A7A0"}[ed]
        assert decoder in hot and after[decoder.encode()][1][0]
        print(ed, len(planned), "transfers verified,", decoder, "hot")
    print("PASS Stories cross-edition PGO")


if __name__ == "__main__":
    main()
