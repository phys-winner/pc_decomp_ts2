"""Opt-in Stories inputs, stripped ELF capability receipts and isolated packaging workspaces."""
from contextlib import contextmanager
import hashlib
import io
import json
import mmap
import os
from pathlib import Path
import re
import struct
import subprocess
import time
import tempfile
import zipfile
import zlib

BOOTSTRAP = b"S2_STORIES_BOOTSTRAP_V1"
HOLDS = b"S2_STORIES_ARM32_HOLDS_V1"
# Source-pinned int1 development snapshots are identifiable but deliberately not launch-ready.
DEV_SNAPSHOTS = {'petstories': '9cdfd0e7cd6eef92477fc949f4b214fb174a689af5f227f253e79a0cd191f05c', 'lifestories': '4299a3ce9292cd3cae197a17f69786a2d5355b47542c4a0055a7833c672750bd'}
EDITIONS = {
    "petstories": ("PetStoriesActivity", "libsimsps.so", "PetStories.json", "SimsPS.exe"),
    "lifestories": ("LifeStoriesActivity", "libsimsls.so", "LifeStories.json", "SimsLS.exe"),
}


def arguments(parser):
    for edition in EDITIONS:
        for abi in ("arm64", "arm32"):
            parser.add_argument(f"--{edition}-engine-{abi}", type=Path,
                                help=f"Opt in with an existing {edition} {abi} NativeActivity engine")
    parser.add_argument("--dev-single-abi-stories", action="store_true",
                        help="Internal only: allow absent Stories ABIs and pinned unsupported snapshots (launch stays refused)")
    parser.add_argument("--output", type=Path, help="Copy signed APK to this path under build/")


def select(args, abis, root, parser):
    selected = {}
    for edition in EDITIONS:
        engines = {abi: getattr(args, f"{edition}_engine_{abi}") for abi in ("arm64", "arm32")}
        engines = {abi: path.resolve() for abi, path in engines.items() if path is not None}
        if not engines:
            continue
        if args.java_only:
            parser.error("Stories engines cannot be mixed with --java-only")
        if not set(engines).issubset(abis):
            parser.error(f"{edition}: engine supplied for an ABI outside --abi")
        if not args.dev_single_abi_stories and set(engines) != {"arm64", "arm32"}:
            parser.error(f"{edition}: both ARM64 and ARMv7 engines required; internal builds may use --dev-single-abi-stories")
        for abi, path in engines.items():
            if not path.is_file():
                parser.error(f"{edition}: missing {abi} engine: {path}")
            with path.open("rb") as source:
                header = source.read(20)
            klass, machine = (1, 40) if abi == "arm32" else (2, 183)
            if (len(header) != 20 or header[:4] != b"\x7fELF" or header[4:6] != bytes((klass, 1))
                    or int.from_bytes(header[16:18], "little") != 3
                    or int.from_bytes(header[18:20], "little") != machine):
                parser.error(f"{edition}: expected little-endian {abi} ELF shared library: {path}")
        selected[edition] = dict(engines=engines, bootstrap={abi: False for abi in engines}, receipts={}, internal=args.dev_single_abi_stories)
    return selected


def inspect_engine(path, edition, abi, ndk):
    """Called on the stripped copy. Strings outside mapped read-only segments prove nothing."""
    tool = ndk / "toolchains/llvm/prebuilt/windows-x86_64/bin/llvm-readelf.exe"
    symbols = subprocess.run([str(tool), "--dyn-syms", "--wide", str(path)],
                             capture_output=True, text=True, check=True).stdout
    entry = re.search(r"^\s*\d+:\s+([0-9a-fA-F]+)\s+\d+\s+FUNC\s+(GLOBAL|WEAK)\s+(DEFAULT|PROTECTED)\s+(\d+)\s+ANativeActivity_onCreate\s*$", symbols, re.M)
    if not entry or int(entry[1], 16) == 0:
        raise ValueError(f"{edition}/{abi}: stripped engine lacks a defined visible dynamic NativeActivity entry point")
    with path.open("rb") as source, mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ) as data:
        if data[:6] != (b"\x7fELF\x01\x01" if abi == "arm32" else b"\x7fELF\x02\x01"):
            raise ValueError("Stripped engine ABI changed")
        if abi == "arm32":
            offset, width, count = struct.unpack_from("<I", data, 28)[0], *struct.unpack_from("<HH", data, 42)
        else:
            offset, width, count = struct.unpack_from("<Q", data, 32)[0], *struct.unpack_from("<HH", data, 54)
        ranges = []
        if not width or offset + width * count > len(data):
            raise ValueError("Invalid stripped ELF program headers")
        for index in range(count):
            at = offset + index * width
            kind = struct.unpack_from("<I", data, at)[0]
            if abi == "arm32":
                start, size, flags = struct.unpack_from("<I", data, at + 4)[0], struct.unpack_from("<I", data, at + 16)[0], struct.unpack_from("<I", data, at + 24)[0]
            else:
                flags = struct.unpack_from("<I", data, at + 4)[0]
                start, size = struct.unpack_from("<Q", data, at + 8)[0], struct.unpack_from("<Q", data, at + 32)[0]
            if start + size > len(data):
                raise ValueError("Truncated stripped ELF segment")
            if kind == 1 and not flags & 2:
                ranges.append((start, start + size))
        def retained(marker):
            return any(data.find(marker + b"\0", start, end) >= 0 for start, end in ranges)
        for other in EDITIONS:
            if other != edition and retained(BOOTSTRAP + b":" + other.encode("ascii")):
                raise ValueError(f"{edition}/{abi}: packed engine declares the {other} contract")
        bootstrap = retained(BOOTSTRAP + b":" + edition.encode("ascii"))
        holds = bootstrap and retained(HOLDS + b":" + edition.encode("ascii"))
    return dict(bootstrap=bootstrap, arm32Ready=holds if abi == "arm32" else True,
                export="ANativeActivity_onCreate", contract=(BOOTSTRAP + b":" + edition.encode("ascii")).decode())


