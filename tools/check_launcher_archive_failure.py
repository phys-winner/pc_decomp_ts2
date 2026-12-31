"""Offline damaged-archive dialog contract, Java compilation and failure checks."""
import json
from pathlib import Path
import tempfile

from check_launcher_mount import ROOT, load, run


def recovery_contracts(source):
    """TD064/FTD067, TD163, FTD218, SUM4-4-F3..F6, PAR-LOWRAM source contracts (launch1, 2026-12-30)."""
    activity = (source / "LauncherActivity.java").read_text(encoding="utf-8")
    # TD064: a Play press during the first texture scan survives recreation (the rotation route).
    assert 'state.putString("texturePlay", texturePlay.id)' in activity
    assert "queuedTexturePlay = state.getString(\"texturePlay\")" in activity
    assert "playRequestedPending |= queuedPlayRequest" in activity
    assert "resumeTexturePlay()" in activity and "texturePlayCheckingNote = true" in activity
    # FTD218: a native end after the first frame on Vulkan synthesizes the renderer offer.
    failure = (source / "Failure.java").read_text(encoding="utf-8")
    assert "RendererFailure crashOffer = presented ? crashOffer(spec, launch, pid, started) : null;" in failure
    assert "!mode.vulkanKind()" in failure
    assert "nativeCrash(context, presented, signal, details, key, crashOffer)" in failure
    assert "exit.normal()" in failure  # user quit stays offer-free
    # TD163: the probe names its own designed SIGKILL exit in the log.
    probe = (source / "Probe.java").read_text(encoding="utf-8")
    assert "the designed cleanup, not a crash" in probe
    assert "killProcess(android.os.Process.myPid())" in probe
    # SUM4-4-F3: every edition restores its own profile; QA profiles included.
    assert "SaveImport.profile(root, selected.id, requested), selected.id" in activity
    assert "boolean restoreNeighborhoods = saveImport;" in activity
    # SUM4-4-F4: the storage card names the last backup attempt.
    assert "lastBackupNote()" in activity and "Texts.BACKUP_LOW_SPACE" in activity
    texts = (source / "Texts.java").read_text(encoding="utf-8")
    assert "BACKUP_NOTE_TEXTS" in texts
    rows = texts.split("BACKUP_NOTE_TEXTS = {", 1)[1].split("};", 1)[0]
    for row in rows.split("        {\n")[1:]:
        assert len([l for l in row.split("\n") if l.strip().startswith('"')]) == 21, "backup note needs 21 languages"

    # SUM4-4-F5/F6: Stories session ownership and the progress overlay reset.
    app = ROOT / "android/app/src/org/sims2/port"
    engine = (app / "StoriesEngine.java").read_text(encoding="utf-8")
    assert "String sessionPrevious = backup.beginSession();" in engine
    assert "backupPercent.accept(-1)" in engine
    assert "NeighborhoodBackup backup,NeighborhoodBackup.Guard guard,String sessionPrevious" in engine
    entry = (app / "StoriesEntryActivity.java").read_text(encoding="utf-8")
    assert "result.abandon()" in entry and "abandoned.abandonOnWorker()" in entry and "if (discard) request.result = null" in entry
    assert "GamePreferences.loadingText(getString(R.string.loading), editionId())" in entry
    stories = (app / "StoriesActivity.java").read_text(encoding="utf-8")
    assert "prepared.abandon()" in stories
    assert "prepared.close(code==0)" in stories  # a real engine exit keeps its guard
    backup_java = (source / "NeighborhoodBackup.java").read_text(encoding="utf-8")
    assert "deleteTree(staging);" in backup_java and "deleteTree(rotating);" in backup_java
    recover = backup_java.split("public void recoverRestore()", 1)[1].split("public void restore(", 1)[0]
    assert "deleteTree(part)" not in recover, "recoverRestore must keep the backup resume scratch (F2)"

    # PAR-LOWRAM: the one-shot minimal-graphics offer/ack is shared by all four editions.
    prefs = (app / "GamePreferences.java").read_text(encoding="utf-8")
    assert "LEGACY.equals(distribution)||\"castaway\".equals(distribution)||\"petstories\".equals(distribution)||\"lifestories\".equals(distribution)" in prefs
    choices = (ROOT / "android/app/src/org/sims2/port/launcher/NativeChoices.java").read_text(encoding="utf-8")
    assert "receipt.minimal_graphics_offer" in choices
    assert "GamePreferences.MINIMAL_GRAPHICS_ONCE" in (app / "StoriesActivity.java").read_text(encoding="utf-8")
    print("PASS TD064/TD163/FTD218/F3-F6/PAR-LOWRAM source contracts")

def localization_contracts(res):
    """FTD238: the Extender/cheat/damaged-package/activity strings exist in every supported locale."""
    keys = ["extender_import_zip", "extender_picker_unavailable", "extender_import_done",
            "extender_import_failed", "extender_ini_error", "extender_ini_save",
            "cheat_registry_error", "cheat_title", "cheat_console", "cheat_console_title",
            "cheat_console_hint", "cheat_execute", "cheat_all_groups", "cheat_command_sent",
            "cheat_command_rejected", "damaged_packages_text", "damaged_packages_title",
            "castaway_engine_missing", "stories_engine_exit_code", "cheat_groups", "cheat_command_cancelled", "cheat_developer", "cheat_original_help", "cheat_developer_help"]
    folders = sorted(p for p in res.iterdir() if p.name.startswith("values") and (p / "strings.xml").is_file())
    assert len(folders) == 21, folders
    for folder in folders:
        data = (folder / "strings.xml").read_text(encoding="utf-8")
        for key in keys:
            assert 'name="%s"' % key in data, (folder.name, key)
        import xml.etree.ElementTree as ET, re
        values = {row.get("name"): row.text for row in ET.fromstring(data)}
        assert len(values["cheat_groups"].split("|")) == 8
        for key in keys:
            assert values[key] and values[key].strip(), (folder.name, key)
            if folder.name != "values-ru":
                assert not re.search("[А-Яа-яЁё]", values[key]), (folder.name, key)
            if folder.name != "values":
                assert values[key] != "Game cheats", (folder.name,key)
    app = ROOT / "android/app/src/org/sims2/port"
    leftovers = {
        "ExtenderSettings.java": ["\u0418\u043c\u043f\u043e\u0440\u0442\u0438\u0440\u043e\u0432\u0430\u0442\u044c LC ZIP", "File picker unavailable", "TS2 Extender ZIP imported", "Could not import the LC ZIP", "Could not open or save TS2Extender.ini"],
        "CheatDialog.java": ["The game could not open the command registry.", "Game cheats", "Game console", "Enter a game command", "Command sent to the game", "The game could not accept the command"],
        "StoriesActivity.java": ["Stories engine exited with code"],
        "GameActivity.java": ["This build does not include the Castaway Stories engine", "Game cheats", "Command sent to the game", "Enter a game command"],
        "StoriesControls.java": ["Game cheats"],
    }
    for name, needles in leftovers.items():
        data = (app / name).read_text(encoding="utf-8")
        for needle in needles:
            assert needle not in data, (name, needle)
    print("PASS FTD238: %d locales carry the shared strings; the hardcoded EN/RU literals are gone" % len(folders))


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
    recovery_contracts(source)
    localization_contracts(ROOT / "android/app/res")
    output = Path(tempfile.gettempdir())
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

