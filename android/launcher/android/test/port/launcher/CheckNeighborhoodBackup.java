package port.launcher;

import java.io.File;
import java.io.InterruptedIOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.attribute.FileTime;

/** Standalone JVM regression test for NeighborhoodBackup. Run with java -ea. */
public final class CheckNeighborhoodBackup {
    private static NeighborhoodBackup.Progress mirror(NeighborhoodBackup backup) throws Exception {
        NeighborhoodBackup.Progress progress = new NeighborhoodBackup.Progress();
        assert backup.mirror(10_000, progress, () -> {}) == NeighborhoodBackup.Status.COMPLETE;
        return progress;
    }

    public static void main(String[] args) throws Exception {
        if (!CheckNeighborhoodBackup.class.desiredAssertionStatus()) throw new IllegalStateException("Use java -ea");
        if (args.length == 1) {
            try (NeighborhoodBackup.Guard lock = NeighborhoodBackup.tryLock(new File(args[0]))) {
                assert lock == null : "Other process acquired the guard";
            }
            return;
        }
        boolean castaway = args.length == 2 && "--castaway".equals(args[0]);
        Path profile = Files.createTempDirectory("neighborhood-backup-jvm-");
        Path live = Files.createDirectories(profile.resolve(castaway
                ? "Documents/Electronic Arts/The Sims Castaway Stories/Neighborhoods"
                : "Documents/EA Games/The Sims 2 Legacy/Neighborhoods"));
        Path backups = profile.resolve("Backups");
        Path copy = backups.resolve("Neighborhoods");
        Path a = Files.write(live.resolve("N001.package"), new byte[]{1});
        Path b = Files.write(live.resolve("N002.package"), new byte[]{2, 3});
        Path realTmp = Files.write(live.resolve("N001.package.tmp"), new byte[]{4});
        Files.createDirectory(live.resolve("Empty"));
        NeighborhoodBackup backup = castaway ? new NeighborhoodBackup(profile.toFile(), true)
                : new NeighborhoodBackup(profile.toFile());

        assert backup.complete() == null;
        assert mirror(backup).copied == 4;
        assert backup.complete().files == 3 && backup.complete().bytes == 4;
        assert Files.isDirectory(copy.resolve("Empty"));
        assert mirror(backup).copied == 0;

        Files.write(a, new byte[]{5, 6});
        assert mirror(backup).copied == 2;
        assert Files.readAllBytes(copy.resolve(a.getFileName()))[0] == 5;
        assert Files.readAllBytes(copy.resolve(b.getFileName()))[0] == 2;
        Files.setLastModifiedTime(b, FileTime.fromMillis(Files.getLastModifiedTime(b).toMillis() - 10_000));
        assert mirror(backup).copied == 2;
        assert Files.getLastModifiedTime(b).equals(Files.getLastModifiedTime(copy.resolve(b.getFileName())));
        Files.delete(b);
        assert mirror(backup).copied == 0 && !Files.exists(copy.resolve(b.getFileName()));
        assert backup.complete().files == 2 && backup.complete().bytes == 3;

        Files.write(a, new byte[]{7, 8, 9});
        NeighborhoodBackup.Progress interrupted = new NeighborhoodBackup.Progress();
        try {
            backup.mirror(10_000, interrupted, () -> {
                if (interrupted.copied > 0) Thread.currentThread().interrupt();
            });
            throw new AssertionError("Interrupted backup completed");
        } catch (InterruptedIOException expected) {
            Thread.interrupted();
        }
        assert backup.complete() == null;
        assert Files.exists(backups.resolve("Neighborhoods.manifest.tmp"));
        assert Files.readAllBytes(copy.resolve(a.getFileName()))[0] == 5;
        Path stale = Files.write(copy.resolve("N002.package.tmp"), new byte[]{0});
        Path scratch = Files.createDirectories(backups.resolve("Neighborhoods.copy"));
        Files.write(scratch.resolve("N001.package.tmp"), new byte[]{0});
        assert mirror(backup).copied == 3 && !Files.exists(stale) && !Files.exists(scratch);
        assert Files.readAllBytes(copy.resolve(realTmp.getFileName()))[0] == 4;

        Files.write(a, new byte[]{10});
        Files.delete(realTmp);
        Path replaced = Files.createDirectory(backups.resolve("Neighborhoods.replaced"));
        Files.write(replaced.resolve("previous.package"), new byte[]{11});
        backup.restore(backup.complete());
        assert Files.readAllBytes(a)[0] == 7 && Files.readAllBytes(realTmp)[0] == 4;
        assert !Files.exists(b) && Files.isDirectory(live.resolve("Empty"));
        assert Files.readAllBytes(replaced.resolve("previous.package"))[0] == 11;
        try (java.util.stream.Stream<Path> displaced = Files.list(backups)) {
            Path retained = displaced.filter(path -> path.getFileName().toString().startsWith("Neighborhoods.replaced-")).findFirst().get();
            assert Files.readAllBytes(retained.resolve(a.getFileName()))[0] == 10;
        }
        assert backup.complete().bytes == 4;

        Path ready = backups.resolve("Neighborhoods.restore-ready");
        Files.move(live, ready);
        java.util.Properties receipt=new java.util.Properties(), published=new java.util.Properties();
        published=NeighborhoodBackup.load(backups.resolve("Neighborhoods.manifest"));
        receipt.setProperty("sha256",published.getProperty("sha256"));
        try(java.io.OutputStream out=Files.newOutputStream(backups.resolve("Neighborhoods.restore-manifest"))){receipt.store(out,null);}
        Path staging = Files.createDirectory(backups.resolve("Neighborhoods.restoring"));
        Files.write(staging.resolve("partial.package"), new byte[]{12});
        backup.recoverRestore();
        assert Files.readAllBytes(a)[0] == 7 && !Files.exists(ready) && !Files.exists(staging);
        try (NeighborhoodBackup.Guard lock = NeighborhoodBackup.tryLock(profile.toFile())) {
            assert lock != null && NeighborhoodBackup.tryLock(profile.toFile()) == null;
            File java = new File(System.getProperty("java.home"), "bin/java");
            Process contender = new ProcessBuilder(java.getPath(), "-ea", "-cp", System.getProperty("java.class.path"),
                    CheckNeighborhoodBackup.class.getName(), profile.toString()).inheritIO().start();
            assert contender.waitFor() == 0;
        }
        try (NeighborhoodBackup.Guard lock = NeighborhoodBackup.tryLock(profile.toFile())) {
            assert lock != null;
        }
        System.out.println("PASS: initial and incremental mirror, deletion, interruption, restore, recovery, and process guard");
    }
}