def validate_contract(audit, digest, edition, abi, internal):
    if audit["bootstrap"]:
        if abi == "arm32" and not audit["arm32Ready"] and not internal:
            raise ValueError(f"{edition}/{abi}: exact ARMv7 holds contract is missing")
        return "edition-contract:" + audit["contract"]
    if internal and abi == "arm64" and DEV_SNAPSHOTS.get(edition) == digest:
        return "unsupported-int1-snapshot:" + edition
    raise ValueError(f"{edition}/{abi}: engine has no verified edition contract or pinned development identity")


def filter_configuration(spec, manifest, selected):
    optional = spec.pop("storiesEditions", {})
    if selected:
        shared_host_options = {"adaptive_ui", "screen_resolution", "frame_rate_limit", "render_aa", "render_msaa",
            "render_upscaler", "ui_fsr", "fps_counter", "minimal_graphics", "neighborhood_backups", "adpf", "adreno6_sysmem", "mesa_gralloc_linear"}
        for option in spec["options"]:
            if "only" not in option:
                option["only"] = [d["id"] for d in spec["distributions"]] + (list(selected) if option["key"] in shared_host_options else [])
        spec["app"]["performanceHudEditions"] = [d["id"] for d in spec["distributions"]] + list(selected)
    for edition in selected:
        record = optional[edition]
        spec["distributions"].append(record["distribution"])
        spec["options"].extend(record["options"])
        spec["folders"].extend(record["folders"])
    disabled = set(EDITIONS) - set(selected)
    for option in spec["options"]:
        if isinstance(option.get("only"), list):
            option["only"] = [edition for edition in option["only"] if edition not in disabled]
    prefixes = spec["app"].get("downloadArchivePrefixes")
    if isinstance(prefixes, dict):
        for edition in disabled:
            prefixes.pop(edition, None)
    for edition in disabled:
        activity = EDITIONS[edition][0]
        for name in (activity, activity.replace("Activity", "NativeActivity")):
            manifest = re.sub(r'    <activity android:name="\.' + name + r'"[\s\S]*?</activity>\n', '', manifest)
    return spec, manifest


def runtime_files(root, selected):
    for edition in selected:
        _, _, catalog, executable = EDITIONS[edition]
        spec = json.loads((root / "config" / catalog).read_text(encoding="utf-8"))
        image = root / spec["file"]
        if hashlib.sha256(image.read_bytes()).hexdigest() != spec["sha256"]:
            raise SystemExit(f"{edition}: executable hash does not match config/{catalog}")
        yield image, f"{edition}/TSBin/{executable}"
        from build_shadow_fix import material_source, write_overlay
        source = material_source(edition)
        shadow_root = root / 'build/shadow-overlays' / edition / hashlib.sha256(source.read_bytes()).hexdigest()
        shadow = write_overlay(source, shadow_root / 'Materials.package')
        for path in shadow or ():
            yield path, f"{edition}/TSData/Res/Materials/{path.name}"
        if edition == "lifestories":
            dll = root / "generated/lifestories/input/ijl15.dll"
            if hashlib.sha256(dll.read_bytes()).hexdigest() != "41d37bfb0a39017497e0aa373dc01f71ac9c5046c75f7cd269bee52112a5f3a1":
                raise SystemExit("lifestories: ijl15.dll hash mismatch")
            yield dll, "lifestories/TSBin/ijl15.dll"


