"""Offline damaged-archive dialog contract, Java compilation and failure checks."""
import json
from pathlib import Path
import tempfile

from check_launcher_mount import ROOT, load, run


def main():
    build = load("archive_build", ROOT / "tools/build_game_apk.py")
    launcher = ROOT / "android/launcher"
    source = launcher / "android/src/port/launcher"
    activity = (source / "LauncherActivity.java").read_text(encoding="utf-8")
    assert "if (!check.cancelled()) archiveError(Failure.of(e));" in activity
    assert "job instanceof Install.UnpackJob || job instanceof MountJob" in activity
    assert "archiveError(job.failure);" in activity
    dialog = activity.split("private void archiveError(", 1)[1].split("private void setBusy", 1)[0]
    assert "Texts.ARCHIVE_DAMAGED), 16" in dialog
    assert "failure.archiveReason(this)), 12" in dialog
    assert "ui.show(ui.dialog()" in dialog
    output = ROOT / "build/gen98/w2"
    output.mkdir(parents=True, exist_ok=True)
    renderer = load("archive_renderer", launcher / "tools/launcher.py")
    config = json.loads((ROOT / "android/port.json").read_text(encoding="utf-8"))
    package = renderer.java_package(config, (ROOT / "android/app/AndroidManifest.xml").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="archive-check-", dir=output) as directory:
        work = Path(directory)
        sources = renderer.render_sources(package, work / "src")
        fixture = work / "ArchiveFailureCheck.java"
        fixture.write_text(JAVA.replace("port.launcher", package), encoding="utf-8")
        classes = work / "classes"
        classes.mkdir()
        run(build.JAVA_HOME / "bin/javac.exe", "--release", "8", "-encoding", "UTF-8",
            "-cp", build.ANDROID_JAR, "-d", classes, *sources, fixture)
        print(f"PASS all {len(sources)} launcher Java sources compile")
        run(build.JAVA_HOME / "bin/java.exe", "-ea", "-cp", str(classes) + ";" + str(build.ANDROID_JAR),
            package + ".ArchiveFailureCheck", work / "input.zip")
    print("PASS archive failure dialog contract")


JAVA = r'''
package port.launcher;
import java.io.*;
import java.nio.channels.FileChannel;
import java.nio.file.Files;
import java.util.Locale;
import java.util.zip.ZipException;

public final class ArchiveFailureCheck {
    public static void main(String[] args) throws Exception {
        File input = new File(args[0]);
        Files.write(input.toPath(), new byte[] {'a', 'b', 'c'});
        Failure mismatch = null;
        try (FileChannel channel = new FileInputStream(input).getChannel()) {
            assert ArchiveMd5.matches(channel, "900150983cd24fb0d6963f7d28e17f72", (a, b) -> {});
            try { ArchiveMd5.matches(channel, "00000000000000000000000000000000", (a, b) -> {}); }
            catch (Failure expected) { mismatch = expected; }
        }
        assert mismatch != null && mismatch.code == Failure.MD5_MISMATCH;
        assert mismatch.detail.equals("00000000000000000000000000000000:900150983cd24fb0d6963f7d28e17f72");
        try (FileChannel channel = new FileInputStream(input).getChannel()) {
            try { new Zip(channel); throw new AssertionError("truncated ZIP accepted"); }
            catch (EOFException expected) { assert Failure.of(expected).damagedArchive(); }
        }
        Files.write(input.toPath(), new byte[64]);
        try (FileChannel channel = new FileInputStream(input).getChannel()) {
            try { new Zip(channel); throw new AssertionError("invalid ZIP accepted"); }
            catch (Failure expected) { assert expected.code == Failure.NOT_ZIP && expected.damagedArchive(); }
        }
        assert Failure.of(new ZipException("bad deflate stream")).damagedArchive();
        assert !Failure.of(new IOException("No space left")).damagedArchive();
        assert !new Failure(Failure.CANCELLED, null).damagedArchive();
        for (String language : new String[] {"en", "ru"}) {
            Locale.setDefault(Locale.forLanguageTag(language)); Texts.reset();
            String wanted = language.equals("ru")
                ? "Похоже, файл скачался не полностью, поэтому игру невозможно установить. Удалите файл и попробуйте скачать его заново."
                : "It looks like the file was not downloaded completely, so the game cannot be installed. Delete the file and download it again.";
            assert Texts.t(null, Texts.ARCHIVE_DAMAGED).equals(wanted);
            assert mismatch.archiveReason(null).contains("900150983cd24fb0d6963f7d28e17f72");
            assert new Failure(Failure.CRC_MISMATCH, "data.bin").archiveReason(null).contains("CRC");
            assert new Failure(Failure.CRC_MISMATCH, "data.bin").archiveReason(null).contains("data.bin");
            assert !new Failure(Failure.ARCHIVE_EOF, null).archiveReason(null).isEmpty();
        }
        for (String language : Texts.LANGUAGES) {
            Locale.setDefault(Locale.forLanguageTag(language)); Texts.reset();
            assert !Texts.t(null, Texts.ARCHIVE_ENTRY_REASON).isEmpty();
        }
        System.out.println("PASS MD5 expected/actual, truncated and malformed ZIP, ZipException, RU/EN strings and locale fallback");
    }
}
'''


if __name__ == "__main__":
    main()

