"""Host-only mount transaction regression and Android launcher compilation check."""
import importlib.util
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(*args):
    result = subprocess.run([str(a) for a in args], cwd=ROOT, capture_output=True, text=True)
    if result.stdout:
        print(result.stdout.rstrip())
    if result.returncode:
        if result.stderr:
            print(result.stderr.rstrip(), file=sys.stderr)
        raise RuntimeError(f"{Path(str(args[0])).name} exited {result.returncode}")
    return result


def main():
    # Reuse the packaging script's SDK/JDK resolution and private launcher renderer.
    os.environ["PORT_LAUNCHER"] = str(ROOT / "android/launcher")
    build = load("mount_apk_build", ROOT / "tools/build_game_apk.py")
    launcher = build.launcher_root().resolve()
    assert launcher == (ROOT / "android/launcher").resolve(), "private launcher required"
    source = launcher / "android/src/port/launcher"
    activity = (source / "LauncherActivity.java").read_text(encoding="utf-8")
    run_job = activity[activity.index("private void runJob(Work.Job job)"):]
    condition = re.search(r"boolean touchesGame\s*=([^;]+);", run_job)
    assert condition and re.search(r"job\s+instanceof\s+MountJob\b", condition[1]), "MountJob missing in touchesGame"
    print("PASS runJob touchesGame includes MountJob")
    diagnostics = (source / "Diagnostics.java").read_text(encoding="utf-8")
    assert '"lastErrorTime"' in activity and "Diagnostics.earlierError(lastError, lastErrorTime, failed)" in activity, \
        "historical error timestamp missing"
    assert '"Last error' not in diagnostics + activity and "at < failureStarted" in diagnostics, \
        "an old launcher error must not stand next to a newer failure"
    print("PASS historical error timestamp is persisted and included in diagnostics")
    output = ROOT / "build/relay-gen16/A-mount"
    output.mkdir(parents=True, exist_ok=True)
    javac = build.JAVA_HOME / "bin/javac.exe"
    java = build.JAVA_HOME / "bin/java.exe"
    with tempfile.TemporaryDirectory(prefix="check-", dir=output) as directory:
        work = Path(directory)
        host_classes = work / "host-classes"
        host_classes.mkdir()
        run(javac, "--release", "8", "-encoding", "UTF-8", "-d", host_classes,
            source / "MountTransaction.java", ROOT / "tools/fixtures/LauncherMountCheck.java")
        run(java, "-ea", "-cp", host_classes, "port.launcher.LauncherMountCheck", work / "cases")
        renderer = load("mount_launcher_renderer", launcher / "tools/launcher.py")
        package = renderer.java_package({}, (ROOT / "android/app/AndroidManifest.xml").read_text(encoding="utf-8"))
        # Match the package selection in prepare(), including app.javaPackage overrides.
        import json
        config = json.loads((ROOT / "android/port.json").read_text(encoding="utf-8"))
        package = renderer.java_package(config, (ROOT / "android/app/AndroidManifest.xml").read_text(encoding="utf-8"))
        sources = renderer.render_sources(package, work / "src")
        classes = work / "launcher-classes"
        classes.mkdir()
        run(javac, "--release", "8", "-encoding", "UTF-8", "-cp", build.ANDROID_JAR,
            "-d", classes, *sources)
        print(f"PASS all {len(sources)} private launcher Java sources compile against android.jar")
    print("PASS check_launcher_mount")


if __name__ == "__main__":
    try:
        main()
    except (Exception, SystemExit) as failure:
        print(f"FAIL check_launcher_mount: {failure}", file=sys.stderr)
        sys.exit(1)