def write_bootstrap_assets(assets, selected):
    if selected:
        folder = assets / "stories"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "build.properties").write_text("devSingleAbi=" + ("1" if any(row.get("internal") for row in selected.values()) else "0") + "\n", encoding="ascii", newline="\n")
    for edition, inputs in selected.items():
        for abi, row in inputs.get("receipts", {}).items():
            folder = assets / "stories" / edition
            folder.mkdir(parents=True, exist_ok=True)
            values = dict(format="2", edition=edition, abi=abi, library=row["library"], sha256=row["sha256"],
                          bytes=str(row["bytes"]), bootstrap="1" if row["bootstrap"] else "0",
                          arm32Ready="1" if row["arm32Ready"] else "0", provenance=row["provenance"])
            if "nativeGraph" in row: values["nativeGraph"] = row["nativeGraph"]
            (folder / f"{abi}.properties").write_text("".join(f"{key}={value}\n" for key, value in values.items()), encoding="ascii", newline="\n")


def reuse_runtime(runtime, previous):
    if previous is None:
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(previous)) as before, zipfile.ZipFile(runtime) as after:
            if before.testzip() is not None:
                return False
            equal = before.namelist() == after.namelist() and all(before.read(name) == after.read(name) for name in after.namelist())
        if equal:
            # A failed cache replay must leave the fresh archive intact.
            name = None
            try:
                with tempfile.NamedTemporaryFile(prefix=runtime.name + ".", suffix=".tmp", dir=runtime.parent, delete=False) as stream:
                    name = Path(stream.name)
                    stream.write(previous); stream.flush(); os.fsync(stream.fileno())
                os.replace(name, runtime)
            finally:
                if name is not None and name.exists(): name.unlink()
        return equal
    except (OSError, EOFError, ValueError, NotImplementedError, RuntimeError, zipfile.BadZipFile, zlib.error):
        return False


@contextmanager
def packaging_lock(root):
    """Serialize shared overlays/compression caches while allowing separate output directories."""
    root = root / "build"
    root.mkdir(exist_ok=True)
    with (root / ".apk-packaging.lock").open("a+b") as stream:
        if stream.tell() == 0:
            stream.write(b"0"); stream.flush()
        deadline = time.monotonic() + 600
        while True:
            try:
                stream.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("APK packaging workspace is still in use")
                time.sleep(1)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def owned_workspace(parent, inputs, parser):
    """The caller's directory is a container; only our marked child is disposable."""
    parent = parent.resolve()
    for source in inputs:
        source = source.resolve()
        if parent == source or parent.is_relative_to(source) or source.is_relative_to(parent):
            parser.error(f"APK output would remove input or overlaps input: {source}")
    child = parent / ".sims2-apk-work"
    marker = child / ".sims2-apk-owned"
    identity = "sims2-apk-workspace-v1\n" + str(child) + "\n"
    if child.is_symlink() or child.resolve() != child:
        parser.error("APK scratch child must not be a link")
    if child.exists():
        if not marker.is_file() or marker.is_symlink() or marker.read_text(encoding="utf-8") != identity:
            parser.error("APK scratch child is unowned; refusing cleanup")
    else:
        child.mkdir(parents=True)
        marker.write_text(identity, encoding="utf-8", newline="\n")
    return child, marker, identity


def packaging_inputs(root):
    """Resolve overlay sources individually too: a file inside a game root may be a symlink."""
    game = Path(os.environ.get("S2_GAME_DATA", r"C:\Games\The Sims 2 Legacy"))
    castaway = Path(os.environ.get("S2_CASTAWAY_DATA", r"C:\Games\The Sims 2\Castaway Stories"))
    inputs = [game, castaway, root / "port.example.json", root / "dependencies.json"]
    from build_shadow_fix import material_source
    inputs.extend(material_source(edition) for edition in EDITIONS)
    inputs.extend(root / path for path in ("android", "tools", "reference", "config", "generated", "research",
                                          "build/overlay", "build/overlay-castaway", "build/native-xz",
                                          "build/arm64-texconv", "build/arm32-texconv"))
    inputs.extend(Path(os.environ.get(key, str(default))) for key, default in (
        ("S2_VULKAN_RUNTIME", root / "build/vulkan-runtime"), ("S2_PANVK_DIR", root.parent / "launcher/drivers/panvk")))
    for relative in ("EP9/TSData/Res/Text/Options.package", "EP9/TSData/Res/UI/ui.package", "EP9/TSData/Res/Text/Neighborhood.package"):
        inputs.append(game / relative)
    for name in ("savedProps.txt", "globalProps.xml", "Graphics Rules.sgr"):
        inputs.extend(game.glob("*/TSData/Res/Config/" + name))
    manifest = root / "port.example.json"
    if manifest.is_file():
        for module in json.loads(manifest.read_text(encoding="utf-8"))["modules"]:
            inputs.append(game / module["source"])
    for folder in ("Config", "CSConfig"):
        for name in ("globalProps.xml", "Graphics Rules.sgr", "savedProps.txt"):
            inputs.append(castaway / "TSData/Res" / folder / name)
    inputs.extend(castaway / path for path in ("TSData/Res/UI/ui.package", "TSData/Res/Text/Options.package"))
    return [path.resolve() for path in inputs]
