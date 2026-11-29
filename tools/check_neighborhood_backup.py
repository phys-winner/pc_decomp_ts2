"""Run the unchanged backup regression and the clean-exit guard regression on the JVM."""
from pathlib import Path
import subprocess
import tempfile

from check_touch import JDK, ROOT


def main():
    launcher = ROOT / "android/launcher/android"
    sources = [launcher / "src/port/launcher/NeighborhoodBackup.java"]
    checks = ("CheckNeighborhoodBackup", "CheckNeighborhoodSession", "CheckNeighborhoodResume")
    sources += [launcher / f"test/port/launcher/{name}.java" for name in checks]
    with tempfile.TemporaryDirectory(prefix="sims2-neighborhood-backup-") as directory:
        out = Path(directory)
        subprocess.run([str(JDK / "bin/javac.exe"), "--release", "8", "-encoding", "UTF-8",
                        "-d", str(out), *map(str, sources)], check=True)
        for name in checks:
            subprocess.run([str(JDK / "bin/java.exe"), "-ea", "-cp", str(out),
                            f"port.launcher.{name}"], check=True)
        subprocess.run([str(JDK / "bin/java.exe"), "-ea", "-cp", str(out),
                        "port.launcher.CheckNeighborhoodBackup", "--castaway", "profile"], check=True)
        print("PASS shared backup/restore regression for Castaway profile paths")


if __name__ == "__main__":
    main()
