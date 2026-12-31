"""Strict offline verification for main APKs with optional Stories editions and ABI receipts."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import zipfile

import build_game_apk as build
from check_release_apk import activities, dex_classes
import stories_editions as stories
import native_graph


def sha(data):
    return hashlib.sha256(data).hexdigest()


def entries(path):
    with zipfile.ZipFile(path) as archive:
        assert archive.testzip() is None, "APK CRC failure"
        return {entry.filename.replace("\\", "/"): dict(crc=f"{entry.CRC:08x}", size=entry.file_size,
                packed=entry.compress_size, sha256=sha(archive.read(entry))) for entry in archive.infolist()}


def properties(data):
    result = {}
    for line in data.decode("ascii").splitlines():
        if line and not line.startswith("#"):
            key, value = line.split("=", 1)
            assert key not in result, "Duplicate receipt key"
            result[key] = value
    return result


def inheritance(data):
    def integer(offset): return struct.unpack_from("<I", data, offset)[0]
    strings = []
    for index in range(integer(56)):
        offset = integer(integer(60) + index * 4)
        while data[offset] & 128: offset += 1
        offset += 1
        strings.append(data[offset:data.index(b"\0", offset)].decode("utf-8", errors="replace"))
    types = [strings[integer(integer(68) + index * 4)] for index in range(integer(64))]
    return {types[integer(integer(100) + index * 32)]: types[integer(integer(100) + index * 32 + 8)]
            for index in range(integer(96)) if integer(integer(100) + index * 32 + 8) != 0xffffffff}


def activity_details(tree):
    result, current, depth, metadata, metadata_depth = {}, None, -1, None, -1
    for line in tree.splitlines():
        element = re.match(r"(\s*)E: (\S+)", line)
        if element:
            indent, tag = len(element[1]), element[2]
            if indent <= depth: current = None
            if indent <= metadata_depth: metadata = None
            if tag == "activity": current, depth = {}, indent
            elif tag == "meta-data" and current is not None:
                metadata, metadata_depth = {}, indent
                current.setdefault("meta-data", []).append(metadata)
            continue
        attr = re.match(r'\s*A: android:(\w+)\([^)]*\)=(?:"([^\"]*)"|(\S+))', line)
        if current is None or attr is None: continue
        indent = len(line) - len(line.lstrip())
        target = current if indent == depth + 2 else metadata if metadata is not None and indent == metadata_depth + 2 else None
        if target is None: continue
        target[attr[1]] = attr[2] if attr[2] is not None else attr[3]
        if target is current and attr[1] == "name":
            result["org.sims2.port" + current["name"] if current["name"].startswith(".") else current["name"]] = current
    return result


def signatures(path, output):
    verified = build.run(build.JAVA_HOME / "bin/java.exe", "-jar", build.TOOLS / "lib/apksigner.jar",
                         "verify", "--verbose", "--print-certs", path).stdout
    (output / (path.stem + "-signature.txt")).write_text(verified, encoding="utf-8")
    assert re.search(r"^Number of signers: 1$", verified, re.M), verified
    certificates = set(re.findall(r"certificate SHA-256 digest: ([0-9a-fA-F]+)", verified))
    assert len(certificates) == 1
    build.run(build.TOOLS / "zipalign.exe", "-c", "-P", "16", "4", path)
    return next(iter(certificates)).lower()


def default_proof(path, baseline_path, output):
    before, after = entries(baseline_path), entries(path)
    assert before.keys() == after.keys(), "Default entry list changed"
    changed = {key: dict(baseline=before[key], default=after[key]) for key in sorted(before) if before[key] != after[key]}
    assert set(changed) == {"classes.dex", "assets/launcher/build.json", "META-INF/MANIFEST.MF", "META-INF/ANDROIDD.SF", "META-INF/ANDROIDD.RSA"}, changed.keys()
    with zipfile.ZipFile(baseline_path) as old, zipfile.ZipFile(path) as new:
        old_classes, new_classes = set(dex_classes(old.read("classes.dex"))), set(dex_classes(new.read("classes.dex")))
        added = new_classes - old_classes
        assert added == {"Lorg/sims2/port/GamePreferences$Edition;"}, added
        assert not old_classes - new_classes
        assert not any("StoriesActivity" in name or "StoriesNativeActivity" in name or "StoriesEntryActivity" in name for name in new_classes)
        old_build, new_build = (json.loads(archive.read("assets/launcher/build.json")) for archive in (old, new))
        assert {k: v for k, v in old_build.items() if k != "built"} == {k: v for k, v in new_build.items() if k != "built"}
    (output / "default-entries.json").write_text(json.dumps(after, indent=2) + "\n", encoding="utf-8")
    (output / "default-diff.json").write_text(json.dumps(changed, indent=2) + "\n", encoding="utf-8")
    return dict(entries=len(after), unchanged=len(after) - len(changed), changed=list(changed),
                classes_before=len(old_classes), classes_after=len(new_classes), added_classes=sorted(added))


def validate_chunks(packed, unpacked, total, chunk, sizes, abi=None):
    # Exact unpack.c geometry and uint32 fields, before touching any decoded output.
    count = len(sizes)
    assert 1 <= count <= 256 and 0 < chunk <= 0xffffffff
    assert (count - 1) * chunk < total <= count * chunk
    assert all(0 < size <= 0xffffffff for size in sizes)
    assert sum(sizes) == packed.stat().st_size
    xz = build.xz_tool()
    with packed.open("rb") as source, unpacked.open("wb") as target:
        for index, size in enumerate(sizes):
            stream = packed.with_name("chunk-" + str(index) + ".xz")
            decoded = packed.with_name("chunk-" + str(index) + ".out")
            stream.write_bytes(source.read(size))
            assert stream.stat().st_size == size
            # --list exposes stream padding/concatenation that --decompress alone accepts.
            audit = subprocess.run([xz, "--robot", "--list", "--verbose", "--verbose", str(stream)], capture_output=True, text=True, check=True).stdout
            rows = [line.split("\t") for line in audit.splitlines() if line.startswith("stream\t")]
            assert len(rows) == 1, "Indexed slice must contain exactly one XZ stream"
            row = rows[0]
            expected = min(chunk, total - index * chunk)
            assert int(row[5]) == size and int(row[6]) == expected and int(row[9]) == 0, audit
            assert row[8] in ("None", "CRC32", "CRC64"), "Checksum unsupported by packed decoder"
            allowed = {"--lzma2", "--arm64" if abi == "arm64" else "--armthumb"} if abi else {"--lzma2"}
            for block in (line.split("\t") for line in audit.splitlines() if line.startswith("block\t")):
                assert {option.split("=")[0] for option in block[-1].split()} <= allowed, audit
            with decoded.open("wb") as output:
                subprocess.run([xz, "--decompress", "--stdout", "--single-stream", str(stream)], stdout=output, check=True)
            assert decoded.stat().st_size == expected
            with decoded.open("rb") as output:
                for block in iter(lambda: output.read(1 << 20), b""): target.write(block)
            stream.unlink(); decoded.unlink()
        assert not source.read(1)


def verify_restore_helper(archive, abi):
    folder = "armeabi-v7a" if abi == "arm32" else "arm64-v8a"
    name = "lib/" + folder + "/libstoriesrestore.so"
    data = archive.read(name)  # Mandatory for both process ABIs, even a single-ABI Stories dev build.
    assert len(data) >= 20 and data[:6] == (b"\x7fELF\x01\x01" if abi == "arm32" else b"\x7fELF\x02\x01")
    assert int.from_bytes(data[16:18], "little") == 3
    assert int.from_bytes(data[18:20], "little") == (40 if abi == "arm32" else 183)
    with tempfile.TemporaryDirectory(prefix="stories-restore-verify-") as temporary:
        path = Path(temporary) / "libstoriesrestore.so"; path.write_bytes(data)
        # Reuse the stripped-export validator; bridge intentionally declares no engine contract.
        audit = stories.inspect_engine(path, "petstories", abi, build.NDK)
        assert audit["export"] == "ANativeActivity_onCreate" and not audit["bootstrap"]
    return dict(asset=name, bytes=len(data), sha256=sha(data), machine=40 if abi == "arm32" else 183)


def check(path, output):
    inventory = entries(path)
    (output / (path.stem + "-entries.json")).write_text(json.dumps(inventory, indent=2) + "\n", encoding="utf-8")
    tree = build.run(build.TOOLS / "aapt2.exe", "dump", "xmltree", path, "--file", "AndroidManifest.xml").stdout
    tree = tree.replace("http://schemas.android.com/apk/res/android:", "android:")
    (output / (path.stem + "-manifest.txt")).write_text(tree, encoding="utf-8")
    assert re.search(r"android:debuggable\([^)]*\)=(?:false|\(type 0x12\)0x0)\s*$", tree, re.M)
    badging = build.run(build.TOOLS / "aapt2.exe", "dump", "badging", path).stdout
    assert "package: name='org.sims2.port'" in badging
    assert "'arm64-v8a'" in badging and "'armeabi-v7a'" in badging
    declared = activity_details(tree)
    native, receipts, restore_helpers = [], [], []
    with zipfile.ZipFile(path) as archive:
        spec = json.loads(archive.read("assets/launcher/port.json"))
        games = {d["id"]: d for d in spec["distributions"]}
        assert {"legacy", "castaway"}.issubset(games)
        enabled = set(games) - {"legacy", "castaway"}
        assert enabled.issubset(stories.EDITIONS)
        internal = properties(archive.read("assets/stories/build.properties"))["devSingleAbi"] == "1" if enabled else False
        supers = inheritance(archive.read("classes.dex"))
        for edition in enabled:
            entry = games[edition]["activity"]
            owner = games[edition]["nativeActivity"]
            assert owner == entry.replace("Activity", "NativeActivity")
            assert declared[entry]["exported"] == "true" and declared[owner]["exported"] == "false"
            assert declared[entry]["hardwareAccelerated"] == declared[owner]["hardwareAccelerated"] == "false", "Preparation must not load a GPU driver before ARMv7 holds"
            assert declared[entry]["launchMode"] == declared[owner]["launchMode"] == "2"
            assert declared[entry]["process"] == declared[owner]["process"] == ":" + edition
            libraries = [item.get("value") for item in declared[owner].get("meta-data", []) if item.get("name") == "android.app.lib_name"]
            assert libraries == [stories.EDITIONS[edition][1][3:-3]], (owner, libraries)
            assert declared[entry]["taskAffinity"] == "org.sims2.port." + edition + ".prepare"
            assert declared[owner]["taskAffinity"] == "org.sims2.port." + edition
            assert supers["L" + entry.replace(".", "/") + ";"] == "Lorg/sims2/port/StoriesEntryActivity;"
            assert supers["L" + owner.replace(".", "/") + ";"] == "Lorg/sims2/port/StoriesActivity;"
            assert games[edition]["renderers"] == ["gles", "vulkan", "vulkan-turnip", "vulkan-panvk"]
            assert set(games[edition]["gameFilesHint"]) == set(spec["app"]["languages"])
            assert all("TSData" in hint for hint in games[edition]["gameFilesHint"].values())
            shared_host = {"adaptive_ui", "screen_resolution", "frame_rate_limit", "render_aa", "render_msaa", "render_upscaler",
                           "ui_fsr", "fps_counter", "adpf", "adreno6_sysmem", "mesa_gralloc_linear", "audio_cubic"}
            for option in spec["options"]:
                if option["key"] in shared_host:
                    assert edition in option.get("only", []), option
                elif option["key"] != edition + "_language":
                    assert edition not in option.get("only", [edition]), option
        if enabled:
            assert supers["Lorg/sims2/port/StoriesEntryActivity;"] == "Landroid/app/Activity;"
            assert supers["Lorg/sims2/port/StoriesActivity;"] == "Landroid/app/NativeActivity;"
            fps = next(option for option in spec["options"] if option["key"] == "fps_counter")
            assert set(fps["only"]) == {"legacy", "castaway"} | enabled
        for abi, folder, prefix in (("arm64", "arm64-v8a", "assets/native/"), ("arm32", "armeabi-v7a", "assets/native/armeabi-v7a/")):
            if enabled: restore_helpers.append(verify_restore_helper(archive, abi))
            for name in ("libs2xz.so", "libs2texconv.so"):
                assert f"lib/{folder}/{name}" in inventory
            assert any(name.startswith(f"lib/{folder}/") and "probe" in name for name in inventory)
            rows = [line.split() for line in archive.read(prefix + "index.txt").decode("ascii").splitlines()]
            assert len({row[0] for row in rows}) == len(rows)
            assert "libsims2.so" in {row[0] for row in rows}
            expected = {"libsims2.so"}
            for edition in enabled:
                asset = f"assets/stories/{edition}/{abi}.properties"
                if asset not in inventory:
                    assert internal, f"Missing {edition}/{abi} without dev exception"
                    continue
                receipt = properties(archive.read(asset)); receipts.append(receipt)
                assert receipt["format"] == "2" and receipt["edition"] == edition and receipt["abi"] == abi
                assert receipt["library"] == stories.EDITIONS[edition][1]
                expected.add(receipt["library"])
            graph = None
            if native_graph.has_manifest(archive, prefix):
                with tempfile.TemporaryDirectory(prefix="stories-graph-verify-") as temporary:
                    graph = native_graph.check_archive(archive, abi, prefix, temporary, validate_chunks)
                assert {"legacy", "castaway"} | enabled == set(graph["roots"])
                assert graph["roots"]["legacy"] == "libsims2.so"
                assert set(graph["roots"].values()) >= expected
                for receipt in receipts:
                    if receipt["abi"] == abi: assert receipt["nativeGraph"] == graph["generation"]
            else:
                assert {row[0] for row in rows} == expected
            for filename, size, digest, chunk, sizes in rows:
                if graph is not None and filename not in expected: continue
                asset = prefix + filename + ".xz"
                assert sum(map(int, sizes.split(","))) == inventory[asset]["size"]
                with tempfile.TemporaryDirectory(prefix="stories-verify-") as temporary:
                    packed, unpacked = Path(temporary) / "engine.xz", Path(temporary) / filename
                    with archive.open(asset) as source, packed.open("wb") as target:
                        for block in iter(lambda: source.read(1 << 20), b""): target.write(block)
                    validate_chunks(packed, unpacked, int(size), int(chunk), list(map(int, sizes.split(","))), abi)
                    assert unpacked.stat().st_size == int(size)
                    hasher = hashlib.sha256()
                    with unpacked.open("rb") as source:
                        for block in iter(lambda: source.read(1 << 20), b""): hasher.update(block)
                    assert hasher.hexdigest() == digest
                    if filename != "libsims2.so":
                        edition = next(key for key in enabled if stories.EDITIONS[key][1] == filename)
                        receipt = next(row for row in receipts if row["edition"] == edition and row["abi"] == abi)
                        assert receipt["sha256"] == digest and receipt["bytes"] == size
                        audit = stories.inspect_engine(unpacked, edition, abi, build.NDK)
                        assert receipt["provenance"] == stories.validate_contract(audit, digest, edition, abi, internal)
                        assert (receipt["bootstrap"] == "1") == audit["bootstrap"]
                        assert (receipt["arm32Ready"] == "1") == audit["arm32Ready"]
                        if not internal: assert audit["bootstrap"] and audit["arm32Ready"]
                    else:
                        with unpacked.open("rb") as source: header = source.read(20)
                        assert header[:6] == (b"\x7fELF\x01\x01" if abi == "arm32" else b"\x7fELF\x02\x01")
                        assert int.from_bytes(header[18:20], "little") == (40 if abi == "arm32" else 183)
                native.append(dict(asset=asset, unpacked=int(size), sha256=digest, packed=inventory[asset]["size"],
                                   packed_sha256=inventory[asset]["sha256"], streams=list(map(int, sizes.split(",")))))
        with zipfile.ZipFile(io.BytesIO(archive.read("assets/runtime.zip"))) as runtime:
            assert runtime.testzip() is None
            for folder in ("Config", "CSConfig"):
                for filename in ("globalProps.xml", "Graphics Rules.sgr"):
                    assert runtime.getinfo(f"castaway/TSData/Res/{folder}/{filename}").file_size > 0
            runtime_stories = {name: dict(size=runtime.getinfo(name).file_size, sha256=sha(runtime.read(name)))
                               for name in runtime.namelist() if name.startswith(("petstories/", "lifestories/"))}
            expected = {f"{edition}/TSBin/{stories.EDITIONS[edition][3]}" for edition in enabled}
            if "lifestories" in enabled: expected.add("lifestories/TSBin/ijl15.dll")
            # runtime_files emits a guarded pair only for a recognized stock shader.
            # Verify its exact transformation and all other stored resources.
            for edition in enabled:
                folder = f"{edition}/TSData/Res/Materials/"
                material, guard = folder + "Materials.package", folder + ".Materials.package.source"
                if material in runtime_stories or guard in runtime_stories:
                    import dbpf
                    from dbpf_gate import check_package
                    from build_shadow_fix import SHADOW_KEY, shadow_material
                    assert material in runtime_stories and guard in runtime_stories, edition
                    stock = dbpf.Package.from_bytes(runtime.read(guard), guard)
                    fixed = shadow_material(stock.read_all()[SHADOW_KEY])
                    check_package(runtime.read(material), material, original=stock,
                                  expected_changes={SHADOW_KEY: fixed}, exact_unchanged=True)
                    expected.update((material, guard))
            assert set(runtime_stories) == expected, set(runtime_stories) ^ expected
            for edition in enabled:
                config = json.loads((build.ROOT / "config" / stories.EDITIONS[edition][2]).read_text(encoding="utf-8"))
                assert runtime_stories[f"{edition}/TSBin/{stories.EDITIONS[edition][3]}"]["sha256"] == config["sha256"]
            if "lifestories" in enabled:
                assert runtime_stories["lifestories/TSBin/ijl15.dll"]["sha256"] == "41d37bfb0a39017497e0aa373dc01f71ac9c5046c75f7cd269bee52112a5f3a1"
    return dict(editions=sorted(games), internal_development=internal, native=native, receipts=receipts,
                stories_runtime=runtime_stories, restore_helpers=restore_helpers, entries=len(inventory), bytes=path.stat().st_size, sha256=sha(path.read_bytes()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apk", nargs="?", type=Path, default=build.ROOT / "build/android-game/sims2.apk")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--default-apk", type=Path)
    parser.add_argument("--baseline", type=Path, default=build.ROOT / "build/gen102/int1/baseline.apk")
    args = parser.parse_args()
    path = args.apk.resolve(); output = (args.out or path.parent).resolve(); output.mkdir(parents=True, exist_ok=True)
    proof = check(path, output)
    certificate = signatures(path, output)
    key = build.run(build.JAVA_HOME / "bin/keytool.exe", "-J-Duser.language=en", "-J-Duser.country=US", "-list", "-v",
                    "-keystore", build.ROOT / "build/android/debug.keystore", "-storepass", "android").stdout
    expected = re.findall(r"SHA256:\s*([0-9a-fA-F:]+)", key)
    assert len(expected) == 1 and certificate == expected[0].replace(":", "").lower()
    proof["signer_certificate"] = certificate
    if args.default_apk:
        proof["default"] = default_proof(args.default_apk.resolve(), args.baseline.resolve(), output)
        assert signatures(args.default_apk.resolve(), output) == signatures(args.baseline.resolve(), output) == certificate
        proof["default"].update(bytes=args.default_apk.stat().st_size, sha256=sha(args.default_apk.read_bytes()))
    proof.update(all_signatures_verified=True, alignment_verified=True, all_engine_hashes_verified=True,
                 stripped_exports_and_contracts_verified=True, class_and_manifest_routes_verified=True)
    (output / "apk-proof.json").write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(proof, indent=2))


if __name__ == "__main__":
    main()
