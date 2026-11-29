package port.launcher;

import java.io.FileOutputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Properties;

/** Clean-exit guard regression cases; the original backup regression stays unchanged. */
public final class CheckNeighborhoodSession {
    private static String start(NeighborhoodBackup backup, Path state) throws Exception {
        String reason = backup.holdReason(backup.hasLoadFailure(state.toFile()));
        if (reason == null) {
            assert backup.mirror(10_000, new NeighborhoodBackup.Progress(), () -> {})
                    == NeighborhoodBackup.Status.COMPLETE;
        }
        backup.beginSession();
        return reason;
    }

    public static void main(String[] args) throws Exception {
        if (!CheckNeighborhoodSession.class.desiredAssertionStatus()) throw new IllegalStateException("Use java -ea");
        Path root = Files.createTempDirectory("neighborhood-session-jvm-");
        Path state = Files.createDirectory(root.resolve("state"));
        Path profile = Files.createDirectory(root.resolve("userdata"));
        Path live = Files.createDirectories(profile.resolve("Documents/EA Games/The Sims 2 Legacy/Neighborhoods"));
        Path save = Files.write(live.resolve("N001.package"), new byte[]{1});
        Path copy = profile.resolve("Backups/Neighborhoods/N001.package");
        Path marker = profile.resolve("Backups/Neighborhoods.session.properties");
        NeighborhoodBackup backup = new NeighborhoodBackup(profile.toFile());

        assert backup.holdReason(false) == null : "First run must allow a mirror";
        assert start(backup, state) == null;
        assert Files.readAllBytes(copy)[0] == 1 && Files.isRegularFile(marker);
        assert !Files.exists(marker.resolveSibling("Neighborhoods.session.properties.tmp"));

        Files.write(save, new byte[]{2, 3});
        assert "previous session did not end cleanly".equals(start(new NeighborhoodBackup(profile.toFile()), state));
        assert Files.readAllBytes(copy)[0] == 1 : "Unclean start overwrote the good backup";
        backup.finishSession();
        assert backup.holdReason(false) == null : "Clean exit must allow the following mirror";
        assert start(backup, state) == null;
        assert Files.readAllBytes(copy)[0] == 2;
        backup.finishSession();

        Properties failure = new Properties();
        failure.setProperty("profile", profile.toFile().getCanonicalPath());
        Path record = state.resolve("neighborhood-recovery.properties");
        try (FileOutputStream out = new FileOutputStream(record.toFile())) { failure.store(out, null); }
        assert backup.hasLoadFailure(state.toFile());
        Files.write(save, new byte[]{4, 5, 6});
        assert "load failure recorded".equals(start(backup, state));
        assert "load failure recorded".equals(backup.holdReason(true)) : "Report one reason when both guards apply";
        assert Files.readAllBytes(copy)[0] == 2 : "Failure record overwrote the good backup";

        Path other = Files.createDirectory(root.resolve("userdata-qa-other"));
        NeighborhoodBackup otherBackup = new NeighborhoodBackup(other.toFile());
        assert !otherBackup.hasLoadFailure(state.toFile()) : "Recovery records must be profile-specific";
        assert otherBackup.holdReason(false) == null;
        Files.delete(record); // Simulate clearing the matching recovery record on clean exit.
        backup.finishSession();
        assert start(backup, state) == null;
        assert Files.readAllBytes(copy)[0] == 4;

        Files.write(marker, new byte[0]);
        assert "previous session did not end cleanly".equals(backup.holdReason(false));
        System.out.println("PASS: first/clean/unclean sessions, held backup preservation, failure record priority and profile isolation, clean-exit rearming");
    }
}
