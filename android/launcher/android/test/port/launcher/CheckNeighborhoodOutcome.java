package port.launcher;

import java.io.IOException;
import java.io.InterruptedIOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Properties;

/** F2/F4 regressions on the JVM: the app's recoverRestore() before mirror() must not defeat the
 *  per-file resume, and every mirror outcome must be recorded for the launcher's storage card.
 *  LOW_SPACE is exercised through the usableSpace() override, never by filling a disk. */
public final class CheckNeighborhoodOutcome {
    private static final int SIZE = 2 * 1024 * 1024;

    private static Path live(Path profile) throws Exception {
        return Files.createDirectories(profile.resolve("Documents/EA Games/The Sims 2 Legacy/Neighborhoods"));
    }

    private static void write(Path live, String name, int size, int seed) throws Exception {
        byte[] bytes = new byte[size];
        for (int i = 0; i < size; i++) bytes[i] = (byte) (seed + i * 17 + i / 131);
        Path path = live.resolve(name);
        Files.createDirectories(path.getParent());
        Files.write(path, bytes);
    }

    private static InterruptedIOException interrupt(NeighborhoodBackup backup, long threshold)
            throws Exception {
        NeighborhoodBackup.Progress progress = new NeighborhoodBackup.Progress();
        try {
            backup.mirror(30_000, progress, () -> { if (progress.copied > threshold) Thread.currentThread().interrupt(); });
            throw new AssertionError("Expected interruption");
        } catch (InterruptedIOException expected) {
            Thread.interrupted();
            return expected;
        }
    }

    /** F2: the game and the entry activity both run recoverRestore() before mirror(); the synced
     *  scratch copies must survive it and the rerun must copy only the rest. */
    private static void resumeAfterRecoverRestore() throws Exception {
        Path profile = Files.createTempDirectory("neighborhood-recover-resume-");
        Path live = live(profile);
        write(live, "N001/town.package", SIZE, 1);
        write(live, "small.package", 512, 2);
        NeighborhoodBackup backup = new NeighborhoodBackup(profile.toFile());
        NeighborhoodBackup.Progress first = new NeighborhoodBackup.Progress();
        try {
            backup.mirror(30_000, first, () -> { if (first.copied > 512 * 1024) Thread.currentThread().interrupt(); });
            throw new AssertionError("Expected interruption");
        } catch (InterruptedIOException expected) { Thread.interrupted(); }
        assert first.copied > 0 && first.copied < SIZE + 512;
        backup.recoverRestore(); // The app runs this before every mirror; the scratch tree must survive it.
        assert Files.isDirectory(profile.resolve("Backups/Neighborhoods.copy")) : "recoverRestore deleted the resume scratch";
        NeighborhoodBackup.Progress second = new NeighborhoodBackup.Progress();
        assert backup.mirror(30_000, second, () -> {}) == NeighborhoodBackup.Status.COMPLETE;
        assert second.copied == second.planned : "Resume must plan only the remainder";
        assert second.planned + first.copied == SIZE + 512 : "The rerun restarted from zero instead of resuming";
        assert !Files.exists(profile.resolve("Backups/Neighborhoods.copy"));
        System.out.println("PASS F2: recoverRestore keeps the synced scratch and the rerun resumes per file");
    }

    /** F4: complete, partial, failed and low-space outcomes are recorded and readable. */
    private static void outcomes() throws Exception {
        Path profile = Files.createTempDirectory("neighborhood-outcome-");
        Path live = live(profile);
        Path backups = profile.resolve("Backups");
        write(live, "N001/town.package", SIZE, 3);
        NeighborhoodBackup backup = new NeighborhoodBackup(profile.toFile());
        assert backup.mirror(30_000, new NeighborhoodBackup.Progress(), () -> {}) == NeighborhoodBackup.Status.COMPLETE;
        Properties complete = backup.lastOutcome();
        assert "complete".equals(complete.getProperty("status")) : complete;

        // An interruption records "partial".
        write(live, "big.package", SIZE, 4);
        interrupt(backup, 512 * 1024);
        assert "partial".equals(backup.lastOutcome().getProperty("status")) : "partial not recorded";

        // A real failure records "failed" with its reason: the mirror tree replaced by a file is
        // an invalid directory the very first checks refuse.
        Path mirror = backups.resolve("Neighborhoods");
        deleteTree(mirror);
        Files.write(mirror, new byte[] {9});
        try {
            backup.mirror(30_000, new NeighborhoodBackup.Progress(), () -> {});
            throw new AssertionError("Expected failure");
        } catch (IOException expected) { }
        Properties failed = backup.lastOutcome();
        assert "failed".equals(failed.getProperty("status")) && !failed.getProperty("detail").isEmpty() : failed;

        // LOW_SPACE through the fixture override, never by filling a real disk.
        Files.delete(mirror);
        NeighborhoodBackup smallDisk = new NeighborhoodBackup(profile.toFile()) {
            @Override long usableSpace(Path path) { return 1024; }
        };
        assert smallDisk.mirror(30_000, new NeighborhoodBackup.Progress(), () -> {}) == NeighborhoodBackup.Status.LOW_SPACE;
        assert "low-space".equals(smallDisk.lastOutcome().getProperty("status")) : "low-space not recorded";
        System.out.println("PASS F4: complete/failed/partial/low-space outcomes recorded, lastOutcome reads them");
    }

    private static void deleteTree(Path path) throws Exception {
        if (!Files.exists(path)) return;
        try (java.util.stream.Stream<Path> entries = Files.walk(path)) {
            for (Path entry : entries.sorted(java.util.Comparator.reverseOrder()).toArray(Path[]::new)) Files.delete(entry);
        }
    }

    public static void main(String[] args) throws Exception {
        if (!CheckNeighborhoodOutcome.class.desiredAssertionStatus()) throw new IllegalStateException("Use java -ea");
        resumeAfterRecoverRestore();
        outcomes();
    }
}
