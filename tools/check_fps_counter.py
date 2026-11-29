"""Check the launcher's FPS formatting and graph scale on the JVM."""

import os
import subprocess
import tempfile
from pathlib import Path

from check_touch import JDK, ROOT


CHECK = r"""
package port.launcher;

public class FpsCounterCheck {
    public static void main(String[] args) {
        assert FpsCounter.POINTS == 304;
        assert FpsCounter.UPDATE_US == 500_000;
        assert FpsCounter.frameRate(30, 500_000).equals("60.0");
        assert FpsCounter.frameRate(100, 1_500_000).equals("66.6");
        assert FpsCounter.frameRate(1, 0).equals("0.0");
        assert FpsCounter.milliseconds(FpsCounter.tenths(16_666)).equals("16.6");
        assert FpsCounter.fpsHeight(0, 60) == 0f;
        assert FpsCounter.fpsHeight(1_000, 60) == 1f;
        assert FpsCounter.fpsHeight(50_000, 60) == 1f / 3;
        assert FpsCounter.fpsHeight(50_000, 120) == 1f / 6;
        assert FpsCounter.fpsHeight(20_000, 60) > FpsCounter.fpsHeight(50_000, 60);
        assert FpsCounter.color(16_666) == 0xff00ff00;
        assert FpsCounter.color(66_667) == 0xffff0000;
        assert FpsCounter.hudScale(2.625f) == 2.0f;
        assert FpsCounter.statName("77 (a (b) c) R").equals("a (b) c");
        assert FpsCounter.meminfo("MemTotal: 11821596 kB").get("MemTotal") == 11821596L * 1024;
    }
}
"""


def main():
    with tempfile.TemporaryDirectory(prefix="sims2-fps-") as directory:
        folder = Path(directory)
        check = folder / "FpsCounterCheck.java"
        check.write_text(CHECK, encoding="utf-8")
        source = Path(os.environ.get("PORT_LAUNCHER", ROOT / "android/launcher")) / "android/src/port/launcher/FpsCounter.java"
        subprocess.run([JDK / "bin/javac.exe", "--release", "8", "-encoding", "UTF-8", "-d", folder,
                        source, check], check=True)
        subprocess.run([JDK / "bin/java.exe", "-ea", "-cp", folder, "port.launcher.FpsCounterCheck"], check=True)
    print("PASS launcher FPS formatting, 60/120 Hz graph scale, and diagnostic parsing")


if __name__ == "__main__":
    main()
